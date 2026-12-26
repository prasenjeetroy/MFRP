"""
bdai.dsl.mathlib -- calculus and more mathematics for BDAI Script.

Calculus
    derivative(f, x, n?)   the slope (n-th derivative).  The first derivative is
                           exact: f is called with the dual number x + 1@e and
                           f(x + 1@e) = f(x) + f'(x)@e.  When f uses something
                           dual numbers can't go through (floor, gamma, ...), or
                           for n >= 2, it is worked out from nearby values with
                           Richardson extrapolation.
    gradient(f, [x, y])    every partial derivative, the same way.
    integral(f, a, b)      tanh-sinh quadrature: it samples f densely near the
                           ends but never AT them, so 1 / sqrt(x) from 0 to 1
                           works; inf ends are mapped onto a finite range.
    limit(f, a, side?)     samples f closer and closer to a and extrapolates.
    solve(f, guess) / solve(f, a, b)   where f(x) = 0: Newton's method from a
                           guess, or a bracket that keeps a sign change.
    sigma / product        Σ and Π of f(k) for whole k.

Plus inverse and hyperbolic trig, number theory (factorial, gcd, primes...),
gamma, erf, linspace, variance, mode and polynomial roots.

Results that are a whole number up to rounding come out whole: integral(sin,
0, pi) is 2, not 2.0000000000000004.
"""

from __future__ import annotations

import cmath
import math
from collections import Counter

from . import numbers as N
from .builtins import _callable, _int, _list, _math1, _num, _numbers, builtin
from .datatypes import DSLSet, items_of
from .errors import DSLLimitError, DSLRuntimeError
from .interpreter import format_number, type_name


# ---------------------------------------------------------------------------
# More functions of one number (they take complex, hyperbolic and dual numbers
# too, through numbers.FUNCTIONS, so derivative() is exact through them)
# ---------------------------------------------------------------------------

def _real(name):
    return N.FUNCTIONS[name][0]


_math1("log2", _real("log2"), "log2(x) -- base-2 logarithm: log2(8) is 3.")
_math1("asin", _real("asin"), "asin(x) -- the angle (radians) whose sine is x; x from -1 to 1.")
_math1("acos", _real("acos"), "acos(x) -- the angle (radians) whose cosine is x; x from -1 to 1.")
_math1("atan", _real("atan"), "atan(x) -- the angle (radians) whose tangent is x. See also atan2(y, x).")
_math1("sinh", _real("sinh"), "sinh(x) -- hyperbolic sine, (e^x - e^-x) / 2.")
_math1("cosh", _real("cosh"), "cosh(x) -- hyperbolic cosine, (e^x + e^-x) / 2: the shape of a hanging chain.")
_math1("asinh", _real("asinh"), "asinh(x) -- inverse hyperbolic sine.")
_math1("acosh", _real("acosh"), "acosh(x) -- inverse hyperbolic cosine; x >= 1.")
_math1("atanh", _real("atanh"), "atanh(x) -- inverse hyperbolic tangent; x between -1 and 1.")
_math1("sec", _real("sec"), "sec(x) -- secant, 1 / cos(x).")
_math1("csc", _real("csc"), "csc(x) -- cosecant, 1 / sin(x).")
_math1("cot", _real("cot"), "cot(x) -- cotangent, 1 / tan(x).")
_math1("erf", _real("erf"), "erf(x) -- the error function, from the normal distribution: erf(1) is 0.842701.")
_math1("gamma", math.gamma, "gamma(x) -- the gamma function, factorial moved over by one: gamma(5) is 24 (= 4!), gamma(0.5) is sqrt(pi).")


def _tidy(value, digits=12):
    """Round to `digits` significant digits, so float crumbs vanish: 2.0000000000000004 -> 2."""
    if isinstance(value, complex):
        return complex(_tidy(value.real, digits), _tidy(value.imag, digits))
    if not isinstance(value, float) or not math.isfinite(value) or value == 0:
        return N._clean(value) if isinstance(value, float) else value
    rounded = round(value, digits - 1 - int(math.floor(math.log10(abs(value)))))
    return N._clean(rounded + 0.0)


@builtin("atan2", 2, 2, "math")
def b_atan2(interp, args, node):
    """atan2(y, x) -- the angle (radians) of the point (x, y), from -pi to pi: atan2(1, -1) is 3 pi / 4. Unlike atan(y / x) it knows the quarter."""
    return math.atan2(_num(args[0], "atan2()'s y"), _num(args[1], "atan2()'s x"))


@builtin("hypot", 1, None, "math")
def b_hypot(interp, args, node):
    """hypot(a, b, ...) -- the length sqrt(a² + b² + ...): hypot(3, 4) is 5. Also takes a list."""
    values = _numbers(args[0]) if len(args) == 1 and isinstance(args[0], list) else [_num(v) for v in args]
    return _tidy(math.hypot(*values))


@builtin("degrees", 1, 1, "math")
def b_degrees(interp, args, node):
    """degrees(radians) -- radians to degrees: degrees(pi) is 180."""
    return _tidy(math.degrees(_num(args[0])))


@builtin("radians", 1, 1, "math")
def b_radians(interp, args, node):
    """radians(degrees) -- degrees to radians: radians(180) is pi. sin(radians(30)) is 0.5."""
    return math.radians(_num(args[0]))


@builtin("sign", 1, 1, "math")
def b_sign(interp, args, node):
    """sign(x) -- 1 if x is positive, -1 if negative, 0 if zero."""
    x = _num(args[0])
    return (x > 0) - (x < 0)


@builtin("clamp", 3, 3, "math")
def b_clamp(interp, args, node):
    """clamp(x, low, high) -- x, kept between low and high: clamp(15, 0, 10) is 10."""
    x, lo, hi = (_num(a) for a in args)
    if lo > hi:
        raise DSLRuntimeError("clamp(x, low, high) needs low <= high", error_type="ValueError")
    return min(max(x, lo), hi)


# ---------------------------------------------------------------------------
# Whole numbers
# ---------------------------------------------------------------------------

def _whole(value, what, low=None):
    n = _int(value, what)
    if low is not None and n < low:
        raise DSLRuntimeError(f"{what} must be {low} or more, got {n}", error_type="ValueError")
    return n


def _ints(args, name):
    values = items_of(args[0], name) if len(args) == 1 and isinstance(args[0], (list, DSLSet)) else args
    return [_int(v, f"{name}'s values") for v in values]


@builtin("factorial", 1, 1, "math")
def b_factorial(interp, args, node):
    """factorial(n) -- n! = 1 × 2 × ... × n: factorial(5) is 120, factorial(0) is 1. For fractions use gamma(x + 1)."""
    n = _whole(args[0], "factorial()'s value", 0)
    if n > 1000:
        raise DSLRuntimeError("factorial() goes up to 1000 (1000! already has 2,568 digits)", error_type="ValueError")
    return math.factorial(n)


@builtin("gcd", 1, None, "math")
def b_gcd(interp, args, node):
    """gcd(a, b, ...) -- the greatest common divisor: gcd(12, 18) is 6. Also takes a list."""
    return math.gcd(*_ints(args, "gcd()"))


@builtin("lcm", 1, None, "math")
def b_lcm(interp, args, node):
    """lcm(a, b, ...) -- the least common multiple: lcm(4, 6) is 12. Also takes a list."""
    return math.lcm(*_ints(args, "lcm()"))


@builtin("comb", 2, 2, "math")
def b_comb(interp, args, node):
    """comb(n, k) -- ways to choose k things from n, order not mattering (n choose k): comb(5, 2) is 10."""
    return math.comb(_whole(args[0], "comb()'s n", 0), _whole(args[1], "comb()'s k", 0))


@builtin("perm", 2, 2, "math")
def b_perm(interp, args, node):
    """perm(n, k) -- ways to arrange k things from n, order mattering: perm(5, 2) is 20."""
    return math.perm(_whole(args[0], "perm()'s n", 0), _whole(args[1], "perm()'s k", 0))


def _check_size(n, limit, name):
    if n > limit:
        raise DSLRuntimeError(f"{name} works up to {limit:,}", error_type="ValueError")


@builtin("is_prime", 1, 1, "math")
def b_is_prime(interp, args, node):
    """is_prime(n) -- true if n is a prime (only divisible by 1 and itself): is_prime(7) is true."""
    n = _int(args[0], "is_prime()'s value")
    _check_size(n, 10 ** 12, "is_prime()")
    if n < 2:
        return False
    if n % 2 == 0:
        return n == 2
    return all(n % d for d in range(3, math.isqrt(n) + 1, 2))


@builtin("primes", 1, 1, "math")
def b_primes(interp, args, node):
    """primes(n) -- every prime up to n: primes(20) is [2, 3, 5, 7, 11, 13, 17, 19]."""
    n = _int(args[0], "primes()'s value")
    _check_size(n, 10 ** 6, "primes()")
    if n < 2:
        return []
    sieve = bytearray([1]) * (n + 1)              # the sieve of Eratosthenes
    sieve[0] = sieve[1] = 0
    for p in range(2, math.isqrt(n) + 1):
        if sieve[p]:
            sieve[p * p::p] = bytearray(len(range(p * p, n + 1, p)))
    return [i for i in range(n + 1) if sieve[i]]


@builtin("factors", 1, 1, "math")
def b_factors(interp, args, node):
    """factors(n) -- n broken into primes: factors(60) is [2, 2, 3, 5] (2 × 2 × 3 × 5 = 60)."""
    n = _whole(args[0], "factors()'s value", 1)
    _check_size(n, 10 ** 12, "factors()")
    out, d = [], 2
    while d * d <= n:
        while n % d == 0:
            out.append(d)
            n //= d
        d += 1 if d == 2 else 2
    if n > 1:
        out.append(n)
    return out


@builtin("divisors", 1, 1, "math")
def b_divisors(interp, args, node):
    """divisors(n) -- every whole number that divides n: divisors(12) is [1, 2, 3, 4, 6, 12]."""
    n = _whole(args[0], "divisors()'s value", 1)
    _check_size(n, 10 ** 12, "divisors()")
    small = [d for d in range(1, math.isqrt(n) + 1) if n % d == 0]
    return small + [n // d for d in reversed(small) if d * d != n]


# ---------------------------------------------------------------------------
# Lists of numbers
# ---------------------------------------------------------------------------

@builtin("linspace", 3, 3, "math")
def b_linspace(interp, args, node):
    """linspace(from, to, n) -- n evenly spaced numbers from `from` to `to`: linspace(0, 1, 5) is [0, 0.25, 0.5, 0.75, 1]."""
    a, b = _num(args[0], "linspace()'s from"), _num(args[1], "linspace()'s to")
    n = _whole(args[2], "linspace()'s n", 1)
    _check_size(n, 100_000, "linspace()")
    if n == 1:
        return [a]
    return [_tidy(a + (b - a) * i / (n - 1)) for i in range(n)]


@builtin("variance", 1, 1, "math")
def b_variance(interp, args, node):
    """variance(list) -- how spread out the values are: the mean of the squared distances from the mean (std(list) squared)."""
    xs = _numbers(args[0])
    if not xs:
        raise DSLRuntimeError("variance() of an empty list")
    m = sum(xs) / len(xs)
    return _tidy(sum((x - m) ** 2 for x in xs) / len(xs))


@builtin("mode", 1, 1, "math")
def b_mode(interp, args, node):
    """mode(list) -- the value that appears most often (the first of them if there's a tie): mode([1, 2, 2, 3]) is 2."""
    values = list(items_of(args[0], "mode()"))
    if not values:
        raise DSLRuntimeError("mode() of an empty list")
    counts = Counter(values)
    best = max(counts.values())
    return next(v for v in values if counts[v] == best)


@builtin("poly_roots", 1, 1, "math")
def b_poly_roots(interp, args, node):
    """poly_roots(coefficients) -- where a polynomial is 0, highest power first: poly_roots([1, 0, -4]) is [-2, 2] (x² - 4 = 0). Complex roots come out complex: poly_roots([1, 0, 1]) is [-1i, 1i]."""
    coeffs = [_num(c, "poly_roots()'s coefficients") for c in _list(args[0], "poly_roots()'s coefficients")]
    while coeffs and coeffs[0] == 0:
        coeffs.pop(0)
    if len(coeffs) < 2:
        raise DSLRuntimeError("poly_roots() needs a polynomial of degree 1 or more, e.g. [1, -3] for x - 3",
                              error_type="ValueError")
    if len(coeffs) > 51:
        raise DSLRuntimeError("poly_roots() works up to degree 50", error_type="ValueError")
    roots = _poly_roots([c / coeffs[0] for c in coeffs])
    out = []
    for r in roots:
        r = complex(_tidy(r.real, 10), _tidy(r.imag, 10))
        out.append(N._clean(r.real) if abs(r.imag) < 1e-9 * max(1, abs(r)) else r)
    return sorted(out, key=lambda r: (isinstance(r, complex), r.real if isinstance(r, complex) else r,
                                      r.imag if isinstance(r, complex) else 0))


def _poly_roots(monic):
    """Roots of x^n + c1 x^(n-1) + ... (Durand-Kerner, then a Newton polish)."""
    n = len(monic) - 1
    if n == 1:
        return [complex(-monic[1])]
    if n == 2:
        b, c = monic[1], monic[2]
        d = cmath.sqrt(b * b - 4 * c)
        return [(-b + d) / 2, (-b - d) / 2]
    p = lambda z: sum(c * z ** (n - i) for i, c in enumerate(monic))
    dp = lambda z: sum(c * (n - i) * z ** (n - i - 1) for i, c in enumerate(monic[:-1]))
    radius = 1 + max(abs(c) for c in monic[1:])
    roots = [radius * cmath.exp(2j * math.pi * (k + 0.25) / n) for k in range(n)]
    for _ in range(500):
        change = 0.0
        for i in range(n):
            den = 1
            for j in range(n):
                if i != j:
                    den *= roots[i] - roots[j]
            step = p(roots[i]) / den if den else 0
            roots[i] -= step
            change = max(change, abs(step))
        if change < 1e-14 * radius:
            break
    for i, r in enumerate(roots):                  # polish each root
        for _ in range(5):
            d = dp(r)
            if d == 0:
                break
            r -= p(r) / d
        roots[i] = r
    return roots


# ---------------------------------------------------------------------------
# Calculus
# ---------------------------------------------------------------------------

def _call(interp, fn, x, node, who):
    """f(x) as a real number; an error names who asked and where."""
    try:
        y = interp.call(fn, [x], node)
    except DSLLimitError:
        raise
    except DSLRuntimeError as exc:
        raise DSLRuntimeError(f"{who}: f has no value at x = {format_number(x)} ({exc.message})",
                              error_type=exc.error_type) from None
    if isinstance(y, complex) and y.imag == 0:
        y = y.real
    if isinstance(y, bool) or not isinstance(y, (int, float)):
        raise DSLRuntimeError(f"{who} needs f to give a real number; f({format_number(x)}) gave "
                              f"{N.pair_text(y.real, y.imag, 'i') if isinstance(y, complex) else type_name(y)}",
                              error_type="ValueError" if isinstance(y, complex) else "TypeError")
    return float(y)


def _richardson(estimate, h0, levels=7, order=2):
    """Extrapolate estimate(h) to h = 0, for an error series in powers of h**order."""
    table, best, best_change = [], None, math.inf
    for k in range(levels):
        row = [estimate(h0 / 2 ** k)]
        for m in range(1, k + 1):
            factor = 2 ** (order * m)
            row.append(row[m - 1] + (row[m - 1] - table[k - 1][m - 1]) / (factor - 1))
        if k:
            change = abs(row[k] - table[k - 1][k - 1])
            if change < best_change:
                best, best_change = row[k], change
        table.append(row)
    return best if best is not None else table[0][0], best_change


def _extrapolate(values, order=1):
    """Richardson on values at h, h/2, h/4, ...: (best estimate at h = 0, its last change)."""
    table, best, best_change = [], values[0], math.inf
    for k, v in enumerate(values):
        row = [v]
        for m in range(1, k + 1):
            row.append(row[m - 1] + (row[m - 1] - table[k - 1][m - 1]) / (2 ** (order * m) - 1))
        if k:
            change = abs(row[k] - table[k - 1][k - 1])
            if change < best_change:
                best, best_change = row[k], change
        table.append(row)
    return best, best_change


def _exact_slope(interp, fn, x, node, args=None, index=0, who="derivative()"):
    """f'(x) through dual numbers, or None if f can't take them."""
    args = list(args) if args is not None else [x]
    at = args[index]
    args[index] = N.Dual(at, 1)
    try:
        y = interp.call(fn, args, node)
    except DSLLimitError:
        raise
    except DSLRuntimeError as exc:
        if exc.error_type == "TypeError":           # floor(), gamma(), max()... on a dual number
            return None
        message = exc.message.replace(f"{format_number(at)} + 1@e", format_number(at))
        raise DSLRuntimeError(f"{who}: f has no slope at {format_number(at)} ({message})",
                              error_type=exc.error_type) from None
    except TypeError:
        return None
    if isinstance(y, N.Dual):
        return y.im
    if N.is_real(y):
        return 0.0                                 # f doesn't depend on x
    return None


def _slope(interp, fn, x, node, who):
    exact = _exact_slope(interp, fn, x, node, who=who)
    if exact is not None:
        return exact
    f = lambda v: _call(interp, fn, v, node, who)
    h0 = 0.05 * (1 + abs(x))
    return _richardson(lambda h: (f(x + h) - f(x - h)) / (2 * h), h0)[0]


@builtin("derivative", 2, 3, "calculus")
def b_derivative(interp, args, node):
    """derivative(f, x, n?) -- the slope of f at x: derivative((x) ==> x ** 2, 3) is 6. n gives a higher derivative (up to 4): derivative(sin, 0, 2) is 0, derivative((x) ==> x ** 3, 1, 2) is 6. The first derivative is exact (dual numbers); higher ones are worked out from nearby values, to about 8 digits."""
    fn = _callable(args[0], "derivative()'s first value")
    x = _num(args[1], "derivative()'s x")
    n = _whole(args[2], "derivative()'s n", 1) if len(args) > 2 else 1
    if n > 4:
        raise DSLRuntimeError("derivative() goes up to the 4th derivative", error_type="ValueError")
    who = "derivative()"
    if n == 1:
        return _tidy(_slope(interp, fn, x, node, who))
    g = lambda v: _slope(interp, fn, v, node, who)   # f', exact where it can be
    h0 = 0.05 * (1 + abs(x))
    stencils = {
        2: lambda h: (g(x + h) - g(x - h)) / (2 * h),
        3: lambda h: (g(x + h) - 2 * g(x) + g(x - h)) / (h * h),
        4: lambda h: (g(x + 2 * h) - 2 * g(x + h) + 2 * g(x - h) - g(x - 2 * h)) / (2 * h ** 3),
    }
    value, _ = _richardson(stencils[n], h0, levels=6)
    scale = 1 + abs(g(x)) + abs(g(x + h0)) + abs(g(x - h0))
    if abs(value) < 1e-8 * scale:            # f''(2) of x³ - 6x² + 9x + 1 is 0, not 1.2e-14
        return 0
    return _tidy(value, 8)


@builtin("gradient", 2, 2, "calculus")
def b_gradient(interp, args, node):
    """gradient(f, [x, y, ...]) -- every partial derivative of f at that point: gradient((x, y) ==> x * x * y, [3, 2]) is [12, 9]. The direction f grows fastest."""
    fn = _callable(args[0], "gradient()'s first value")
    point = [_num(v, "gradient()'s point") for v in _list(args[1], "gradient()'s point")]
    if not point:
        raise DSLRuntimeError("gradient() needs a point, e.g. [1, 2]", error_type="ValueError")
    out = []
    for i in range(len(point)):
        exact = _exact_slope(interp, fn, None, node, point, i, who="gradient()")
        if exact is None:
            def f(v, i=i):
                moved = list(point)
                moved[i] = v
                y = interp.call(fn, moved, node)
                if isinstance(y, bool) or not isinstance(y, (int, float)):
                    raise DSLRuntimeError("gradient() needs f to give a number", error_type="TypeError")
                return float(y)
            h0 = 0.05 * (1 + abs(point[i]))
            exact = _richardson(lambda h: (f(point[i] + h) - f(point[i] - h)) / (2 * h), h0)[0]
        out.append(_tidy(exact))
    return out


def _tanh_sinh(g, a, b):
    """The integral of g over [a, b] (finite) by tanh-sinh quadrature.  An area
    that is 0 up to rounding (x³ - 2x from 0 to 2) comes out as exactly 0: the
    integral of |g| is added up alongside, to tell a crumb from a real area."""
    value, size = _tanh_sinh_pair(g, a, b)
    return 0.0 if abs(value) <= 1e-13 * size else value


def _tanh_sinh_pair(g, a, b):
    c, d = (a + b) / 2, (b - a) / 2
    half_pi = math.pi / 2
    t_max = 3.2                                    # past this the weights are below 1e-17

    sizes = [0.0]

    def term(t):
        u = half_pi * math.sinh(t)
        x = c + d * math.tanh(u)
        if x <= a or x >= b:                       # rounded onto an end: skip it
            return 0.0
        value = d * half_pi * math.cosh(t) / math.cosh(u) ** 2 * g(x)
        sizes[0] += abs(value)
        return value

    def size():
        return h * sizes[0]

    h = 0.5
    total = term(0.0) + sum(term(k * h) + term(-k * h) for k in range(1, int(t_max / h) + 1))
    estimate = h * total
    for level in range(1, 9):
        h /= 2
        total += sum(term(k * h) + term(-k * h) for k in range(1, int(t_max / h) + 1, 2))
        new = h * total
        scale = max(1.0, abs(new), 1e-3 * size())
        if level >= 3 and abs(new - estimate) <= 1e-13 * scale:
            return new, size()
        if level == 8 and abs(new - estimate) <= 1e-7 * scale:
            return new, size()                     # close enough
        estimate = new
    raise DSLRuntimeError("integral(): the area doesn't settle to a number; it is probably infinite "
                          "(like 1 / x from 0 to 1)", error_type="ValueError")


@builtin("integral", 3, 3, "calculus")
def b_integral(interp, args, node):
    """integral(f, a, b) -- the area under f from a to b: integral((x) ==> x ** 2, 0, 3) is 9, integral(sin, 0, pi) is 2. Either end can be inf or -inf: integral((x) ==> exp(-x * x), -inf, inf) is sqrt(pi). f isn't needed AT the ends, so integral((x) ==> 1 / sqrt(x), 0, 1) is 2."""
    fn = _callable(args[0], "integral()'s first value")
    a, b = _num(args[1], "integral()'s a"), _num(args[2], "integral()'s b")
    if math.isnan(a) or math.isnan(b):
        raise DSLRuntimeError("integral() needs numbers for its ends, not nan", error_type="ValueError")
    if a == b:
        return 0
    if a > b:
        return _tidy(-b_integral(interp, [fn, b, a], node))
    f = lambda x: _call(interp, fn, x, node, "integral()")
    if math.isinf(a) and math.isinf(b):            # (-inf, inf): split at 0
        value = (_tanh_sinh(lambda t: f(-t / (1 - t)) / (1 - t) ** 2, 0.0, 1.0)
                 + _tanh_sinh(lambda t: f(t / (1 - t)) / (1 - t) ** 2, 0.0, 1.0))
    elif math.isinf(b):                            # [a, inf): x = a + t / (1 - t)
        value = _tanh_sinh(lambda t: f(a + t / (1 - t)) / (1 - t) ** 2, 0.0, 1.0)
    elif math.isinf(a):                            # (-inf, b]: x = b - t / (1 - t)
        value = _tanh_sinh(lambda t: f(b - t / (1 - t)) / (1 - t) ** 2, 0.0, 1.0)
    else:
        value = _tanh_sinh(f, a, b)
    if not math.isfinite(value):
        raise DSLRuntimeError("integral(): the area is infinite (or f grows too fast)", error_type="ValueError")
    return _tidy(value, 11)


def _one_side(interp, fn, a, direction, node):
    """The limit of f as x -> a from one side (direction +1: from above), or ±inf."""
    if math.isinf(a):
        at = lambda h: (1 / h) if a > 0 else (-1 / h)
        h0 = 0.01
    else:
        at = lambda h: a + direction * h
        h0 = 0.1 * (1 + abs(a))
    values = []
    for k in range(26):
        try:
            values.append(_call(interp, fn, at(h0 / 2 ** k), node, "limit()"))
        except DSLRuntimeError:
            if k >= 20:
                break
            values.append(None)
    known = [v for v in values if v is not None and math.isfinite(v)]
    if len(known) < 8:
        raise DSLRuntimeError(f"limit(): f has no value close to {format_number(a)}", error_type="ValueError")
    tail = known[-6:]
    if all(abs(v) > 1e6 for v in tail) and all(abs(tail[i + 1]) > 1.2 * abs(tail[i]) for i in range(5)) \
            and len({v > 0 for v in tail}) == 1:
        return math.inf if tail[-1] > 0 else -math.inf  # grows without bound
    # Richardson on 8 clean values in a row (h halving each time), error in powers of h
    for start in range(len(values) - 8, -1, -1):
        stretch = values[start:start + 8]
        if all(v is not None and math.isfinite(v) for v in stretch):
            estimate, change = _extrapolate(stretch)
            if change <= 1e-7 * max(1.0, abs(estimate)):
                return estimate
            break
    last, before = known[-1], known[-2]
    if abs(last - before) <= 1e-6 * max(1.0, abs(last)):
        return last                                # settled the slow way
    if not math.isinf(a):                          # closing in on f(a), slowly (sqrt near 0)
        try:
            at_a = _call(interp, fn, a, node, "limit()")
        except DSLRuntimeError:
            at_a = None
        if at_a is not None:
            gaps = [abs(v - at_a) for v in known[-8:]]
            if all(gaps[i + 1] < gaps[i] for i in range(7)) and gaps[-1] < 0.1 * max(gaps[0], 1e-300):
                return at_a
    raise DSLRuntimeError(f"limit(): f doesn't settle near {format_number(a)} (it keeps changing: "
                          f"{format_number(known[-3])}, {format_number(before)}, {format_number(last)})",
                          error_type="ValueError")


def _limit_value(v):
    """A limit is good to about 1e-7, so a smaller one is 0 (x sin(1/x) at 0 is 0, not 3e-08)."""
    return 0 if math.isfinite(v) and abs(v) < 1e-7 else _tidy(v, 10)


@builtin("limit", 2, 3, "calculus")
def b_limit(interp, args, node):
    """limit(f, a, side?) -- what f(x) gets close to as x gets close to a, even where f(a) itself has no value: limit((x) ==> sin(x) / x, 0) is 1. side is "left" or "right" for a one-sided limit: limit((x) ==> 1 / x, 0, "right") is inf. a can be inf: limit((x) ==> (1 + 1 / x) ** x, inf) is e."""
    fn = _callable(args[0], "limit()'s first value")
    a = _num(args[1], "limit()'s a")
    side = args[2] if len(args) > 2 else None
    if side not in (None, "left", "right"):
        raise DSLRuntimeError('limit()\'s side is "left" or "right"', error_type="ValueError")
    if math.isinf(a):
        return _limit_value(_one_side(interp, fn, a, -1 if a > 0 else 1, node))
    if side:
        return _limit_value(_one_side(interp, fn, a, -1 if side == "left" else 1, node))
    left, right = _one_side(interp, fn, a, -1, node), _one_side(interp, fn, a, 1, node)
    if left == right or (math.isfinite(left) and math.isfinite(right)
                         and abs(left - right) <= 1e-6 * max(1.0, abs(left), abs(right))):
        return _limit_value((left + right) / 2 if math.isfinite(left) else left)
    raise DSLRuntimeError(f"limit(): no single limit at {format_number(a)}: from the left f goes to "
                          f"{format_number(_tidy(left, 10))}, from the right to {format_number(_tidy(right, 10))}. "
                          'Ask for one side: limit(f, a, "left") or limit(f, a, "right")', error_type="ValueError")


@builtin("solve", 2, 3, "calculus")
def b_solve(interp, args, node):
    """solve(f, guess) or solve(f, a, b) -- an x where f(x) = 0. With a guess it uses Newton's method: solve((x) ==> x ** 2 - 2, 1) is 1.414214. With a and b, where f(a) and f(b) have opposite signs, it finds the root between them: solve(cos, 0, 3) is pi / 2. To solve f(x) = g(x), solve (x) ==> f(x) - g(x)."""
    fn = _callable(args[0], "solve()'s first value")
    f = lambda x: _call(interp, fn, x, node, "solve()")
    if len(args) == 3:
        a, b = _num(args[1], "solve()'s a"), _num(args[2], "solve()'s b")
        if a > b:
            a, b = b, a
        fa, fb = f(a), f(b)
        if fa == 0:
            return _tidy(a)
        if fb == 0:
            return _tidy(b)
        if (fa > 0) == (fb > 0):
            raise DSLRuntimeError(f"solve(f, a, b) needs f(a) and f(b) on opposite sides of 0; here f({format_number(a)}) "
                                  f"is {format_number(fa)} and f({format_number(b)}) is {format_number(fb)}. "
                                  "Give a guess instead: solve(f, guess)", error_type="ValueError")
        for _ in range(200):                       # Illinois: false position that can't stall
            m = b - fb * (b - a) / (fb - fa)
            if not a < m < b:
                m = (a + b) / 2
            fm = f(m)
            if fm == 0 or b - a <= 1e-15 * max(1.0, abs(m)):
                return _tidy(m)
            if (fm > 0) == (fb > 0):
                b, fb = m, fm
                fa /= 2
            else:
                a, fa = m, fm
                fb /= 2
        return _tidy((a + b) / 2)
    x = _num(args[1], "solve()'s guess")
    for _ in range(100):
        fx = f(x)
        if fx == 0:
            return _tidy(x)
        slope = _slope(interp, fn, x, node, "solve()")
        if slope == 0 or not math.isfinite(slope):
            x += 1e-3 * (1 + abs(x))               # flat here: step off and try again
            continue
        step = fx / slope
        x -= step
        if not math.isfinite(x):
            break
        if abs(step) <= 1e-14 * (1 + abs(x)):
            if abs(f(x)) <= 1e-9 * (1 + abs(fx) + abs(slope)):
                return _tidy(x)
            break
    raise DSLRuntimeError(f"solve(): found no x near {format_number(_num(args[1]))} where f(x) = 0. "
                          "Try another guess, or solve(f, a, b) with f(a) and f(b) of opposite signs",
                          error_type="ValueError")


def _series(interp, args, node, name, start, combine):
    fn = _callable(args[0], f"{name}()'s first value")
    a, b = _int(args[1], f"{name}()'s from"), _int(args[2], f"{name}()'s to")
    if b - a + 1 > 1_000_000:
        raise DSLRuntimeError(f"{name}() adds up to 1,000,000 terms", error_type="ValueError")
    total = start
    for k in range(a, b + 1):
        term = interp.call(fn, [k], node)
        if isinstance(term, bool) or not (isinstance(term, (int, float)) or N.is_special(term)):
            raise DSLRuntimeError(f"{name}() needs f to give a number; f({k}) gave {type_name(term)}",
                                  error_type="TypeError")
        total = interp.binary_op(node, combine, total, term)
    return _tidy(total) if isinstance(total, float) else total


@builtin("sigma", 3, 3, "calculus")
def b_sigma(interp, args, node):
    """sigma(f, from, to) -- Σ: f(from) + ... + f(to), for every whole k from `from` to `to`: sigma((k) ==> k ** 2, 1, 4) is 30."""
    return _series(interp, args, node, "sigma", 0, "+")


@builtin("product", 3, 3, "calculus")
def b_product(interp, args, node):
    """product(f, from, to) -- Π: f(from) × ... × f(to), for every whole k: product((k) ==> k, 1, 5) is 120."""
    return _series(interp, args, node, "product", 1, "*")
