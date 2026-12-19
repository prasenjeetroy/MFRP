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
so it never complains about code that would work.  Nothing is executed.
"""

from __future__ import annotations

from dataclasses import fields, is_dataclass

from . import ast as A
from .errors import DSLError, suggest
from .parser import parse

MAX_WARNINGS = 50
# Names a script can use without making them: the language's own, and the
# ones a construct makes for you (`times` in -- blink, `err` in a handler).
IMPLICIT = {"self", "times", "err", "true", "false", "null"}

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


def _walk(node):
    yield node
    for child in _children(node):
        yield from _walk(child)


def _made_names(nodes) -> set:
    made = set()
    for node in nodes:
        if isinstance(node, A.Assign) and isinstance(node.target, A.Name):
            made.add(node.target.id)
        elif isinstance(node, (A.Let, A.Const, A.MatrixDecl, A.ModuleDecl)):
            made.add(node.name)
        elif isinstance(node, A.FnDecl):
            made.add(node.name)
            made.update(node.params)
        elif isinstance(node, A.FnLit):
            made.update(node.params)
        elif isinstance(node, (A.For, A.ListComp)):
            made.add(node.var)
        elif isinstance(node, A.GroupDecl):
            made.add(node.name)
            made.update(name for name, _ in node.fields)
    return made


def check(source: str) -> list[dict]:
    try:
        program = parse(source)
    except DSLError as exc:
        return [{"severity": "error", "kind": exc.kind, "message": exc.message,
                 "line": exc.line, "col": exc.col, "length": 0}]
    nodes = list(_walk(program))
    known = _made_names(nodes) | global_names() | IMPLICIT
    problems, seen = [], set()
    for node in nodes:
        if not isinstance(node, A.Name) or node.id in known:
            continue
        if (node.id, node.line, node.col) in seen:
            continue
        seen.add((node.id, node.line, node.col))
        problems.append({"severity": "warning", "kind": "NameError",
                         "message": f"Unknown name '{node.id}'.{suggest(node.id, known)}",
                         "line": node.line, "col": node.col, "length": len(node.id)})
        if len(problems) >= MAX_WARNINGS:
            break
    return sorted(problems, key=lambda p: (p["line"], p["col"]))
