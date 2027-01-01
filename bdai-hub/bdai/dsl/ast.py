"""
bdai.dsl.ast -- The Abstract Syntax Tree.

The parser turns a flat list of tokens into a TREE that reflects the
structure of the program.  For example  `1 + 2 * 3`  becomes:

            Binary(+)
           /         \\
     Number(1)     Binary(*)
                  /         \\
            Number(2)    Number(3)

Notice that precedence (* before +) is now encoded in the SHAPE of the
tree, so the interpreter never has to think about it.

Each node is a small dataclass.  `line`/`col` are kept for error messages.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Node:
    line: int = field(default=0, kw_only=True, repr=False, compare=False)
    col: int = field(default=0, kw_only=True, repr=False, compare=False)


# ---------------------------------------------------------------------------
# Expressions -- things that produce a value
# ---------------------------------------------------------------------------

@dataclass
class Number(Node):
    value: float


@dataclass
class UnitNumber(Node):
    """4i (complex), 4j (hyperbolic), 4@e (dual; 4ε works too)."""
    value: float
    unit: str


@dataclass
class String(Node):
    value: str


@dataclass
class Bool(Node):
    value: bool


@dataclass
class Null(Node):
    pass


@dataclass
class Undefined(Node):
    pass


@dataclass
class Name(Node):
    id: str


@dataclass
class ListLit(Node):
    items: list


@dataclass
class DictLit(Node):
    """{"a": 2, c: 3, f = define() {}, (1,): "t"} -- each key is either a Key (a
    non-quoted name, read as d.c) or an expression whose value is the key."""
    pairs: list          # [(Key | key_expr, value_expr), ...]


@dataclass
class TupleLit(Node):
    """(1, 2), (1,), () -- a tuple: like a list, but it can't change."""
    items: list


@dataclass
class KeyLit(Node):
    """nq c -- the non-quoted dict key c, as a value."""
    name: str


@dataclass
class JsonLit(Node):
    """JSON {"a": 1} -- JSON text, written as JSON."""
    expr: Node


@dataclass
class NamedArg(Node):
    """dict(a = 1) (the key "a") or dict(nq a = 1) (the non-quoted key a)."""
    name: str
    value: Node
    bare: bool


@dataclass
class Unpack(Node):
    """a, b = t -- one name for each item."""
    names: list
    value: Node


@dataclass
class SetLit(Node):
    """{1, 2, 3} -- a set: no duplicates, no order.  ({} alone is an empty dict.)"""
    items: list


@dataclass
class ListComp(Node):
    """[expr for var in iterable if cond] -- build a list, as in Python.

    names: for [k for k, v in pairs], the names each item is unpacked into."""
    expr: Node
    var: str
    iterable: Node
    cond: Node | None
    names: list | None = None


@dataclass
class Template(Node):
    """t"Hi {name}, you are {age:.1f}" -- text with values filled in.

    parts holds plain strings and (expression, format_spec) pairs."""
    parts: list


@dataclass
class Slice(Node):
    """The a:b:c inside x[a:b:c].  Any of the three may be missing (None)."""
    start: Node | None
    stop: Node | None
    step: Node | None


@dataclass
class NumberName(Node):
    """n"pi" -- the NAME of a number; num(n"pi") turns it into 3.14159..."""
    name: str


@dataclass
class NumberNameVar(Node):
    """n{c} -- the number name held in the variable c (e.g. a parameter)."""
    var: str


@dataclass
class Input(Node):
    """? "Your age: " input_type = int -- ask the user for a value."""
    prompt: Node | None
    kind: str            # str, int, float, number or bool


@dataclass
class FnLit(Node):
    params: list
    body: list           # list of statements
    name: str = "<lambda>"
    checks: dict = field(default_factory=dict)   # {param: ParamCheck}


@dataclass
class Unary(Node):
    op: str              # "-" or "not"
    operand: Node


@dataclass
class Binary(Node):
    op: str              # + - * / % ** @ ! == != < > <= >= in
    left: Node
    right: Node


@dataclass
class Chain(Node):
    """a < b <= c -- a chain of comparisons, as in Python: a < b and b <= c,
    each value worked out once, stopping at the first false link."""
    ops: list            # ["<", "<="]
    operands: list       # [a, b, c]


@dataclass
class Logical(Node):
    op: str              # "and" / "or"  (short-circuit!)
    left: Node
    right: Node


@dataclass
class Conditional(Node):
    """then if cond else other -- Python's one-line if."""
    cond: Node
    then: Node
    other: Node


@dataclass
class Piecewise(Node):
    """piecewise { cond: value, cond: value, else: value } -- the value of the
    first piece whose condition is true; only that value is worked out."""
    pieces: list            # [(cond, value), ...]
    other: Node | None      # the else piece


@dataclass
class Inline(Node):
    """inline sqrt(a) / 2 -- the expression shown as maths notation (it isn't run).
    inline a = b shows an equation; a bare = at the end, inline sqrt(2) =,
    works the expression out and shows its value after the =.  \\\\ may follow
    that bare = (inline sqrt(2) = \\\\) to show nothing more comes; it is optional."""
    expr: Node
    rhs: list = field(default_factory=list)     # inline a = b = c: [b, c]
    compute: bool = False
    simplify: bool = False                      # inline [x + 2 * x]: shown simplified, 3x
    raw: bool = False                           # inline _ @{eq}: exactly as written, nothing worked out
    boxed: bool = False                         # inline sol x = 2: in a solution box


@dataclass
class RandomMany(Node):
    """rdignum(6) * 100 -- 100 random numbers, all different when possible.
    (random(1, 6)) * 10, in brackets, is a plain multiplication."""
    call: Node
    count: Node


@dataclass
class Fixed(Node):
    """price.2f -- the number shown with 2 decimals (0 to 6); still a float."""
    expr: Node
    digits: int


@dataclass
class Hold(Node):
    """@(2 * pi) -- a number kept as written: print gives 6.283185, inline shows 2π."""
    expr: Node
    value: object = None        # the number, once worked out (in a formula)


@dataclass
class Eqtn(Node):
    """eqtn x + 1 + y = 0 -- an equation value, with as many = as you like."""
    sides: list


@dataclass
class Named(Node):
    """A formula stored in a variable, used inside a bigger one: with
    y = x ** 2 + c, the y in 3 * y.  Shown as y; inline [ ] puts the formula in."""
    name: str
    node: Node


@dataclass
class InlineLine(Node):
    """inline "=>", x ** 2 = 4 -- several parts on one line (a statement only)."""
    parts: list             # Inline nodes


@dataclass
class Splice(Node):
    """@{expression} inside an inline: the expression's value, written as maths."""
    expr: Node


@dataclass
class Guard(Node):
    """expr if ZeroDivisionError handler  /  expr *{{if Error print("...")}}*

    clauses: [(error_name, Error(...) argument or None, handler, when), ...]
    when: the condition after `and` (if ValueError and x != "Hi" ...), or None.
    mode: "and" for and*{ }*: each part (each argument of a call, each side of
    an operator) is tried on its own, so every error in it is handled."""
    expr: Node
    clauses: list
    mode: str = "or"


@dataclass
class Preset(Node):
    """A value worked out already (and*{ }* tries each part first, then the whole)."""
    value: object


@dataclass
class Terminate(Node):
    """handler -> terminate: inside *{{ }}*, run the handler (if any), then
    stop the whole script instead of carrying on (or asking again)."""
    handler: Node | None


@dataclass
class Call(Node):
    callee: Node
    args: list


@dataclass
class Index(Node):
    obj: Node
    index: Node


@dataclass
class Member(Node):
    obj: Node
    name: str


@dataclass
class Assign(Node):
    target: Node         # Name, Index or Member
    op: str              # "=", "+=", "-=", "*=", "/="
    value: Node


# ---------------------------------------------------------------------------
# Statements -- things that DO something
# ---------------------------------------------------------------------------

@dataclass
class Let(Node):
    name: str
    value: Node


@dataclass
class Const(Node):
    """const NAME = value -- a variable that can never be given a new value."""
    name: str
    value: Node


@dataclass
class MatrixDecl(Node):
    """m(2 * 3) = row1: [1, 2, 3] row2: [4, 5, 6]"""
    name: str
    rows: Node           # the expected number of rows ...
    cols: Node           # ... and columns, checked when the line runs
    data: list           # [ListLit, ...], one per row


@dataclass
class ChainEnd(Node):
    """--- on its own line: the next line can't continue this one with '.'."""


@dataclass
class ParamCheck(Node):
    """define f(items: list *{{if ValueError print("Give a list")}}*) { }

    kind: the type the argument must be (or None); clauses: as in Guard;
    default: define f(a = 1): the value used when the call leaves a out (or None)."""
    kind: str | None
    clauses: list
    default: Node | None = None


@dataclass
class ErrNameDecl(Node):
    """err_name Negative(a, b) { *{{if Error(a < 0 or b < 0) print("...")}}* }

    A stored check: Negative(x, y) runs its checks (the first that fires runs
    its handler) and gives true if one fired; *{{if Negative(x, y)}}* uses it
    like an Error(...) check."""
    name: str
    params: list
    clauses: list
    checks: dict = field(default_factory=dict)   # {param: ParamCheck}


@dataclass
class FnDecl(Node):
    name: str
    params: list
    body: list
    checks: dict = field(default_factory=dict)   # {param: ParamCheck}


@dataclass
class Return(Node):
    value: Node | None


@dataclass
class If(Node):
    branches: list       # [(condition, body), ...]  -- if + elifs
    else_body: list | None


@dataclass
class While(Node):
    cond: Node
    body: list


@dataclass
class For(Node):
    """for x in items { }  /  for key, value in d.items() { } (names: [key, value])"""
    var: str
    iterable: Node
    body: list
    names: list | None = None


@dataclass
class Try(Node):
    """try { } except ValueError as e { } except { } finally { }

    handlers: [(error_name or None, as_name or None, body), ...]"""
    body: list
    handlers: list
    finally_body: list | None


@dataclass
class Break(Node):
    pass


@dataclass
class Continue(Node):
    pass


@dataclass
class ExprStmt(Node):
    expr: Node


@dataclass
class Delay(Node):
    """-- delay time(ms): wait, then carry on with the next line."""
    ms: Node


@dataclass
class Steps(Node):
    """step, step, ..., loop() while cond -- one line of an animation.

    A step is ("wait", ms), ("clear",), ("show", expr, ms_or_None): work the
    expression out and, if it gives something (not an assignment, not null),
    show it on the same line, then wait ms; ("do", statement); or
    ("after", ms, step) / ("after", ms, [statements]): wait, then do it.
    `times` is the round number while loop() repeats it."""
    steps: list
    loop: object = None          # the loop() while condition, or None to run once
    clear_at_end: bool = False   # a clr_scrn after loop(): clear once it is over


@dataclass
class Animate(Node):
    """animate { line ... } (or animate <one chain>): an animation value.
    -- animate ... and a bare animate {...} line start it; name = animate {...}
    keeps it, and name.run() starts it.  It plays while the script goes on."""
    lines: list                  # Steps nodes, one a line
    loop: object = None          # loop() while ... (or @loop()) on the last line: the whole block again


@dataclass
class Start(Node):
    """-- after time(ms) ..., -- delay time(ms), ..., -- animate ...: start an animation now."""
    animation: Node


@dataclass
class GroupDecl(Node):
    """interface Name { field = value   @cstr(...) { }   @method() { } }  (@cstr is __cstr__, the constructor)"""
    name: str
    fields: list         # [(field_name, default_expr or None), ...]
    methods: list        # [FnDecl, ...]
    parent: str | None = None    # interface Admin(User): the interface it extends


@dataclass
class ModuleDecl(Node):
    """module name : start ... end"""
    name: str
    body: list


@dataclass
class Use(Node):
    """use name -- copy a module's members into the current scope."""
    name: str


@dataclass
class Store(Node):
    """store { ... } -- the names first set in it keep their values from run to
    run (until the page is refreshed); store -> { ... } keeps them for good."""
    body: list
    forever: bool


@dataclass
class LoopBlock(Node):
    """loopbl(3) { ... } -- the body, that many times; blcntr is 1, 2, 3 in it."""
    times: Node
    body: list


@dataclass
class Once(Node):
    """once Intro { ... } -- runs the first time only (until the page is
    refreshed); once Intro -> { ... } only ever once.  Intro is a variable,
    true once it has run; remove Intro lets it run again."""
    name: str
    body: list
    forever: bool


@dataclass
class Remove(Node):
    """remove: forget everything stored; remove a, b: forget those names."""
    names: list


@dataclass
class Seq(Node):
    """a || b -- a group: a, then b, as one value (the last one's), so
    print("Hello") || print("Hi") if s else print("empty") runs both or neither."""
    parts: list


@dataclass
class Returned(Node):
    """returned f(2) -- what the call gives back, with nothing it prints shown."""
    call: Node


@dataclass
class FromModule(Node):
    """from tools --> greet, add [, self] -- copy some of a module's members in.
    Without self, the module's own name is hidden afterwards; with it, it stays."""
    name: str
    names: list
    keep: bool


@dataclass
class Import(Node):
    """import tools [as t]  |  from tools import a, b  |  from tools import *

    module: the saved script's name as written (a name or "a text");
    alias: the name it gets (None: the module's own name);
    names: None to bind the whole module, else the names to copy in (["*"] for all)."""
    module: str
    alias: str | None
    names: list | None


@dataclass
class Program(Node):
    body: list


def dump(node, indent: int = 0) -> str:
    """Pretty-print a tree -- try `bdai.dsl.parse(src)` then `dump(...)`."""
    pad = "  " * indent
    if isinstance(node, list):
        return "\n".join(dump(n, indent) for n in node)
    if isinstance(node, tuple):
        return "\n".join(dump(n, indent) for n in node)
    if not isinstance(node, Node):
        return f"{pad}{node!r}"
    simple = {k: v for k, v in vars(node).items()
              if k not in ("line", "col") and not isinstance(v, (Node, list, tuple))}
    children = {k: v for k, v in vars(node).items()
                if k not in ("line", "col") and isinstance(v, (Node, list, tuple))}
    head = f"{pad}{type(node).__name__}" + (
        "(" + ", ".join(f"{k}={v!r}" for k, v in simple.items()) + ")" if simple else "")
    parts = [head]
    for key, child in children.items():
        if child is None or child == []:
            continue
        parts.append(f"{pad}  .{key}:")
        parts.append(dump(child, indent + 2))
    return "\n".join(parts)
