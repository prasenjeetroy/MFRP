"""trig.solve and calc.solve -- equations algebra.solve can't do.

algebra.solve works with polynomials and answers exactly.  These two take any
equation built from numbers, letters and maths functions:

  trig.solve("2sin(x) = 1")          every solution in one turn, 0 <= x < 2π:
                                     [π/6, 5π/6] (they print as 0.523599, 2.617994)
  calc.solve("exp(x) = 5")           every real solution from -100 to 100
  calc.solve("y' = y", 0, 1)         a differential equation: the function y
                                     with y(0) = 1, so y(1) is 2.718282

A polynomial equation goes to algebra.solve, so its answers stay exact.  The
rest is numerical: the left side minus the right side is sampled along the
range, every change of sign is narrowed down by bisection, and every place
where it only touches zero (sin(x) = 1) is found as a minimum.  An answer that
is a simple fraction of π is kept as one: inline shows π/6.
"""

from __future__ import annotations

import math
import re

from . import ast as A
from .builtins import builtin
from .errors import DSLLimitError, DSLRuntimeError

TRIG = {"sin", "cos", "tan", "sec", "csc", "cot", "asin", "acos", "atan", "atan2"}
CONSTANTS = {"pi", "e", "inf", "tau"}
TURN = 2 * math.pi


def _fail(message, kind="ValueError"):
    raise DSLRuntimeError(message, error_type=kind)


# ---------------------------------------------------------------- equations
def _sides(target, who):
    """The two sides of an equation, as syntax trees."""
    from . import typeset as T
    from .symbolic import Equation
    if isinstance(target, Equation):
        nodes = [T._resolve(n, set()) for n in target.nodes()]
        if len(nodes) != 2:
            _fail(f"{who} solves an eqtn with one '=' (this one has {len(nodes) - 1})")
        return nodes, None
    if not isinstance(target, str):
        from .interpreter import type_name
        _fail(f'{who}\'s equation is text, like "sin(x) = 0.5", or an eqtn, not a {type_name(target)}', "TypeError")
    parts = [p for p in re.split(r"(?<![<>!=])=(?!=)", target)]
    if len(parts) > 2:
        _fail(f"An equation has one '=', and {target!r} has {len(parts) - 1}", "SyntaxError")
    if any(not p.strip() for p in parts):
        _fail(f"{target!r} needs something on both sides of '='", "SyntaxError")
    try:
        nodes = [T.math_node(p) for p in parts]
    except Exception:
        _fail(f"{who} can't read {target!r}: write maths like \"2sin(x) + x**2 = 1\"", "SyntaxError")
    if len(nodes) == 1:
        nodes.append(A.Number(0))               # no = means "= 0"
    return nodes, target


def _walk(node):
    yield node
    for value in vars(node).values():
        if isinstance(value, A.Node):
            yield from _walk(value)
        elif isinstance(value, list):
            for item in value:
                if isinstance(item, A.Node):
                    yield from _walk(item)


def _calls(nodes):
    return {n.callee.id for node in nodes for n in _walk(node)
            if isinstance(n, A.Call) and isinstance(n.callee, A.Name)}


def _letters(nodes, interp):
    """The letters in the equation that have no number in the program."""
    callees = {id(n.callee) for node in nodes for n in _walk(node) if isinstance(n, A.Call)}
    found = []
    for node in nodes:
        for n in _walk(node):
            if isinstance(n, A.Name) and id(n) not in callees and n.id not in CONSTANTS \
                    and not isinstance(_known(interp, n.id), (int, float)) and n.id not in found:
                found.append(n.id)
    return found


def _known(interp, name):
    env = getattr(interp, "call_env", None) or interp.globals
    scope = env.lookup(name)
    value = scope.vars.get(name) if scope else None
    return None if isinstance(value, bool) else value


# ---------------------------------------------------------------- compiling
def _compile(node, interp, names):
    """node as a Python function of a dict {letter: number}: quick enough to
    be called thousands of times while searching."""
    if isinstance(node, A.Number):
        c = node.value
        return lambda v: c
    if isinstance(node, A.Hold):
        c = node.value
        return lambda v: c
    if isinstance(node, A.Named):
        return _compile(node.node, interp, names)
    if isinstance(node, A.Name):
        if node.id in names:
            key = node.id
            return lambda v: v[key]
        value = _known(interp, node.id)
        if isinstance(value, (int, float)):
            return lambda v: value
        _fail(f"The equation has the letter {node.id}: say which letter to solve for, "
              "or give the others a value first")
    if isinstance(node, A.Unary) and node.op in ("-", "+"):
        inner = _compile(node.operand, interp, names)
        return (lambda v: -inner(v)) if node.op == "-" else inner
    if isinstance(node, A.Binary) and node.op in ("+", "-", "*", "/", "**", "%"):
        a, b = _compile(node.left, interp, names), _compile(node.right, interp, names)
        return {"+": lambda v: a(v) + b(v), "-": lambda v: a(v) - b(v), "*": lambda v: a(v) * b(v),
                "/": lambda v: a(v) / b(v), "**": lambda v: a(v) ** b(v), "%": lambda v: a(v) % b(v)}[node.op]
    if isinstance(node, A.Call) and isinstance(node.callee, A.Name):
        fn = _known(interp, node.callee.id)
        if fn is None or not callable(getattr(fn, "fn", None)) and type(fn).__name__ != "Function":
            _fail(f"The equation calls {node.callee.id}(...), which isn't a function")
        args = [_compile(arg, interp, names) for arg in node.args]
        return lambda v: interp.call(fn, [arg(v) for arg in args], node)
    _fail("trig.solve and calc.solve work with numbers, letters, + - * / ** and maths functions")


def _real(f):
    """f, but None where it has no real value (log(-1), 1/0, a complex answer)."""
    def g(v):
        try:
            y = f(v)
        except DSLLimitError:
            raise
        except (DSLRuntimeError, ArithmeticError, ValueError, TypeError):
            return None
        if isinstance(y, complex):
            if abs(y.imag) > 1e-12 * max(1.0, abs(y.real)):
                return None
            y = y.real
        if isinstance(y, bool) or not isinstance(y, (int, float)) or not math.isfinite(y):
            return None
        return float(y)
    return g


# ---------------------------------------------------------------- roots
def _bisect(f, a, b, fa):
    for _ in range(200):
        m = (a + b) / 2
        if m in (a, b):
            break
        fm = f(m)
        if fm is None:
            return None
        if fm == 0:
            return m
        if (fa < 0) == (fm < 0):
            a, fa = m, fm
        else:
            b = m
    return (a + b) / 2


def _touch(f, a, b):
    """The x in [a, b] where |f| is smallest (golden section)."""
    g = (math.sqrt(5) - 1) / 2
    c, d = b - g * (b - a), a + g * (b - a)
    for _ in range(120):
        fc, fd = f(c), f(d)
        if fc is None or fd is None:
            return None
        if abs(fc) < abs(fd):
            b, d = d, c
            c = b - g * (b - a)
        else:
            a, c = c, d
            d = a + g * (b - a)
    return (a + b) / 2


def _roots(f, low, high, samples):
    xs = [low + (high - low) * i / samples for i in range(samples + 1)]
    ys = [f(x) for x in xs]

    def close(x, near):                        # 0 there, judged by the size of f close by
        y = None if x is None else f(x)
        return y is not None and abs(y) <= 1e-9 * max(1.0, near)
    found = []
    for i in range(samples):
        y0, y1 = ys[i], ys[i + 1]
        if y0 is None or y1 is None:
            continue
        if y0 == 0:
            found.append(xs[i])
        elif (y0 < 0) != (y1 < 0) and y1 != 0:
            r = _bisect(f, xs[i], xs[i + 1], y0)
            if close(r, min(abs(y0), abs(y1))):   # a jump across 0 (tan at π/2) is not a solution
                found.append(r)
    if ys[-1] == 0:
        found.append(xs[-1])
    for i in range(1, samples):                # sin(x) = 1: touches 0 without crossing
        y_, y, y2 = ys[i - 1], ys[i], ys[i + 1]
        if None in (y_, y, y2) or y == 0 or (y_ < 0) != (y < 0) or (y < 0) != (y2 < 0):
            continue
        if abs(y) <= abs(y_) and abs(y) <= abs(y2):
            r = _touch(f, xs[i - 1], xs[i + 1])
            if close(r, 1e-3 * min(abs(y_), abs(y2))):
                found.append(r)
    found.sort()
    out = []
    for r in found:
        if not out or abs(r - out[-1]) > 1e-6 * max(1.0, abs(r)):
            out.append(r)
    return out


def _pi_node(p, q):
    top = A.Name("pi") if abs(p) == 1 else A.Binary("*", A.Number(abs(p)), A.Name("pi"))
    node = top if q == 1 else A.Binary("/", top, A.Number(q))
    return A.Unary("-", node) if p < 0 else node


def _tidy(r, with_pi):
    """A nice number: a whole number, or k·π/n for small n (kept as π/6 for inline)."""
    from .symbolic import Held
    if abs(r - round(r)) < 1e-7:
        return int(round(r))
    if with_pi:
        for q in (1, 2, 3, 4, 6, 8, 12):
            p = round(r * q / math.pi)
            if p and abs(r - p * math.pi / q) < 1e-7:
                from math import gcd
                g = gcd(p, q)
                return Held(p * math.pi / q, _pi_node(p // g, q // g))
    return float(f"{r:.12g}")


def _range(value, who):
    if not (isinstance(value, (list, tuple)) and len(value) == 2
            and all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in value)):
        _fail(f"{who}'s range is a list of two numbers, like [0, 10]", "TypeError")
    low, high = float(value[0]), float(value[1])
    if not low < high:
        _fail(f"{who}'s range goes from the smaller number to the bigger one: [{value[1]}, {value[0]}] "
              f"should be [{value[0]}, {value[1]}]" if low > high else f"{who}'s range is empty")
    if high - low > 1e6:
        _fail(f"{who} searches a range up to 1,000,000 wide")
    return low, high


def _solve(interp, target, variable, span, who, default_span):
    from .algebra import _solve as algebra_solve, _constants
    from .symbolic import Solutions
    nodes, text = _sides(target, who)
    calls = _calls(nodes)
    letters = _letters(nodes, interp)
    if variable is not None:
        if not isinstance(variable, str):
            _fail(f"{who}'s variable is a letter in quotes, like \"x\"", "TypeError")
        if variable not in letters:
            _fail(f"The equation has no {variable} in it" + (f" (it has {', '.join(letters)})" if letters else ""))
    else:
        if len(letters) != 1:
            _fail(f"{who} solves for one letter; this equation has " + (", ".join(letters) or "none")
                  + (". Say which: " + who + "(equation, \"" + letters[0] + "\")" if letters else ""))
        variable = letters[0]
    if not calls and span is None:
        try:                                    # a polynomial: algebra.solve, exactly
            roots = algebra_solve(target, variable if len(letters) > 1 else None, lambda line: None,
                                  _constants(interp))
            return Solutions(roots, variable) if isinstance(roots, list) else roots
        except DSLRuntimeError:
            pass                                # 1/x + x = 3, x**0.5 = 2 ...: numerically
    others = [n for n in letters if n != variable]
    if others:
        _fail(f"Give {', '.join(others)} a value first: {who} works the answer out as a number")
    left, right = (_real(_compile(n, interp, {variable})) for n in nodes)

    def f(x):
        a, b = left({variable: x}), right({variable: x})
        return None if a is None or b is None else a - b
    low, high = span if span is not None else default_span(calls)
    samples = min(40000, max(4000, int((high - low) * 200)))
    roots = _roots(f, low, high, samples)
    if span is None and default_span(calls) == (0.0, TURN):
        roots = [r for r in roots if r < TURN - 1e-9]       # one turn: 0 <= x < 2π
    return Solutions([_tidy(r, with_pi=bool(calls & TRIG)) for r in roots], variable)


def _optional(args, start):
    variable = span = None
    for value in args[start:]:
        if isinstance(value, str) and variable is None:
            variable = value
        elif isinstance(value, (list, tuple)) and span is None:
            span = value
        else:
            _fail('After the equation come the letter to solve for ("x") and a range ([0, 10]), both optional',
                  "TypeError")
    return variable, span


@builtin("trig.solve", 1, 3, "trig")
def b_trig_solve(interp, args, node):
    """trig.solve(equation, variable?, range?) -- solve an equation with sin, cos, tan (and algebra too): every solution in one turn, 0 <= x < 2π, unless you give a range. trig.solve("2sin(x) = 1") is [π/6, 5π/6]: they print as 0.523599 and 2.617994, and inline shows π/6. trig.solve("sin(x) = cos(x)", [0, 10]) searches 0 to 10. An eqtn works too: trig.solve(eqtn tan(x) = 1). A polynomial goes to algebra.solve."""
    variable, span = _optional(args, 1)
    span = None if span is None else _range(span, "trig.solve")
    return _solve(interp, args[0], variable, span, "trig.solve", lambda calls: (0.0, TURN))


# ---------------------------------------------------------------- differential equations
_DERIVATIVE = re.compile(r"\b([A-Za-z])('+)|\bd(\d?)([A-Za-z])\s*/\s*d([A-Za-z])(\d?)\b")


def _is_differential(target):
    return isinstance(target, str) and bool(_DERIVATIVE.search(target))


def _ode(interp, text, x0, start):
    found = list(_DERIVATIVE.finditer(text))
    names, order, independent = set(), 0, None
    for m in found:
        if m.group(1):
            names.add(m.group(1))
            order = max(order, len(m.group(2)))
        else:
            names.add(m.group(4))
            order = max(order, int(m.group(3) or 1))
            independent = m.group(5)
    if len(names) != 1:
        _fail("calc.solve solves a differential equation for one function, like y' = x + y")
    y = names.pop()
    if order > 4:
        _fail("calc.solve solves differential equations up to the 4th derivative (y'''')")

    def rename(m):
        k = len(m.group(2)) if m.group(1) else int(m.group(3) or 1)
        return f" __d{k} "
    source = _DERIVATIVE.sub(rename, text)
    nodes, _ = _sides(source, "calc.solve")
    if independent is None:
        letters = [n for n in _letters(nodes, interp) if n != y and not n.startswith("__d")]
        if len(letters) > 1:
            _fail(f"The equation has {', '.join(letters)} besides {y}: give them values first, "
                  "or write the derivative as dy/dx to say which letter it is by")
        independent = letters[0] if letters else ("t" if y == "x" else "x")
    slots = {independent, y} | {f"__d{k}" for k in range(1, order + 1)}
    left, right = (_compile(n, interp, slots) for n in nodes)
    if isinstance(x0, bool) or not isinstance(x0, (int, float)):
        _fail(f"calc.solve's start is the {independent} where the values are known, like 0", "TypeError")
    start = list(start) if isinstance(start, (list, tuple)) else [start]
    if len(start) != order or any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in start):
        want = {1: f"{y}({x0})", 2: f"[{y}({x0}), {y}'({x0})]"}.get(order, f"{order} numbers: {y}, {y}', ...")
        _fail(f"This equation has {y}" + "'" * order + f", so calc.solve needs {want}", "TypeError")

    def highest(x, state):
        """The highest derivative, from the equation, where the rest is known."""
        v = {independent: x, y: state[0]}
        for k in range(1, order):
            v[f"__d{k}"] = state[k]
        top = f"__d{order}"

        def g(d):
            v[top] = d
            return left(v) - right(v)
        g0 = g(0.0)
        probe = max(1.0, abs(g0)) if math.isfinite(g0) else 1.0
        g1 = g(probe)
        if not (math.isfinite(g0) and math.isfinite(g1)) or not all(math.isfinite(s) for s in state):
            _fail(f"{y} grows without limit near {independent} = {x:.6g}")
        if g1 == g0:
            if max(abs(s) for s in state) > 1e12:
                _fail(f"{y} grows without limit near {independent} = {x:.6g}")
            _fail(f"calc.solve can't find {y}" + "'" * order + f" from the equation at {independent} = {x:.6g}")
        d = -g0 * probe / (g1 - g0)             # exact when the equation is linear in it
        for _ in range(8):                      # a few secant steps otherwise
            gd = g(d)
            if abs(gd) < 1e-12:
                break
            h = 1e-6 * max(1.0, abs(d))
            slope = (g(d + h) - gd) / h
            if slope == 0:
                break
            d -= gd / slope
        return d

    def deriv(x, state):
        return state[1:] + [highest(x, state)]

    def rk4(x, state, h):
        k1 = deriv(x, state)
        k2 = deriv(x + h / 2, [s + h / 2 * k for s, k in zip(state, k1)])
        k3 = deriv(x + h / 2, [s + h / 2 * k for s, k in zip(state, k2)])
        k4 = deriv(x + h, [s + h * k for s, k in zip(state, k3)])
        return [s + h / 6 * (a + 2 * b + 2 * c + d) for s, a, b, c, d in zip(state, k1, k2, k3, k4)]

    step = 0.01
    tracks = {1: [(float(x0), [float(v) for v in start])], -1: [(float(x0), [float(v) for v in start])]}

    def value(x):
        direction = 1 if x >= x0 else -1
        track = tracks[direction]
        far = int(abs(x - x0) / step)
        if far > 200_000:
            _fail(f"{y} is worked out step by step from {independent} = {x0}; {x:.6g} is too far away")
        try:
            while len(track) <= far:
                px, ps = track[-1]
                ns = rk4(px, ps, direction * step)
                if not all(math.isfinite(s) for s in ns):
                    _fail(f"{y} grows without limit near {independent} = {px:.6g}")
                track.append((px + direction * step, ns))
        except (ArithmeticError, ValueError, TypeError):
            _fail(f"{y} has no value near {independent} = {track[-1][0]:.6g}")
        px, ps = track[far]
        rest = x - px
        return (rk4(px, ps, rest) if rest else ps)[0]

    def call(interp_, args, node_):
        x = args[0]
        if isinstance(x, bool) or not isinstance(x, (int, float)):
            from .interpreter import type_name
            _fail(f"{y}({independent}) takes a number, not a {type_name(x)}", "TypeError")
        out = value(float(x))
        return int(round(out)) if abs(out - round(out)) < 1e-9 else out

    from .interpreter import Builtin
    return Builtin(y, call, f"{y}({independent}): the solution of {text.strip()}", 1, 1, "calculus")


@builtin("calc.solve", 1, 3, "calculus")
def b_calc_solve(interp, args, node):
    """calc.solve(equation, ...) -- solve any equation: algebra, trigonometry, exp, log, sqrt, and differential equations. calc.solve("exp(x) = 5") is [1.609438]: every real solution from -100 to 100 (or in a range you give, calc.solve(eq, "x", [0, 10])). An equation with only sin, cos, tan searches one turn, 0 to 2π, like trig.solve. A differential equation gives back the function: y = calc.solve("y' = y", 0, 1) is the y with y(0) = 1, so y(1) is 2.718282. For y'' give two starting values: calc.solve("y'' = -y", 0, [0, 1]) is sin. dy/dx works too."""
    target = args[0]
    if _is_differential(target):
        if len(args) != 3:
            _fail('A differential equation needs where it starts and the values there: '
                  'calc.solve("y\' = y", 0, 1) is the y with y(0) = 1', "TypeError")
        return _ode(interp, target, args[1], args[2])
    variable, span = _optional(args, 1)
    span = None if span is None else _range(span, "calc.solve")
    only_trig = lambda calls: (0.0, TURN) if calls and calls <= TRIG else (-100.0, 100.0)
    return _solve(interp, target, variable, span, "calc.solve", only_trig)
