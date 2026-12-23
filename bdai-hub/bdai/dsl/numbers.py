"""
bdai.dsl.numbers -- Complex, hyperbolic and dual numbers.

All three are a + b·u for some new unit u, and differ only in what u² is:

    complex      3 + 4i     i² = -1     rotations, square roots of negatives
    hyperbolic   3 + 4j     j² = +1     (split-complex) special relativity
    dual         3 + 4@e    ε² =  0     derivatives: f(a + ε) = f(a) + f'(a)ε

In a script the unit is written straight after a number: 4i, 4j, 4@e.  The
dual unit ε is written @e, since few keyboards have ε (4ε works too).
`4 @ e`, with spaces, is still the matrix product.
On its own, i is still an ordinary name (a loop variable), so the unit
alone is 1i.

Complex numbers are Python's own `complex` (cmath does the maths).
Hyperbolic and Dual are small classes here.  A function f on a hyperbolic
number works through the idempotent basis e1 = (1 + j)/2, e2 = (1 - j)/2,
where a + bj = (a + b)e1 + (a - b)e2 and f acts on each part on its own:

    f(a + bj) = (f(a + b) + f(a - b))/2  +  (f(a + b) - f(a - b))/2 · j

A function on a dual number uses its derivative (automatic differentiation):

    f(a + bε) = f(a) + b · f'(a) · ε
"""

from __future__ import annotations

import cmath
import math

from .errors import DSLRuntimeError

UNITS = {"i": "complex", "j": "hyperbolic", "@e": "dual", "ε": "dual"}


def is_real(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def _clean(x):
    """6.0 -> 6 for printing, and -0.0 -> 0."""
    if isinstance(x, float) and x.is_integer() and abs(x) < 1e15:
        return int(x)
    return x


class _Pair:
    """a + b·unit, for the hyperbolic and dual numbers."""

    unit = "?"
    dsl_type = "?"

    __slots__ = ("re", "im")

    def __init__(self, re, im=0):
        self.re = re
        self.im = im

    # -- reading ----------------------------------------------------------------
    @property
    def dsl_fields(self):
        return ["real", "imag"]

    def dsl_member(self, name):
        if name in ("real", "re"):
            return self.re
        if name in ("imag", "im"):
            return self.im
        raise KeyError(name)

    def dsl_str(self, nested=False):
        return pair_text(self.re, self.im, self.unit)

    def __repr__(self):
        return self.dsl_str()

    def __eq__(self, other):
        if isinstance(other, type(self)):
            return self.re == other.re and self.im == other.im
        if is_real(other):
            return self.im == 0 and self.re == other
        return NotImplemented

    def __hash__(self):
        return hash((type(self).__name__, self.re, self.im))

    def __bool__(self):
        return bool(self.re or self.im)

    def __neg__(self):
        return type(self)(-self.re, -self.im)

    def conj(self):
        return type(self)(self.re, -self.im)

    def lift(self, x):
        """A real number as one of these."""
        return x if isinstance(x, type(self)) else type(self)(x, 0)

    def add(self, other):
        o = self.lift(other)
        return type(self)(self.re + o.re, self.im + o.im)

    def sub(self, other):
        o = self.lift(other)
        return type(self)(self.re - o.re, self.im - o.im)


class Hyperbolic(_Pair):
    """a + bj with j² = +1 (split-complex numbers)."""

    unit = "j"
    dsl_type = "hyperbolic"
    __slots__ = ()

    def mul(self, other):
        o = self.lift(other)
        return Hyperbolic(self.re * o.re + self.im * o.im, self.re * o.im + self.im * o.re)

    def norm(self):
        """a² - b²: can be negative, or 0 for a number that isn't 0."""
        return self.re * self.re - self.im * self.im

    def inverse(self):
        n = self.norm()
        if n == 0:
            raise DSLRuntimeError(f"{self.dsl_str()} has no inverse: for a + bj that needs "
                                  "a² ≠ b² (it is a zero divisor)", error_type="ZeroDivisionError")
        return Hyperbolic(self.re / n, -self.im / n)

    def div(self, other):
        return self.mul(self.lift(other).inverse())

    def apply(self, fn, name):
        """f(a + bj) through the idempotent basis (see the module docstring)."""
        try:
            p, q = fn(self.re + self.im), fn(self.re - self.im)
        except (ValueError, OverflowError, ZeroDivisionError):
            raise DSLRuntimeError(f"{name}() is undefined for {self.dsl_str()} (it needs "
                                  f"{name}({_clean(self.re + self.im)}) and {name}({_clean(self.re - self.im)}))",
                                  error_type="ValueError") from None
        return Hyperbolic((p + q) / 2, (p - q) / 2)

    def power(self, exponent):
        if isinstance(exponent, int):
            if exponent < 0:
                return self.inverse().power(-exponent)
            result, base = Hyperbolic(1, 0), self
            while exponent:                          # repeated squaring
                if exponent & 1:
                    result = result.mul(base)
                base = base.mul(base)
                exponent >>= 1
            return result
        return self.apply(lambda x: _real_power(x, exponent), "**")   # a real power


class Dual(_Pair):
    """a + bε with ε² = 0, written a + b@e.  The ε part carries a derivative along."""

    unit = "@e"
    dsl_type = "dual"
    __slots__ = ()

    def mul(self, other):
        o = self.lift(other)
        return Dual(self.re * o.re, self.re * o.im + self.im * o.re)

    def inverse(self):
        if self.re == 0:
            raise DSLRuntimeError(f"{self.dsl_str()} has no inverse: a dual number a + b@e "
                                  "needs a ≠ 0", error_type="ZeroDivisionError")
        return Dual(1 / self.re, -self.im / (self.re * self.re))

    def div(self, other):
        return self.mul(self.lift(other).inverse())

    def apply(self, fn, derivative, name):
        """f(a + bε) = f(a) + b·f'(a)·ε"""
        try:
            return Dual(fn(self.re), self.im * derivative(self.re))
        except (ValueError, OverflowError, ZeroDivisionError):
            raise DSLRuntimeError(f"{name}() is undefined for {self.dsl_str()}",
                                  error_type="ValueError") from None

    def power(self, exponent):
        if self.re == 0 and (not isinstance(exponent, int) or exponent < 1):
            if exponent == 0:
                return Dual(1, 0)
            raise DSLRuntimeError(f"{self.dsl_str()} ** {exponent} is undefined (0 to that power "
                                  "has no derivative)", error_type="ValueError")
        return self.apply(lambda x: _real_power(x, exponent),
                          lambda x: exponent * _real_power(x, exponent - 1), "**")


def _real_power(x, p):
    result = x ** p
    if isinstance(result, complex):
        raise ValueError("complex result")
    return result


def pair_text(re, im, unit) -> str:
    """3 + 4i, 3 - 4i, 4i, -4i, 0i."""
    from .interpreter import format_number
    if re == 0 and im != 0:
        return f"{format_number(_clean(im))}{unit}"
    sign = "-" if im < 0 or (im == 0 and math.copysign(1, im) < 0) else "+"
    return f"{format_number(_clean(re))} {sign} {format_number(_clean(abs(im)))}{unit}"


def complex_text(z: complex) -> str:
    return pair_text(z.real, z.imag, "i")


def make(unit: str, value):
    """4i, 4j, 4@e as values."""
    kind = UNITS[unit]
    if kind == "complex":
        return complex(0, value)
    return Hyperbolic(0, value) if kind == "hyperbolic" else Dual(0, value)


SPECIAL = (complex, Hyperbolic, Dual)


def is_special(x) -> bool:
    return isinstance(x, SPECIAL)


def kind_of(x) -> str:
    if isinstance(x, complex):
        return "complex"
    return x.dsl_type


def _parts(v):
    if isinstance(v, complex):
        return (v.real, v.imag)
    if isinstance(v, _Pair):
        return (v.re, v.im)
    return (v, 0)


def number_op(op, a, b):
    """a op b when either side is complex, hyperbolic or dual (the other may be a
    real number).  Gives None for an operator these numbers don't have."""
    kinds = {type(v) for v in (a, b) if is_special(v)}
    for v in (a, b):
        if not (is_special(v) or is_real(v)):
            return None
    if op in ("==", "!="):
        if len(kinds) > 1:      # 2 + 0i == 2 + 0j: equal only when both are plain numbers
            same = _parts(a) == _parts(b) and _parts(a)[1] == 0
        else:
            same = a == b
        return same if op == "==" else not same
    if len(kinds) > 1:
        names = sorted(kind_of(v) for v in (a, b))
        raise DSLRuntimeError(f"Can't mix {names[0]} and {names[1]} numbers in {op}: they have "
                              "different units (i² = -1, j² = 1, @e² = 0)", error_type="TypeError")
    if op in ("<", ">", "<=", ">=") and kinds == {Dual}:
        # Dual numbers compare by their real part, so a function with an if
        # (or a piecewise) still has a derivative: derivative(f, x) follows
        # the branch f takes at x.
        left, right = _parts(a)[0], _parts(b)[0]
        return {"<": left < right, ">": left > right, "<=": left <= right, ">=": left >= right}[op]
    if op in ("<", ">", "<=", ">="):
        kind = kind_of(a if is_special(a) else b)
        raise DSLRuntimeError(f"{kind.capitalize()} numbers have no order, so {op} can't compare "
                              "them; compare abs(z) (their size) instead", error_type="TypeError")
    kind = kinds.pop()
    if kind is complex:
        try:
            if op == "+":
                return a + b
            if op == "-":
                return a - b
            if op == "*":
                return a * b
            if op == "/":
                return a / b
            if op == "**":
                if b == 0:
                    return complex(1, 0)
                if a == 0 and (b.real if isinstance(b, complex) else b) < 0:
                    raise ZeroDivisionError
                return a ** b
        except ZeroDivisionError:
            raise DSLRuntimeError("Division by zero", error_type="ZeroDivisionError") from None
        except OverflowError:
            raise DSLRuntimeError("Math error: the number is too large", error_type="ValueError") from None
        return None
    x = a if isinstance(a, kind) else kind(a, 0)
    if op == "+":
        return x.add(b)
    if op == "-":
        return x.sub(b)
    if op == "*":
        return x.mul(b)
    if op == "/":
        if is_real(b) and b == 0:
            raise DSLRuntimeError("Division by zero", error_type="ZeroDivisionError")
        return x.div(b)
    if op == "**":
        if not is_real(b):
            raise DSLRuntimeError(f"The power of a {x.dsl_type} number must be a real number",
                                  error_type="TypeError")
        return x.power(b)
    return None


# -- functions on them -------------------------------------------------------------

def _sigmoid(x):
    return 1 / (1 + math.exp(-x)) if x > -700 else 0.0


# name: (real function, its derivative, complex function or None)
FUNCTIONS = {
    "sqrt": (math.sqrt, lambda x: 0.5 / math.sqrt(x), cmath.sqrt),
    "exp": (math.exp, math.exp, cmath.exp),
    "log": (math.log, lambda x: 1 / x, cmath.log),
    "log10": (math.log10, lambda x: 1 / (x * math.log(10)), cmath.log10),
    "sin": (math.sin, math.cos, cmath.sin),
    "cos": (math.cos, lambda x: -math.sin(x), cmath.cos),
    "tan": (math.tan, lambda x: 1 / math.cos(x) ** 2, cmath.tan),
    "tanh": (math.tanh, lambda x: 1 - math.tanh(x) ** 2, cmath.tanh),
    "sigmoid": (_sigmoid, lambda x: _sigmoid(x) * (1 - _sigmoid(x)), None),
    "log2": (math.log2, lambda x: 1 / (x * math.log(2)), lambda z: cmath.log(z) / math.log(2)),
    "asin": (math.asin, lambda x: 1 / math.sqrt(1 - x * x), cmath.asin),
    "acos": (math.acos, lambda x: -1 / math.sqrt(1 - x * x), cmath.acos),
    "atan": (math.atan, lambda x: 1 / (1 + x * x), cmath.atan),
    "sinh": (math.sinh, math.cosh, cmath.sinh),
    "cosh": (math.cosh, math.sinh, cmath.cosh),
    "asinh": (math.asinh, lambda x: 1 / math.sqrt(x * x + 1), cmath.asinh),
    "acosh": (math.acosh, lambda x: 1 / math.sqrt(x * x - 1), cmath.acosh),
    "atanh": (math.atanh, lambda x: 1 / (1 - x * x), cmath.atanh),
    "sec": (lambda x: 1 / math.cos(x), lambda x: math.sin(x) / math.cos(x) ** 2, lambda z: 1 / cmath.cos(z)),
    "csc": (lambda x: 1 / math.sin(x), lambda x: -math.cos(x) / math.sin(x) ** 2, lambda z: 1 / cmath.sin(z)),
    "cot": (lambda x: 1 / math.tan(x), lambda x: -1 / math.sin(x) ** 2, lambda z: 1 / cmath.tan(z)),
    "erf": (math.erf, lambda x: 2 / math.sqrt(math.pi) * math.exp(-x * x), None),
}


def _tidy_complex(z):
    """Drop rounding crumbs: exp(i pi) is -1 + 0i, not -1 + 1.2e-16i, and no -0."""
    if not isinstance(z, complex):
        return z
    size = abs(z)
    re = 0.0 if abs(z.real) <= 1e-15 * size else z.real
    im = 0.0 if abs(z.imag) <= 1e-15 * size else z.imag
    return complex(re + 0.0, im + 0.0)


def apply(name, z):
    """sqrt(z), exp(z), ... for a complex, hyperbolic or dual z."""
    fn, derivative, complex_fn = FUNCTIONS[name]
    if isinstance(z, complex):
        if complex_fn is None:
            raise DSLRuntimeError(f"{name}() works on real, hyperbolic and dual numbers, "
                                  "not complex ones", error_type="TypeError")
        try:
            return _tidy_complex(complex_fn(z))
        except (ValueError, OverflowError, ZeroDivisionError):
            raise DSLRuntimeError(f"{name}() is undefined for {complex_text(z)}",
                                  error_type="ValueError") from None
    if isinstance(z, Hyperbolic):
        return z.apply(fn, name)
    return z.apply(fn, derivative, name)


def size(z):
    """abs(z): |z| for complex, sqrt(|a² - b²|) for hyperbolic.  For a dual
    number it is |a| with the derivative part carried along (a + b@e when
    a >= 0, else -a - b@e), so derivative((x) ==> abs(x), -2) is -1."""
    if isinstance(z, complex):
        return abs(z)
    if isinstance(z, Hyperbolic):
        return math.sqrt(abs(z.norm()))
    return z if z.re >= 0 else -z
