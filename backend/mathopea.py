"""Mathopea (a BDAI studio): number tools and a safe function plotter."""

import ast
import math
import operator

from harmonic_numbers import harmonic_sequence

MAX_EXPR_LENGTH = 200


class MathError(ValueError):
    """Raised for bad input to a math tool."""


# --------------------------------------------------------------- number explorer

def prime_factors(n: int) -> list:
    factors, d = [], 2
    while d * d <= n:
        while n % d == 0:
            factors.append(d)
            n //= d
        d += 1 if d == 2 else 2
    if n > 1:
        factors.append(n)
    return factors


def divisors(n: int) -> list:
    small, large = [], []
    d = 1
    while d * d <= n:
        if n % d == 0:
            small.append(d)
            if d != n // d:
                large.append(n // d)
        d += 1
    return small + large[::-1]


def collatz_steps(n: int) -> int:
    steps = 0
    while n != 1:
        n = n // 2 if n % 2 == 0 else 3 * n + 1
        steps += 1
    return steps


def explore_number(n: int) -> dict:
    if not 1 <= n <= 10**12:
        raise MathError("Pick a whole number from 1 to 1,000,000,000,000")
    factors = prime_factors(n)
    divs = divisors(n)
    root = math.isqrt(n)
    return {
        "n": n,
        "is_prime": len(factors) == 1,
        "prime_factors": factors,
        "divisors": divs[:200],  # a number can have thousands; show the first 200
        "divisor_count": len(divs),
        "is_perfect": sum(divs) - n == n,
        "is_square": root * root == n,
        "digit_sum": sum(int(c) for c in str(n)),
        "binary": bin(n)[2:],
        "hex": hex(n)[2:].upper(),
        "roman": to_roman(n) if n < 4000 else None,
        "collatz_steps": collatz_steps(n),
    }


def to_roman(n: int) -> str:
    table = [(1000, "M"), (900, "CM"), (500, "D"), (400, "CD"), (100, "C"),
             (90, "XC"), (50, "L"), (40, "XL"), (10, "X"), (9, "IX"),
             (5, "V"), (4, "IV"), (1, "I")]
    out = []
    for value, letters in table:
        count, n = divmod(n, value)
        out.append(letters * count)
    return "".join(out)


# --------------------------------------------------------------- sequences

def primes_up_to(limit: int) -> list:
    if not 2 <= limit <= 200_000:
        raise MathError("Limit must be between 2 and 200,000")
    sieve = bytearray([1]) * (limit + 1)
    sieve[0:2] = b"\x00\x00"
    for i in range(2, math.isqrt(limit) + 1):
        if sieve[i]:
            sieve[i * i::i] = bytearray(len(range(i * i, limit + 1, i)))
    return [i for i, is_p in enumerate(sieve) if is_p]


def fibonacci(count: int) -> list:
    if not 1 <= count <= 500:
        raise MathError("Count must be between 1 and 500")
    a, b, out = 0, 1, []
    for _ in range(count):
        out.append(str(a))  # strings: JavaScript numbers lose precision past 2^53
        a, b = b, a + b
    return out


def harmonic(n: int) -> dict:
    if not 1 <= n <= 2000:
        raise MathError("n must be between 1 and 2000")
    sequence, exact = [], None
    for k, exact in harmonic_sequence(n):
        sequence.append({"k": k, "value": float(exact)})
    return {
        "n": n,
        "numerator": str(exact.numerator),
        "denominator": str(exact.denominator),
        "decimal": float(exact),
        "approximation": math.log(n) + 0.5772156649015329,
        "sequence": sequence,
    }


# --------------------------------------------------------------- safe expressions
#
# User formulas such as "sin(x) * x^2" are parsed into a syntax tree and
# evaluated by hand. Only numbers, x, the constants and functions listed
# below, and arithmetic are allowed, so a formula cannot run any other code.

FUNCTIONS = {
    "sin": math.sin, "cos": math.cos, "tan": math.tan,
    "asin": math.asin, "acos": math.acos, "atan": math.atan,
    "sinh": math.sinh, "cosh": math.cosh, "tanh": math.tanh,
    "exp": math.exp, "log": math.log, "ln": math.log, "log10": math.log10,
    "log2": math.log2, "sqrt": math.sqrt, "abs": abs,
    "floor": math.floor, "ceil": math.ceil,
}
CONSTANTS = {"pi": math.pi, "e": math.e, "tau": math.tau}
BINARY_OPS = {
    ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
    ast.Div: operator.truediv, ast.Pow: operator.pow, ast.Mod: operator.mod,
}
UNARY_OPS = {ast.USub: operator.neg, ast.UAdd: operator.pos}


def compile_expression(text: str):
    """Check a formula and return a function f(x) -> float."""
    text = (text or "").strip()
    if not text:
        raise MathError("Type a formula, for example sin(x) * x")
    if len(text) > MAX_EXPR_LENGTH:
        raise MathError(f"Formula is too long ({MAX_EXPR_LENGTH} characters max)")
    try:
        tree = ast.parse(text.replace("^", "**"), mode="eval")
    except SyntaxError:
        raise MathError("That formula has a syntax error") from None

    def check(node):
        if isinstance(node, ast.Expression):
            check(node.body)
        elif isinstance(node, ast.Constant):
            if isinstance(node.value, bool) or not isinstance(node.value, (int, float)):
                raise MathError("Only numbers are allowed as values")
        elif isinstance(node, ast.Name):
            if node.id != "x" and node.id not in CONSTANTS:
                raise MathError(f"Unknown name '{node.id}'. Use x, pi, e or tau")
        elif isinstance(node, ast.BinOp):
            if type(node.op) not in BINARY_OPS:
                raise MathError("Only + - * / ^ % are allowed")
            check(node.left)
            check(node.right)
        elif isinstance(node, ast.UnaryOp):
            if type(node.op) not in UNARY_OPS:
                raise MathError("Only + and - signs are allowed")
            check(node.operand)
        elif isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name) or node.func.id not in FUNCTIONS:
                raise MathError(
                    f"Unknown function. Available: {', '.join(sorted(FUNCTIONS))}")
            if len(node.args) != 1 or node.keywords:
                raise MathError(f"{node.func.id}() takes exactly one value")
            check(node.args[0])
        else:
            raise MathError("That formula uses something that is not allowed")

    check(tree)

    def evaluate(node, x):
        if isinstance(node, ast.Expression):
            return evaluate(node.body, x)
        if isinstance(node, ast.Constant):
            return float(node.value)  # floats overflow cleanly instead of hanging
        if isinstance(node, ast.Name):
            return x if node.id == "x" else CONSTANTS[node.id]
        if isinstance(node, ast.BinOp):
            return BINARY_OPS[type(node.op)](evaluate(node.left, x), evaluate(node.right, x))
        if isinstance(node, ast.UnaryOp):
            return UNARY_OPS[type(node.op)](evaluate(node.operand, x))
        return float(FUNCTIONS[node.func.id](evaluate(node.args[0], x)))

    def f(x: float):
        try:
            y = evaluate(tree, float(x))
        except (ArithmeticError, ValueError):
            return None  # e.g. 1/0, log(-1), sqrt(-1), overflow
        if isinstance(y, complex) or math.isnan(y) or math.isinf(y):
            return None  # e.g. (-8)^0.5 gives a complex number
        return y

    return f


def analyse_function(expr: str, xmin: float, xmax: float, points: int = 400) -> dict:
    """Sample f(x) on [xmin, xmax] and find roots, extremes and the area."""
    try:
        xmin, xmax, points = float(xmin), float(xmax), int(points)
    except (TypeError, ValueError):
        raise MathError("x range and points must be numbers") from None
    if not (math.isfinite(xmin) and math.isfinite(xmax)) or xmin >= xmax:
        raise MathError("x min must be smaller than x max")
    if xmax - xmin > 1e6:
        raise MathError("The x range is too wide (1,000,000 max)")
    points = max(10, min(points, 2000))

    f = compile_expression(expr)
    step = (xmax - xmin) / (points - 1)
    xs = [xmin + i * step for i in range(points)]
    ys = [f(x) for x in xs]

    # Roots: look for a sign change between neighbours, then refine by bisection.
    roots = []
    for i in range(points - 1):
        y0, y1 = ys[i], ys[i + 1]
        if y0 is None or y1 is None:
            continue
        if y0 == 0:
            roots.append(xs[i])
        elif y0 * y1 < 0 and abs(y1 - y0) < 1e6:  # skip jumps like tan(x) at pi/2
            lo, hi = xs[i], xs[i + 1]
            for _ in range(60):
                mid = (lo + hi) / 2
                fm = f(mid)
                if fm is None:
                    break
                if (fm < 0) == (y0 < 0):
                    lo = mid
                else:
                    hi = mid
            roots.append((lo + hi) / 2)
    if ys[-1] == 0:
        roots.append(xs[-1])

    valid = [(x, y) for x, y in zip(xs, ys) if y is not None]
    # Area: trapezoid rule over the parts where f is defined.
    area = sum((ys[i] + ys[i + 1]) / 2 * step for i in range(points - 1)
               if ys[i] is not None and ys[i + 1] is not None)

    return {
        "expr": expr,
        "xs": xs,
        "ys": ys,
        "roots": [round(r, 10) for r in roots[:50]],
        "min": min(valid, key=lambda p: p[1]) if valid else None,
        "max": max(valid, key=lambda p: p[1]) if valid else None,
        "area": area if valid else None,
        "undefined_points": points - len(valid),
    }
