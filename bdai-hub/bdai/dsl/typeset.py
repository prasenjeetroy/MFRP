"""
bdai.dsl.typeset -- `inline`: show an expression as real maths notation.

    inline sqrt(a) + x ** 2 / 3          # √a + x²⁄3, typeset: a radical with a bar,
                                         # a raised 2, a stacked fraction
    inline (x) ==> ... is shown as x ↦ ...
    inline a ** 2 + b ** 2 = c ** 2      # an equation: nothing is worked out
    inline sqrt(2) * pi =                # a bare = at the end works it out: … = 4.442883

The code is never run to draw it (only the bare `=` runs it), so names such as
x need no value.  The expression's syntax tree is laid out as a small tree of
boxes, the shapes of maths notation:

    ("mi", "x")  ("mn", "2")  ("mo", "+")  ("mtext", "if ")   letters, numbers, signs, words
    ("row", [box, ...])                                       side by side
    ("frac", top, bottom)  ("sqrt", box)  ("root", box, n)    stacked / under a radical
    ("sup", base, power)  ("sub", base, index)  ("subsup", base, index, power)
    ("under", base, below)  ("underover", base, below, above) lim, Σ, Π
    ("fence", "(", box, ")")  ("binom", n, k)  ("table", [[box, ...], ...])

and the boxes are written out twice: as MathML, which browsers typeset
natively (DSL Studio shows it in a maths font), and as plain Unicode text
(√a + x²/3) for the terminal, str() and print checks.
"""

from __future__ import annotations

import contextvars
import math
import re
from html import escape

from . import ast as A
from .errors import DSLRuntimeError

GREEK = {
    "alpha": "α", "beta": "β", "gamma": "γ", "delta": "δ", "epsilon": "ε", "zeta": "ζ", "eta": "η",
    "theta": "θ", "iota": "ι", "kappa": "κ", "lambda": "λ", "lam": "λ", "mu": "μ", "nu": "ν", "xi": "ξ",
    "pi": "π", "rho": "ρ", "sigma": "σ", "tau": "τ", "phi": "φ", "chi": "χ", "psi": "ψ", "omega": "ω",
    "Gamma": "Γ", "Delta": "Δ", "Theta": "Θ", "Lambda": "Λ", "Xi": "Ξ", "Pi": "Π", "Sigma": "Σ",
    "Phi": "Φ", "Psi": "Ψ", "Omega": "Ω", "inf": "∞", "infinity": "∞",
}
COMPARE = {"==": "=", "!=": "≠", "===": "≡", "!==": "≢", "<": "<", ">": ">", "<=": "≤", ">=": "≥", "in": "∈"}
FUNCTIONS = {"sin", "cos", "tan", "sec", "csc", "cot", "sinh", "cosh", "tanh", "erf", "max", "min",
             "gcd", "lcm", "sign", "mean", "median", "sum", "det"}
INVERSE = {"asin": "sin", "acos": "cos", "atan": "tan", "asinh": "sinh", "acosh": "cosh", "atanh": "tanh"}
SUPER = str.maketrans("0123456789+-−=()niaxykT", "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁻⁼⁽⁾ⁿⁱᵃˣʸᵏᵀ")
SUB = str.maketrans("0123456789+-−=()aeioxnkmt", "₀₁₂₃₄₅₆₇₈₉₊₋₋₌₍₎ₐₑᵢₒₓₙₖₘₜ")
SPACED = {"+", "−", "±", "⇒", "⇔", "⇐", "=", "≠", "≡", "≢", "<", ">", "≤", "≥", "≈", "∈", "∧", "∨", "→", "↦", "×", "mod"}
APPLY = "\u2061"          # the invisible "function application" sign of MathML
ARROWS = {"=>": "⇒", "->": "→", "<=>": "⇔", "<=": "⇐"}     # inline "=>", x = 2

# While an inline is laid out, @{expression} needs the interpreter to work the
# expression out: eval_Inline puts a function here (per thread, per run).
EVALUATE = contextvars.ContextVar("inline_evaluate", default=None)
RAW = contextvars.ContextVar("inline_raw", default=False)      # inline _ ...: nothing worked out
HELD_VALUES = contextvars.ContextVar("held_values", default=False)   # print: @(2 * pi) is 6.283185


def as_text(node):
    """A formula as print shows it: like inline @{...}, with @(...) as its value."""
    from .interpreter import format_number
    token = HELD_VALUES.set(True)
    try:
        return _text(layout(plain_simplify(node), format_number))
    finally:
        HELD_VALUES.reset(token)

# How tightly each kind of expression binds, to know where brackets go back in
# (the syntax tree has no brackets: a * (b + c) is just Binary(*, a, Binary(+, ...))).
LOGIC, COMPARISON, SUM, PRODUCT, NEGATIVE, POWER, ATOM = range(7)


class MathValue:
    """What `inline ...` makes: print() and a line on its own show it as maths."""
    dsl_type = "math"

    def __init__(self, box, boxed=False):
        self.box = box
        self.boxed = boxed            # inline sol ...: a solution, drawn in a box

    def mathml(self) -> str:
        return f'<math displaystyle="true">{_mathml(self.box)}</math>'

    def text(self) -> str:
        return _text(self.box)

    def dsl_str(self, nested=False):
        return self.text()

    def part(self) -> dict:
        part = {"mathml": self.mathml(), "text": self.text()}
        if self.box[0] == "table" and self.box[2] == "steps":
            part["lines"] = step_lines_parts(self.box)   # words wrap; only the maths is typeset
            if self.boxed:                               # inline sol @{algebra.steps(...)}: the answer boxed
                part["sol_line"] = len(part["lines"]) - 1
        elif self.boxed:
            part["boxed"] = True
        return part


def step_lines_parts(box) -> list:
    """algebra.steps' working for the console: one line per step, each a list of
    {"text"} and {"mathml"} pieces, so a long step wraps instead of being cut off."""
    lines = []
    for (row,) in box[1]:
        pieces = []
        for item in row[1] if row[0] == "row" else [row]:
            if item[0] == "mtext":
                pieces.append({"text": item[1]})
            elif item[0] == "space":
                pieces.append({"text": " "})
            else:
                pieces.append({"mathml": f'<math displaystyle="true">{_mathml(item)}</math>', "text": _text(item)})
        lines.append(pieces)
    return lines


# ----------------------------------------------------------------- layout
def layout(node, number_text) -> tuple:
    """The box for an expression's syntax tree.  number_text(v) writes a number."""
    return _lay(node, number_text)[0]


def _atom_node(atoms, v):
    return atoms[int(v[1:])][0] if v.startswith("\0") else None


def solution_box(value, lhs, number_text):
    """x = @{trig.solve(...)} (lhs the x) or @{trig.solve(...)} alone (lhs None):
    x = π/6, 5π/6, and "no solution" when there is none."""
    if not value:
        return ("mtext", "no solution")
    if value.var is None:
        return value_box(value, number_text)
    lhs = _name(value.var) if lhs is None else lhs
    return ("row", [lhs, ("mo", "="), value_box(value, number_text)])


def value_box(value, number_text):
    """The box for a worked-out value (after a bare `=`)."""
    if isinstance(value, MathValue):
        return value.box
    if hasattr(value, "node") and isinstance(value, float):      # @(2 * pi), trig.solve's π/6
        return layout(A.Hold(value.node, float(value)), number_text)
    if getattr(value, "dsl_type", None) == "symbol" and hasattr(value, "node"):
        return layout(value.node, number_text)       # x = inline_var; r = 3 * x: the formula 3x
    if hasattr(value, "step_lines"):
        return steps_box(value.step_lines)           # algebra.steps(...): the working, typeset
    if hasattr(value, "var") and isinstance(value, list):     # trig.solve / calc.solve: π/6, 5π/6
        return _commas([math_box(v) if isinstance(v, str) else value_box(v, number_text) for v in value]) \
            if value else ("mtext", "no solution")
    if getattr(value, "solved", False) and isinstance(value, dict):   # algebra.solve of a system
        return _commas([("row", [_name(str(k)), ("mo", "="), value_box(v, number_text)]) for k, v in value.items()])
    if isinstance(value, dict):                  # a dict: {a: 1, b: 2}
        return ("fence", "{", _commas([("row", [("mtext", str(k)), ("mo", ":"), value_box(v, number_text)])
                                        for k, v in value.items()]), "}")
    if callable(value) or type(value).__name__ in ("Builtin", "Function"):
        raise DSLRuntimeError("inline shows numbers and formulas, not a function: show one of its values, "
                              "like inline sol y(1) =", error_type="TypeError")
    if isinstance(value, bool) or value is None:
        return ("mtext", "true" if value is True else "false" if value is False else "null")
    if isinstance(value, complex):               # -2i, 1 + 2i
        im = ("row", [("mn", number_text(abs(value.imag))), ("mi", "i")]) if abs(value.imag) != 1 else ("mi", "i")
        if value.real == 0:
            return ("row", [("mo", "−"), im]) if value.imag < 0 else im
        return ("row", [value_box(value.real, number_text), ("mo", "−" if value.imag < 0 else "+"), im])
    if isinstance(value, (int, float)):
        if isinstance(value, float) and math.isinf(value):
            return ("row", [("mo", "−"), ("mi", "∞")]) if value < 0 else ("mi", "∞")
        if value < 0:
            return ("row", [("mo", "−"), ("mn", number_text(-value))])
        return ("mn", number_text(value))
    if isinstance(value, str):
        return ("mtext", value)
    if getattr(value, "dsl_type", None) == "matrix" or type(value).__name__ == "Matrix":
        value = value.rows                     # a matrix made with m(2 * 2) = row1: ... row2: ...
    if isinstance(value, list):
        if value and all(isinstance(r, list) and r and len(r) == len(value[0]) for r in value):
            return ("fence", "[", ("table", [[value_box(v, number_text) for v in r] for r in value]), "]")
        return ("fence", "[", _commas([value_box(v, number_text) for v in value]), "]")
    if hasattr(value, "dsl_str") and not isinstance(value, (int, float, complex)):
        return ("mtext", value.dsl_str())              # undefined, a dict, ...
    return ("mn", number_text(value).replace("-", "−"))


def _lay(node, num):
    """(box, how tightly it binds)."""
    lay = lambda n: _lay(n, num)
    if isinstance(node, A.Binary) and node.op == "/" and isinstance(node.left, A.Unary) and node.left.op == "-":
        node = A.Unary("-", A.Binary("/", node.left.operand, node.right))   # -3y/2 is −3y/2, not (−3y)/2
    if isinstance(node, A.Number):
        return ("mn", num(node.value)), ATOM
    if isinstance(node, A.UnitNumber):
        unit = {"i": ("mi", "i"), "j": ("mi", "j")}.get(node.unit, ("mi", "ε"))
        if node.value == 1:
            return unit, ATOM
        return ("row", [("mn", num(node.value)), unit]), PRODUCT
    if isinstance(node, A.Name):
        return _name(node.id), ATOM
    if isinstance(node, A.String):
        if node.value.strip() in ARROWS:              # inline "=>", x = 2
            return ("mo", ARROWS[node.value.strip()]), ATOM
        return ("mtext", node.value), ATOM
    if isinstance(node, A.Splice):
        return _splice(node, num)
    if isinstance(node, A.Named):                     # y = x ** 2 + c, inside 3y: shown as y
        return _name(node.name), ATOM
    if isinstance(node, A.Hold):                      # @(2 * pi): 2π in inline, 6.283185 in print
        if HELD_VALUES.get() and node.value is not None:
            return lay(A.Number(node.value))
        token = RAW.set(True)
        try:
            return lay(node.expr)
        finally:
            RAW.reset(token)
    if isinstance(node, A.Bool):
        return ("mtext", "true" if node.value else "false"), ATOM
    if isinstance(node, A.Null):
        return ("mtext", "null"), ATOM
    if isinstance(node, A.Undefined):
        return ("mtext", "undefined"), ATOM
    if isinstance(node, A.Unary):
        if node.op in ("-", "±"):
            inner, p = lay(node.operand)
            return ("row", [("mo", "−" if node.op == "-" else "±"), _wrap(inner, p, PRODUCT)]), NEGATIVE
        if node.op == "-":
            inner, p = lay(node.operand)
            return ("row", [("mo", "−"), _wrap(inner, p, PRODUCT)]), NEGATIVE
        inner, p = lay(node.operand)
        return ("row", [("mo", "¬"), _wrap(inner, p, NEGATIVE)]), NEGATIVE
    if isinstance(node, A.Binary):
        return _binary(node, num)
    if isinstance(node, A.InlineLine):
        raise DSLRuntimeError("inline a, b: the parts go at the start of a line", error_type="SyntaxError")
    if isinstance(node, A.Chain):
        parts = [_wrap(*lay(node.operands[0]), SUM)]
        for op, operand in zip(node.ops, node.operands[1:]):
            parts += [("mo", COMPARE[op]), _wrap(*lay(operand), SUM)]
        return ("row", parts), COMPARISON
    if isinstance(node, A.Logical):
        left, right = lay(node.left), lay(node.right)
        sign = "∧" if node.op == "and" else "∨"
        return ("row", [_wrap(*left, COMPARISON), ("mo", sign), _wrap(*right, COMPARISON)]), LOGIC
    if isinstance(node, A.Call):
        return _call(node, num)
    if isinstance(node, A.Index):
        base, p = lay(node.obj)
        return ("sub", _wrap(base, p, ATOM), lay(node.index)[0]), ATOM
    if isinstance(node, A.Member):
        if node.name == "T":                                     # m.T: the transpose, mᵀ
            base, p = lay(node.obj)
            return ("sup", _wrap(base, p, ATOM), ("mi", "T")), POWER
        if isinstance(node.obj, A.Name):
            return ("mi", f"{node.obj.id}.{node.name}"), ATOM
        return ("row", [_wrap(*lay(node.obj), ATOM), ("mo", "."), ("mi", node.name)]), ATOM
    if isinstance(node, A.ListLit):
        items = node.items
        rows = [r.items if isinstance(r, A.ListLit) else None for r in items]
        if items and all(r is not None and r and len(r) == len(rows[0]) for r in rows):
            return ("fence", "[", ("table", [[lay(v)[0] for v in r] for r in rows]), "]"), ATOM
        return ("fence", "[", _commas([lay(v)[0] for v in items]), "]"), ATOM
    if isinstance(node, A.FnLit):
        params = _commas([_name(p) for p in node.params])
        if len(node.params) != 1:
            params = ("fence", "(", params, ")")
        return ("row", [params, ("mo", "↦"), lay(_body(node))[0]]), LOGIC
    if isinstance(node, A.Conditional):
        return _cases([(lay(node.then)[0], lay(node.cond)[0])], lay(node.other)[0]), ATOM
    if isinstance(node, A.Piecewise):
        pieces = [(lay(value)[0], lay(cond)[0]) for cond, value in node.pieces]
        return _cases(pieces, lay(node.other)[0] if node.other is not None else None), ATOM
    raise DSLRuntimeError(f"inline can't write {_what(node)} as maths: use numbers, names, "
                          "operators and maths functions", error_type="TypeError")


def _splice(node, num):
    """@{expression}: the expression's VALUE, written as maths."""
    evaluate = EVALUATE.get()
    if evaluate is None:
        raise DSLRuntimeError("@{...} only works inside inline", error_type="SyntaxError")
    value = evaluate(node.expr)
    if hasattr(value, "step_lines"):
        return steps_box(value.step_lines), ATOM     # algebra.steps(eq): the working, typeset
    if isinstance(value, str):
        return math_box(value), ATOM                 # eq = "x + 2 = 4"; inline @{eq}
    if getattr(value, "dsl_type", None) == "symbol" and hasattr(value, "node"):
        # @{eq}: like terms collected, numbers worked out, y kept as y;  _ @{eq}: as built
        return _lay(value.node if RAW.get() else plain_simplify(value.node), num)
    if getattr(value, "dsl_type", None) == "eqtn":       # eq = eqtn x + 1 + y = 0
        boxes = [layout(n if RAW.get() else plain_simplify(n), num) for n in value.nodes()]
        out = boxes[0]
        for box in boxes[1:]:
            out = ("row", [out, ("mo", "="), box])
        return out, ATOM
    if hasattr(value, "node") and isinstance(value, float):      # r = @(2 * pi); inline @{r}: 2π
        return _lay(A.Hold(value.node, float(value)), num)
    box = value_box(value, num)
    return box, (NEGATIVE if box_is_negative(box) else ATOM)


# ------------------------------------------------- maths written as text
# (?![\w.]): a whole number only, so 14x is 14 * x (not 1 * 4x after backtracking)
_MATH_TOKEN = re.compile(r"\s*(?:(\d+\.?\d*(?:e[+-]?\d+)?[ij]?(?![\w.])|\.\d+[ij]?(?![\w.])|\d+\.?\d*)"
                         r"|([A-Za-z_]\w*)|(\*\*|\+/-|<=|>=|!=|==|[-+*/^()=×·±,<>≤≥≠%]))")
_OPS = {"^": "**", "×": "*", "·": "*", "+/-": "±", "≤": "<=", "≥": ">=", "≠": "!="}
_WORDS = set(GREEK) | {"pi", "inf", "sqrt", "root", "abs", "exp", "log", "ln", "sin", "cos", "tan"}


def math_source(text):
    """Maths as written on paper, "3x**2 + 4x = 0" or "(-4 ± sqrt(52)) / 2a", as
    BDAI Script: 3x is (3 * x), so / 2a divides by 2a; ^ is a power; ac is a * c."""
    toks, pos = [], 0
    text = text.strip()
    while pos < len(text):
        m = _MATH_TOKEN.match(text, pos)
        if not m or m.end() == pos:
            raise ValueError(text[pos:])
        number, name, op = m.groups()
        if name and 2 <= len(name) <= 3 and name.isalpha() and name not in _WORDS \
                and not text[m.end():].lstrip().startswith("("):
            toks += [("name", ch) for ch in name]        # ax is a·x, 4ac is 4·a·c
        else:
            toks.append(("num", number) if number else ("name", name) if name else ("op", _OPS.get(op, op)))
        pos = m.end()
    out, i = _run(toks, 0)
    if i != len(toks):
        raise ValueError(text)
    return out


def _run(toks, i, stop=None):
    """Read terms until `stop`: (BDAI source, next index)."""
    out = []
    while i < len(toks) and toks[i] != ("op", stop):
        factors = []
        while i < len(toks) and (toks[i][0] in ("num", "name") or toks[i] == ("op", "(")):
            factor, i = _factor(toks, i)
            factors.append(factor)
        if factors:
            out.append(factors[0] if len(factors) == 1 else "(" + " * ".join(factors) + ")")
        if i < len(toks) and toks[i] != ("op", stop):
            if toks[i][0] != "op":
                raise ValueError(toks[i][1])
            out.append({"=": " = ", ",": ", "}.get(toks[i][1], f" {toks[i][1]} "))
            i += 1
    return "".join(out), i


def _factor(toks, i):
    kind, value = toks[i]
    if (kind, value) == ("op", "("):
        inner, i = _run(toks, i + 1, ")")
        text = f"({inner})"
    elif kind == "name" and i + 1 < len(toks) and toks[i + 1] == ("op", "(") and len(value) > 1:
        inner, i = _run(toks, i + 2, ")")             # sqrt(52): a call
        text = f"{value}({inner})"
    else:
        text = value
    i += 1
    if i < len(toks) and toks[i] == ("op", "**"):     # 2x**2 is 2·x², not (2x)²
        i += 1
        sign = ""
        if i < len(toks) and toks[i] in (("op", "-"), ("op", "+")):
            sign, i = toks[i][1], i + 1
        power, i = _factor(toks, i)
        text = f"{text} ** {sign}{power}"
    return text, i


def _parse_inline(text):
    from .parser import parse
    program = parse("inline " + math_source(text))
    return program.body[0].expr


def math_node(text):
    """The syntax tree of maths written as text, "4x**2 + 9x" (no =)."""
    return _parse_inline(text).expr


def math_box(text, num=None):
    """Maths written as text, laid out; text that isn't maths stays text."""
    if num is None:
        from .interpreter import format_number as num
    try:
        node = _parse_inline(text)
        box = layout(node.expr, num)
        for side in node.rhs:
            box = ("row", [box, ("mo", "="), layout(side, num)])
        return box
    except Exception:                                   # not maths after all: show it as it is
        return ("mtext", text)


def steps_box(lines):
    """The working of algebra.steps, one step a line: words as text, maths (between $ marks) typeset."""
    rows = []
    for line in lines:
        parts = []
        for k, piece in enumerate(line.split("$")):
            if not piece.strip():
                continue
            if parts and not (k % 2 == 0 and piece.lstrip()[:1] in ",.:;)"):   # no space before ", with"
                parts.append(("space",))
            parts.append(math_box(piece) if k % 2 else ("mtext", piece.strip()))
        rows.append([("row", parts)])
    return ("table", rows, "steps")


def _what(node):
    names = {"DictLit": "a dict", "SetLit": "a set", "Template": "a template string",
             "ListComp": "a list comprehension", "Input": "a ? question", "Slice": "a slice"}
    return names.get(type(node).__name__, f"a {type(node).__name__}")


def _name(name):
    if name in GREEK:
        return ("mi", GREEK[name])
    if "_" in name.strip("_"):
        base, _, index = name.strip("_").partition("_")
        return ("sub", _name(base), ("mn", index) if index.isdigit() else _name(index))
    return ("mi", name)


def _body(fn):
    """The expression a one-line function (x) ==> ... gives."""
    if len(fn.body) == 1 and isinstance(fn.body[0], A.Return) and fn.body[0].value is not None:
        return fn.body[0].value
    raise DSLRuntimeError("inline can only write a one-line function, (x) ==> ..., as maths",
                          error_type="TypeError")


def _wrap(box, binds, needs):
    """Put brackets round a box that binds more loosely than its place needs."""
    return ("fence", "(", box, ")") if binds < needs else box


def _commas(boxes):
    out = []
    for i, b in enumerate(boxes):
        out += ([("mo", ",")] if i else []) + [b]
    return ("row", out)


def _cases(pieces, other):
    rows = [[value, ("row", [("mtext", "if "), cond])] for value, cond in pieces]
    if other is not None:
        rows.append([other, ("mtext", "otherwise")])
    return ("fence", "{", ("table", rows, "cases"), "")


def _starts_with_number(box):
    while box[0] == "row" and box[1]:
        box = box[1][0]
    while box[0] in ("sup", "sub", "subsup"):
        box = box[1]
    return box[0] == "mn" or box == ("mo", "−")


def _number_factor(node):
    """2 or -2 in a product, as a number (else None)."""
    if isinstance(node, A.Number) and not isinstance(node.value, bool):
        return node.value
    if isinstance(node, A.Unary) and node.op == "-" and isinstance(node.operand, A.Number):
        return -node.operand.value
    return None


def _factors(node, out):
    if isinstance(node, A.Binary) and node.op == "*":
        _factors(node.left, out)
        _factors(node.right, out)
    else:
        out.append(node)
    return out


def tidy_product(node):
    """x * 2 -> 2x and 2 * 7 * x**4 -> 14x^4: the numbers in a product are
    multiplied together and put in front, as in maths.  A product of numbers
    only (2 * 3) is left as written."""
    factors = _factors(node, [])
    numbers = [v for v in map(_number_factor, factors) if v is not None]
    rest = [f for f in factors if _number_factor(f) is None]
    if not numbers or not rest or (len(numbers) == 1 and _number_factor(factors[0]) is not None):
        return node
    coef = 1
    for v in numbers:
        coef *= v
    if coef == 0:
        return node
    if isinstance(coef, float) and coef.is_integer():
        coef = int(coef)
    body = A.Number(abs(coef)) if abs(coef) != 1 else None
    for f in rest:                                   # 2 * a * b, built left to right like the parser
        body = f if body is None else A.Binary("*", body, f)
    return A.Unary("-", body) if coef < 0 else body


def _whole_coefficient(node):
    """4 * x -> (4, x); x -> (1, x); 6 -> (6, None).  None when a number in it isn't whole."""
    factors = _factors(node, [])
    coef, rest = 1, []
    for f in factors:
        v = _number_factor(f)
        if v is None:
            rest.append(f)
        elif isinstance(v, int) or (isinstance(v, float) and v.is_integer()):
            coef *= int(v)
        else:
            return None
    body = None
    for f in rest:
        body = f if body is None else A.Binary("*", body, f)
    return coef, body


def _with_coefficient(coef, body):
    """coef * body as a flat product: 2 * x * y, -x, 3."""
    out = A.Number(abs(coef)) if abs(coef) != 1 or body is None else None
    for f in (_factors(body, []) if body is not None else []):
        out = f if out is None else A.Binary("*", out, f)
    return A.Unary("-", out) if coef < 0 else out


def tidy_division(node):
    """4x/2 -> 2x, 6x/4 -> 3x/2, 4x/(2y) -> 2x/y: whole numbers above and below
    the line are cancelled.  A division of numbers only (8/2, a step of the
    working) is left as written."""
    left, right = node.left, node.right
    if isinstance(left, A.Binary) and left.op == "/":      # 3x/2/2 is 3x/(2 * 2)
        left, right = left.left, A.Binary("*", left.right, right)
    top, bottom = _whole_coefficient(left), _whole_coefficient(right)
    if top is None or bottom is None or (top[1] is None and bottom[1] is None):
        return node
    (a, upper), (b, lower) = top, bottom
    if b == 0 or a == 0:
        return node
    g = math.gcd(a, b) * (-1 if b < 0 else 1)
    if g == 1 and left is node.left:
        return node
    a, b = a // g, b // g
    numerator = _with_coefficient(abs(a), upper)
    out = numerator if b == 1 and lower is None else A.Binary("/", numerator, _with_coefficient(b, lower))
    return A.Unary("-", out) if a < 0 else out                 # −3x/2, not (−3x)/2


def _binary(node, num):
    if node.op == "*" and not RAW.get():
        tidy = tidy_product(node)
        if tidy is not node:
            return _lay(tidy, num)
    if node.op == "/" and not RAW.get():
        tidy = tidy_division(node)
        if tidy is not node:
            return _lay(tidy, num)
    op = node.op
    (left, lp), (right, rp) = _lay(node.left, num), _lay(node.right, num)
    if op in ("+", "-", "±"):
        sign = {"+": "+", "-": "−", "±": "±"}[op]
        if box_is_negative(right):
            right, rp = ("fence", "(", right, ")"), ATOM
        return ("row", [_wrap(left, lp, SUM), ("mo", sign), _wrap(right, rp, SUM + (op != "+"))]), SUM
    if op == "/":
        return ("frac", left, right), POWER          # a fraction is a block: (a/b)² needs brackets
    if op == "**":
        base = left if lp == ATOM and left[0] not in ("frac", "sqrt", "root") else ("fence", "(", left, ")")
        return ("sup", base, right), POWER
    if op == "*":
        left, right = _wrap(left, lp, PRODUCT), _wrap(right, rp, PRODUCT + 1)
        if box_is_negative(right):
            right = ("fence", "(", right, ")")
        # 2x, 3 sin(x), x y: written side by side; 2 × 3 keeps a × (x * 2 became 2x above)
        times = [] if not _starts_with_number(right) and not right[0] == "mtext" else [("mo", "×")]
        return ("row", [left] + times + [right]), PRODUCT
    if op == "%":
        return ("row", [_wrap(left, lp, PRODUCT), ("mo", "mod"), _wrap(right, rp, PRODUCT + 1)]), PRODUCT
    if op == "@":
        return ("row", [_wrap(left, lp, PRODUCT), ("mo", "·"), _wrap(right, rp, PRODUCT + 1)]), PRODUCT
    if op in COMPARE:
        return ("row", [_wrap(left, lp, SUM), ("mo", COMPARE[op]), _wrap(right, rp, SUM)]), COMPARISON
    return ("row", [_wrap(left, lp, PRODUCT), ("mo", op), _wrap(right, rp, PRODUCT + 1)]), PRODUCT


def box_is_negative(box):
    return box[0] == "row" and bool(box[1]) and box[1][0] == ("mo", "−")


def _apply(name_box, args):
    return ("row", [name_box, ("mo", APPLY), ("fence", "(", _commas(args), ")")]), ATOM


def _call(node, num):
    lay = lambda n: _lay(n, num)[0]
    args = node.args
    name = node.callee.id if isinstance(node.callee, A.Name) else None
    n = len(args)
    if isinstance(node.callee, A.Member) and not args:      # m.det(), m.inverse(), m.transpose()
        base, p = _lay(node.callee.obj, num)
        method = node.callee.name
        if method == "det":
            return _det(base)
        if method == "inverse":
            return ("sup", _wrap(base, p, ATOM), ("row", [("mo", "−"), ("mn", "1")])), POWER
        if method == "transpose":
            return ("sup", _wrap(base, p, ATOM), ("mi", "T")), POWER
    if name == "sqrt" and n == 1:
        return ("sqrt", lay(args[0])), ATOM
    if name == "root" and n == 2:
        return ("root", lay(args[0]), lay(args[1])), ATOM
    if name == "cbrt" and n == 1:
        return ("root", lay(args[0]), ("mn", "3")), ATOM
    if name == "abs" and n == 1:
        return ("fence", "|", lay(args[0]), "|"), ATOM
    if name == "floor" and n == 1:
        return ("fence", "⌊", lay(args[0]), "⌋"), ATOM
    if name == "ceil" and n == 1:
        return ("fence", "⌈", lay(args[0]), "⌉"), ATOM
    if name == "exp" and n == 1:
        return ("sup", ("mi", "e"), lay(args[0])), POWER
    if name in ("log", "ln") and n == 1:
        return _apply(("mi", "ln"), [lay(args[0])])
    if name == "log" and n == 2:
        return _apply(("sub", ("mi", "log"), lay(args[1])), [lay(args[0])])
    if name in ("log10", "log2") and n == 1:
        return _apply(("sub", ("mi", "log"), ("mn", name[3:])), [lay(args[0])])
    if name in INVERSE and n == 1:
        return _apply(("sup", ("mi", INVERSE[name]), ("row", [("mo", "−"), ("mn", "1")])), [lay(args[0])])
    if name == "factorial" and n == 1:
        inner, p = _lay(args[0], num)
        return ("row", [_wrap(inner, p, ATOM), ("mo", "!")]), POWER
    if name == "comb" and n == 2:
        return ("binom", lay(args[0]), lay(args[1])), ATOM
    if name == "det" and n == 1:
        return _det(lay(args[0]))
    if name == "gamma" and n == 1:
        return _apply(("mi", "Γ"), [lay(args[0])])
    if name == "integral" and n == 3:
        body, var = _function_body(args[0], "x", num)
        sign = ("subsup", ("mo", "∫"), lay(args[1]), lay(args[2]))
        return ("row", [sign, body, ("space",), ("mi", "d"), var]), PRODUCT   # ∫∫ xy dx dy
    if name == "derivative" and n in (2, 3):
        body, var = _function_body(args[0], "x", num)
        order = lay(args[2]) if n == 3 else None
        d = ("mi", "d")
        top = ("sup", d, order) if order else d
        bottom = ("row", [d, ("sup", var, order) if order else var])
        at = ("sub", ("mo", "|"), ("row", [var, ("mo", "="), lay(args[1])]))
        inner = body if body[0] == "fence" else ("fence", "(", body, ")")    # d/dx (x³ − 3x), not ((...))
        return ("row", [("frac", top, bottom), inner, at]), PRODUCT
    if name == "limit" and n in (2, 3):
        body, var = _function_body(args[0], "x", num)
        to = lay(args[1])
        if n == 3 and isinstance(args[2], A.String) and args[2].value in ("left", "right"):
            to = ("sup", to, ("mo", "−" if args[2].value == "left" else "+"))
        return ("row", [("under", ("mi", "lim"), ("row", [var, ("mo", "→"), to])), body]), SUM
    if name in ("sigma", "product") and n == 3:
        body, var = _function_body(args[0], "n", num)
        sign = ("mo", "∑" if name == "sigma" else "∏")
        return ("row", [("underover", sign, ("row", [var, ("mo", "="), lay(args[1])]), lay(args[2])),
                        body]), SUM
    callee = _name(name) if name else _lay(node.callee, num)[0]
    if name in FUNCTIONS:
        callee = ("mi", name)
    return _apply(callee, [lay(a) for a in args])


def _det(box):
    """det of a written-out matrix is |a b; c d|; of anything else, det(M)."""
    if box[0] == "fence" and box[1] == "[" and box[2][0] == "table":
        return ("fence", "|", box[2], "|"), ATOM
    return _apply(("mi", "det"), [box])


def _function_body(fn, default, num):
    """(body, variable) of the function given to integral, sigma and the like:
    (t) ==> t ** 2 is t² in t; a named function f is f(x)."""
    if isinstance(fn, A.FnLit) and len(fn.params) == 1:
        body, p = _lay(_body(fn), num)
        return _wrap(body, p, PRODUCT), _name(fn.params[0])
    var = ("mi", default)
    return _apply(_lay(fn, num)[0], [var])[0], var


# --------------------------------------------------------------- writers
def _mathml(box) -> str:
    kind = box[0]
    if kind in ("mi", "mn", "mtext"):
        text = escape(box[1])
        if kind == "mi" and len(box[1]) == 1 and box[1] in "π∞ΓΔΘΛΞΠΣΦΨΩ":
            return f'<mi mathvariant="normal">{text}</mi>'
        return f"<{kind}>{text}</{kind}>"
    if kind == "mo":
        if box[1] in ("∑", "∏", "∫"):
            return f'<mo largeop="true" movablelimits="false">{box[1]}</mo>'
        if box[1] == APPLY:
            return "<mo>&#x2061;</mo>"
        return f"<mo>{escape(box[1])}</mo>"
    if kind == "space":
        return '<mspace width="0.2em"></mspace>'
    if kind == "row":
        return "<mrow>" + "".join(_mathml(b) for b in box[1]) + "</mrow>"
    if kind == "frac":
        return f"<mfrac>{_mathml(box[1])}{_mathml(box[2])}</mfrac>"
    if kind == "binom":
        return f'<mrow><mo>(</mo><mfrac linethickness="0">{_mathml(box[1])}{_mathml(box[2])}</mfrac><mo>)</mo></mrow>'
    if kind == "sqrt":
        return f"<msqrt>{_mathml(box[1])}</msqrt>"
    if kind == "root":
        return f"<mroot>{_mathml(box[1])}{_mathml(box[2])}</mroot>"
    if kind in ("sup", "sub", "under"):
        tag = {"sup": "msup", "sub": "msub", "under": "munder"}[kind]
        return f"<{tag}>{_mathml(box[1])}{_mathml(box[2])}</{tag}>"
    if kind in ("subsup", "underover"):
        tag = "msubsup" if kind == "subsup" else "munderover"
        return f"<{tag}>{_mathml(box[1])}{_mathml(box[2])}{_mathml(box[3])}</{tag}>"
    if kind == "fence":
        close = f'<mo fence="true" stretchy="true">{escape(box[3])}</mo>' if box[3] else ""
        return (f'<mrow><mo fence="true" stretchy="true">{escape(box[1])}</mo>'
                f"{_mathml(box[2])}{close}</mrow>")
    if kind == "table":
        # a piecewise or the steps of algebra.steps: lined up on the left, full-size
        # fractions (a matrix keeps the compact style of its cells)
        kind = box[2] if len(box) > 2 else ""
        td = '<mtd displaystyle="true">' if kind else "<mtd>"
        rows = "".join("<mtr>" + "".join(f"{td}{_mathml(c)}</mtd>" for c in row) + "</mtr>" for row in box[1])
        return f'<mtable class="{kind}">{rows}</mtable>' if kind else f"<mtable>{rows}</mtable>"
    raise ValueError(kind)


def _simple(box):
    return box[0] in ("mi", "mn", "fence", "sqrt", "root", "sup", "sub") or (
        box[0] == "row" and len(box[1]) == 3 and box[1][1] == ("mo", APPLY))


def _raised(box, table, mark):
    """x² for a power that has small raised digits; x^(n + 1/2) for one that hasn't."""
    text = _text(box).replace(" ", "")
    keys = {chr(k) for k in table}
    if text and all(ch in keys for ch in text):
        return text.translate(table)
    return mark + (text if _simple(box) else f"({text})")


def _text(box) -> str:
    kind = box[0]
    if kind in ("mi", "mn", "mtext"):
        return box[1]
    if kind == "space":
        return " "
    if kind == "mo":
        return "" if box[1] == APPLY else f" {box[1]} " if box[1] in SPACED else ", " if box[1] == "," else box[1]
    if kind == "row":            # a − at the start is a minus sign: no spaces round it
        out = ""
        for i, b in enumerate(box[1]):
            if i and box[1][i - 1][0] in ("sqrt", "root") and b[0] not in ("mo", "space"):
                out += "·"           # √2·π, not √2π (which reads as √(2π))
            out += "−" if i == 0 and b == ("mo", "−") else _text(b)
        while "  " in out:
            out = out.replace("  ", " ")
        return out.strip()
    if kind == "frac":
        top, bottom = box[1], box[2]
        juxtaposed = top[0] == "row" and all(b[0] in ("mn", "mi", "sup") for b in top[1])   # 2θ/3
        juxtaposed = juxtaposed or (box_is_negative(top) and len(top[1]) == 2 and _simple(top[1][1]))   # −c/3
        a = _text(top) if _simple(top) or juxtaposed else f"({_text(top)})"
        b = _text(bottom) if _simple(bottom) else f"({_text(bottom)})"
        return f"{a}/{b}"
    if kind == "binom":
        return f"C({_text(box[1])}, {_text(box[2])})"
    if kind in ("sqrt", "root"):
        inner = _text(box[1]) if _simple(box[1]) else f"({_text(box[1])})"
        index = "" if kind == "sqrt" else _raised(box[2], SUPER, "")
        return f"{index}√{inner}"
    if kind == "sup":
        return _text(box[1]) + _raised(box[2], SUPER, "^")
    if kind == "sub":
        return _text(box[1]) + _raised(box[2], SUB, "_")
    if kind in ("subsup", "underover"):
        return f"{_text(box[1])}{_raised(box[2], SUB, '_')}{_raised(box[3], SUPER, '^')} "
    if kind == "under":
        return f"{_text(box[1])}{_raised(box[2], SUB, '_')} "
    if kind == "fence":
        return f"{box[1]}{_text(box[2])}{box[3]}"
    if kind == "table":
        return "; ".join(" ".join(_text(c) for c in row) for row in box[1])
    raise ValueError(kind)


# ------------------------------------------------------- inline [ ... ]
# inline [x + 2 * x] shows 3x: the maths is multiplied out, like terms are
# collected and common factors cancel (4x/(6x) is 2/3).  It works on
# polynomials and fractions of them; anything else (sin(x), sqrt(x), i) is
# kept whole and treated like one more letter, so x + sin(x) + 2x is 3x + sin(x).
from dataclasses import fields as _fields, is_dataclass as _is_dataclass, replace as _replace
from fractions import Fraction as _Fraction


def simplify_inline(expr, rhs):
    """The (expr, rhs) of `inline [...]`, simplified.  @{...} becomes its value."""
    if isinstance(expr, A.Splice) and not rhs:
        value = _evaluate_splice(expr)
        if isinstance(value, str) and not hasattr(value, "step_lines"):
            parsed = _parse_inline(value)          # eq = "x + 2x = 6"; inline [@{eq}]
            expr, rhs = parsed.expr, parsed.rhs
        elif getattr(value, "dsl_type", None) == "eqtn":   # eq = eqtn ...; inline [@{eq}]: each side
            consts = {c for side in value.sides for c in getattr(side, "consts", ())}
            expr, *rhs = (simplify(n, consts=consts) for n in value.nodes())
            return expr, rhs
    return simplify(expr), [simplify(side) for side in rhs]


def _evaluate_splice(node):
    evaluate = EVALUATE.get()
    if evaluate is None:
        raise DSLRuntimeError("@{...} only works inside inline", error_type="SyntaxError")
    return evaluate(node.expr)


def _resolve(node, consts):
    """@{...} inside the brackets: put the value's formula in its place
    (and the formulas of the letters stored in it: y becomes x ** 2 + c)."""
    if isinstance(node, A.Hold):
        return node                                     # @(2 * pi) stays as written
    if isinstance(node, A.Named):
        return _resolve(node.node, consts)
    if isinstance(node, A.Splice):
        value = _evaluate_splice(node)
        if getattr(value, "dsl_type", None) == "symbol" and hasattr(value, "node"):
            consts |= set(getattr(value, "consts", ()))
            return _resolve(value.node, consts)
        if isinstance(value, str) and not hasattr(value, "step_lines"):
            return math_node(value)
        if isinstance(value, (int, float, complex)) and not isinstance(value, bool):
            from .symbolic import node_of
            return node_of(value)
        return node                                     # steps, a matrix...: shown as it is
    return _map_children(node, lambda child: _resolve(child, consts))


def _map_children(node, fn):
    if not _is_dataclass(node) or not isinstance(node, A.Node):
        return node
    changes = {}
    for f in _fields(node):
        if f.name in ("line", "col"):
            continue
        v = getattr(node, f.name)
        if isinstance(v, A.Node):
            new = fn(v)
        elif isinstance(v, list) and any(isinstance(x, A.Node) for x in v):
            new = [fn(x) if isinstance(x, A.Node) else x for x in v]
        else:
            continue
        if new is not v:
            changes[f.name] = new
    return _replace(node, **changes) if changes else node


def simplify(node, plain=False, consts=None):
    """inline [ ... ]: everything (y's formula put in, brackets multiplied out,
    shared brackets cancelled).  plain=True is @{eq} without brackets: like
    terms collected and numbers worked out, but a stored formula stays its
    letter (y), a bracket stays a bracket, and the terms keep their order."""
    consts = set(consts or ())
    node = node if plain else _resolve(node, consts)
    atoms = []
    rational = _to_rational(node, atoms, plain)
    if rational is None:
        return node
    brackets = {f"\0{k}" for k, (atom, _) in enumerate(atoms) if _is_sum(atom)}
    top, bottom = _cancel(*rational, shared_brackets=not plain, keep=brackets if plain else ())
    if plain and not bottom.is_const() and len(top.terms) > 1 and _is_sum(node):
        # x/(x + 1) + 1: plain inline doesn't add fractions over letters; each term on its own
        return _map_children(node, plain_simplify)
    show = lambda poly: _poly_node(poly, atoms, keep_order=plain, last=consts)
    if bottom.is_const():
        c = bottom.const_value()
        return show(top * _poly_const(1 / c if isinstance(c, _Fraction) else 1.0 / c))
    names = _letters(top)
    lead = top.terms[max(top.terms, key=lambda m: (sum(p for _, p in m), _lex(m, names)))]
    if lead < 0 and len(top.terms) > 1:      # −(x + y)/(x − y), not (−x − y)/(x − y)
        return A.Unary("-", A.Binary("/", show(-top), show(bottom)))
    return A.Binary("/", show(top), show(bottom))


def plain_simplify(node):
    return simplify(node, plain=True)


def _poly_const(c):
    from .algebra import Poly
    return Poly.const(c)


def _atom(node, atoms, plain=False):
    """sin(x), sqrt(2), i ...: one more 'letter' for the polynomial maths."""
    if not isinstance(node, (A.Named, A.Hold)):
        node = _map_children(node, lambda child: simplify(child, plain))   # sin(x + 2x) is sin(3x)
    for k, (seen, _) in enumerate(atoms):
        if seen == node:
            return f"\0{k}"
    atoms.append((node, None))
    return f"\0{len(atoms) - 1}"


def _is_sum(node):
    return isinstance(node, A.Binary) and node.op in ("+", "-") or \
        (isinstance(node, A.Unary) and node.op == "-" and _is_sum(node.operand))


def _to_rational(node, atoms, plain=False):
    """node as (top, bottom) polynomials, or None if it isn't maths at all.
    plain: a stored formula (y) and a bracket that would be multiplied out
    (3(x + 1), (x + 1)², 1/(x + 1)) stay whole, as one more letter."""
    from .algebra import Poly
    from .symbolic import _coefficient
    one = Poly.const(_Fraction(1))
    if plain and (isinstance(node, A.Named) or (isinstance(node, A.Binary) and node.op == "**" and _is_sum(node.left))):
        return Poly.var(_atom(node, atoms, plain)), one
    if isinstance(node, A.Named):
        return _to_rational(node.node, atoms, plain)
    if isinstance(node, A.Hold):                         # @(2 * pi): one more letter, as written
        return Poly.var(_atom(node, atoms, plain)), one
    def part(child, keep_bracket):
        if plain and keep_bracket and _is_sum(child):   # 3(x + 1) + 2(x + 1) is 5(x + 1)
            return Poly.var(_atom(child, atoms, plain)), one
        return _to_rational(child, atoms, plain)
    if isinstance(node, A.Number):
        c = _coefficient(node.value)
        return None if c is None else (Poly.const(c), one)
    if isinstance(node, A.Name):
        return Poly.var(node.id), one
    if isinstance(node, A.Unary) and node.op == "-":
        inner = _to_rational(node.operand, atoms, plain)
        return None if inner is None else (-inner[0], inner[1])
    if isinstance(node, A.Binary) and node.op in ("+", "-", "*", "/", "**"):
        left = part(node.left, node.op == "*")
        if left is None:
            return None
        if node.op == "**":
            power = _to_rational(node.right, atoms, plain)
            n = None
            if power is not None and power[0].is_const() and power[1].is_const():
                n = power[0].const_value() / power[1].const_value()
            if n is not None and n == int(n) and abs(n) <= 50:
                top, bottom = left
                return (top ** int(n), bottom ** int(n)) if n >= 0 else (bottom ** -int(n), top ** -int(n))
            return Poly.var(_atom(node, atoms, plain)), one
        right = part(node.right, node.op in ("*", "/"))
        if right is None:
            return None
        (a, b), (c, d) = left, right
        if node.op == "+":
            return a * d + c * b, b * d
        if node.op == "-":
            return a * d - c * b, b * d
        if node.op == "*":
            return a * c, b * d
        if not c.terms:
            return None                                  # / 0: leave it as written
        return a * d, b * c
    if isinstance(node, (A.Call, A.UnitNumber, A.Splice)) or (isinstance(node, A.Unary) and node.op == "±"):
        return Poly.var(_atom(node, atoms, plain)), one
    return None


def _cancel(top, bottom, shared_brackets=True, keep=()):
    """Cancel what the top and bottom share: numbers, letters, and (in one
    letter) any common polynomial factor, so (x**2 - 1)/(x - 1) is x + 1."""
    from .algebra import Poly
    if not top.terms:
        return top, Poly.const(_Fraction(1))
    # decimals (3.141593...) become exact fractions for the working, so they cancel too
    as_exact = lambda p: Poly({m: _Fraction(c) if isinstance(c, float) and math.isfinite(c) else c
                               for m, c in p.terms.items()})
    top, bottom = as_exact(top), as_exact(bottom)
    exact = all(isinstance(c, _Fraction) for p in (top, bottom) for c in p.terms.values())
    # letters: x**2 y / (x y**3) -> x / y**2
    shared = None
    for m in list(top.terms) + list(bottom.terms):
        powers = dict(m)
        shared = powers if shared is None else {v: min(p, powers.get(v, 0)) for v, p in shared.items()}
    shared = {v: p for v, p in (shared or {}).items() if p > 0 and v not in keep}   # plain: brackets stay
    if shared:
        divide = lambda poly: Poly({tuple((v, p - shared.get(v, 0)) for v, p in m if p - shared.get(v, 0) > 0): c
                                    for m, c in poly.terms.items()})
        top, bottom = divide(top), divide(bottom)
    # a common polynomial factor, in any number of letters: (x + y)a / ((x + y)b) is a/b
    if shared_brackets and exact and not bottom.is_const() and not top.is_const():
        g = _mgcd(top, bottom)
        if not g.is_const():
            top, bottom = _mdivide(top, g), _mdivide(bottom, g)
    # numbers: whole-number coefficients with nothing in common, bottom positive
    if exact:
        top_c, bottom_c = _content(top), _content(bottom)
        ratio = top_c / bottom_c
        top = Poly({m: c / top_c * ratio.numerator for m, c in top.terms.items()})
        bottom = Poly({m: c / bottom_c * ratio.denominator for m, c in bottom.terms.items()})
        names = _letters(bottom)                 # the term shown first: highest power, x before y
        lead = bottom.terms[max(bottom.terms, key=lambda m: (sum(p for _, p in m), _lex(m, names)))]
        if lead < 0:
            top, bottom = -top, -bottom
    return top, bottom


def _content(poly):
    """The positive number that makes every coefficient a whole number with nothing in common."""
    from math import gcd, lcm
    nums, dens = [abs(c.numerator) for c in poly.terms.values()], [c.denominator for c in poly.terms.values()]
    n, d = 0, 1
    for v in nums:
        n = gcd(n, v)
    for v in dens:
        d = lcm(d, v)
    return _Fraction(n or 1, d)


def _poly_node(poly, atoms, keep_order=False, last=()):
    """A polynomial as a syntax tree, highest powers first: 3x² − 2x/3 + 1
    (keep_order: the terms in the order they were first written)."""
    if not poly.terms:
        return A.Number(0)
    names = sorted(poly.variables(), key=lambda v: v in last)   # constants (inline_const) after x
    # highest power first; terms with sin(x) and the like after the plain letters
    order = list(poly.terms) if keep_order else \
        sorted(poly.terms, key=lambda m: (any(v.startswith("\0") and not isinstance(atoms[int(v[1:])][0], A.Hold)
                                              for v, _ in m),
                                          -sum(p for v, p in m if not isinstance(_atom_node(atoms, v), A.Hold)),
                                          tuple(-dict(m).get(v, 0) for v in names)))
    out = None
    for m in order:
        c = poly.terms[m]
        negative = c < 0
        term = _term_node(-c if negative else c, m, atoms)
        if out is None:
            out = A.Unary("-", term) if negative else term
        else:
            out = A.Binary("-" if negative else "+", out, term)
    return out


def _number(c):
    if isinstance(c, _Fraction) and c.denominator > 10 ** 6:
        c = float(c)                                  # a decimal that went through the working
    if isinstance(c, _Fraction):
        return A.Number(c.numerator) if c.denominator == 1 else A.Binary("/", A.Number(c.numerator), A.Number(c.denominator))
    return A.Number(int(c) if isinstance(c, float) and c.is_integer() else c)


def _term_node(c, mono, atoms):
    """One term, a flat product built left to right: 3 * x * y, 2x/3."""
    if isinstance(c, _Fraction) and c.denominator > 10 ** 6:
        c = float(c)                                  # a decimal: 3.141593x, not a huge fraction
    whole = c.numerator if isinstance(c, _Fraction) and c.denominator != 1 else c
    out = None if whole == 1 and mono else (A.Number(whole) if isinstance(c, _Fraction) and c.denominator != 1
                                             else _number(c))
    held = lambda v: v.startswith("\0") and isinstance(atoms[int(v[1:])][0], A.Hold)
    # @(2 * pi) first (it is a number), then the letters, then sin(x) ...
    for v, p in sorted(mono, key=lambda vp: 0 if held(vp[0]) else 2 if vp[0].startswith("\0") else 1):
        base = atoms[int(v[1:])][0] if v.startswith("\0") else A.Name(v)
        factor = base if p == 1 else A.Binary("**", base, A.Number(p))
        out = factor if out is None else A.Binary("*", out, factor)
    if isinstance(c, _Fraction) and c.denominator != 1:       # 2x/3
        return A.Binary("/", out, A.Number(c.denominator))
    return out


# -- gcd of polynomials in several letters (exact Fraction coefficients) ------
# The usual recursive method: pick a main letter, write both polynomials with
# coefficients that are polynomials in the other letters, take out their
# contents (gcd of those coefficients, found the same way), and run Euclid's
# algorithm on what is left using pseudo-remainders, which never divide.
def _letters(*polys):
    return sorted({v for p in polys for m in p.terms for v, _ in m})


def _lex(m, names):
    powers = dict(m)
    return tuple(powers.get(v, 0) for v in names)


def _mdivide(a, b):
    """a / b when b divides a exactly, else None."""
    from .algebra import Poly
    names = _letters(a, b)
    lead_b = max(b.terms, key=lambda m: _lex(m, names))
    lb, quotient, rest = _lex(lead_b, names), Poly(), a
    while rest.terms:
        lead = max(rest.terms, key=lambda m: _lex(m, names))
        la = _lex(lead, names)
        if any(x < y for x, y in zip(la, lb)):
            return None
        step = Poly({tuple((v, e) for v, e in zip(names, (x - y for x, y in zip(la, lb))) if e):
                     rest.terms[lead] / b.terms[lead_b]})
        quotient, rest = quotient + step, rest - step * b
    return quotient


def _in_letter(p, v):
    """p as {power of v: coefficient polynomial in the other letters}."""
    from .algebra import Poly
    out = {}
    for m, c in p.terms.items():
        k = dict(m).get(v, 0)
        rest = tuple((name, e) for name, e in m if name != v)
        out.setdefault(k, Poly())
        out[k] = out[k] + Poly({rest: c})
    return out


def _monic(p):
    """Scaled so the numbers have nothing in common and the leading one is positive."""
    from .algebra import Poly
    if not p.terms:
        return p
    names = _letters(p)
    c = _content(p)
    lead = p.terms[max(p.terms, key=lambda m: _lex(m, names))]
    sign = -1 if lead < 0 else 1
    return Poly({m: v / c * sign for m, v in p.terms.items()})


def _mgcd(a, b, depth=0):
    from .algebra import Poly
    one = Poly.const(_Fraction(1))
    if not a.terms:
        return _monic(b) if b.terms else one
    if not b.terms:
        return _monic(a)
    names = _letters(a, b)
    if not names or depth > 12:
        return one
    v = names[0]
    if v not in _letters(a):
        return _mgcd(a, _vcontent(b, v, depth), depth + 1)
    if v not in _letters(b):
        return _mgcd(_vcontent(a, v, depth), b, depth + 1)
    ca, cb = _vcontent(a, v, depth), _vcontent(b, v, depth)
    pa, pb = _mdivide(a, ca), _mdivide(b, cb)
    common = _mgcd(ca, cb, depth + 1)
    while pb.terms and _degree(pb, v) > 0:
        r = _pseudo_remainder(pa, pb, v)
        pa, pb = pb, (_mdivide(r, _vcontent(r, v, depth)) if r.terms else r)
    g = pa if not pb.terms else one        # a constant remainder: nothing in common in v
    g = _mdivide(g, _vcontent(g, v, depth)) if g.terms and not g.is_const() else one
    return _monic(common * g)


def _vcontent(p, v, depth):
    """gcd of p's coefficients as a polynomial in v."""
    from .algebra import Poly
    g = Poly()
    for coeff in _in_letter(p, v).values():
        g = _mgcd(g, coeff, depth + 1)
    return g if g.terms else Poly.const(_Fraction(1))


def _degree(p, v):
    return max((dict(m).get(v, 0) for m in p.terms), default=0)


def _pseudo_remainder(a, b, v):
    from .algebra import Poly
    db = _degree(b, v)
    lb = _in_letter(b, v)[db]
    while a.terms and _degree(a, v) >= db:
        da = _degree(a, v)
        la = _in_letter(a, v)[da]
        shift = Poly({((v, da - db),) if da - db else (): _Fraction(1)})
        a = lb * a - la * shift * b
    return a


# ------------------------------------------------- plain inline: numbers
# Plain `inline` works out + - * / ** between plain numbers (2 + 3 is 5,
# 2 ** 3 is 8, 6 / 4 is 3/2, x + 2 + 3 is x + 5) and nothing else: x + 2x,
# letters and brackets stay as written.  (inline [ ... ] does the rest.)
def _num_value(node):
    """The exact value of a plain number node (2, -2, 3/2), else None."""
    from .symbolic import _coefficient
    if isinstance(node, A.Number):
        return _coefficient(node.value)
    if isinstance(node, A.Unary) and node.op == "-":
        v = _num_value(node.operand)
        return None if v is None else -v
    if isinstance(node, A.Binary) and node.op == "/" and isinstance(node.left, A.Number) \
            and isinstance(node.right, A.Number):
        a, b = _num_value(node.left), _num_value(node.right)
        if a is not None and b is not None and b != 0 and isinstance(a, _Fraction) and isinstance(b, _Fraction):
            return a / b
    return None


def _value_node(v):
    if isinstance(v, _Fraction) and v.denominator > 10 ** 6:
        v = float(v)
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    negative = v < 0
    out = _number(abs(v) if not isinstance(v, _Fraction) else abs(v))
    return A.Unary("-", out) if negative else out


def _signed_terms(node, sign, out):
    if isinstance(node, A.Binary) and node.op in ("+", "-"):
        _signed_terms(node.left, sign, out)
        _signed_terms(node.right, sign if node.op == "+" else -sign, out)
    else:
        out.append((sign, node))
    return out


def _decimal(node):
    """Was a number in it written as a decimal (0.1)?  Then the answer is a decimal too."""
    if isinstance(node, A.Number):
        return isinstance(node.value, float)
    return any(_decimal(v) for v in vars(node).values() if isinstance(v, A.Node))


def without_fixed(node):
    """inline x.2f shows x: .2f only says how a value is shown.  A value worked
    out (after a bare =, or in @{...}) still has its decimals."""
    from dataclasses import fields, is_dataclass, replace
    if isinstance(node, A.Fixed):
        return without_fixed(node.expr)
    if not is_dataclass(node) or isinstance(node, A.Splice):
        return node
    changes = {}
    for f in fields(node):
        value = getattr(node, f.name)
        if isinstance(value, A.Node):
            new = without_fixed(value)
        elif isinstance(value, list):
            new = [without_fixed(v) if isinstance(v, A.Node) else v for v in value]
        else:
            continue
        if new is not value and new != value:
            changes[f.name] = new
    return replace(node, **changes) if changes else node


def fold_numbers(node):
    """Work out the plain-number arithmetic in a written formula (see above)."""
    if isinstance(node, (A.Splice, A.Hold)):
        return node                                     # @{...}, @(...): shown as they are
    return _fold(_map_children(node, fold_numbers))


def _fold(node):
    decimal = _decimal(node)
    def _make(v):                                       # 0.1 + 0.2 is 0.3, not 3/10
        if decimal and isinstance(v, _Fraction) and v.denominator != 1:
            v = float(v)
        return _value_node(v)
    if isinstance(node, A.Binary) and node.op in ("+", "-"):
        terms = _signed_terms(node, 1, [])
        values = [_num_value(t) for _, t in terms]
        if sum(v is not None for v in values) < 2:
            return node
        total = sum(sign * v for (sign, _), v in zip(terms, values) if v is not None)
        first = next(k for k, v in enumerate(values) if v is not None)
        kept = []
        for k, ((sign, t), v) in enumerate(zip(terms, values)):
            if v is None:
                kept.append((sign, t))
            elif k == first and (total != 0 or len(kept) + sum(w is None for w in values[k + 1:]) == 0):
                kept.append((1, _make(total)))
        out = None
        for sign, t in kept:
            if out is None:
                out = t if sign > 0 else A.Unary("-", t)
            elif sign > 0 and isinstance(t, A.Unary) and t.op == "-" and _num_value(t) is not None:
                out = A.Binary("-", out, t.operand)     # x + (−5) is x − 5
            else:
                out = A.Binary("+" if sign > 0 else "-", out, t)
        return out
    if isinstance(node, A.Binary) and node.op in ("*", "/", "**"):
        a, b = _num_value(node.left), _num_value(node.right)
        if a is None or b is None:
            return node
        if node.op == "*":
            return _make(a * b)
        if node.op == "/":
            if b == 0:
                return node
            if isinstance(a, _Fraction) and isinstance(b, _Fraction):
                return _make(a / b)              # 6/4 is 3/2: a fraction, in lowest terms
            return _make(a / b)
        if b == int(b) and abs(b) <= 64 and not (a == 0 and b < 0):
            n = int(b)
            if abs(a) > 1 and abs(n) * math.log10(float(abs(a))) > 30:
                return node                             # too long to write out
            return _make(a ** n if n >= 0 else 1 / (_Fraction(a) if isinstance(a, _Fraction) else a) ** -n)
        return node                                     # 2 ** 0.5 stays √-like, as written
    if isinstance(node, A.Unary) and node.op == "-" and isinstance(node.operand, A.Unary) \
            and node.operand.op == "-":
        return node.operand.operand                     # −(−2) is 2
    return node
