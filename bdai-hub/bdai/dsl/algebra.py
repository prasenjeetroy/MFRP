"""
bdai.dsl.algebra -- the algebra module: equations written as text, solved exactly.

    algebra.solve("3x = 2")                        [0.666667]   (2/3)
    algebra.solve("3x**2 + 4x + 3 = 0")            two complex solutions
    algebra.solve(["x + y = 3", "x - y = 1"])      {x: 2, y: 1}
    algebra.solve("2x + 3y = 6", "x")              ["3 - 3y/2"]  (x in terms of y)
    algebra.steps("3x = 2")                        prints the working, gives the answer
    algebra.expand("(x + 1)**2")                   "x**2 + 2x + 1"
    algebra.factor("x**2 - 5x + 6")                "(x - 2)(x - 3)"

The text is read like maths on paper: `3x` and `2(x + 1)` and `(x + 1)(x - 1)`
multiply, `^` is a power like `**`.  Coefficients are kept as exact fractions
(0.5 is 1/2), so 3x = 2 gives exactly 2/3, and a polynomial's rational roots
are found exactly (the rational root theorem) before any rounding: only what
is left after them, of degree 3 or more, is solved numerically.
"""

from __future__ import annotations

import cmath
import math
import re
from fractions import Fraction

from . import ast as _A

from .builtins import builtin
from .errors import DSLRuntimeError
from .interpreter import format_number, to_str, type_name
from .mathlib import _poly_roots, _tidy

MAX_TEXT = 2000
MAX_POWER = 50
MAX_TERMS = 2000


def _fail(message, kind="ValueError"):
    raise DSLRuntimeError(message, error_type=kind)


# ---------------------------------------------------------------------------
# Polynomials: {monomial: coefficient}, a monomial being ((var, power), ...)
# ---------------------------------------------------------------------------

class Poly:
    __slots__ = ("terms",)

    def __init__(self, terms=None):
        self.terms = {m: c for m, c in (terms or {}).items() if c != 0}

    @staticmethod
    def const(c):
        return Poly({(): c})

    @staticmethod
    def var(name):
        return Poly({((name, 1),): Fraction(1)})

    def is_const(self):
        return all(m == () for m in self.terms)

    def const_value(self):
        return self.terms.get((), Fraction(0))

    def variables(self):
        return sorted({v for m in self.terms for v, _ in m})

    def degree(self, var=None):
        return max((sum(p for v, p in m if var is None or v == var) for m in self.terms), default=0)

    def __add__(self, other):
        out = dict(self.terms)
        for m, c in other.terms.items():
            out[m] = out.get(m, 0) + c
        return Poly(out)

    def __neg__(self):
        return Poly({m: -c for m, c in self.terms.items()})

    def __sub__(self, other):
        return self + (-other)

    def __mul__(self, other):
        out = {}
        for m1, c1 in self.terms.items():
            for m2, c2 in other.terms.items():
                powers = dict(m1)
                for v, p in m2:
                    powers[v] = powers.get(v, 0) + p
                m = tuple(sorted(powers.items()))
                out[m] = out.get(m, 0) + c1 * c2
        if len(out) > MAX_TERMS:
            _fail(f"That expands to more than {MAX_TERMS:,} terms")
        return Poly(out)

    def __pow__(self, n):
        result = Poly.const(Fraction(1))
        for _ in range(n):
            result = result * self
        return result

    def coefficients(self, var):
        """[a_n, ..., a_0] of a polynomial in `var` alone."""
        out = [Fraction(0)] * (self.degree(var) + 1)
        for m, c in self.terms.items():
            out[len(out) - 1 - sum(p for _, p in m)] = c
        return out


# ---------------------------------------------------------------------------
# Reading the text
# ---------------------------------------------------------------------------

_TOKEN = re.compile(r"\s*(?:(\d+\.?\d*|\.\d+)|([A-Za-z_]\w*)|(\*\*|==|[-+*/^()=×·]))")


def _tokens(text):
    out, pos = [], 0
    text = text.rstrip()
    while pos < len(text):
        m = _TOKEN.match(text, pos)
        if not m or m.end() == pos:
            _fail(f"algebra can't read {text[pos:].strip()[:1]!r} in {text!r}: use numbers, letters, "
                  "+ - * / ^ ** and brackets", "SyntaxError")
        number, name, op = m.groups()
        if number is not None:
            out.append(("num", Fraction(number)))
        elif name is not None:
            out.append(("name", name))
        else:
            out.append(("op", {"^": "**", "×": "*", "·": "*", "==": "="}.get(op, op)))
        pos = m.end()
    # Maths on paper: 3x, 2(x + 1), (x + 1)(x - 1), x(x + 1) all multiply
    joined = []
    for tok in out:
        if joined and tok[0] in ("num", "name") or (joined and tok == ("op", "(")):
            prev = joined[-1]
            if prev[0] == "num" and tok[0] == "num":
                _fail(f"Two numbers in a row in {text!r}", "SyntaxError")
            if prev[0] in ("num", "name") or prev == ("op", ")"):
                joined.append(("op", "*"))
        joined.append(tok)
    return joined


class _Reader:
    """expr := term (+|- term)*   term := factor (*|/ factor)*
    factor := (+|-) factor | atom (** factor)?   atom := number | name | ( expr )"""

    def __init__(self, text):
        self.text = text
        self.toks = _tokens(text)
        self.i = 0

    def peek(self):
        return self.toks[self.i] if self.i < len(self.toks) else (None, None)

    def take(self, *ops):
        if self.peek()[0] == "op" and self.peek()[1] in ops:
            self.i += 1
            return self.toks[self.i - 1][1]
        return None

    def whole(self):
        if not self.toks:
            _fail("algebra needs an expression, got empty text", "SyntaxError")
        value = self.expr()
        if self.i < len(self.toks):
            kind, val = self.peek()
            _fail(f"Unexpected {val if kind != 'num' else format_number(float(val))!r} in {self.text!r}",
                  "SyntaxError")
        return value

    def expr(self):
        value = self.term()
        while (op := self.take("+", "-")):
            value = value + self.term() if op == "+" else value - self.term()
        return value

    def term(self):
        value = self.factor()
        while (op := self.take("*", "/")):
            right = self.factor()
            if op == "*":
                value = value * right
            else:
                if not right.is_const():
                    _fail(f"algebra solves polynomial equations, and {self.text!r} divides by an expression "
                          f"with {', '.join(right.variables())} in it. Multiply both sides by it first")
                if right.const_value() == 0:
                    _fail(f"{self.text!r} divides by zero", "ZeroDivisionError")
                value = value * Poly.const(1 / right.const_value())
        return value

    def factor(self):
        if self.take("-"):
            return -self.factor()
        if self.take("+"):
            return self.factor()
        base = self.atom()
        if self.take("**"):
            exponent = self.factor()
            if not exponent.is_const():
                _fail(f"A power must be a number in {self.text!r}, not an expression with "
                      f"{', '.join(exponent.variables())}")
            n = exponent.const_value()
            if base.is_const() and (n.denominator == 1 if isinstance(n, Fraction) else float(n).is_integer()):
                b = base.const_value()
                if b == 0 and n < 0:
                    _fail(f"0 can't be raised to a negative power in {self.text!r}", "ZeroDivisionError")
                return Poly.const(b ** int(n))
            if base.is_const():
                return Poly.const(float(base.const_value()) ** float(n))
            if n != int(n) or n < 0:
                _fail(f"A variable's power must be a whole number 0 or more in {self.text!r}, not "
                      f"{format_number(float(n))}")
            if n > MAX_POWER:
                _fail(f"algebra works with powers up to {MAX_POWER}")
            return base ** int(n)
        return base

    def atom(self):
        kind, value = self.peek()
        if kind == "num":
            self.i += 1
            return Poly.const(value)
        if kind == "name":
            self.i += 1
            if value == "pi":
                return Poly.const(math.pi)
            return Poly.var(value)
        if self.take("("):
            inner = self.expr()
            if not self.take(")"):
                _fail(f"A bracket isn't closed in {self.text!r}", "SyntaxError")
            return inner
        if kind is None:
            _fail(f"{self.text!r} ends too soon", "SyntaxError")
        _fail(f"Unexpected {value!r} in {self.text!r}", "SyntaxError")


def _text(value, what):
    if not isinstance(value, str):
        _fail(f"{what} is text, like \"3x = 2\", or an eqtn (eqtn 3 * x = 2), not a {type_name(value)}", "TypeError")
    if len(value) > MAX_TEXT:
        _fail(f"{what} is longer than {MAX_TEXT:,} characters")
    return value


def _expression(text):
    if "=" in text:
        _fail(f"{text!r} is an equation; algebra.expand and algebra.factor take an expression "
              "(no =). To solve it, use algebra.solve")
    return _Reader(text).whole()


def _equation(text):
    """lhs = rhs as the polynomial lhs - rhs (which is 0); no = means "= 0"."""
    parts = re.split(r"==|=", text)
    if len(parts) > 2:
        _fail(f"An equation has one '=', and {text!r} has {len(parts) - 1}", "SyntaxError")
    if any(not p.strip() for p in parts):
        _fail(f"{text!r} needs something on both sides of '='", "SyntaxError")
    left = _Reader(parts[0].strip()).whole()
    return left - _Reader(parts[1].strip()).whole() if len(parts) == 2 else left


# ---------------------------------------------------------------------------
# Writing polynomials and numbers
# ---------------------------------------------------------------------------

def _num_text(c):
    if isinstance(c, Fraction):
        return str(c.numerator) if c.denominator == 1 else f"{c.numerator}/{c.denominator}"
    if isinstance(c, complex):
        return to_str(c)
    return format_number(c)


def _mono_text(m):
    return "*".join(v if p == 1 else f"{v}**{p}" for v, p in m)


def _poly_text(poly):
    if not poly.terms:
        return "0"
    names = poly.variables()                       # x**3 + 3x**2*y + 3x*y**2 + y**3
    order = sorted(poly.terms, key=lambda m: (-sum(p for _, p in m), tuple(-dict(m).get(v, 0) for v in names)))
    out = []
    for m in order:
        c = poly.terms[m]
        negative = c < 0
        c = -c if negative else c
        mono = _mono_text(m)
        if not mono:
            body = _num_text(c)
        elif isinstance(c, Fraction) and c.denominator != 1:
            body = f"{'' if c.numerator == 1 else c.numerator}{mono}/{c.denominator}"
        elif c == 1:
            body = mono
        else:
            body = f"{_num_text(c)}{mono}"              # 3x**2, 3x*y
        if not out:
            out.append(f"-{body}" if negative else body)
        else:
            out.append(f"{'-' if negative else '+'} {body}")
    return " ".join(out)


def _value(r):
    """An exact or rounded root as a BDAI number."""
    if isinstance(r, Fraction):
        return r.numerator if r.denominator == 1 else r.numerator / r.denominator
    if isinstance(r, complex):
        r = complex(_tidy(r.real, 10), _tidy(r.imag, 10))
        return r.real if r.imag == 0 else r
    return _tidy(float(r), 10)


def _is(x, r):
    """A step's "x = 2/3 (about 0.666667)", with its maths between $ marks."""
    if isinstance(r, Fraction) and r.denominator != 1:
        return f"${x} = {_num_text(r)}$ (about ${format_number(r.numerator / r.denominator)}$)"
    return f"${x} = {_num_text(_value(r))}$"


def _root_text(r):
    if isinstance(r, Fraction):
        exact = _num_text(r)
        return exact if r.denominator == 1 else f"{exact} (about {format_number(r.numerator / r.denominator)})"
    return _num_text(_value(r))


# ---------------------------------------------------------------------------
# Solving one polynomial in one variable
# ---------------------------------------------------------------------------

def _divisors(n, limit=10 ** 12):
    n = abs(n)
    if n == 0 or n > limit:
        return None
    small = [d for d in range(1, math.isqrt(n) + 1) if n % d == 0]
    return small + [n // d for d in reversed(small) if d * d != n]


def _horner_divide(coeffs, r):
    """coeffs / (x - r): (quotient, remainder)."""
    out, acc = [], 0
    for c in coeffs:
        acc = acc * r + c
        out.append(acc)
    return out[:-1], out[-1]


def _rational_roots(coeffs):
    """Exact rational roots (with repeats) and what is left: (roots, rest)."""
    if not all(isinstance(c, Fraction) for c in coeffs):
        return [], coeffs
    scale = math.lcm(*(c.denominator for c in coeffs))
    ints = [int(c * scale) for c in coeffs]
    ps, qs = _divisors(ints[-1]), _divisors(ints[0])
    if ps is None or qs is None or len(ps) * len(qs) > 20000:
        return [], coeffs
    candidates = sorted({Fraction(s * p, q) for p in ps for q in qs for s in (1, -1)})
    roots = []
    for r in candidates:
        while len(coeffs) > 1:
            quotient, rem = _horner_divide(coeffs, r)
            if rem != 0:
                break
            roots.append(r)
            coeffs = quotient
    return roots, coeffs


def _exact_sqrt(q):
    """sqrt of a non-negative Fraction if it is rational, else None."""
    n, d = q.numerator, q.denominator
    rn, rd = math.isqrt(n), math.isqrt(d)
    return Fraction(rn, rd) if rn * rn == n and rd * rd == d else None


def _quadratic(a, b, c):
    disc = b * b - 4 * a * c
    if isinstance(disc, Fraction) and disc >= 0 and (s := _exact_sqrt(disc)) is not None:
        return [(-b - s) / (2 * a), (-b + s) / (2 * a)], disc
    d = cmath.sqrt(float(disc))
    if disc >= 0:
        d = d.real
    return [(-float(b) - d) / (2 * float(a)), (-float(b) + d) / (2 * float(a))], disc


def _numeric(coeffs):
    lead = complex(coeffs[0])
    found = _poly_roots([complex(c) / lead for c in coeffs])
    return [r.real if abs(r.imag) < 1e-9 * max(1, abs(r)) else r for r in found]


def _solve_one(coeffs):
    """Every root of [a_n, ..., a_0] (a_n != 0): (rational roots, other roots)."""
    zeros = 0
    while len(coeffs) > 1 and coeffs[-1] == 0:      # x * (...): 0 is a root
        coeffs = coeffs[:-1]
        zeros += 1
    exact, rest = _rational_roots(coeffs)
    exact = [Fraction(0)] * zeros + exact
    others = []
    if len(rest) == 2:
        r = -rest[1] / rest[0]
        (exact if isinstance(r, Fraction) else others).append(r)
    elif len(rest) == 3:
        roots, _ = _quadratic(*rest)
        for r in roots:
            (exact if isinstance(r, Fraction) else others).append(r)
    elif len(rest) > 3:
        others = _numeric(rest)
    return exact, others


def _distinct(roots):
    out = []
    for r in roots:
        v = _value(r)
        if not any(abs(complex(v) - complex(_value(o))) <= 1e-9 * max(1, abs(v)) for o in out):
            out.append(r)
    return sorted(out, key=lambda r: (isinstance(_value(r), complex), complex(_value(r)).real,
                                      complex(_value(r)).imag))


# ---------------------------------------------------------------------------
# The solver, with an optional record of the working
# ---------------------------------------------------------------------------

FUNCTION_CALL = re.compile(r"\b(sin|cos|tan|asin|acos|atan|sinh|cosh|tanh|exp|log|log2|log10|ln|sqrt|root|"
                           r"cbrt|abs|floor|ceil|sec|csc|cot|gamma|erf)\s*\(")


def _no_functions(text):
    """algebra works with polynomials; sin(x) = 0.5 is for the numeric solve()."""
    found = FUNCTION_CALL.search(text)
    if found:
        name = found.group(1)
        left, _, right = text.partition("=")
        f = f"{left.strip()} - ({right.strip()})" if right.strip() else left.strip()
        _fail(f"algebra.solve works with polynomial equations (powers of x), and {text.strip()!r} has "
              f"{name}(...). Use trig.solve({text.strip()!r}) for sin, cos and tan, or "
              f"calc.solve({text.strip()!r}) for exp, log, sqrt and the rest")


def _eqtn_parts(eq):
    """An eqtn as [(text, polynomial)], one for each '=': a = b = c is a = b and b = c.
    Stored formulas are put in (y becomes x**2 + c); fractions are cleared."""
    from . import typeset as T
    from .symbolic import _coefficient
    sides = []
    for node in eq.nodes():
        node = T._resolve(node, set())
        sides.append(_known_numbers(node))
    parts = []
    for left, right in zip(sides, sides[1:]):
        atoms = []
        rational = T._to_rational(_A.Binary("-", left, right), atoms)
        if rational is None or atoms:
            _fail("algebra.solve solves an eqtn when both sides are polynomials or fractions of them "
                  "(no sqrt, sin or other functions of the unknown)")
        top, bottom = T._cancel(*rational)
        lhs, rhs = (T._to_rational(side, []) for side in (left, right))
        text = f"{_fraction_text(*lhs)} = {_fraction_text(*rhs)}"
        parts.append((text, top, bottom))
    return parts


def _known_numbers(node):
    """pi and e inside a formula are the numbers, not letters to solve for."""
    from . import typeset as T
    if isinstance(node, _A.Name) and node.id in ("pi", "e"):
        return _A.Number(math.pi if node.id == "pi" else math.e)
    if isinstance(node, _A.Hold) and node.value is not None:    # @(2 * pi): its value
        return _A.Number(node.value)
    return T._map_children(node, _known_numbers)


def _fraction_text(top, bottom):
    if bottom.is_const() and bottom.const_value() == 1:
        return _poly_text(top)
    wrap = lambda p: f"({_poly_text(p)})" if len(p.terms) > 1 else _poly_text(p)
    return f"{wrap(top)} / {wrap(bottom)}"


def _poly_at(poly, values):
    total = 0
    for mono, c in poly.terms.items():
        term = c
        for v, p in mono:
            term = term * values[v] ** p
        total += term
    return total


def _solve(target, variable, say, constant=lambda name: False):
    from .symbolic import Equation, Solutions
    if isinstance(target, Equation):
        parts = _eqtn_parts(target)
        if len(parts) > 1:                       # a = b = c: solved together
            if variable is not None:
                _fail(f"This eqtn has {len(parts) + 1} sides, so it is {len(parts)} equations solved together, "
                      "for every letter; leave out the variable (or solve two sides: "
                      "algebra.solve(eqtn eq[0] = eq[1], \"x\"))", "TypeError")
            return _solve_system([(text, top) for text, top, _ in parts], say)
        text, poly, bottom = parts[0]
        say(f"Solve ${text}$")
        if not bottom.is_const():
            say(f"Multiply both sides by ${_poly_text(bottom)}$")
        roots = _solve_poly(poly, text, variable, say, constant)
        if bottom.is_const() or not poly.variables() or len(poly.variables()) > 1:
            return roots
        x = poly.variables()[0]
        kept = Solutions([r for r in roots if not isinstance(r, str) and _poly_at(bottom, {x: r}) != 0], x)
        if len(kept) < len(roots):
            say(f"${x}$ can't make ${_poly_text(bottom)}$ zero, so that answer is left out")
        return kept
    if isinstance(target, list):
        if variable is not None:
            _fail("algebra.solve of several equations finds every variable; leave out the variable",
                  "TypeError")
        if any(isinstance(t, Equation) for t in target):
            parts = []
            for t in target:
                if isinstance(t, Equation):
                    parts += [(text, top) for text, top, _ in _eqtn_parts(t)]
                else:
                    parts.append((_text(t, "Each equation"), _equation(_text(t, "Each equation"))))
            return _solve_system(parts, say)
        return _solve_system([_text(t, "Each equation") for t in target], say)
    text = _text(target, "algebra.solve's equation")
    _no_functions(text)
    poly = _equation(text)
    say(f"Solve ${text.strip()}$")
    return _solve_poly(poly, text, variable, say, constant)


def _solve_poly(poly, text, variable, say, constant):
    """The roots, as a list that remembers the letter solved for (inline shows x = -2, 2)."""
    from .symbolic import Solutions
    roots = _solve_poly_roots(poly, text, variable, say, constant)
    if not isinstance(roots, list):
        return roots
    if variable is None:
        unknowns = [n for n in poly.variables() if not constant(n)]
        variable = unknowns[0] if unknowns else None
    return Solutions(roots, variable)


def _solve_poly_roots(poly, text, variable, say, constant):
    names = poly.variables()
    if variable is not None:
        variable = _text(variable, "algebra.solve's variable")
        if variable not in names:
            _fail(f"{text!r} has no {variable} in it" + (f" (it has {', '.join(names)})" if names else ""))
    else:
        unknowns = [n for n in names if not constant(n)]      # c = inline_const: not an unknown
        if len(unknowns) > 1:
            _fail(f"{text!r} has {', '.join(unknowns)}. Say which to solve for, algebra.solve(equation, "
                  f"\"{unknowns[0]}\"), make the others constants (c = inline_const), "
                  "or give one equation per variable as a list")
        if names and not unknowns:
            _fail(f"{text!r} has only constants ({', '.join(names)}): there is nothing to solve for")
        variable = unknowns[0] if unknowns else None
    moved = f"{_poly_text(poly)} = 0"
    if moved.replace(" ", "") != text.replace(" ", ""):
        say(f"Everything on one side: ${moved}$")
    if variable is None:
        if poly.terms:
            say("That is never true, so there is no solution")
            return []
        _fail("Both sides are the same, so every number solves it")
    others = [v for v in names if v != variable]
    if others and all(constant(v) for v in others):
        return _solve_with_constants(poly, variable, others, say)
    if others:
        return _make_subject(poly, variable, others, say)
    coeffs = poly.coefficients(variable)
    degree = len(coeffs) - 1
    x = variable
    if degree == 1:
        a, b = coeffs
        say(f"${_poly_text(Poly({((x, 1),): a}))} = {_num_text(-b)}$")
        root = -b / a
        say(f"${x} = {_num_text(-b)} / {_num_text(a)}$" if a != 1 else f"${x} = {_num_text(-b)}$")
        say(_is(x, root))
        return [_value(root)]
    if degree == 2:
        a, b, c = coeffs
        say(f"A quadratic, $a{x}**2 + b{x} + c = 0$, with $a = {_num_text(a)}$, $b = {_num_text(b)}$, "
            f"$c = {_num_text(c)}$")
        roots, disc = _quadratic(a, b, c)
        say(f"Discriminant $b**2 - 4ac = {_num_text(disc)}$: "
            + ("positive, so two solutions" if disc > 0 else "zero, so one solution" if disc == 0
               else "negative, so two complex solutions"))
        say(f"${x} = (-b ± sqrt(b**2 - 4ac)) / 2a = ({_num_text(-b)} ± sqrt({_num_text(disc)})) / {_num_text(2 * a)}$")
        roots = _distinct(roots)
        say(" or ".join(_is(x, r) for r in roots))
        return [_value(r) for r in roots]
    exact, others = _solve_one(coeffs)
    say(f"A polynomial of degree {degree}")
    if exact:
        say("Whole-number and fraction solutions (by trying $±p/q$): "
            + ", ".join(f"${_num_text(r)}$" for r in _distinct(exact)))
    if others:
        say(f"The rest, worked out numerically: " + ", ".join(f"${_num_text(_value(r))}$" for r in _distinct(others)))
    roots = _distinct(exact + others)
    say(" or ".join(_is(x, r) for r in roots))
    return [_value(r) for r in roots]


def _group(poly):
    """A polynomial's text, in brackets when it has several terms or a minus sign."""
    text = _poly_text(poly)
    return text if len(poly.terms) <= 1 and not text.startswith("-") else f"({text})"


def _below(poly):
    """A denominator: 3, c, (2c), (c + 1)."""
    text = _poly_text(poly)
    return text if poly.is_const() or (len(poly.terms) == 1 and text.isidentifier()) else f"({text})"


def _times(a, x, power=""):
    """a·x as text: 3x, c*x, (c + 1)*x**2."""
    if a.is_const():
        return _poly_text(Poly({((x, int(power) if power else 1),): a.const_value()}))
    return f"{_group(a)}*{x}{'**' + power if power else ''}"


def _solve_with_constants(poly, x, consts, say):
    """Solve for x when the other letters are constants (made with inline_const):
    the answers are texts in terms of them, "-c/3 + 2", "sqrt(c)"."""
    parts = {}
    for m, c in poly.terms.items():
        power = sum(p for v, p in m if v == x)
        rest = tuple(t for t in m if t[0] != x)
        parts[power] = parts.get(power, Poly()) + Poly({rest: c})
    names = ", ".join(f"${name}$" for name in consts)
    say(f"Treat {names} as constant{'s' if len(consts) > 1 else ''} and solve for ${x}$")
    degree = max(parts)
    zero = Poly()
    if degree == 1:
        a, rhs = parts[1], -parts.get(0, zero)
        if _poly_text(a).startswith("-"):              # (v - u) / t, not (u - v) / (-t)
            a, rhs = -a, -rhs
        say(f"${_times(a, x)} = {_poly_text(rhs)}$")
        if a.is_const():
            answer = _poly_text(rhs * Poly.const(1 / a.const_value()))
        else:
            say(f"Divide by ${_poly_text(a)}$, taking ${_poly_text(a)} ≠ 0$")
            top = _poly_text(rhs) if len(rhs.terms) <= 1 else f"({_poly_text(rhs)})"
            answer = f"{top} / {_below(a)}"
        say(f"${x} = {answer}$")
        return [answer]
    if degree == 2:
        a, b, c = parts[2], parts.get(1, zero), parts.get(0, zero)
        if not b.terms and a.is_const():                  # a x² + c = 0: x = ±√(-c/a)
            square = _poly_text(-c * Poly.const(1 / a.const_value()))
            say(f"${x}**2 = {square}$")
            say(f"${x} = ± sqrt({square})$")
            return [f"sqrt({square})", f"-sqrt({square})"]
        disc = b * b - Poly.const(Fraction(4)) * a * c
        d, below = _poly_text(disc), _below(a * Poly.const(Fraction(2)))
        top = _poly_text(-b) if b.terms else ""
        say(f"A quadratic in ${x}$, with discriminant ${d}$")   # no a, b, c: c may be a constant
        if not disc.terms:
            answer = f"{_poly_text(-b) if len(b.terms) <= 1 else _group(-b)} / {below}"
            say(f"${x} = {answer}$")
            return [answer]
        say(f"${x} = ({top} ± sqrt({d})) / {below}$")
        return [f"({top} + sqrt({d})) / {below}" if top else f"sqrt({d}) / {below}",
                f"({top} - sqrt({d})) / {below}" if top else f"-sqrt({d}) / {below}"]
    _fail(f"With constants in it, algebra solves for {x} when {x} is at most squared (here it has power {degree})")


def _make_subject(poly, x, others, say):
    """Solve a linear equation for x in terms of the other variables: a text answer."""
    if poly.degree(x) != 1:
        _fail(f"algebra can solve for {x} in terms of {', '.join(others)} when {x} appears only to the "
              f"first power (here it has power {poly.degree(x)})")
    with_x = Poly({tuple(t for t in m if t[0] != x): c for m, c in poly.terms.items() if any(v == x for v, _ in m)})
    rest = Poly({m: c for m, c in poly.terms.items() if all(v != x for v, _ in m)})
    if not with_x.is_const():
        _fail(f"{x} is multiplied by {', '.join(with_x.variables())}, so algebra can't divide by it safely "
              "(it might be 0)")
    a = with_x.const_value()
    answer = _poly_text(-rest * Poly.const(1 / a))
    say(f"${_poly_text(Poly({((x, 1),): a}))} = {_poly_text(-rest)}$")
    say(f"${x} = {answer}$")
    return [answer]


def _solve_system(texts, say):
    if not texts:
        _fail("algebra.solve needs at least one equation")
    if isinstance(texts[0], tuple):                 # [(text, polynomial)]: from an eqtn
        texts, polys = [t for t, _ in texts], [p for _, p in texts]
    else:
        polys = [_equation(t) for t in texts]
    names = sorted({v for p in polys for v in p.variables()})
    say("Solve together: " + "; ".join(f"${t.strip()}$" for t in texts))
    if any(p.degree() > 1 for p in polys):
        _fail("algebra.solve solves several equations together when they are linear (no powers or "
              "variables multiplied together)")
    if len(polys) != len(names):
        _fail(f"{len(polys)} equation{'s' if len(polys) != 1 else ''} with {len(names)} variable"
              f"{'s' if len(names) != 1 else ''} ({', '.join(names) or 'none'}): give one equation per variable")
    rows = [[p.terms.get(((v, 1),), Fraction(0)) for v in names] + [-p.const_value()] for p in polys]
    n = len(names)
    for col in range(n):                       # Gaussian elimination, exact with fractions
        pivot = max(range(col, n), key=lambda r: abs(rows[r][col]))
        if rows[pivot][col] == 0:
            _fail("These equations have no single solution: either none, or infinitely many "
                  "(one equation follows from the others)")
        rows[col], rows[pivot] = rows[pivot], rows[col]
        for r in range(n):
            if r != col and rows[r][col] != 0:
                f = rows[r][col] / rows[col][col]
                rows[r] = [a - f * b for a, b in zip(rows[r], rows[col])]
    answer = {}
    for i, v in enumerate(names):
        root = rows[i][n] / rows[i][i]
        say(_is(v, root))
        answer[v] = _value(root)
    from .datatypes import record
    out = record(answer)                     # {x: 7, y: 3}: read as sol.x
    out.solved = True                        # inline shows x = 7, y = 3
    return out


# ---------------------------------------------------------------------------
# The module's functions
# ---------------------------------------------------------------------------

@builtin("algebra.solve", 1, 2, "algebra")
def b_solve(interp, args, node):
    """algebra.solve(equation, variable?) -- solve an equation written as text, the way you would on paper: algebra.solve("3x = 2") is [0.666667], algebra.solve("3x**2 + 4x + 3 = 0") gives its two complex solutions, algebra.solve("x**3 = 8x") is [-2.828427, 0, 2.828427]. Always a list: every solution, each once ([] if there is none). Several equations at once, if they are linear: algebra.solve(["x + y = 3", "x - y = 1"]) is {x: 2, y: 1}. With a variable, it makes that the subject: algebra.solve("2x + 3y = 6", "x") is ["3 - 3y/2"]. 3x and 2(x + 1) multiply; ^ is a power like **. An equation value works too: algebra.solve(eqtn x + 1 + y = 0, "x") is ["-y - 1"]."""
    return _solve(args[0], args[1] if len(args) > 1 else None, lambda line: None, _constants(interp))


def _constants(interp):
    """Is this letter a constant (c = inline_const) where algebra was called?"""
    from .symbolic import Symbolic
    env = getattr(interp, "call_env", None) or interp.globals

    def constant(name):
        scope = env.lookup(name)
        value = scope.vars.get(name) if scope else None
        return isinstance(value, Symbolic) and name in value.consts
    return constant


class StepText(str):
    """algebra.steps' working: a string, one step a line, so print(steps) shows
    it as text; inline @{steps} typesets it.  step_lines keeps each step with
    its maths between $ marks, so words stay words when it is typeset."""

    def __new__(cls, lines):
        text = super().__new__(cls, "\n".join(line.replace("$", "") for line in lines))
        text.step_lines = lines
        return text


@builtin("algebra.steps", 1, 2, "algebra")
def b_steps(interp, args, node):
    """algebra.steps(equation, variable?) -- the working of algebra.solve, as a string, one step a line (it doesn't print anything): moving everything to one side, the quadratic formula and its discriminant, exact fractions (x = 2/3). print(algebra.steps(eq)) shows it as text; inline @{algebra.steps(eq)} shows it as maths. The answers themselves come from algebra.solve."""
    lines = []

    def say(line):
        if not lines or lines[-1] != line:           # x + 8 = 0 needs no "x = -8" twice
            lines.append(line)
    _solve(args[0], args[1] if len(args) > 1 else None, say, _constants(interp))
    return StepText(lines)


@builtin("algebra.expand", 1, 1, "algebra")
def b_expand(interp, args, node):
    """algebra.expand(expression) -- multiply out the brackets and collect like terms: algebra.expand("(x + 1)**2") is "x**2 + 2x + 1", algebra.expand("(a + b)(a - b)") is "a**2 - b**2"."""
    return _poly_text(_expression(_text(args[0], "algebra.expand's expression")))


@builtin("algebra.factor", 1, 1, "algebra")
def b_factor(interp, args, node):
    """algebra.factor(expression) -- break a polynomial in one variable into factors, as far as whole numbers and fractions allow: algebra.factor("x**2 - 5x + 6") is "(x - 2)(x - 3)", algebra.factor("2x**3 - 2x") is "2x(x - 1)(x + 1)". What can't be broken further stays in brackets: algebra.factor("x**2 + 1") is "x**2 + 1"."""
    text = _text(args[0], "algebra.factor's expression")
    poly = _expression(text)
    names = poly.variables()
    if len(names) > 1:
        _fail(f"algebra.factor works with one variable; {text!r} has {', '.join(names)}")
    if not names:
        return _poly_text(poly)
    x = names[0]
    coeffs = poly.coefficients(x)
    if not all(isinstance(c, Fraction) for c in coeffs):
        return _poly_text(poly)
    zeros = 0
    while len(coeffs) > 1 and coeffs[-1] == 0:
        coeffs = coeffs[:-1]
        zeros += 1
    roots, rest = _rational_roots(coeffs)
    # (x - p/q) is (qx - p) / q: keep whole numbers inside the brackets
    counts = {}
    for r in roots:
        counts[r] = counts.get(r, 0) + 1
    scale = Fraction(1)
    pieces = []
    for r, k in sorted(counts.items()):
        q, p = r.denominator, r.numerator
        lin = Poly({((x, 1),): Fraction(q)}) - Poly.const(Fraction(p))
        scale /= Fraction(q) ** k
        pieces.append(f"({_poly_text(lin)})" + (f"**{k}" if k > 1 else ""))
    rest_poly = Poly({((x, len(rest) - 1 - i),) if len(rest) - 1 - i else (): c for i, c in enumerate(rest)})
    rest_poly = rest_poly * Poly.const(scale)
    # pull the number in front out of the rest: 2x**2 + 4 is 2(x**2 + 2)
    rc = list(rest_poly.terms.values())
    content = Fraction(math.gcd(*(c.numerator for c in rc)), math.lcm(*(c.denominator for c in rc)))
    if rest[0] < 0:
        content = -content
    rest_poly = rest_poly * Poly.const(1 / content)
    head = "" if content == 1 else "-" if content == -1 else _num_text(content)
    xs = "" if not zeros else (x if zeros == 1 else f"{x}**{zeros}")
    if rest_poly.is_const():                            # every factor was found
        return head + xs + "".join(pieces) if (pieces or xs) else _num_text(content)
    rest_text = _poly_text(rest_poly)
    if not pieces and not xs and not head:
        return rest_text
    return head + xs + "".join(pieces) + f"({rest_text})"
