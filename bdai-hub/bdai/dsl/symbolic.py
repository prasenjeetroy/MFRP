"""
bdai.dsl.symbolic -- maths symbols: x = inline_var.

    x = inline_var            # x is a symbol now, not a number
    r = 3 * x                 # r is the formula 3x
    y = x ** 2
    n = 3 * r + 4 * y         # 9x + 4x²: numbers in a product are multiplied (see typeset.tidy_product)
    m = n in terms(x)         # 4x² + 9x: multiplied out and collected
    inline @{m} = 0           # shown as maths

A Symbolic value holds a syntax tree (the same nodes the parser makes), so
inline can typeset it like code you wrote yourself.  Arithmetic and the maths
functions (sqrt, sin, ...) on a symbol build a bigger tree instead of a
number.  `expr in terms(x)` checks that nothing but x is left in expr (else a
TermError) and, when it is a polynomial, multiplies it out and collects like
terms, using the algebra module's exact polynomials.
"""

from __future__ import annotations

import math
from fractions import Fraction

from . import ast as A
from .errors import DSLRuntimeError

ARITHMETIC = {"+", "-", "*", "/", "**", "%", "±"}


class Symbolic:
    """A formula in maths symbols: x, 3x, sqrt(x) + 1, ..."""
    dsl_type = "symbol"

    def __init__(self, node, names, consts=(), label=None):
        self.node = node
        self.names = frozenset(names)
        self.consts = frozenset(consts) & self.names   # c = inline_const: a fixed, unknown number
        self.label = label        # y = x ** 2 + c: the name it was stored in (shown inside bigger formulas)
        self.fresh = False        # inline_var("theta"): a new symbol, not yet stored anywhere

    @classmethod
    def symbol(cls, name, const=False):
        out = cls(A.Name(name), {name}, {name} if const else ())
        out.fresh = True
        return out

    def named(self, name):
        """This formula stored as `name`: inside a bigger formula it is shown as name."""
        if self.fresh:                         # t = inline_var("theta"): t is the symbol θ itself
            self.fresh = False
            return self
        if isinstance(self.node, A.Name) and self.node.id == name:
            return self
        return Symbolic(self.node, self.names, self.consts, name)

    def dsl_str(self, nested=False):
        from .typeset import as_text
        return as_text(self.node)


class Terms:
    """terms(x, y): what `expr in terms(x, y)` expresses expr in."""
    dsl_type = "terms"

    def __init__(self, names):
        self.names = tuple(names)

    def dsl_str(self, nested=False):
        return f"terms({', '.join(self.names)})"


class Unnamed:
    """inline_var() / inline_const() before `x = ...` gives it a name."""
    dsl_type = "symbol"

    def __init__(self, const):
        self.const = const

    def dsl_str(self, nested=False):
        return "inline_const" if self.const else "inline_var"


UNNAMED = Unnamed(False)
UNNAMED_CONST = Unnamed(True)


class Solutions(list):
    """trig.solve / calc.solve's answers: an ordinary list that remembers the
    letter solved for, so inline shows x = π/6, 5π/6 (and "no solution")."""

    def __init__(self, roots, var):
        super().__init__(roots)
        self.var = var


class Held(float):
    """@(2 * pi): a number that remembers how it was written.  It works out
    and prints as its value (6.283185); inline shows it as written (2π)."""

    def __new__(cls, value, node):
        out = super().__new__(cls, value)
        out.node = node
        return out


def node_of(value):
    """The syntax tree for a value inside a formula."""
    if isinstance(value, Held):
        return A.Hold(value.node, float(value))
    if isinstance(value, Symbolic):
        return A.Named(value.label, value.node) if value.label else value.node
    if isinstance(value, bool) or value is None:
        raise DSLRuntimeError(f"A formula can't hold {str(value).lower() if value is not None else 'null'}: "
                              "use numbers and maths symbols", error_type="TypeError")
    if isinstance(value, float) and abs(value) == math.pi:     # pi * x is πx, not 3.141593x
        return A.Unary("-", A.Name("pi")) if value < 0 else A.Name("pi")
    if isinstance(value, (int, float)):
        return A.Unary("-", A.Number(-value)) if value < 0 else A.Number(value)
    if isinstance(value, complex):
        real, imag = value.real, value.imag
        i_part = A.UnitNumber(abs(imag), "i")
        if real == 0:
            return A.Unary("-", i_part) if imag < 0 else i_part
        return A.Binary("-" if imag < 0 else "+", node_of(real), i_part)
    from .interpreter import type_name
    raise DSLRuntimeError(f"A formula can't hold a {type_name(value)}: use numbers and maths symbols",
                          error_type="TypeError")


def _names(*values):
    out = set()
    for v in values:
        if isinstance(v, Symbolic):
            out |= v.names
    return out


def _consts(*values):
    out = set()
    for v in values:
        if isinstance(v, Symbolic):
            out |= v.consts
    return out


def binary(op, a, b):
    if op not in ARITHMETIC:
        sym = next(v for v in (a, b) if isinstance(v, Symbolic))
        raise DSLRuntimeError(f"{sym.dsl_str()} is a maths symbol (inline_var) with no value, so it can't be "
                              f"used with {op!r}; + - * / ** build formulas with it", error_type="TypeError")
    return Symbolic(A.Binary(op, node_of(a), node_of(b)), _names(a, b), _consts(a, b))


def unary(op, a):
    if op not in ("-", "±"):
        raise DSLRuntimeError(f"{a.dsl_str()} is a maths symbol (inline_var) with no value, so 'not' "
                              "can't use it", error_type="TypeError")
    return Symbolic(A.Unary(op, node_of(a)), a.names, a.consts)


def call(name, args):
    """sqrt(x), sin(2x), root(x, 3): a formula, since x has no value."""
    return Symbolic(A.Call(A.Name(name), [node_of(a) for a in args]), _names(*args), _consts(*args))


# ------------------------------------------------------------ in terms(x)
def _coefficient(v):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        return None                                    # NaN and inf aren't exact numbers
    if isinstance(v, int) or float(v).is_integer():
        return Fraction(int(v))
    exact = Fraction(repr(v))
    return exact if exact.denominator <= 10 ** 6 else float(v)   # 0.1 is 1/10; pi stays 3.141593


def to_poly(node):
    """The exact polynomial a formula is, or None (sin(x), 1 / x, x ** 0.5, ...)."""
    from .algebra import Poly
    if isinstance(node, A.Number):
        c = _coefficient(node.value)
        return None if c is None else Poly.const(c)
    if isinstance(node, A.Name):
        return Poly.var(node.id)
    if isinstance(node, A.Named):                       # y inside 3y: its formula
        return to_poly(node.node)
    if isinstance(node, A.Hold) and node.value is not None:   # @(2 * pi): its value
        c = _coefficient(node.value)
        return None if c is None else Poly.const(c)
    if isinstance(node, A.Unary) and node.op == "-":
        inner = to_poly(node.operand)
        return None if inner is None else -inner
    if isinstance(node, A.Binary) and node.op in ("+", "-", "*", "/", "**"):
        left, right = to_poly(node.left), to_poly(node.right)
        if left is None or right is None:
            return None
        if node.op == "+":
            return left + right
        if node.op == "-":
            return left - right
        if node.op == "*":
            return left * right
        if not right.is_const():
            return None
        c = right.const_value()
        if node.op == "/":
            if c == 0:
                return None
            return left * Poly.const(1 / c if isinstance(c, Fraction) else 1.0 / c)
        if c == int(c) and 0 <= c <= 50:
            return left ** int(c)
    return None


def express(value, terms):
    """`value in terms(x)`."""
    if isinstance(value, (int, float, complex)) and not isinstance(value, bool):
        return value                                   # a plain number is in terms of anything
    if not isinstance(value, Symbolic):
        from .interpreter import type_name
        raise DSLRuntimeError(f"Only a formula or a number can be put in terms of {', '.join(terms.names)}, "
                              f"not a {type_name(value)}", error_type="TypeError")
    extra = sorted(value.names - set(terms.names) - value.consts)   # constants may stay
    if extra:
        raise DSLRuntimeError(f"{value.dsl_str()} can't be expressed in terms of {', '.join(terms.names)}: "
                              f"it also has {', '.join(extra)}", error_type="TermError")
    poly = to_poly(value.node)
    if poly is None:
        return value                                   # sqrt(x) + 1 is already in terms of x
    if poly.is_const():
        c = poly.const_value()
        return (c.numerator if c.denominator == 1 else c.numerator / c.denominator) \
            if isinstance(c, Fraction) else c
    from .algebra import _poly_text
    from .typeset import math_node
    return Symbolic(math_node(_poly_text(poly)), poly.variables(), value.consts)


class Equation:
    """eqtn x + 1 + y = 0 -- an equation: its sides, as many as there are =.
    print shows it like inline @{eq}; inline [@{eq}] simplifies each side;
    algebra.solve(eq, "x") solves it.  eq[0] is the first side, len(eq) how many."""
    dsl_type = "eqtn"

    def __init__(self, sides):
        self.sides = list(sides)

    def nodes(self):
        return [node_of(side) for side in self.sides]

    def dsl_str(self, nested=False):
        from .typeset import as_text
        return " = ".join(as_text(n) for n in self.nodes())

    def dsl_len(self):
        return len(self.sides)

    def dsl_index(self, index):
        if not isinstance(index, int) or isinstance(index, bool):
            raise DSLRuntimeError("An eqtn's index is a whole number: eq[0] is its first side", error_type="TypeError")
        if not -len(self.sides) <= index < len(self.sides):
            raise DSLRuntimeError(f"Index {index} out of range: this eqtn has {len(self.sides)} sides",
                                  error_type="IndexError")
        return self.sides[index]

    def __eq__(self, other):
        return isinstance(other, Equation) and self.dsl_str() == other.dsl_str()

    __hash__ = None
