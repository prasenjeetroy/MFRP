"""
bdai.dsl.builtins -- The standard library of BDAI Script.

Every built-in is a Python function with the signature

        fn(interp, args, node) -> value

and is registered with a name, docstring, argument count and category.
The web IDE reads this registry to show autocomplete-style help, and
`help()` inside a script prints it.

Higher-order functions (map, filter, reduce, sort with a key) must call
back INTO the script -- that's what `interp.call(fn, args, node)` does.
"""

from __future__ import annotations

import math
import random
import time

from .datatypes import DSLDict, DSLSet, JSONValue, Matrix, check_key, from_json, items_of, method_docs, to_json
from .errors import ERROR_TYPES, DSLLimitError, DSLRuntimeError, RaisedError
from .interpreter import (SELF_STR, Builtin, Function, Instance, NumberText, convert_input, format_number, to_str,
                          truthy, type_name)
from . import ast as A
from . import numbers as N
from .lexer import NUMBER_NAMES

_REGISTRY: list[tuple] = []


def builtin(name: str, min_args: int = 0, max_args: int | None = None, category: str = "core"):
    """Decorator that records a function as a DSL built-in.

    This is the same pattern Flask uses for @app.route(...):
    a decorator that *registers* the function and returns it unchanged.
    """
    def decorator(fn):
        _REGISTRY.append((name, fn, (fn.__doc__ or "").strip(), min_args, max_args, category))
        return fn
    return decorator


def install(interp):
    """Copy every registered built-in (and constant) into a fresh interpreter."""
    from . import algebra, mathlib, ml_builtins, numsolve  # noqa: F401  -- importing registers their functions
    from .interpreter import Module
    modules: dict[str, dict] = {}
    for name, fn, doc, lo, hi, cat in _REGISTRY:
        if "." in name:                        # requests.get lives in the requests module
            module, member = name.split(".", 1)
            modules.setdefault(module, {})[member] = Builtin(name, fn, doc, lo, hi, cat)
        else:
            interp.define_builtin(name, fn, doc, lo, hi, cat)
    for module, members in modules.items():
        interp.globals.define(module, Module(module, members))
    interp.globals.define("pi", math.pi)
    interp.globals.define("e", math.e)
    interp.globals.define("inf", math.inf)       # for integral(f, 0, inf), limit(f, inf)
    interp._rng = random.Random()                # a new run, new numbers; seed(n) repeats them


def catalog() -> list[dict]:
    """Documentation of all built-ins and methods (for the IDE side panel)."""
    from . import algebra, mathlib, ml_builtins, numsolve  # noqa: F401
    return ([{"name": n, "doc": d, "category": c} for n, _, d, _, _, c in _REGISTRY]
            + method_docs())


# -- argument helpers ---------------------------------------------------------

def _num(value, what="argument"):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise DSLRuntimeError(f"{what} must be a number, got {type_name(value)}")
    return value


def _int(value, what="argument"):
    v = _num(value, what)
    if isinstance(v, float):
        if not v.is_integer():
            raise DSLRuntimeError(f"{what} must be a whole number, got {format_number(v)}")
        v = int(v)
    return v


def _list(value, what="argument"):
    if not isinstance(value, list):
        raise DSLRuntimeError(f"{what} must be a list, got {type_name(value)}")
    return value


def _str(value, what="argument"):
    if not isinstance(value, str):
        raise DSLRuntimeError(f"{what} must be a string, got {type_name(value)}")
    return str.__str__(value)        # a non-quoted key (for algo in keys(settings)) is its text


def _callable(value, what="argument"):
    if not isinstance(value, (Function, Builtin)):
        raise DSLRuntimeError(f"{what} must be a function, got {type_name(value)}")
    return value


def _numbers(values, what="list"):
    if isinstance(values, DSLSet):
        values = values.values()
    return [_num(v, f"every item of the {what}") for v in _list(values, what)]


# ---------------------------------------------------------------------------
# Output & introspection
# ---------------------------------------------------------------------------

@builtin("print", category="io")
def b_print(interp, args, node):
    """print(a, b, ...) -- show values separated by spaces. A value made with inline is shown as maths: print("Area:", inline pi * r ** 2)."""
    if any(getattr(a, "dsl_type", None) == "math" for a in args):
        interp.print_math(args)
        return
    interp.print(" ".join(to_str(a) for a in args))


@builtin("self_str", 0, 0, "core")
def b_self_str(interp, args, node):
    """self_str -- the name it is stored under, as a string: hello = self_str makes hello the string "hello". It works for a variable (let and const too), a field (self.title = self_str is "title", and title = self_str inside an interface), a dict entry ({colour: self_str} is {colour: "colour"}, d["size"] = self_str is "size"). self_str() is the same."""
    return SELF_STR


@builtin("reset", 0, 0, "core")
def b_reset(interp, args, node):
    """reset() -- forget everything stored with store { } and store -> { }, then go on with the code after it. The values stay as they are for this run; the next run starts afresh. remove does the same, and remove a, b forgets only those names."""
    interp.remove_stored()


@builtin("stored", 0, 1, "core")
def b_stored(interp, args, node):
    """stored() -- what is stored: a dict of each stored name and where it is kept, "page" (store { }, once Name { }: until the page is refreshed) or "forever" (store -> { }, once Name -> { }), e.g. {data: "page", visits: "forever"}. stored("page") or stored("forever") gives just the names kept there, as a list."""
    from .datatypes import Key
    if args:
        where = args[0]
        if where not in ("page", "forever"):
            raise DSLRuntimeError(f'stored() takes "page" or "forever", not {to_str(where, True)}')
        return list(interp.stored[where])
    out = DSLDict()
    for where in ("page", "forever"):
        for name in interp.stored[where]:
            out[Key(name)] = where
    return out


@builtin("inline_var", 0, 1, "core")
def b_inline_var(interp, args, node):
    """inline_var -- a maths symbol with no value: x = inline_var makes x the symbol x, so r = 3 * x is the formula 3x, sqrt(x) is √x, and inline @{r} shows it. n in terms(x) multiplies a formula out. inline_var("theta") names one without assigning it."""
    from . import symbolic as S
    if not args:
        return S.UNNAMED
    if not isinstance(args[0], str) or not args[0].isidentifier():
        raise DSLRuntimeError("inline_var's name is a name in quotes: inline_var(\"theta\")", error_type="TypeError")
    return S.Symbolic.symbol(args[0])


@builtin("inline_const", 0, 1, "core")
def b_inline_const(interp, args, node):
    """inline_const -- a maths constant: c = inline_const makes c a symbol that stands for a fixed number you don't know. Formulas use it like inline_var, n in terms(x) lets it stay, and algebra.solve treats it as a constant, giving the answer in terms of it: algebra.solve("3x + c = 6") is ["-c/3 + 2"]."""
    from . import symbolic as S
    if not args:
        return S.UNNAMED_CONST
    if not isinstance(args[0], str) or not args[0].isidentifier():
        raise DSLRuntimeError("inline_const's name is a name in quotes: inline_const(\"k\")", error_type="TypeError")
    return S.Symbolic.symbol(args[0], const=True)


@builtin("terms", 1, None, "core")
def b_terms(interp, args, node):
    """terms(x, ...) -- with in: n in terms(x) writes the formula n using only the symbol x (made with x = inline_var), multiplied out with like terms collected: 3 * (3 * x) + 4 * x ** 2 in terms(x) is 4x² + 9x. If n has another symbol in it, that is a TermError: n in terms(x) *{{if TermError print("not in x")}}*."""
    from . import symbolic as S
    names = []
    for a in args:
        if isinstance(a, S.Symbolic) and isinstance(a.node, A.Name):
            names.append(a.node.id)
        elif isinstance(a, str) and a.isidentifier():
            names.append(a)
        else:
            raise DSLRuntimeError("terms() takes maths symbols, made with x = inline_var: terms(x)",
                                  error_type="TypeError")
    return S.Terms(names)


@builtin("warn", category="io")
def b_warn(interp, args, node):
    """warn(a, b, ...) -- show a warning in the console, in yellow, and carry on: warn("Low on memory")."""
    interp.print(" ".join(to_str(a) for a in args), level="warn")


@builtin("err", 1, 3, "io")
def b_err(interp, args, node):
    """err(message, type?) -- raise an error: the script stops and the console shows the message in red, e.g. if b == 0 { err("Cannot divide by zero") }. try { } except { } or *{{if Error ...}}* can catch it. The type is "Error" unless you give one: err("Not a list", "ValueError"). err(true, message) shows the message in red but does NOT stop: the script carries on (err(false, message) stops, like err(message))."""
    keep_going = False
    if isinstance(args[0], bool):              # err(true, "...") / err(false, "...")
        keep_going, args = args[0], args[1:]
        if not args:
            raise DSLRuntimeError("err(true, message) needs a message after true", error_type="TypeError")
    elif len(args) > 2:
        raise DSLRuntimeError("err() takes a message and an error type; to carry on after it, "
                              "write err(true, message)", error_type="TypeError")
    kind = "Error"
    if len(args) == 2:
        kind = args[1]
        if kind not in ERROR_TYPES:
            raise DSLRuntimeError(f"err()'s type is an error type: {', '.join(ERROR_TYPES)}; "
                                  f"not {to_str(kind, True)}", error_type="ValueError")
    if keep_going:
        interp.print(to_str(args[0]), level="error")    # red, and the script goes on
        return None
    raise RaisedError(to_str(args[0]), node.line, node.col, kind)


@builtin("html", 1, 2, "io")
def b_html(interp, args, node):
    """html(page, height?) -- show a web page you write, in the output: html("<button onclick='this.textContent++'>0</button>"). Its scripts run, so it can be interactive, in a locked-down frame (no access to your account). height is in pixels (default: fits the page, up to 600)."""
    page = to_str(args[0])
    if len(page) > 200_000:
        raise DSLRuntimeError("html() pages are limited to 200,000 characters")
    item = {"type": "html", "html": page}
    if len(args) > 1:
        height = _int(args[1], "height")
        if not 40 <= height <= 2000:
            raise DSLRuntimeError("html()'s height is between 40 and 2000 pixels", error_type="ValueError")
        item["height"] = height
    interp.emit(item)


@builtin("clr_scrn", 0, 0, "io")
def b_clr_scrn(interp, args, node):
    """clr_scrn -- clear the output screen. Brackets are optional: write it alone on a line, or after a wait:  -- after time(5000) clr_scrn"""
    interp.emit({"type": "clear"})


@builtin("type", 1, 1, "core")
def b_type(interp, args, node):
    """type(x) -- the type name: number, string, bool, list, dict, set, matrix, function, null, dataset, model, interface, module, or an interface's name for an object made from it."""
    return type_name(args[0])


@builtin("help", 0, 1, "io")
def b_help(interp, args, node):
    """help() lists all built-ins; help(fn) explains one."""
    if args:
        fn = args[0]
        if isinstance(fn, Builtin):
            interp.print(fn.doc or f"{fn.name}: no documentation")
        elif isinstance(fn, Function):
            interp.print(f"define {fn.name}({', '.join(fn.params)}) -- user-defined function")
        elif type_name(fn) == "module":            # help(algebra): what it has
            interp.print(f"module {fn.name}:")
            for name, member in fn.members.items():
                doc = getattr(member, "doc", "") if isinstance(member, Builtin) else ""
                interp.print(f"  {doc.split(' -- ')[0] if doc else name}")
        else:
            interp.print(f"{to_str(fn, True)} is a {type_name(fn)}, not a function")
        return None
    groups: dict = {}
    for item in catalog():
        groups.setdefault(item["category"], []).append(item["name"])
    for cat, names in groups.items():
        interp.print(f"{cat:>6}: {', '.join(names)}")
    return None


@builtin("assert", 1, 2, "core")
def b_assert(interp, args, node):
    """assert(condition, message?) -- stop with an error if condition is false."""
    if not truthy(args[0]):
        raise DSLRuntimeError("Assertion failed" + (f": {to_str(args[1])}" if len(args) > 1 else ""))
    return True


@builtin("table", 1, 2, "io")
def b_table(interp, args, node):
    """table(rows, title?) -- display a list of dicts (or list of lists) as a table."""
    rows = _list(args[0], "rows")
    title = to_str(args[1]) if len(args) > 1 else None
    if rows and isinstance(rows[0], dict):
        columns = list(rows[0].keys())
        body = [[to_str(r.get(c)) for c in columns] for r in rows if isinstance(r, dict)]
    else:
        width = max((len(r) for r in rows if isinstance(r, list)), default=0)
        columns = [f"col{i}" for i in range(width)]
        body = [[to_str(v) for v in r] if isinstance(r, list) else [to_str(r)] for r in rows]
    interp.emit({"type": "table", "title": title, "columns": columns, "rows": body[:500]})


@builtin("chart", 2, 3, "io")
def b_chart(interp, args, node):
    """chart(kind, data, options?) -- draw a chart. kind: "line", "bar", "scatter".
    line: list of numbers, or dict of name -> list.  bar: dict label -> number.
    scatter: a dataset (first 2 features, coloured by class) or list of [x, y]."""
    from .ml_builtins import chart_spec
    kind = _str(args[0], "chart kind")
    options = args[2] if len(args) > 2 and isinstance(args[2], dict) else {}
    interp.emit({"type": "chart", "spec": chart_spec(kind, args[1], options)})


@builtin("plot", 1, 4, "io")
def b_plot(interp, args, node):
    """plot(f, from?, to?, options?) -- draw the graph of a function: plot((x) ==> x ** 2, -3, 3), plot(sin, 0, 2 * pi). Several at once: plot({sin: sin, cos: cos}, 0, 2 * pi) or plot([f, g]). x goes from -10 to 10 unless you say. Where f(x) has no real value (sqrt of a negative, 1 / 0) the line has a gap. options: {title, points (default 200), x_label, y_label}."""
    fns = _plot_functions(args[0])
    rest = list(args[1:])
    options = rest.pop() if rest and isinstance(rest[-1], dict) else {}
    if len(rest) == 1:
        raise DSLRuntimeError("plot() needs both ends of x: plot(f, from, to)", error_type="TypeError")
    lo = _num(rest[0], "plot()'s from") if rest else -10
    hi = _num(rest[1], "plot()'s to") if rest else 10
    if not (math.isfinite(lo) and math.isfinite(hi)) or lo >= hi:
        raise DSLRuntimeError(f"plot() needs from < to, got {format_number(lo)} and {format_number(hi)}",
                              error_type="ValueError")
    count = _int(options.get("points", 200), "points")
    if not 2 <= count <= 2000:
        raise DSLRuntimeError("plot()'s points is between 2 and 2000", error_type="ValueError")
    xs = [lo + (hi - lo) * i / (count - 1) for i in range(count)]
    series, breaks = {}, {}
    for name, fn in fns:
        failures = []

        def at(x):
            try:
                y = interp.call(fn, [x], node)
            except DSLLimitError:
                raise                                  # out of steps or time: stop
            except DSLRuntimeError as exc:             # no value here: a gap
                failures.append(exc)
                return None
            return _plot_value(y, "plot()", f"{name}({format_number(x)})")

        ys = [at(x) for x in xs]
        if failures and all(v is None for v in ys):
            raise DSLRuntimeError(f"plot(): {name}(x) failed at every x; at x = {format_number(xs[0])}: "
                                  f"{failures[0].message}", error_type=failures[0].error_type)
        series[name] = ys
        breaks[name] = _plot_breaks(xs, ys, at)
    y_range = _plot_range([v for ys in series.values() for v in ys if v is not None])
    title = options.get("title")
    interp.emit({"type": "chart", "spec": {
        "kind": "plot", "x": xs, "series": series,
        "title": to_str(title) if title is not None else None,
        "x_label": to_str(options.get("x_label", "x")),
        "y_label": to_str(options["y_label"]) if options.get("y_label") is not None else None,
        "y_range": y_range, "breaks": {k: v for k, v in breaks.items() if v},
    }})


@builtin("plot3d", 1, 4, "io")
def b_plot3d(interp, args, node):
    """plot3d(f, from?, to?, options?) -- a 3D graph. A function of x and y draws the surface z = f(x, y): plot3d((x, y) ==> sin(x) * cos(y), -3, 3) (x and y from -5 to 5 unless you say; y_from and y_to give y its own range). A function of one value t that gives [x, y, z] draws a 3D line: plot3d((t) ==> [cos(t), sin(t), t / 5], 0, 6 * pi) (t from 0 to 2 pi unless you say); several lines: plot3d({a: f, b: g}, ...). A function of x, y and z that gives [u, v, w] draws a vector field, an arrow at each point of a grid: plot3d((x, y, z) ==> [-y, x, 0], -2, 2) ({points: n} arrows along each side, 2 to 12, default 7; {normalize: true} makes them all one length; y_from, y_to, z_from, z_to). plot3d([[x, y, z], ...]) draws points; add {line: true} to join them. Drag the graph to turn it; hover to read values. options: {title, points, y_from, y_to, line, x_label, y_label, z_label}."""
    target = args[0]
    rest = list(args[1:])
    options = rest.pop() if rest and isinstance(rest[-1], dict) else {}
    labels = {k: to_str(options.get(k, k[0])) for k in ("x_label", "y_label", "z_label")}
    title = to_str(options["title"]) if options.get("title") is not None else None
    curves = _curve_functions(target)
    if curves:                                         # 3D lines: t -> [x, y, z]
        if len(rest) == 1:
            raise DSLRuntimeError("plot3d() needs both ends of t: plot3d(f, from, to)", error_type="TypeError")
        lo = _num(rest[0], "plot3d()'s from") if rest else 0
        hi = _num(rest[1], "plot3d()'s to") if rest else 2 * math.pi
        if not (math.isfinite(lo) and math.isfinite(hi)) or lo >= hi:
            raise DSLRuntimeError(f"plot3d() needs from < to, got {format_number(lo)} and {format_number(hi)}",
                                  error_type="ValueError")
        count = _int(options.get("points", 300), "points")
        if not 2 <= count <= 5000:
            raise DSLRuntimeError("plot3d()'s points is between 2 and 5000 for a line", error_type="ValueError")
        ts = [lo + (hi - lo) * i / (count - 1) for i in range(count)]
        lines = {}
        for name, fn in curves:
            pts, failures = [], []
            for t in ts:
                try:
                    p = interp.call(fn, [t], node)
                except DSLLimitError:
                    raise
                except DSLRuntimeError as exc:         # no point here: a gap in the line
                    failures.append(exc)
                    pts.append(None)
                    continue
                pts.append(_point3d(p, f"{name}({format_number(t)})"))
            if all(p is None for p in pts):
                why = failures[0].message if failures else "it gave no real point"
                raise DSLRuntimeError(f"plot3d(): {name}(t) failed for every t; at t = {format_number(ts[0])}: {why}",
                                      error_type=failures[0].error_type if failures else "ValueError")
            lines[name] = pts
        interp.emit({"type": "chart", "spec": {"kind": "line3d", "t": ts, "curves": lines,
                                               "title": title, **labels}})
        return None
    if isinstance(target, list):                       # points in 3D
        if rest:
            raise DSLRuntimeError("plot3d() of points takes no range: plot3d([[x, y, z], ...], options?)",
                                  error_type="TypeError")
        points = []
        for p in target:
            if not (isinstance(p, list) and len(p) == 3):
                raise DSLRuntimeError(f"plot3d() points are [x, y, z] lists; got {to_str(p, True)}",
                                      error_type="TypeError")
            points.append([float(_num(v, "a point's value")) for v in p])
        if not points:
            raise DSLRuntimeError("plot3d() needs at least one point", error_type="ValueError")
        if len(points) > 5000:
            raise DSLRuntimeError("plot3d() draws up to 5,000 points", error_type="ValueError")
        if truthy(options.get("line", False)):        # join them into a line
            interp.emit({"type": "chart", "spec": {"kind": "line3d", "t": None, "curves": {"line": points},
                                                   "title": title, **labels}})
        else:
            interp.emit({"type": "chart", "spec": {"kind": "points3d", "points": points, "title": title, **labels}})
        return None
    if not isinstance(target, (Function, Builtin)):
        raise DSLRuntimeError(f"plot3d() draws a function of x and y, like plot3d((x, y) ==> x * y), "
                              f"or a list of [x, y, z] points; not {type_name(target)}", error_type="TypeError")
    if _param_count(target) == 3:                      # a vector field F(x, y, z) = [u, v, w]
        return _plot_field(interp, target, rest, options, title, labels, node)
    if len(rest) == 1:
        raise DSLRuntimeError("plot3d() needs both ends of x: plot3d(f, from, to)", error_type="TypeError")
    x_lo = _num(rest[0], "plot3d()'s from") if rest else -5
    x_hi = _num(rest[1], "plot3d()'s to") if rest else 5
    y_lo = _num(options.get("y_from", x_lo), "y_from")
    y_hi = _num(options.get("y_to", x_hi), "y_to")
    for lo, hi, axis in ((x_lo, x_hi, "x"), (y_lo, y_hi, "y")):
        if not (math.isfinite(lo) and math.isfinite(hi)) or lo >= hi:
            raise DSLRuntimeError(f"plot3d() needs {axis} from < to, got {format_number(lo)} and "
                                  f"{format_number(hi)}", error_type="ValueError")
    count = _int(options.get("points", 40), "points")
    if not 5 <= count <= 80:
        raise DSLRuntimeError("plot3d()'s points (the grid size) is between 5 and 80", error_type="ValueError")
    xs = [x_lo + (x_hi - x_lo) * i / (count - 1) for i in range(count)]
    ys = [y_lo + (y_hi - y_lo) * i / (count - 1) for i in range(count)]
    name = getattr(target, "name", None)
    name = name if name and name != "<lambda>" else "f"
    failures = []
    grid = []                                          # grid[j][i] is f(xs[i], ys[j])
    for y in ys:
        row = []
        for x in xs:
            try:
                z = interp.call(target, [x, y], node)
            except DSLLimitError:
                raise
            except DSLRuntimeError as exc:             # no value here: a hole
                failures.append(exc)
                row.append(None)
                continue
            row.append(_plot_value(z, "plot3d()", f"{name}({format_number(x)}, {format_number(y)})"))
        grid.append(row)
    known = [v for row in grid for v in row if v is not None]
    if not known:
        first = failures[0].message if failures else "it gave no real number"
        raise DSLRuntimeError(f"plot3d(): {name}(x, y) failed everywhere; at ({format_number(xs[0])}, "
                              f"{format_number(ys[0])}): {first}",
                              error_type=failures[0].error_type if failures else "ValueError")
    interp.emit({"type": "chart", "spec": {
        "kind": "surface", "x": xs, "y": ys, "z": grid, "z_range": _plot_range(known),
        "title": title, **labels,
    }})


def _takes_one(fn):
    """Is fn a function of one value (a 3D line's t) rather than two (a surface's x, y)?"""
    if isinstance(fn, Function):
        return len(fn.params) == 1
    return fn.max_args == 1


def _param_count(fn):
    if isinstance(fn, Function):
        return len(fn.params)
    return fn.min_args if fn.min_args == fn.max_args else None


def _plot_field(interp, fn, rest, options, title, labels, node):
    """plot3d((x, y, z) ==> [u, v, w]): an arrow at every point of a 3D grid."""
    if len(rest) == 1:
        raise DSLRuntimeError("plot3d() needs both ends: plot3d(F, from, to)", error_type="TypeError")
    lo = _num(rest[0], "plot3d()'s from") if rest else -5
    hi = _num(rest[1], "plot3d()'s to") if rest else 5
    ranges = {"x": (lo, hi)}
    for axis in ("y", "z"):
        ranges[axis] = (_num(options.get(f"{axis}_from", lo), f"{axis}_from"),
                        _num(options.get(f"{axis}_to", hi), f"{axis}_to"))
    for axis, (a, b) in ranges.items():
        if not (math.isfinite(a) and math.isfinite(b)) or a >= b:
            raise DSLRuntimeError(f"plot3d() needs {axis} from < to, got {format_number(a)} and "
                                  f"{format_number(b)}", error_type="ValueError")
    n = _int(options.get("points", 7), "points")
    if not 2 <= n <= 12:
        raise DSLRuntimeError("plot3d()'s points is between 2 and 12 for a vector field "
                              "(that many arrows along each side)", error_type="ValueError")
    axes = {k: [N._clean(a + (b - a) * i / (n - 1)) for i in range(n)] for k, (a, b) in ranges.items()}
    arrows, failures = [], []
    for z in axes["z"]:
        for y in axes["y"]:
            for x in axes["x"]:
                call = f"F({format_number(x)}, {format_number(y)}, {format_number(z)})"
                try:
                    v = interp.call(fn, [x, y, z], node)
                except DSLLimitError:
                    raise
                except DSLRuntimeError as exc:         # no arrow here
                    failures.append(exc)
                    continue
                if not (isinstance(v, list) and len(v) == 3):
                    raise DSLRuntimeError(f"plot3d() needs a vector field to give [u, v, w]; {call} gave "
                                          f"{to_str(v, True)}", error_type="TypeError")
                uvw = [_plot_value(c, "plot3d()", call) for c in v]
                if None not in uvw:
                    arrows.append([x, y, z, *uvw])
    if not arrows:
        why = failures[0].message if failures else "it gave no real vector"
        raise DSLRuntimeError(f"plot3d(): the vector field failed at every point; {why}",
                              error_type=failures[0].error_type if failures else "ValueError")
    interp.emit({"type": "chart", "spec": {"kind": "field3d", "arrows": arrows,
                                           "ranges": {k: list(v) for k, v in ranges.items()},
                                           "normalize": truthy(options.get("normalize", False)),
                                           "title": title, **labels}})
    return None


def _curve_functions(value):
    """[(name, fn)] when plot3d() was given 3D-line functions, else []."""
    if isinstance(value, (Function, Builtin)):
        return _plot_functions(value) if _takes_one(value) else []
    if isinstance(value, dict) and value and all(isinstance(v, (Function, Builtin)) for v in value.values()):
        return _plot_functions(value)
    if isinstance(value, list) and value and all(isinstance(v, (Function, Builtin)) for v in value):
        return _plot_functions(value)
    return []


def _point3d(p, call):
    """f(t) as an [x, y, z] point, or None (a gap) where it has no real value."""
    if not (isinstance(p, list) and len(p) == 3):
        raise DSLRuntimeError(f"plot3d() needs a line's function to give [x, y, z]; {call} gave "
                              f"{to_str(p, True)}", error_type="TypeError")
    out = [_plot_value(v, "plot3d()", call) for v in p]
    return None if None in out else out


def _plot_functions(value):
    """[(name, function)] from a function, a list of functions or a dict name -> function."""
    def name_of(fn, i):
        name = getattr(fn, "name", None)
        return name if name and name != "<lambda>" else ("f" if i is None else f"f{i + 1}")
    if isinstance(value, (Function, Builtin)):
        return [(name_of(value, None), value)]
    if isinstance(value, dict) and value:
        return [(to_str(k), _callable(v, f"plot()'s {to_str(k)}")) for k, v in value.items()]
    if isinstance(value, list) and value:
        fns = [_callable(v, "each item of plot()'s list") for v in value]
        names = [name_of(fn, i) for i, fn in enumerate(fns)]
        return [(n if names.count(n) == 1 else f"f{i + 1}", fn) for i, (n, fn) in enumerate(zip(names, fns))]
    raise DSLRuntimeError(f"plot() draws a function, like plot((x) ==> x ** 2), not {type_name(value)}",
                          error_type="TypeError")


def _plot_value(y, who, call):
    """f(x) as a real number for the graph, or None (a gap) when it has none.
    who and call name the graph and the call for an error: "plot()", "f(2)"."""
    if isinstance(y, complex):
        y = y.real if y.imag == 0 else None            # sqrt(-1) is 1i: no point on a real graph
    elif N.is_special(y):
        y = y.re if y.im == 0 else None
    elif isinstance(y, bool) or not isinstance(y, (int, float)):
        raise DSLRuntimeError(f"{who} needs the function to give a number; {call} gave {type_name(y)}",
                              error_type="TypeError")
    if y is None or not math.isfinite(y) or abs(y) > 1e300:
        return None
    return float(y)


def _plot_range(values):
    """A y range that ignores spikes (tan near pi / 2, 1 / x near 0), or None to fit everything."""
    if len(values) < 10:
        return None
    ordered = sorted(values)
    low, high = ordered[int(len(ordered) * 0.05)], ordered[int(len(ordered) * 0.95) - 1]
    if ordered[-1] - ordered[0] <= 4 * ((high - low) or 1):
        return None                                    # no spikes: fit all of it
    pad = (high - low) * 0.25 or 1
    return [max(ordered[0], low - pad), min(ordered[-1], high + pad)]


def _plot_breaks(xs, ys, at):
    """Indexes i where the line from point i to i + 1 jumps across a break (tan at
    pi / 2, 1 / x at 0, a step in a piecewise function) and must not be drawn.
    A big jump is halved again and again, keeping the half where f changes
    most: across a break the change stays big however close the ends get, but
    a steep, smooth curve's change shrinks away."""
    known = sorted(v for v in ys if v is not None)
    if len(known) < 2:
        return []
    span = (known[int(len(known) * 0.95) - 1] - known[int(len(known) * 0.05)]) or (known[-1] - known[0]) or 1
    out = []
    for i in range(len(ys) - 1):
        a, b = ys[i], ys[i + 1]
        if a is None or b is None or abs(b - a) < 0.5 * span:
            continue
        lo, hi, flo, fhi = xs[i], xs[i + 1], a, b
        for _ in range(40):
            mid_x = (lo + hi) / 2
            mid = at(mid_x)
            if mid is None or not min(flo, fhi) <= mid <= max(flo, fhi):
                out.append(i)                      # a hole or a pole in between
                break
            if abs(mid - flo) >= abs(fhi - mid):
                hi, fhi = mid_x, mid
            else:
                lo, flo = mid_x, mid
            if abs(fhi - flo) < 0.1 * span:        # it shrinks: smooth after all
                break
        else:
            out.append(i)                          # still a jump at a hair's width
    return out


# ---------------------------------------------------------------------------
# Conversion
# ---------------------------------------------------------------------------

@builtin("str", 1, 1, "core")
def b_str(interp, args, node):
    """str(x) -- convert anything to text."""
    return to_str(args[0])


@builtin("num", 1, 1, "core")
def b_num(interp, args, node):
    """num("3.5") -- convert text (or a bool) to a number. num(n"pi") and num(n"e") give π and e: n"..." is the name of a number (e, pi, tau, phi, inf, nan); n{c} is the name held in the variable c; num("pi") is an error, since "pi" is just text."""
    v = args[0]
    if isinstance(v, NumberText):
        return v.value
    if isinstance(v, bool):
        return 1 if v else 0
    if isinstance(v, (int, float)):
        return v
    try:
        text = _str(v).strip()
        return int(text) if text.lstrip("-").isdigit() else float(text)
    except ValueError:
        raise DSLRuntimeError(f"Cannot convert {to_str(v, True)} to a number" + _name_hint(v)) from None


def _name_hint(v) -> str:
    """num("pi"): point at n"pi"."""
    if isinstance(v, str) and v.strip().lower() in NUMBER_NAMES:
        return f'. For the number {v.strip()}, write num(n"{v.strip()}")'
    return ""


@builtin("int", 1, 1, "core")
def b_int(interp, args, node):
    """int(x) -- drop the fractional part: int(3.9) == 3."""
    return int(_num(b_num(interp, args, node)))


@builtin("bool", 1, 1, "core")
def b_bool(interp, args, node):
    """bool(x) -- truthiness: 0, "", [], {}, null and false are false."""
    return truthy(args[0])


# ---------------------------------------------------------------------------
# Math
# ---------------------------------------------------------------------------

def _math1(name, fn, doc):
    def impl(interp, args, node):
        x = args[0]
        if N.is_special(x):                       # complex, hyperbolic or dual
            if name == "abs":
                return N.size(x)
            if name in N.FUNCTIONS:
                return N.apply(name, x)
            raise DSLRuntimeError(f"{name}() works on real numbers, not {N.kind_of(x)} ones",
                                  error_type="TypeError")
        try:
            return fn(_num(x))
        except (ValueError, OverflowError, ZeroDivisionError):
            if name in ("sqrt", "log", "log10", "log2") and isinstance(x, (int, float)) and x < 0:
                return N.apply(name, complex(x))  # sqrt(-4) is 2i: a complex number
            raise DSLRuntimeError(f"{name}() is undefined for {format_number(x)}") from None
    impl.__doc__ = doc
    builtin(name, 1, 1, "math")(impl)


_math1("sqrt", math.sqrt, "sqrt(x) -- square root. sqrt(-4) is 2i, a complex number; it also works on complex, hyperbolic and dual numbers.")
_math1("exp", math.exp, "exp(x) -- e to the power x. Works on complex, hyperbolic and dual numbers too.")
_math1("log", math.log, "log(x, base?) -- logarithm: natural (base e) unless you give a base, e.g. log(8, 2) is 3. log(-1) is a complex number (pi times i).")
_log1 = _REGISTRY.pop()[1]           # the one-value log, kept as a helper


@builtin("log", 1, 2, "math")
def b_log(interp, args, node):
    """log(x, base?) -- logarithm: natural (base e) unless you give a base, e.g. log(8, 2) is 3, log(100, 10) is 2. log(-1) is a complex number (pi times i)."""
    if len(args) == 1:
        return _log1(interp, args, node)
    base = _num(args[1], "log()'s base")
    if base <= 0 or base == 1:
        raise DSLRuntimeError(f"log()'s base is a positive number other than 1, not {format_number(base)}",
                              error_type="ValueError")
    value = interp.binary_op(node, "/", _log1(interp, args[:1], node), math.log(base))
    if isinstance(value, float) and abs(value - round(value)) < 1e-12:
        return round(value)                        # log(8, 2) is 3, not 2.9999999999999996
    return value
_math1("log10", math.log10, "log10(x) -- base-10 logarithm.")
_math1("sin", math.sin, "sin(x) -- sine (radians). Works on complex, hyperbolic and dual numbers too.")
_math1("cos", math.cos, "cos(x) -- cosine (radians).")
_math1("tan", math.tan, "tan(x) -- tangent (radians).")
_math1("floor", math.floor, "floor(x) -- round down.")
_math1("ceil", math.ceil, "ceil(x) -- round up.")
_math1("abs", abs, "abs(x) -- distance from zero. For 3 + 4i it is 5 (the length); for a + bj, sqrt(|a² - b²|); for a + b@e, |a|.")
_math1("sigmoid", lambda z: 1 / (1 + math.exp(-z)) if z > -700 else 0.0,
       "sigmoid(x) -- squash into (0, 1); the classic neuron activation.")
_math1("tanh", math.tanh, "tanh(x) -- squash into (-1, 1).")


# -- complex, hyperbolic and dual numbers (see numbers.py) -------------------

def _parts(args, what):
    re = _num(args[0], f"{what}'s first value") if args else 0
    im = _num(args[1], f"{what}'s second value") if len(args) > 1 else 0
    return re, im


@builtin("complex", 0, 2, "numbers")
def b_complex(interp, args, node):
    """complex(re, im) -- the complex number re + im·i, the same as re + im i: complex(3, 4) is 3 + 4i. i² = -1."""
    return complex(*_parts(args, "complex()"))


@builtin("hyperbolic", 0, 2, "numbers")
def b_hyperbolic(interp, args, node):
    """hyperbolic(a, b) -- the hyperbolic (split-complex) number a + bj, the same as a + b j: j² = +1, so (1j) * (1j) is 1."""
    return N.Hyperbolic(*_parts(args, "hyperbolic()"))


@builtin("dual", 0, 2, "numbers")
def b_dual(interp, args, node):
    """dual(a, b) -- the dual number a + b@e, where @e is ε and ε² = 0. f(x + 1@e) gives f(x) + f'(x)@e: the derivative comes for free."""
    return N.Dual(*_parts(args, "dual()"))


def _special(x, name):
    if N.is_special(x):
        return x
    return complex(_num(x, f"{name}()'s value"))


@builtin("re", 1, 1, "numbers")
def b_re(interp, args, node):
    """re(z) -- the real part: re(3 + 4i) is 3. Also z.real."""
    z = args[0]
    return N._clean(z.real if isinstance(z, complex) else z.re if N.is_special(z) else _num(z))


@builtin("im", 1, 1, "numbers")
def b_im(interp, args, node):
    """im(z) -- the part with the unit: im(3 + 4i) is 4, im(3 + 4j) is 4, im(3 + 4@e) is 4. Also z.imag."""
    z = args[0]
    return N._clean(z.imag if isinstance(z, complex) else z.im if N.is_special(z) else 0 * _num(z))


@builtin("conj", 1, 1, "numbers")
def b_conj(interp, args, node):
    """conj(z) -- the conjugate, with the unit part's sign flipped: conj(3 + 4i) is 3 - 4i."""
    z = args[0]
    if isinstance(z, complex):
        return z.conjugate()
    return z.conj() if N.is_special(z) else _num(z)


@builtin("arg", 1, 1, "numbers")
def b_arg(interp, args, node):
    """arg(z) -- a complex number's angle in radians: arg(1i) is pi / 2. With abs(z) it gives the polar form."""
    import cmath
    z = args[0]
    if N.is_special(z) and not isinstance(z, complex):
        raise DSLRuntimeError(f"arg() is for complex numbers, not {N.kind_of(z)} ones", error_type="TypeError")
    return cmath.phase(complex(_num(z) if not isinstance(z, complex) else z))


_math1("relu", lambda z: max(0.0, z), "relu(x) -- max(0, x); the modern default activation.")


@builtin("round", 1, 2, "math")
def b_round(interp, args, node):
    """round(x, digits?) -- round to the given number of decimals (default 0)."""
    digits = _int(args[1], "digits") if len(args) > 1 else 0
    z = args[0]
    if N.is_special(z):                          # round each part
        parts = (z.real, z.imag) if isinstance(z, complex) else (z.re, z.im)
        re, im = (round(p, digits) + 0.0 for p in parts)
        return complex(re, im) if isinstance(z, complex) else type(z)(N._clean(re), N._clean(im))
    r = round(_num(z), digits)
    return int(r) if digits == 0 else r


@builtin("pow", 2, 2, "math")
def b_pow(interp, args, node):
    """pow(x, y) -- x to the power y (same as x ** y)."""
    return interp.binary_op(node, "**", args[0], args[1])


@builtin("root", 2, 2, "math")
def b_root(interp, args, node):
    """root(x, n) -- the n-th root of x: root(27, 3) is 3, root(16, 4) is 2, root(100, 100) is 1.047129. root(x, 2) is sqrt(x). An odd root of a negative number is negative: root(-8, 3) is -2; an even one is complex: root(-4, 2) is 2i. Works on complex, hyperbolic and dual numbers too."""
    x = args[0]
    n = _num(args[1], "root()'s second value (which root)")
    if n == 0:
        raise DSLRuntimeError("root(x, 0) has no meaning: there is no 0th root", error_type="ZeroDivisionError")
    if isinstance(x, complex):
        return _complex_root(x, n)
    if isinstance(x, N.Hyperbolic):
        return x.apply(lambda v: _real_root(v, n), "root")
    if isinstance(x, N.Dual):                      # d/dv v^(1/n) = v^(1/n) / (n v)
        return x.apply(lambda v: _real_root(v, n), lambda v: _real_root(v, n) / (n * v), "root")
    x = _num(x, "root()'s first value")
    try:
        return _real_root(x, n)
    except ValueError:                             # an even root of a negative: complex
        return _complex_root(complex(x), n)


def _real_root(x, n):
    """The real n-th root, exact when the answer is whole (root(27, 3) is 3, not
    3.0000000000000004).  A negative x has one only for an odd whole n."""
    if x < 0:
        if float(n).is_integer() and int(n) % 2:
            return -_real_root(-x, n)
        raise ValueError("no real root")
    try:
        r = x ** (1 / n)
    except (OverflowError, ZeroDivisionError):
        raise DSLRuntimeError(f"root({format_number(x)}, {format_number(n)}) is too large") from None
    if float(n).is_integer() and n > 0 and float(x).is_integer():
        near = round(r)
        if near ** int(n) == x:
            return near
    return r


def _complex_root(z, n):
    """The principal n-th root (the one with the smallest angle), with rounding
    crumbs such as 1.2e-16 cleaned away: root(-4, 2) is 2i."""
    import cmath
    size, angle = abs(z), cmath.phase(z) / n
    if size == 0:
        return 0j
    m = _real_root(size, n)
    re, im = m * math.cos(angle), m * math.sin(angle)
    tiny = 1e-12 * m
    return complex(0.0 if abs(re) < tiny else re, 0.0 if abs(im) < tiny else im)


@builtin("min", 1, None, "math")
def b_min(interp, args, node):
    """min(list) or min(a, b, ...) -- the smallest value."""
    values = items_of(args[0]) if len(args) == 1 and isinstance(args[0], (list, DSLSet)) else args
    if not values:
        raise DSLRuntimeError("min() of an empty list")
    return min(values)


@builtin("max", 1, None, "math")
def b_max(interp, args, node):
    """max(list) or max(a, b, ...) -- the largest value."""
    values = items_of(args[0]) if len(args) == 1 and isinstance(args[0], (list, DSLSet)) else args
    if not values:
        raise DSLRuntimeError("max() of an empty list")
    return max(values)


@builtin("sum", 1, 1, "math")
def b_sum(interp, args, node):
    """sum(list) -- add up a list of numbers."""
    return sum(_numbers(args[0]))


@builtin("mean", 1, 1, "math")
def b_mean(interp, args, node):
    """mean(list) -- the average."""
    xs = _numbers(args[0])
    if not xs:
        raise DSLRuntimeError("mean() of an empty list")
    return sum(xs) / len(xs)


@builtin("median", 1, 1, "math")
def b_median(interp, args, node):
    """median(list) -- the middle value (robust to outliers)."""
    xs = sorted(_numbers(args[0]))
    if not xs:
        raise DSLRuntimeError("median() of an empty list")
    m = len(xs) // 2
    return xs[m] if len(xs) % 2 else (xs[m - 1] + xs[m]) / 2


@builtin("std", 1, 1, "math")
def b_std(interp, args, node):
    """std(list) -- standard deviation: how spread out the values are."""
    xs = _numbers(args[0])
    if not xs:
        raise DSLRuntimeError("std() of an empty list")
    m = sum(xs) / len(xs)
    return math.sqrt(sum((x - m) ** 2 for x in xs) / len(xs))


@builtin("dot", 2, 2, "math")
def b_dot(interp, args, node):
    """dot(a, b) -- dot product of two equal-length number lists."""
    a, b = _numbers(args[0]), _numbers(args[1])
    if len(a) != len(b):
        raise DSLRuntimeError(f"dot(): lengths differ ({len(a)} vs {len(b)})")
    return sum(x * y for x, y in zip(a, b))


MAX_FDIGITS = 6           # numbers are shown with at most 6 decimals


def _random_kind(value, fdigits, who):
    if value not in ("int", "float"):
        raise DSLRuntimeError(f'{who}\'s value is "int" or "float", not {to_str(value)}', error_type="ValueError")
    if fdigits is None:
        return MAX_FDIGITS if value == "float" else None
    if value == "int":
        raise DSLRuntimeError(f'{who}\'s fdigits (decimal digits) only goes with "float": '
                              f'{who}(..., "float", {to_str(fdigits)})', error_type="ValueError")
    if isinstance(fdigits, bool) or not isinstance(fdigits, int) or not 0 <= fdigits <= MAX_FDIGITS:
        raise DSLRuntimeError(f"{who}'s fdigits is a whole number from 0 to {MAX_FDIGITS}, not {to_str(fdigits)}",
                              error_type="ValueError")
    return fdigits


def _arg(args, i, default):
    return args[i] if len(args) > i and args[i] is not None else default


def _random_plan(args):
    """random's arguments as (low, high, make): a whole number k from low to
    high, both included, and make(k), the number it stands for."""
    first, second = _arg(args, 0, 0), _arg(args, 1, 1)
    for name, v in (("first", first), ("second", second)):
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
            raise DSLRuntimeError(f"random's {name} is a number, not {to_str(v)}", error_type="ValueError")
    if first > second:
        raise DSLRuntimeError(f"random's first ({to_str(first)}) is bigger than its second ({to_str(second)})",
                              error_type="ValueError")
    digits = _random_kind(_arg(args, 2, "int"), args[3] if len(args) > 3 else None, "random")
    scale = 10 ** (digits or 0)
    low, high = math.ceil(first * scale - 1e-9), math.floor(second * scale + 1e-9)
    if low > high:
        raise DSLRuntimeError(f"There is no whole number from {to_str(first)} to {to_str(second)}"
                              + ("" if digits is None else f" with {digits} decimals"), error_type="ValueError")
    return low, high, (lambda k: k) if digits is None else (lambda k: k / scale)


def _rdignum_plan(args):
    digits = args[0]
    if isinstance(digits, bool) or not isinstance(digits, int) or digits < 1:
        raise DSLRuntimeError(f"rdignum's digits is a whole number, 1 or more, not {to_str(digits)}",
                              error_type="ValueError")
    if digits > 300:
        raise DSLRuntimeError("rdignum makes numbers of up to 300 digits", error_type="ValueError")
    fdigits = _random_kind(_arg(args, 1, "int"), args[2] if len(args) > 2 else None, "rdignum")
    scale = 10 ** (fdigits or 0)
    low = 0 if digits == 1 else 10 ** (digits - 1) * scale
    high = 10 ** digits * scale - 1
    if fdigits is None:
        return low, high, lambda k: k
    return low, high, (lambda k: k / scale) if fdigits else (lambda k: float(k))


def random_many(interp, plan, args, count):
    """rdignum(6) * 100: count numbers, all different when there are enough to go round."""
    if isinstance(count, bool) or not isinstance(count, int) or count < 0:
        raise DSLRuntimeError(f"How many random picks is a whole number, 0 or more, not {to_str(count)}",
                              error_type="ValueError")
    if count > 1_000_000:
        raise DSLRuntimeError("At most 1,000,000 random picks at once", error_type="ValueError")
    low, high, make = plan(args)
    rng = interp._rng
    if count <= high - low + 1:
        picked = rng.sample(range(low, high + 1), count)       # no two the same
    else:
        picked = [rng.randint(low, high) for _ in range(count)]   # not enough different ones: repeats
    return [make(k) for k in picked]


@builtin("random", 0, 4, "math")
def b_random(interp, args, node):
    """random(first = 0, second = 1, value = "int", fdigits) -- a random number from first to second, both included. random() is 0 or 1; random(1, 6) is a dice roll; random(10, 23, "float") is any number like 10, 16.23433 or 23 (up to 6 decimals); random(0, 2, "float", 2) has 2 decimals, like 1.37. Named arguments work too: random(second = 100). first bigger than second, or a value other than "int" or "float", is a ValueError (catch it with *{{if ValueError ...}}*)."""
    low, high, make = _random_plan(args)
    return make(interp._rng.randint(low, high))


b_random.dsl_params = ["first", "second", "value", "fdigits"]
b_random.dsl_plan = _random_plan


@builtin("rdignum", 1, 3, "math")
def b_rdignum(interp, args, node):
    """rdignum(digits, value = "int", fdigits) -- a random number with that many digits: rdignum(10) is a ten-digit whole number like 4819203756. rdignum(10, "float") has 10 digits before the point and up to 6 after it; rdignum(10, "float", 2) has 2 decimals. digits below 1 is a ValueError (catch it with *{{if ValueError ...}}*)."""
    low, high, make = _rdignum_plan(args)
    return make(interp._rng.randint(low, high))


b_rdignum.dsl_params = ["digits", "value", "fdigits"]
b_rdignum.dsl_plan = _rdignum_plan


def _rletter_plan(args):
    return 0, 25, lambda k: chr(ord("A") + k)


@builtin("rletter", 0, 0, "math")
def b_rletter(interp, args, node):
    """rletter() -- a random capital letter from "A" to "Z". rletter() * 5 is a list of 5 different letters."""
    low, high, make = _rletter_plan(args)
    return make(interp._rng.randint(low, high))


b_rletter.dsl_params = []
b_rletter.dsl_plan = _rletter_plan


def _ritem_plan(args):
    items = list(items_of(args[0], "ritem()"))
    if not items:
        raise DSLRuntimeError("ritem() needs a list with at least one item, not an empty one", error_type="ValueError")
    return 0, len(items) - 1, lambda k: items[k]


@builtin("ritem", 1, 1, "math")
def b_ritem(interp, args, node):
    """ritem(list) -- a random item from the list: ritem(["rock", "paper", "scissors"]). ritem(xs) * 3 is a list of 3 items from different places in xs. Works on strings (a random character) and sets too; an empty list is a ValueError."""
    low, high, make = _ritem_plan(args)
    return make(interp._rng.randint(low, high))


b_ritem.dsl_params = ["list"]
b_ritem.dsl_plan = _ritem_plan


@builtin("lcode", 1, 1, "core")
def b_lcode(interp, args, node):
    """lcode(x) -- a letter's place in the alphabet, or the letter in that place: lcode("A") is 1, lcode("z") is 26 and lcode(1) is "A". A number gives a capital letter. Anything other than one letter or a whole number from 1 to 26 is a ValueError."""
    x = args[0]
    if isinstance(x, str):
        if len(x) == 1 and "a" <= x.lower() <= "z":
            return ord(x.upper()) - ord("A") + 1
        raise DSLRuntimeError(f'lcode() needs one letter from A to Z, not "{x}"', error_type="ValueError")
    if isinstance(x, bool) or not isinstance(x, (int, float)) or x != int(x) or not 1 <= x <= 26:
        raise DSLRuntimeError(f"lcode() needs one letter or a whole number from 1 to 26, not {to_str(x)}",
                              error_type="ValueError")
    return chr(ord("A") + int(x) - 1)


@builtin("seed", 1, 1, "math")
def b_seed(interp, args, node):
    """seed(n) -- make random(), rdignum(), rletter() and ritem() reproducible."""
    interp._rng.seed(_int(args[0]))


@builtin("clock", 0, 0, "core")
def b_clock(interp, args, node):
    """clock() -- milliseconds since an arbitrary point; subtract two to time code. Includes the time spent in -- delay and -- after waits."""
    return round(time.perf_counter() * 1000 + interp.waited_ms, 3)


# ---------------------------------------------------------------------------
# Lists & dicts
# ---------------------------------------------------------------------------

@builtin("len", 1, 1, "list")
def b_len(interp, args, node):
    """len(x) -- number of items in a list, tuple, dict or string (or rows in a dataset)."""
    v = args[0]
    if isinstance(v, (list, tuple, dict, str)):
        return len(v)
    if hasattr(v, "dsl_len"):
        return v.dsl_len()
    raise DSLRuntimeError(f"len() of a {type_name(v)}")


@builtin("range", 1, 3, "list")
def b_range(interp, args, node):
    """range(stop) / range(start, stop, step?) -- list of whole numbers."""
    nums = [_int(a) for a in args]
    r = range(*nums)
    if len(r) > 1_000_000:
        raise DSLRuntimeError("range() too large (max 1,000,000 items)")
    return list(r)


@builtin("push", 2, 2, "list")
def b_push(interp, args, node):
    """push(list, value) -- append to the end (modifies the list) and return it."""
    _list(args[0]).append(args[1])
    return args[0]


@builtin("pop", 1, 2, "list")
def b_pop(interp, args, node):
    """pop(list, index?) -- remove and return the last (or given) item."""
    lst = _list(args[0])
    if not lst:
        raise DSLRuntimeError("pop() from an empty list")
    return lst.pop(_int(args[1]) if len(args) > 1 else -1)


@builtin("slice", 2, 3, "list")
def b_slice(interp, args, node):
    """slice(list_or_string, start, end?) -- a portion, like Python's x[start:end]."""
    v = args[0]
    if not isinstance(v, (list, str)):
        raise DSLRuntimeError("slice() needs a list or string")
    start = _int(args[1])
    end = _int(args[2]) if len(args) > 2 and args[2] is not None else None
    return v[start:end]


@builtin("contains", 2, 2, "list")
def b_contains(interp, args, node):
    """contains(collection, value) -- is value in the list/string/dict keys?"""
    coll = args[0]
    if not isinstance(coll, (list, str, dict)):
        raise DSLRuntimeError("contains() needs a list, string or dict")
    return args[1] in coll


@builtin("index_of", 2, 2, "list")
def b_index_of(interp, args, node):
    """index_of(list, value) -- position of value, or -1."""
    lst = args[0]
    return lst.index(args[1]) if args[1] in lst else -1


@builtin("reverse", 1, 1, "list")
def b_reverse(interp, args, node):
    """reverse(x) -- a new list, last item first; works on a list, set or dict (its keys). On text it gives the text backwards: reverse("abc") is "cba"."""
    v = args[0]
    if isinstance(v, str):
        return v[::-1]
    return list(reversed(list(items_of(v, "reverse()"))))


@builtin("sort", 1, 3, "list")
def b_sort(interp, args, node):
    """sort(x, key_fn?, descending?) -- a new sorted list of a list, set, text or dict (its keys): sort([3, 1, 2]) is [1, 2, 3], sort(words, len) sorts by length, sort(l, null, true) is largest first."""
    lst = list(items_of(args[0], "sort()"))
    key = _callable(args[1], "key") if len(args) > 1 and args[1] is not None else None
    desc = truthy(args[2]) if len(args) > 2 else False
    try:
        if key:
            keys = [interp.call(key, [v], node) for v in lst]
            order = sorted(range(len(lst)), key=lambda i: keys[i], reverse=desc)
            return [lst[i] for i in order]
        return sorted(lst, reverse=desc)
    except TypeError:
        raise DSLRuntimeError("sort(): items cannot be compared (mixed types?)") from None


@builtin("unique", 1, 1, "list")
def b_unique(interp, args, node):
    """unique(list) -- remove duplicates, keeping first occurrences."""
    out = []
    for v in _list(args[0]):
        if v not in out:
            out.append(v)
    return out


@builtin("map", 2, 2, "func")
def b_map(interp, args, node):
    """map(list, fn) -- apply fn to every item.  [1,2,3] |> map((x) ==> x * 2)"""
    fn = _callable(args[1], "map function")
    return [interp.call(fn, [v], node) for v in _list(args[0])]


@builtin("filter", 2, 2, "func")
def b_filter(interp, args, node):
    """filter(list, fn) -- keep items where fn(item) is true."""
    fn = _callable(args[1], "filter function")
    return [v for v in _list(args[0]) if truthy(interp.call(fn, [v], node))]


@builtin("reduce", 3, 3, "func")
def b_reduce(interp, args, node):
    """reduce(list, fn, start) -- combine items: reduce([1,2,3], (a,b) ==> a+b, 0) == 6."""
    fn = _callable(args[1], "reduce function")
    acc = args[2]
    for v in _list(args[0]):
        acc = interp.call(fn, [acc, v], node)
    return acc


@builtin("zip", 2, 2, "list")
def b_zip(interp, args, node):
    """zip(a, b) -- pair up items: [[a0, b0], [a1, b1], ...]."""
    return [[x, y] for x, y in zip(_list(args[0]), _list(args[1]))]


@builtin("enumerate", 1, 1, "list")
def b_enumerate(interp, args, node):
    """enumerate(list) -- [[0, item0], [1, item1], ...]."""
    return [[i, v] for i, v in enumerate(_list(args[0]))]


@builtin("count", 1, 1, "list")
def b_count(interp, args, node):
    """count(list) -- dict of value -> how many times it appears."""
    out: dict = {}
    for v in _list(args[0]):
        key = v if isinstance(v, str) else to_str(v)
        out[key] = out.get(key, 0) + 1
    return out


@builtin("keys", 1, 1, "list")
def b_keys(interp, args, node):
    """keys(dict) -- list of keys."""
    if not isinstance(args[0], dict):
        raise DSLRuntimeError("keys() needs a dict")
    return list(args[0].keys())


@builtin("values", 1, 1, "list")
def b_values(interp, args, node):
    """values(dict) -- list of values."""
    if not isinstance(args[0], dict):
        raise DSLRuntimeError("values() needs a dict")
    return list(args[0].values())


@builtin("items", 1, 1, "list")
def b_items(interp, args, node):
    """items(dict) -- list of (key, value) tuples."""
    if not isinstance(args[0], dict):
        raise DSLRuntimeError("items() needs a dict")
    return [(k, v) for k, v in args[0].items()]


@builtin("get", 2, 3, "list")
def b_get(interp, args, node):
    """get(dict, key, default?) -- value for key, or default (null) if missing."""
    if not isinstance(args[0], dict):
        raise DSLRuntimeError("get() needs a dict")
    return args[0].get(args[1], args[2] if len(args) > 2 else None)


# ---------------------------------------------------------------------------
# Python-style built-ins: the same names and behaviour as in Python
# ---------------------------------------------------------------------------

@builtin("float", 1, 1, "python")
def b_float(interp, args, node):
    """float(x) -- a number with a decimal point: float("2.5") is 2.5."""
    v = args[0]
    if isinstance(v, NumberText):
        return float(v.value)
    if isinstance(v, str):
        return convert_input(v, "float", lambda msg: (_ for _ in ()).throw(
            DSLRuntimeError(f"Cannot convert {to_str(v, True)} to a number" + _name_hint(v))))
    return float(_num(1 if v is True else 0 if v is False else v))


@builtin("list", 0, 1, "python")
def b_list(interp, args, node):
    """list(x) -- a new list: list({1, 2}), list("abc") is ["a", "b", "c"], list(dict) is its keys."""
    return list(items_of(args[0], "list()")) if args else []


@builtin("set", 0, 1, "python")
def b_set(interp, args, node):
    """set(x?) -- a set of the unique items: set([1, 1, 2]) is {1, 2}.  set() is an empty set."""
    return DSLSet(items_of(args[0], "set()")) if args else DSLSet()


@builtin("dict", 0, 1, "python")
def b_dict(interp, args, node):
    """dict(pairs?, name = value, ...) -- a dict, as in Python: dict([("a", 1)]) is {"a": 1}, dict(a = 1, b = 2) is {"a": 1, "b": 2} (quoted keys), and dict(nq a = 1) is {a: 1}, a non-quoted key read as d.a."""
    if not args:
        return DSLDict()
    if isinstance(args[0], dict):
        return DSLDict(args[0])
    out = DSLDict()
    for pair in items_of(args[0], "dict()"):
        if not isinstance(pair, (list, tuple)) or len(pair) != 2:
            raise DSLRuntimeError("dict() needs (key, value) pairs: dict([(\"a\", 1), (\"b\", 2)])")
        out[check_key(pair[0])] = pair[1]
    return out


@builtin("tuple", 0, 1, "python")
def b_tuple(interp, args, node):
    """tuple(x?) -- a tuple of the items: tuple([1, 2]) is (1, 2), tuple("ab") is ("a", "b"), tuple() is (). A tuple is like a list that can't change, so it can be a dict key. Write one as (1, 2); one item needs a comma: (4,) is a tuple, (4) is just 4."""
    return tuple(items_of(args[0], "tuple()")) if args else ()


@builtin("JSON", 1, 1, "python")
def b_json(interp, args, node):
    """JSON(text or value) -- JSON: JSON("[1, 2]") checks the text is JSON; JSON(d) is d.dumps(). Write it straight in as JSON {"a": 1}; .parse() gives back the dict or list."""
    value = args[0]
    if isinstance(value, JSONValue):
        return value
    if isinstance(value, str):
        from_json(value)                       # check it
        return JSONValue(value.strip())
    return JSONValue(to_json(value))


@builtin("matrix", 1, 1, "python")
def b_matrix(interp, args, node):
    """matrix(rows) -- a matrix from a list of rows: matrix([[1, 2], [3, 4]])."""
    if isinstance(args[0], Matrix):
        return Matrix.build(args[0].rows)
    return Matrix.build(_list(args[0], "matrix()"))


@builtin("identity", 1, 1, "python")
def b_identity(interp, args, node):
    """identity(n) -- the n x n matrix with 1s on the diagonal."""
    n = _int(args[0], "size")
    if n < 1:
        raise DSLRuntimeError("identity() needs a size of 1 or more")
    return Matrix.build([[1 if i == j else 0 for j in range(n)] for i in range(n)])


@builtin("zeros", 2, 2, "python")
def b_zeros(interp, args, node):
    """zeros(rows, cols) -- a matrix full of 0s."""
    r, c = _int(args[0], "rows"), _int(args[1], "cols")
    if r < 1 or c < 1:
        raise DSLRuntimeError("zeros() needs at least 1 row and 1 column")
    return Matrix.build([[0] * c for _ in range(r)])


@builtin("any", 1, 1, "python")
def b_any(interp, args, node):
    """any(list) -- true if at least one item is true."""
    return any(truthy(v) for v in items_of(args[0], "any()"))


@builtin("all", 1, 1, "python")
def b_all(interp, args, node):
    """all(list) -- true if every item is true."""
    return all(truthy(v) for v in items_of(args[0], "all()"))


@builtin("chr", 1, 1, "python")
def b_chr(interp, args, node):
    """chr(n) -- the character with that code: chr(65) is "A"."""
    n = _int(args[0])
    if not 0 <= n <= 0x10FFFF:
        raise DSLRuntimeError("chr() needs a code from 0 to 1114111")
    return chr(n)


@builtin("ord", 1, 1, "python")
def b_ord(interp, args, node):
    """ord(c) -- the code of one character: ord("A") is 65."""
    text = _str(args[0])
    if len(text) != 1:
        raise DSLRuntimeError(f"ord() needs exactly one character, got {len(text)}")
    return ord(text)


@builtin("divmod", 2, 2, "python")
def b_divmod(interp, args, node):
    """divmod(a, b) -- [a // b, a % b]: divmod(17, 5) is [3, 2]."""
    a, b = _num(args[0]), _num(args[1])
    if b == 0:
        raise DSLRuntimeError("Division by zero")
    return list(divmod(a, b))


for _name, _fn in (("bin", bin), ("oct", oct), ("hex", hex)):
    def _base(interp, args, node, fn=_fn):
        return fn(_int(args[0]))
    _base.__doc__ = f"{_name}(n) -- n written in base {dict(bin=2, oct=8, hex=16)[_name]}: {_name}(10) is \"{_fn(10)}\"."
    builtin(_name, 1, 1, "python")(_base)


@builtin("isinstance", 2, 2, "python")
def b_isinstance(interp, args, node):
    """isinstance(x, "list") -- true if type(x) is that name (or one of a list of names). isinstance(null, "null_type") is true ("null" works too)."""
    names = args[1] if isinstance(args[1], list) else [args[1]]
    names = ["null_type" if n == "null" else n for n in (_str(n, "type name") for n in names)]
    if isinstance(args[0], Instance):            # an Admin is a User too, if Admin extends User
        return any(g.name in names for g in args[0].group.lineage())
    return type_name(args[0]) in names


# ---------------------------------------------------------------------------
# Strings
# ---------------------------------------------------------------------------

@builtin("upper", 1, 1, "string")
def b_upper(interp, args, node):
    """upper(s) -- UPPER CASE."""
    return _str(args[0]).upper()


@builtin("lower", 1, 1, "string")
def b_lower(interp, args, node):
    """lower(s) -- lower case."""
    return _str(args[0]).lower()


@builtin("trim", 1, 1, "string")
def b_trim(interp, args, node):
    """trim(s) -- remove surrounding whitespace."""
    return _str(args[0]).strip()


@builtin("split", 1, 3, "string")
def b_split(interp, args, node):
    """split(s, sep?) -- split text into a list.  On a DATASET, split(ds, ratio) makes train/test."""
    from .ml_builtins import DatasetValue, split_dataset
    if isinstance(args[0], DatasetValue):
        return split_dataset(interp, args, node)
    text = _str(args[0])
    sep = _str(args[1], "separator") if len(args) > 1 else None
    return text.split(sep) if sep else text.split()


@builtin("join", 1, 2, "string")
def b_join(interp, args, node):
    """join(list, sep?) -- glue items into one string."""
    sep = _str(args[1], "separator") if len(args) > 1 else ""
    return sep.join(to_str(v) for v in _list(args[0]))


@builtin("replace", 3, 3, "string")
def b_replace(interp, args, node):
    """replace(s, old, new) -- replace every occurrence."""
    return _str(args[0]).replace(_str(args[1]), _str(args[2]))


@builtin("starts_with", 2, 2, "string")
def b_starts_with(interp, args, node):
    """starts_with(s, prefix) -- true if s begins with prefix."""
    return _str(args[0]).startswith(_str(args[1]))


@builtin("format", 1, None, "string")
def b_format(interp, args, node):
    """format("{} scored {}", name, value) -- fill {} placeholders in order."""
    template = _str(args[0])
    parts = template.split("{}")
    if len(parts) - 1 != len(args) - 1:
        raise DSLRuntimeError(f"format(): {len(parts) - 1} placeholders but "
                              f"{len(args) - 1} values")
    out = parts[0]
    for value, rest in zip(args[1:], parts[1:]):
        out += to_str(value) + rest
    return out


@builtin("pct", 1, 2, "string")
def b_pct(interp, args, node):
    """pct(0.953, digits?) -- format a fraction as a percentage: "95.3%"."""
    digits = _int(args[1]) if len(args) > 1 else 1
    return f"{_num(args[0]) * 100:.{digits}f}%"


# ---------------------------------------------------------------------------
# Web requests, as in Python's requests library (the network code is in http.py)
# ---------------------------------------------------------------------------

def _request(method):
    def fn(interp, args, node):
        asked = time.perf_counter()
        try:
            return interp.http.request(method, args[0], args[1] if len(args) > 1 else None)
        finally:                                # waiting for the network isn't running
            interp._deadline += time.perf_counter() - asked
    return fn


for _method, _doc in [
    ("get", 'requests.get(url, options?) -- fetch a web page or API, as in Python: r = requests.get("https://api.github.com/zen"); print(r.status_code, r.text). The options are a dict: {params: {q: "cats"}} adds ?q=cats, {headers: {...}}, {timeout: 5}. The answer has r.status_code, r.ok, r.text, r.json(), r.headers, r.url and r.raise_for_status(). The request comes from the server, so only public internet addresses work.'),
    ("post", 'requests.post(url, options?) -- send data: requests.post(url, {json: {name: "Asha"}}) sends JSON; {data: {a: 1}} sends a form. Also headers, params, timeout.'),
    ("put", "requests.put(url, options?) -- like requests.post, with PUT."),
    ("patch", "requests.patch(url, options?) -- like requests.post, with PATCH."),
    ("delete", "requests.delete(url, options?) -- send a DELETE request."),
    ("head", "requests.head(url, options?) -- only the status and headers, no text."),
]:
    _fn = _request(_method.upper())
    _fn.__doc__ = _doc
    builtin(f"requests.{_method}", 1, 2, "web")(_fn)
