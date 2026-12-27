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
COMPARE = {"==": "=", "!=": "≠", "<": "<", ">": ">", "<=": "≤", ">=": "≥", "in": "∈"}
FUNCTIONS = {"sin", "cos", "tan", "sec", "csc", "cot", "sinh", "cosh", "tanh", "erf", "max", "min",
             "gcd", "lcm", "sign", "mean", "median", "sum", "det"}
INVERSE = {"asin": "sin", "acos": "cos", "atan": "tan", "asinh": "sinh", "acosh": "cosh", "atanh": "tanh"}
SUPER = str.maketrans("0123456789+-−=()niaxykT", "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁻⁼⁽⁾ⁿⁱᵃˣʸᵏᵀ")
SUB = str.maketrans("0123456789+-−=()aeioxnkmt", "₀₁₂₃₄₅₆₇₈₉₊₋₋₌₍₎ₐₑᵢₒₓₙₖₘₜ")
SPACED = {"+", "−", "±", "⇒", "⇔", "⇐", "=", "≠", "<", ">", "≤", "≥", "≈", "∈", "∧", "∨", "→", "↦", "×", "mod"}
APPLY = "\u2061"          # the invisible "function application" sign of MathML
ARROWS = {"=>": "⇒", "->": "→", "<=>": "⇔", "<=": "⇐"}     # inline "=>", x = 2

# While an inline is laid out, @{expression} needs the interpreter to work the
# expression out: eval_Inline puts a function here (per thread, per run).
EVALUATE = contextvars.ContextVar("inline_evaluate", default=None)

# How tightly each kind of expression binds, to know where brackets go back in
# (the syntax tree has no brackets: a * (b + c) is just Binary(*, a, Binary(+, ...))).
LOGIC, COMPARISON, SUM, PRODUCT, NEGATIVE, POWER, ATOM = range(7)


class MathValue:
    """What `inline ...` makes: print() and a line on its own show it as maths."""
    dsl_type = "math"

    def __init__(self, box):
        self.box = box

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


def value_box(value, number_text):
    """The box for a worked-out value (after a bare `=`)."""
    if isinstance(value, MathValue):
        return value.box
    if getattr(value, "dsl_type", None) == "symbol" and hasattr(value, "node"):
        return layout(value.node, number_text)       # x = inline_var; r = 3 * x: the formula 3x
    if hasattr(value, "step_lines"):
        return steps_box(value.step_lines)           # algebra.steps(...): the working, typeset
    if isinstance(value, bool) or value is None:
        return ("mtext", "true" if value is True else "false" if value is False else "null")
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
    return ("mn", number_text(value).replace("-", "−"))


def _lay(node, num):
    """(box, how tightly it binds)."""
    lay = lambda n: _lay(n, num)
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
    if isinstance(node, A.Bool):
        return ("mtext", "true" if node.value else "false"), ATOM
    if isinstance(node, A.Null):
        return ("mtext", "null"), ATOM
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
        return _lay(value.node, num)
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
    if node.op == "*":
        tidy = tidy_product(node)
        if tidy is not node:
            return _lay(tidy, num)
    if node.op == "/":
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
        base = left if lp == ATOM and left[0] != "frac" else ("fence", "(", left, ")")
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
