"""
bdai.dsl.lint -- find mistakes in a script without running it (DSL Studio's squiggles).

check(source) parses the script and returns a list of problems:

  * "error": the lexer or parser can't read the script (a SyntaxError), with
    the line and column where it stopped.
  * "warning": a name that is used but never made anywhere in the script and
    isn't a built-in, which is usually a typo (`pritn("hi")`).  It comes with
    a "Did you mean ...?" hint.

The name check is deliberately forgiving: a name counts as made if it is
assigned, declared, a parameter or a loop variable *anywhere* in the script,
so it never complains about code that would work.  A name alone on its line
(`total`) isn't flagged either: it is usually an assignment still being typed
(`total = 5`), so a name is only flagged once it is used, as in `print(totl)`.
Nothing is executed.

`import`: check(source, importer) also warns about a saved script that
doesn't exist, and learns the names `from tools import *` brings in by
reading (not running) that script.  Without an importer, `import *` turns
the unknown-name warnings off, since any name could come from it.
"""

from __future__ import annotations

from dataclasses import fields, is_dataclass

from . import ast as A
from .errors import DSLError, renamed, suggest
from .parser import parse

MAX_WARNINGS = 50
# Names a script can use without making them: the language's own, and the
# ones a construct makes for you (`times` in an animation, `err` in a handler).
IMPLICIT = {"self", "super", "times", "err", "true", "false", "null"}

_global_names: set | None = None


def global_names() -> set:
    """Every built-in function and constant (print, len, pi, None, ...)."""
    global _global_names
    if _global_names is None:
        from .interpreter import Interpreter
        env = Interpreter().globals
        _global_names = set(env.vars) if hasattr(env, "vars") else set(env.values)
    return _global_names


def _children(node):
    """Every Node inside `node` (in lists, tuples and fields)."""
    stack = [getattr(node, f.name) for f in fields(node)] if is_dataclass(node) else [node]
    while stack:
        item = stack.pop()
        if isinstance(item, A.Node):
            yield item
        elif isinstance(item, (list, tuple)):
            stack.extend(item)
        elif isinstance(item, dict):             # a function's {param: ParamCheck}
            stack.extend(item.values())


def _walk(node):
    yield node
    for child in _children(node):
        yield from _walk(child)


def _made_names(nodes) -> set:
    made = set()
    for node in nodes:
        if isinstance(node, A.Assign) and isinstance(node.target, A.Name):
            made.add(node.target.id)
        elif isinstance(node, (A.Let, A.Const, A.MatrixDecl, A.ModuleDecl, A.Once)):
            made.add(node.name)
        elif isinstance(node, A.LoopBlock):
            made.add("blcntr")
        elif isinstance(node, A.FnDecl):
            made.add(node.name)
            made.update(node.params)
        elif isinstance(node, A.ErrNameDecl):
            made.add(node.name)
            made.update(node.params)
        elif isinstance(node, A.FnLit):
            made.update(node.params)
        elif isinstance(node, (A.For, A.ListComp)):
            made.update(node.names or [node.var])
        elif isinstance(node, A.Unpack):
            made.update(node.names)
        elif isinstance(node, A.Try):
            made.update(alias for _, alias, _ in node.handlers if alias)
        elif isinstance(node, A.GroupDecl):
            made.add(node.name)
            made.update(name for name, _ in node.fields)
        elif isinstance(node, A.FromModule):
            made.update(node.names)
        elif isinstance(node, A.Import):
            if node.names is None:
                made.add(node.alias or node.module)
            elif node.names != ["*"]:
                made.update(node.names)
    return made


def _star_names(module: str, importer, seen: set) -> set | None:
    """The top-level names `from module import *` brings in; None if unknown."""
    found = importer(module) if importer else None
    if found is None or found[0] in seen:
        return None
    seen.add(found[0])
    try:
        program = parse(found[1])
    except DSLError:
        return None
    names = set()
    for stmt in program.body:                          # top-level names only
        if isinstance(stmt, (A.FnDecl, A.ErrNameDecl)):
            names.add(stmt.name)                        # not its parameters
        elif isinstance(stmt, A.ExprStmt):
            names |= _made_names([stmt.expr])           # x = 1
        else:
            names |= _made_names([stmt])
        if isinstance(stmt, A.Import) and stmt.names == ["*"]:
            more = _star_names(stmt.module, importer, seen)
            if more is None:
                return None
            names |= more
    return {n for n in names if not n.startswith("_")}


def check(source: str, importer=None) -> list[dict]:
    try:
        program = parse(source)
    except DSLError as exc:
        return [{"severity": "error", "kind": exc.kind, "message": exc.message,
                 "line": exc.line, "col": exc.col, "length": 0}]
    nodes = list(_walk(program))
    known = _made_names(nodes) | global_names() | IMPLICIT
    # `total` alone on a line: probably `total = ...` half typed, so not a use.
    being_typed = {id(n.expr) for n in nodes if isinstance(n, A.ExprStmt) and isinstance(n.expr, A.Name)}
    # inline x ** 2: x is a letter in a formula, not a variable (unless a bare = works it out)
    spliced = {id(m) for n in nodes if isinstance(n, A.Splice) for m in _walk(n.expr)}   # @{q}: a real q
    being_typed |= {id(m) for n in nodes if isinstance(n, A.Inline) and not n.compute
                    for m in _walk(n) if isinstance(m, A.Name) and id(m) not in spliced}
    # eqtn x + 1 = 0: a letter with no value is a maths symbol there (a called function still counts)
    eqtn_callees = {id(m.callee) for n in nodes if isinstance(n, A.Eqtn) for m in _walk(n) if isinstance(m, A.Call)}
    being_typed |= {id(m) for n in nodes if isinstance(n, A.Eqtn)
                    for m in _walk(n) if isinstance(m, A.Name) and id(m) not in eqtn_callees}
    # { a: 1, b: this.a + 1 }: this is the dict being built
    being_typed |= {id(m) for n in nodes if isinstance(n, A.DictLit)
                    for m in _walk(n) if isinstance(m, A.Name) and m.id == "this"}
    problems, seen = [], set()
    names_unknowable = False
    for node in nodes:
        if not isinstance(node, A.Import):
            continue
        if importer is not None and importer(node.module) is None:
            problems.append({"severity": "warning", "kind": "ImportError",
                             "message": f'There is no saved script called "{node.module}"',
                             "line": node.line, "col": node.col, "length": len("import")})
        if node.names == ["*"]:
            star = _star_names(node.module, importer, set())
            if star is None:
                names_unknowable = True
            else:
                known |= star
    if names_unknowable:                # any name might come from that script
        return sorted(problems, key=lambda p: (p["line"], p["col"]))
    # n{c} uses the variable c too
    nodes = [A.Name(n.var, line=n.line, col=n.col + 2) if isinstance(n, A.NumberNameVar) else n for n in nodes]
    for node in nodes:
        if not isinstance(node, A.Name) or node.id in known or id(node) in being_typed:
            continue
        if (node.id, node.line, node.col) in seen:
            continue
        seen.add((node.id, node.line, node.col))
        problems.append({"severity": "warning", "kind": "NameError",
                         "message": f"Unknown name '{node.id}'.{renamed(node.id) or suggest(node.id, known)}",
                         "line": node.line, "col": node.col, "length": len(node.id)})
        if len(problems) >= MAX_WARNINGS:
            break
    return sorted(problems, key=lambda p: (p["line"], p["col"]))
