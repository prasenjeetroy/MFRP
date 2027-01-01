"""
bdai.dsl.interpreter -- Step 3: walk the tree and RUN it.

This is a "tree-walking interpreter": for every node type there is a method
that knows how to evaluate it.  `1 + 2` is evaluated by evaluating the left
child, then the right child, then adding.  Recursion does the rest.

Key ideas you'll meet here:
  * ENVIRONMENTS (scopes): a chain of dictionaries.  Looking up a variable
    walks outward until it is found -- this is how closures "remember"
    variables from where they were created.
  * CONTROL FLOW with exceptions: `return`, `break` and `continue` jump out
    of deeply nested evaluation, which Python exceptions do naturally.
  * SANDBOXING: the script runs on our server, so we count every step and
    enforce limits on time, recursion depth and output size.
  * WAITS WITHOUT SLEEPING: `-- delay time(ms)` must not tie up a server
    thread, so it records {"type": "wait", "ms": ...} in the output instead.
    DSL Studio plays the output back with the real pauses, and clock()
    moves forward by every wait, so timing code still adds up.
  * INPUT WITHOUT WAITING: `? "Your age: "` can't stop a server thread to
    wait for a person either.  DSL Studio runs the script with the answers
    typed so far; when it asks for one more, run() stops and returns
    {"input": {"prompt": ...}}.  The console shows the prompt, you type the
    answer there, and the script runs again from the start with one more
    answer.  Each run picks a new seed for random() and returns it as
    "seed"; the replay passes it back (run(seed=...)), so it prints the
    same things up to the new answer.  In a terminal, `on_input` asks
    for real.
  * CATCHING ERRORS: `a / b *{{if ZeroDivisionError print("...")}}*` runs the
    handler instead of stopping the script.  Errors carry Python's type
    names (DSLRuntimeError.error_type).  Limit errors can't be caught.
    `Error(x)` is a check of your own: true/false is a condition tested
    first; any other value is compared with the result (for print(...),
    with the text it is about to print).  On a question (`x = ? "..."`),
    the checks look at the answer instead and ask again until it passes:
    see ask_until_valid().
  * ASSIGNMENT DECLARES: `x = 5` changes x if it exists, and otherwise makes
    a new variable, like Python.  A new variable made inside an if/while/for
    block belongs to the function (or script) around it, so it is still
    there after the block.  `let` still makes one only in the current block.
"""

from __future__ import annotations

import sys
import time
from typing import Any, Callable

from . import ast as A
from .datatypes import (DSLDict, DSLSet, JSONValue, Key, MISSING, Matrix, bound_method, check_key, dict_get,
                        dict_has, items_of, key_text, matrix_op, method_names, set_op, to_json)
from .errors import (RENAMED_METHODS, DSLError, DSLLimitError, DSLRuntimeError, DSLSyntaxError,
                     renamed, suggest)
from . import numbers as N
from . import storage
from . import typeset as T
from . import symbolic as S
from .lexer import NUMBER_NAMES
from .parser import parse
from .timeline import AnimationFailed, Timeline

# Each script-level call uses ~10 Python frames; make room for max_depth.
sys.setrecursionlimit(max(sys.getrecursionlimit(), 8000))

MAX_WAIT_MS = 10 * 60 * 1000          # one -- delay / -- after: 10 minutes
MAX_TOTAL_WAIT_MS = 60 * 60 * 1000    # all waits in one run: 1 hour


# ---------------------------------------------------------------------------
# Runtime values
# ---------------------------------------------------------------------------

class Function:
    """A user-defined function: parameters + body + the scope it was born in."""

    __slots__ = ("name", "params", "body", "closure", "origin", "checks")

    def __init__(self, name, params, body, closure, origin=None, checks=None):
        self.name = name
        self.params = params
        self.body = body
        self.closure = closure
        self.origin = origin          # the saved script it came from (None: this one)
        self.checks = checks or {}    # {param: ParamCheck}: its type and *{{ }}* checks

    def __repr__(self):
        return f"<function {self.name}({', '.join(self.params)})>"


class ErrorCheck:
    """err_name Negative(a, b) { *{{if Error(...) handler}}* }: a stored check.

    Calling it runs the checks in order; the first whose condition is true runs
    its handler, and the call gives true.  If none fires it gives false."""

    dsl_type = "err_name"

    def __init__(self, name, params, clauses, closure, checks=None, origin=None):
        self.name = name
        self.params = params
        self.clauses = clauses
        self.closure = closure
        self.checks = checks or {}
        self.origin = origin

    def __repr__(self):
        return f"<err_name {self.name}({', '.join(self.params)})>"


class Group:
    """An interface (BDAI Script's class, written `interface Name { ... }`):
    fields with defaults plus methods.

    Calling an interface makes an Instance.  Each method runs in a scope where
    `self` is that instance.

    interface Admin(User) { ... } extends User: Admin has User's fields and
    methods too, and its own win.  In Admin's methods, super.name(...) runs
    User's version of a method.
    """

    dsl_type = "interface"

    def __init__(self, name, fields, methods, closure, origin=None, parent=None):
        self.name = name
        self.closure = closure
        self.origin = origin          # the saved script it came from (None: this one)
        self.parent = parent          # the interface it extends, or None
        self.home = {n: self for n, _ in fields}      # where each field's default is worked out
        self.owner = {n: self for n in methods}       # which interface wrote each method
        if parent is not None:
            own = dict(fields)
            merged = [(n, own.pop(n) if n in own else d) for n, d in parent.fields]
            fields = merged + list(own.items())
            self.home = {**parent.home, **self.home}
            self.owner = {**parent.owner, **self.owner}
            methods = {**parent.methods, **methods}
        self.fields = fields          # [(name, default_expr or None), ...]
        self.methods = methods        # {name: FnDecl}

    def lineage(self):
        """This interface, then the one it extends, and so on."""
        group = self
        while group is not None:
            yield group
            group = group.parent

    def bind(self, instance, method_name):
        decl = self.methods[method_name]
        owner = self.owner.get(method_name, self)
        scope = Environment(owner.closure)
        scope.define("self", instance)
        if owner.parent is not None:
            scope.define("super", Super(instance, owner.parent))
        return Function(f"{owner.name}.{method_name}", decl.params, decl.body, scope,
                        owner.origin, decl.checks)

    def __repr__(self):
        return f"<interface {self.name}>"


class Super:
    """super in a method of interface Admin(User): super.greet() is User's
    greet for this same object; super.cstr(...) runs User's constructor."""

    dsl_type = "super"

    def __init__(self, instance, group):
        self.instance = instance
        self.group = group

    @property
    def dsl_fields(self):
        return list(self.group.methods) + (["cstr"] if "__cstr__" not in self.group.methods else [])

    def dsl_member(self, name):
        if name in ("cstr", "constructor"):
            name = "__cstr__"
        if name in self.group.methods:
            return self.group.bind(self.instance, name)
        if name == "__cstr__":                   # the default constructor: fills the fields
            group, instance = self.group, self.instance

            def fill(interp, args, node):
                interp.default_cstr(group, instance, args, {}, node)
            return Builtin(f"{group.name}.__cstr__", fill, "", 0, None)
        raise KeyError(name)


class Instance:
    """One object made from an interface: `p = Point(3, 4)`."""

    def __init__(self, group):
        self.group = group
        self.fields: dict[str, Any] = {}

    @property
    def dsl_type(self):
        return self.group.name

    @property
    def dsl_fields(self):
        return list(self.fields) + [m for m in self.group.methods if m not in self.fields]

    def dsl_member(self, name):
        if name in self.fields:
            return self.fields[name]
        if name in self.group.methods:
            return self.group.bind(self, name)
        raise KeyError(name)

    def dsl_set(self, name, value):
        self.fields[name] = value

    def __repr__(self):
        inner = ", ".join(f"{k}={to_str(v, True)}" for k, v in self.fields.items())
        return f"<{self.group.name}{' ' + inner if inner else ''}>"


class Animation:
    """animate { ... }: what to play.  As a statement it starts playing (and
    the script goes on); name.run() starts a kept one, name.wait() waits for
    it to end."""

    dsl_type = "animation"
    dsl_fields = ["run", "wait"]

    def __init__(self, node, closure):
        self.node = node
        self.closure = closure
        self.playing = []             # timeline tasks started by run()

    def dsl_member(self, name):
        if name == "run":
            return Builtin("animation.run", lambda interp, args, node: interp.start_animation(self, node),
                           "animation.run() -- start playing it; the script goes on", 0, 0)
        if name == "wait":
            return Builtin("animation.wait", lambda interp, args, node: interp.wait_for(self, node),
                           "animation.wait() -- wait until it has finished playing (starting it if it isn't)",
                           0, 0)
        raise KeyError(name)

    def dsl_str(self, nested=False):
        return "<animation>"

    def __repr__(self):
        return "<animation>"


class HiddenModule:
    """A module's name after `from tools --> greet` (without self): using
    tools itself is an error that says to add self."""

    def __init__(self, module, names):
        self.module = module
        self.names = names


class Module:
    """`module name : start ... end` -- everything the body defined, under one name.

    A module written in a script waits: its body runs when the script calls
    name.run(), and only then are its members there.  (`start` is what runs
    it; saved scripts and built-in modules have none: they are ready.)"""

    dsl_type = "module"

    def __init__(self, name, members, start=None):
        self.name = name
        self.members = members        # the module scope's own variables
        self.start = start            # run() for a module written in the script
        self.ran = start is None

    @property
    def dsl_fields(self):
        return (["run"] if self.start else []) + list(self.members)

    def dsl_member(self, name):
        if name == "run" and self.start:
            return Builtin(f"{self.name}.run", lambda interp, args, node: self.start(node),
                           f"{self.name}.run() -- run the module's code; then its members are there", 0, 0)
        return self.members[name]     # KeyError -> "module has no field ..."

    def dsl_set(self, name, value):
        self.members[name] = value

    def __repr__(self):
        return f"<module {self.name}>"


class Builtin:
    """A function implemented in Python and exposed to scripts."""

    __slots__ = ("name", "fn", "doc", "min_args", "max_args", "category")

    def __init__(self, name: str, fn: Callable, doc: str = "", min_args: int = 0,
                 max_args: int | None = None, category: str = "core"):
        self.name = name
        self.fn = fn
        self.doc = doc
        self.min_args = min_args
        self.max_args = max_args
        self.category = category

    def __repr__(self):
        return f"<builtin {self.name}>"


class CustomMatch(Exception):
    """print(...) produced the text an Error("...") check is looking for."""

    def __init__(self, owner, value):
        self.owner = owner
        self.value = value


class ErrorText(str):
    """`err` inside an error handler: the message, as text.  It can still be
    called, so err("...") raises an error there too, as everywhere else."""


class SelfStr:
    """What self_str() gives: assigning it stores the name instead (see is_self_str)."""
    dsl_type = "self_str"

    def dsl_str(self, nested=False):
        return "self_str"


SELF_STR = SelfStr()


def is_self_str(value) -> bool:
    """hello = self_str or hello = self_str(): the value is the name, "hello"."""
    return value is SELF_STR or (isinstance(value, Builtin) and value.name == "self_str")


def js_number(text):
    """A string as a number, the way JavaScript's == reads it: "" is 0,
    " 3 " is 3, "Infinity" is inf, anything else that isn't a number is NaN."""
    text = text.strip()
    if text == "":
        return 0
    if text.lstrip("+-") == "Infinity":
        return float("-inf") if text.startswith("-") else float("inf")
    if "_" in text or any(w in text.lower() for w in ("inf", "nan")):
        return float("nan")
    try:
        return int(text) if text.lstrip("+-").isdigit() else float(text)
    except ValueError:
        return float("nan")


def loose_equal(a, b):
    """a == b, JavaScript's loose rules: 3 == "3" and "" == 0 and true == 1 are
    true (the string or bool becomes a number), null == undefined is true and
    each equals nothing else, and NaN equals nothing.  Lists, dicts and the rest
    are equal when their contents are."""
    a_none, b_none = a is None or a is UNDEFINED, b is None or b is UNDEFINED
    if a_none or b_none:
        return a_none and b_none
    if isinstance(a, bool) and isinstance(b, bool):
        return a == b
    if isinstance(a, bool):
        return loose_equal(int(a), b)
    if isinstance(b, bool):
        return loose_equal(a, int(b))
    num = (int, float)
    if isinstance(a, num) and isinstance(b, str):
        return a == js_number(b)
    if isinstance(a, str) and isinstance(b, num):
        return js_number(a) == b
    return a == b


class FixedFloat(float):
    """price.2f: a float that is shown with that many decimals (3.10, and 3 for
    .0f).  Only the showing changes: it keeps every decimal, so 2.6.0f shows 3
    but 2.6.0f + 0.4 is 3."""

    def __new__(cls, value, digits):
        out = super().__new__(cls, value)
        out.digits = digits
        return out


class NumberText(str):
    """n"pi": the name of a number.  num(), float() and int() turn it into the number."""

    @property
    def value(self):
        return NUMBER_NAMES[self]


class NeedInput(Exception):
    """The script asked for input and no answer is left (DSL Studio's console asks the person)."""

    def __init__(self, prompt):
        self.prompt = prompt


class TerminateSignal(Exception):
    """`-> terminate` in an error handler: the script stops here."""

    def __init__(self, line):
        self.line = line


class ReturnSignal(Exception):
    def __init__(self, value):
        self.value = value


class BreakSignal(Exception):
    pass


class ContinueSignal(Exception):
    pass


class Environment:
    """One scope.  `parent` links to the enclosing scope.

    `block` marks the scope of an if/while/for body: a variable made there
    with plain `x = ...` goes to the nearest scope that is not a block.
    `consts` holds the names declared with `const` in this scope.
    """

    __slots__ = ("vars", "parent", "block", "consts")

    def __init__(self, parent: "Environment | None" = None, block: bool = False):
        self.vars: dict[str, Any] = {}
        self.parent = parent
        self.block = block
        self.consts: set[str] = set()

    def define(self, name: str, value):
        self.vars[name] = value

    def home(self) -> "Environment":
        """Where a brand-new `x = ...` variable lives: skip block scopes."""
        env = self
        while env.block and env.parent is not None:
            env = env.parent
        return env

    def lookup(self, name: str):
        env = self
        while env is not None:
            if name in env.vars:
                return env
            env = env.parent
        return None

    def all_names(self):
        names, env = set(), self
        while env is not None:
            names |= env.vars.keys()
            env = env.parent
        return names


# ---------------------------------------------------------------------------
# Formatting values as text (used by print, str, and the web UI)
# ---------------------------------------------------------------------------

def format_number(v) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, FixedFloat):
        from decimal import ROUND_HALF_UP, Decimal
        # as written: 2.5.0f is 3 and 1.005.2f is 1.01 (halves go up, not to even)
        text = str(Decimal(repr(float(v))).quantize(Decimal(1).scaleb(-v.digits), rounding=ROUND_HALF_UP))
        return text[1:] if text.startswith("-") and float(text) == 0 else text   # -0.00 is 0.00
    if isinstance(v, int):
        return str(v)
    if v != v:
        return "NaN"
    if v in (float("inf"), float("-inf")):
        return "inf" if v > 0 else "-inf"
    if v.is_integer() and abs(v) < 1e15:
        return str(int(v))
    if abs(v) < 1e-4 or abs(v) >= 1e15:
        return f"{v:.4g}"
    short = repr(float(v))
    if "e" not in short and len(short.split(".")[1]) <= 6:
        return short.rstrip("0").rstrip(".")          # 8593295744.55, not 8593295744.549999
    return f"{v:.6f}".rstrip("0").rstrip(".")


class UndefinedType:
    """undefined: a value that was never given (different from null, which is "nothing")."""
    dsl_type = "undefined"
    _one = None

    def __new__(cls):
        if cls._one is None:
            cls._one = super().__new__(cls)
        return cls._one

    def dsl_str(self, nested=False):
        return "undefined"

    def __repr__(self):
        return "undefined"


UNDEFINED = UndefinedType()


def to_str(value, nested: bool = False) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return format_number(value)
    if isinstance(value, complex):
        return N.complex_text(value)
    if isinstance(value, Key):
        return str.__str__(value)                  # a non-quoted key: c, never "c"
    if isinstance(value, str):
        if not nested:
            return value
        return '"' + value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'
    if isinstance(value, list):
        if len(value) > 50:
            inner = ", ".join(to_str(v, True) for v in value[:50])
            return f"[{inner}, ... {len(value) - 50} more]"
        return "[" + ", ".join(to_str(v, True) for v in value) + "]"
    if isinstance(value, tuple):
        inner = ", ".join(to_str(v, True) for v in value)
        return f"({inner},)" if len(value) == 1 else f"({inner})"
    if isinstance(value, dict):
        if getattr(value, "indent", None) is not None:
            return indented(value, value.indent)            # d.indent(2): one entry a line
        return "{" + ", ".join(f"{to_str(k, True)}: {to_str(v, True)}" for k, v in value.items()) + "}"
    if hasattr(value, "dsl_str"):
        return value.dsl_str(nested)
    return repr(value)


def indented(value, width, level=0) -> str:
    """d.indent(2): a dict one entry a line; nested dicts, and lists holding
    dicts or lists, are laid out the same way, one level further in."""
    pad, inner = " " * (width * level), " " * (width * (level + 1))
    if isinstance(value, dict) and value:
        rows = [f"{inner}{to_str(k, True)}: {indented(v, width, level + 1)}" for k, v in value.items()]
        return "{\n" + ",\n".join(rows) + "\n" + pad + "}"
    if isinstance(value, list) and any(isinstance(v, (dict, list)) and v for v in value):
        rows = [inner + indented(v, width, level + 1) for v in value]
        return "[\n" + ",\n".join(rows) + "\n" + pad + "]"
    return to_str(value, True)


def stored_name(stmt):
    """The name a store block line sets (x = ..., let x = ..., const x = ...), or None."""
    if isinstance(stmt, (A.Let, A.Const)):
        return stmt.name
    if isinstance(stmt, A.ExprStmt) and isinstance(stmt.expr, A.Assign) and stmt.expr.op == "=" \
            and isinstance(stmt.expr.target, A.Name):
        return stmt.expr.target.id
    return None


def type_name(value) -> str:
    if value is None:
        return "null_type"
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, (int, float)):
        return "number"
    if isinstance(value, Key):
        return "key"
    if isinstance(value, str):
        return "string"
    if isinstance(value, list):
        return "list"
    if isinstance(value, tuple):
        return "tuple"
    if isinstance(value, dict):
        return "dict"
    if isinstance(value, (Function, Builtin)):
        return "function"
    return getattr(value, "dsl_type", type(value).__name__.lower())


def truthy(value) -> bool:
    """false, null, 0, "" and empty collections are 'falsy'; all else is true."""
    if value is None or value is False or value is UNDEFINED:
        return False
    if isinstance(value, (int, float)):
        return value != 0 and value == value          # NaN is falsy too
    if isinstance(value, (str, list, dict, tuple)):
        return len(value) > 0
    if isinstance(value, (DSLSet, Matrix)):
        return value.dsl_len() > 0
    if N.is_special(value):
        return bool(value)
    return True


# ---------------------------------------------------------------------------
# The interpreter
# ---------------------------------------------------------------------------

class Interpreter:
    def __init__(self, max_steps: int = 2_000_000, max_seconds: float = 5.0,
                 max_depth: int = 120, max_output: int = 2000):
        self.max_steps = max_steps
        self.max_seconds = max_seconds
        self.max_depth = max_depth
        self.max_output = max_output
        self.silent = 0                          # > 0 inside returned f(...)
        # store { ... }: what earlier runs kept ({"page": {...}, "forever": {...}},
        # see storage.py).  Set it before run(); after a run that finished,
        # it holds what is stored now (the REPL keeps one interpreter, so its
        # page store lasts as long as the REPL).
        self.saved = storage.empty()
        self.stored = storage.empty()
        self.kept = {}                           # name -> (kind, env, Store node) this run
        self.steps = 0
        self.depth = 0
        self.output: list[dict] = []        # [{"type": "text", "text": ...}, ...]
        self.globals = Environment()
        self.call_env = self.globals
        self.waited_ms = 0.0                # total of every -- delay / -- after
        self.input_lines: list[str] = []    # answers for ?, in order
        self.on_input: Callable[[str], str] | None = None   # set by the terminal runner
        self.ask: bool = False              # out of answers: stop and ask (DSL Studio's console)
        self.print_checks: list[list] = []  # Error("text") checks watching print()
        # import: importer(name) -> (saved name, source) or None.  The web app
        # looks in the user's saved scripts; the terminal looks for name.bdai.
        self.importer: Callable[[str], tuple[str, str] | None] | None = None
        self.file: str | None = None        # the saved script running now (None: the main one)
        self._modules: dict[str, Module] = {}   # saved name -> its module, imported once
        self._importing: list[str] = []     # imports in progress, to catch a cycle
        self._deadline = 0.0
        from .http import HttpClient
        self.http = HttpClient()            # requests.get(...): public addresses only
        from .builtins import install       # local import avoids a cycle
        install(self)
        self._builtins = dict(self.globals.vars)   # what an imported script starts with

    # -- public API ---------------------------------------------------------
    def run(self, source: str, stdin: str | list[str] | None = None, seed: int | None = None) -> dict:
        """Parse and execute a program.  Never raises: errors are returned.

        stdin: the answers for `?`: text with one per line, or a list.
        With `ask` set, running out of answers stops the script and the result's
        "input" holds the prompt to show; otherwise it is an error.
        """
        started = time.perf_counter()
        self._deadline = started + self.max_seconds
        self.steps = 0
        self.waited_ms = 0.0
        self.http.reset()
        import random as _random
        self.seed = _random.SystemRandom().randrange(2 ** 31) if seed is None else int(seed)
        self._rng.seed(self.seed)                # new numbers each run; the same seed, the same numbers
        if isinstance(stdin, list):
            self.input_lines = list(stdin)
        else:
            self.input_lines = stdin.split("\n") if stdin else []
        error = None
        result = None
        waiting = None
        terminated = None
        self.timeline = Timeline(self.emit)
        self.stored = {kind: dict(entries) for kind, entries in self.saved.items()}
        self.kept = {}
        try:
            try:
                program = parse(source)
                for stmt in program.body:
                    result = self.execute(stmt, self.globals)
                self.timeline.finish()               # the animations still playing play to the end
            except AnimationFailed as failed:        # an animation stopped with an error
                raise failed.error from None
        except NeedInput as need:
            waiting = {"prompt": need.prompt}
            result = None
        except TerminateSignal as stop:
            terminated = {"line": stop.line}    # stopped on purpose: not an error
            result = None
        except DSLError as exc:
            error = exc
        except ReturnSignal:
            error = DSLRuntimeError("'return' used outside of a function")
        except (BreakSignal, ContinueSignal):
            error = DSLRuntimeError("'break'/'continue' used outside of a loop")
        except RecursionError:
            error = DSLLimitError("Recursion too deep")
        finally:
            self.timeline.close()
        store = None
        if waiting is None:                      # a run waiting for an answer runs again: keep nothing yet
            try:
                store = self.finish_store()
                self.saved = store
            except DSLError as exc:
                error = error or exc
        return {
            "ok": error is None,
            "output": self.output,
            "result": None if result is None or result is UNDEFINED else to_str(result, True),
            "input": waiting,               # {"prompt": ...}: waiting for an answer
            "terminated": terminated,       # {"line": n}: a handler's -> terminate stopped it
            "error": None if error is None else {**error.to_dict(),
                                                 "pretty": error.format_with_source(source)},
            "steps": self.steps,
            "ms": round((time.perf_counter() - started) * 1000, 2),
            "seed": self.seed,              # pass it back to replay with the same random numbers
            "store": store,                 # what store { } keeps now (None: unchanged)
        }

    # -- store { ... } ------------------------------------------------------
    def exec_Store(self, node, env):
        """The first `name = ...` (or let/const) of each name sets its value the
        first time; on later runs the stored value is brought back instead and
        that line is skipped.  Everything else in the block runs every time."""
        kind = "forever" if node.forever else "page"
        other = "page" if node.forever else "forever"
        firsts, names = {}, []
        for i, stmt in enumerate(node.body):
            name = stored_name(stmt)
            if name is not None and name not in names:
                names.append(name)
                firsts[i] = name

        def find_interface(name):
            scope = env.lookup(name)
            return scope.vars[name] if scope else None

        for i, stmt in enumerate(node.body):
            name = firsts.get(i)
            if name is not None:
                for where in (kind, other):     # (moved between store and store ->: keep it)
                    if name in self.stored[where]:
                        self.tick(stmt)
                        try:
                            value = storage.decode(self.stored[where][name], name, find_interface)
                        except storage.StoreError as exc:
                            self.error(stmt, str(exc), "StoreError")
                        self.restore(stmt, env, name, value)
                        break
                else:
                    self.execute(stmt, env)
                continue
            self.execute(stmt, env)
        for name in names:
            self.kept[name] = (kind, env, node)
            self.keep(name)                     # can it be kept? say so here, not at the end

    def exec_Once(self, node, env):
        """Run the body unless an earlier run (or this one) already did: the
        name is a stored variable, true once the body has run."""
        kind = "forever" if node.forever else "page"
        done = False
        for where in (kind, "page" if node.forever else "forever"):
            if node.name in self.stored[where]:
                try:
                    done = truthy(storage.decode(self.stored[where][node.name], node.name, lambda _: None))
                except storage.StoreError:
                    done = False
                break
        if not done:
            self.execute_block(node.body, Environment(env, block=True))
        self.assign_name(node, env, node.name, True)
        self.kept[node.name] = (kind, env, node)
        self.keep(node.name)

    def restore(self, stmt, env, name, value):
        if isinstance(stmt, A.Let):
            env.define(name, value)
        elif isinstance(stmt, A.Const):
            env.define(name, value)
            env.consts.add(name)
        else:
            self.assign_name(stmt.expr, env, name, value)

    def keep(self, name):
        """Store the current value of a kept name (StoreError if it can't be)."""
        kind, env, node = self.kept[name]
        scope = env.lookup(name)
        if scope is None:
            return
        try:
            data = storage.encode(scope.vars[name], name)
        except storage.StoreError as exc:
            self.error(node, str(exc), "StoreError")
        self.stored["page" if kind == "forever" else "forever"].pop(name, None)
        self.stored[kind][name] = data

    def finish_store(self) -> dict:
        """At the end of a run: the kept names' values as they are now."""
        for name in list(self.kept):
            self.keep(name)
        for kind in storage.KINDS:
            if storage.size(self.stored[kind]) > storage.MAX_STORED:
                node = next((n for k, _, n in self.kept.values() if k == kind), None)
                raise DSLRuntimeError(f"Too much is stored (the limit is {storage.MAX_STORED // 1000} KB): "
                                      "store less, or remove what you no longer need",
                                      node and node.line, node and node.col, "StoreError")
        return self.stored

    def remove_stored(self, names=None):
        """remove / reset(): forget everything stored; remove a, b: those names."""
        if not names:
            self.stored = storage.empty()
            self.kept = {}
            return
        for name in names:
            for kind in storage.KINDS:
                self.stored[kind].pop(name, None)
            self.kept.pop(name, None)

    def exec_Remove(self, node, env):
        self.remove_stored(node.names)

    def emit(self, item: dict):
        if self.silent:                          # inside returned f(...): nothing is shown
            return
        if len(self.output) >= self.max_output:
            raise DSLLimitError(f"Too much output (limit {self.max_output} items)")
        self.output.append(item)

    def print(self, text: str, **extra):
        for check in self.print_checks:     # Error("...") checks: stop before printing
            for value in check:
                if not isinstance(value, bool) and to_str(value) == text:
                    raise CustomMatch(check, value)
        self.emit({"type": "text", "text": text, **extra})

    def define_builtin(self, name, fn, doc="", min_args=0, max_args=None, category="core"):
        self.globals.define(name, Builtin(name, fn, doc, min_args, max_args, category))

    # -- the step counter: our sandbox --------------------------------------
    def tick(self, node):
        self.steps += 1
        if self.steps > self.max_steps:
            raise DSLLimitError(f"Step limit exceeded ({self.max_steps:,} steps). "
                                "Infinite loop?", node.line, node.col)
        if self.steps % 2000 == 0 and time.perf_counter() > self._deadline:
            raise DSLLimitError(f"Time limit exceeded ({self.max_seconds}s)",
                                node.line, node.col)

    def error(self, node, message, error_type=None):
        raise DSLRuntimeError(message, node.line, node.col, error_type)

    # -- statements ---------------------------------------------------------
    def execute(self, node, env):
        self.tick(node)
        method = getattr(self, "exec_" + type(node).__name__)
        return method(node, env)

    def execute_block(self, body, env):
        for stmt in body:
            self.execute(stmt, env)

    def exec_ExprStmt(self, node, env):
        value = self.eval(node.expr, env)
        if isinstance(value, Animation) and isinstance(node.expr, (A.Animate, A.Call)):
            self.start_animation(value, node)          # animate { ... } / dot_load(10): it plays
            return None
        if isinstance(node.expr, A.Inline):           # inline ... on its own line: show it
            self.print_math([value])
        elif isinstance(node.expr, A.InlineLine):     # inline "=>", x = 2
            self.print_math(value)
        return value

    def eval_Inline(self, node, env):
        token = T.EVALUATE.set(lambda expr: self.eval(expr, env))      # for @{...}
        raw = T.RAW.set(node.raw)
        try:
            shown, shown_rhs = T.without_fixed(node.expr), [T.without_fixed(side) for side in node.rhs]
            if node.raw:                                               # inline _ ...: as written
                expr, rhs = shown, shown_rhs
            elif node.simplify:                                          # inline [ ... ]
                expr, rhs = T.simplify_inline(shown, shown_rhs)
            elif node.compute:          # inline 1 / 3 + 1 / 6 = : the sum as written, then its value
                expr, rhs = shown, shown_rhs
            else:                                                      # 2 + 3 is 5; x + 2x stays
                expr, rhs = T.fold_numbers(shown), [T.fold_numbers(side) for side in shown_rhs]
            box = self.solutions_box(node, expr, rhs, env)
            answer = box is not None                     # a solve's answers: always in a box
            if box is None:
                box = T.layout(expr, format_number)
                for side in rhs:
                    box = ("row", [box, ("mo", "="), T.layout(side, format_number)])
            if node.compute:
                value = self.eval(node.expr, env)
                value = float(value) if isinstance(value, S.Held) else value     # @(2 * pi) = 6.283185
                box = ("row", [box, ("mo", "="), T.value_box(value, format_number)])
        except DSLRuntimeError as exc:
            if exc.line is None:
                exc.line, exc.col = node.line, node.col
            raise
        finally:
            T.EVALUATE.reset(token)
            T.RAW.reset(raw)
        steps = box[0] == "table" and box[2] == "steps"   # algebra.steps: its last line boxed
        return T.MathValue(box, node.boxed or answer or steps)

    def eval_Fixed(self, node, env):
        """price.2f: the number, shown with 2 decimals; a float even with .0f."""
        value = self.eval(node.expr, env)
        if isinstance(value, NumberText):
            value = value.value                          # n"pi".2f is 3.14
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            self.error(node, f".{node.digits}f shows a number with {node.digits} decimals; "
                             f"this is a {type_name(value)}", "TypeError")
        if value != value or value in (float("inf"), float("-inf")):
            return float(value)                      # NaN and inf have no decimals
        return FixedFloat(float(value), node.digits)

    def solutions_box(self, node, expr, rhs, env):
        """inline @{trig.solve(...)} or inline x = @{calc.solve(...)}: x = π/6, 5π/6
        (no list brackets), or "no solution", drawn in a box (in inline only:
        print(trig.solve(...)) is plain text).  None for any other inline."""
        if node.compute or node.simplify:
            return None
        if not rhs and isinstance(node.expr, A.Splice):
            lhs, splice = None, node.expr
        elif len(node.rhs) == 1 and isinstance(node.rhs[0], A.Splice):
            lhs, splice = expr, node.rhs[0]
        else:
            return None
        value = self.eval(splice.expr, env)
        if lhs is None and getattr(value, "solved", False) and isinstance(value, dict):
            return T.value_box(value, format_number)         # algebra.solve of a system: x = 2, y = 1
        if not isinstance(value, S.Solutions):
            cached = [value]                     # laid out as usual, without working it out again
            T.EVALUATE.set(lambda e: cached.pop() if e is splice.expr and cached else self.eval(e, env))
            return None
        return T.solution_box(value, None if lhs is None else T.layout(lhs, format_number), format_number)

    def eval_Hold(self, node, env):
        """@(2 * pi): the number, remembering how it was written."""
        value = self.eval(node.expr, env)
        if isinstance(value, S.Held):
            return value
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            self.error(node, f"@(...) keeps a number as it was written, like @(2 * pi); "
                             f"this is a {type_name(value)}", "TypeError")
        return S.Held(value, node.expr)

    def eval_Eqtn(self, node, env):
        """eqtn x + 1 + y = 0: each side worked out as a formula.  A letter with
        no value is a maths symbol here (as if it were x = inline_var)."""
        from .lint import _children

        def every(n):
            for child in _children(n):
                yield child
                yield from every(child)
        nodes = list(every(node))
        callees = {id(n.callee) for n in nodes if isinstance(n, A.Call)}
        letters = Environment(env)
        for n in nodes:
            if isinstance(n, A.Name) and id(n) not in callees and env.lookup(n.id) is None:
                letters.define(n.id, S.Symbolic.symbol(n.id))
        sides = []
        for side in node.sides:
            value = self.eval(side, letters)
            if isinstance(value, bool) or not isinstance(value, (int, float, complex, S.Symbolic)):
                self.error(side, f"Each side of an eqtn is a formula or a number, not a {type_name(value)}",
                           "TypeError")
            sides.append(value)
        return S.Equation(sides)

    def eval_InlineLine(self, node, env):
        return [self.eval(part, env) for part in node.parts]

    def eval_Splice(self, node, env):
        return self.eval(node.expr, env)              # (inline 2 * @{q} = works it out too)

    def print_math(self, values):
        """A line with maths on it: print("Area:", inline pi * r ** 2)."""
        parts = [v.part() if isinstance(v, T.MathValue) else {"text": to_str(v)} for v in values]
        text = " ".join(p["text"].strip() for p in parts)
        for check in self.print_checks:
            for value in check:
                if not isinstance(value, bool) and to_str(value) == text:
                    raise CustomMatch(check, value)
        self.emit({"type": "math", "parts": parts, "text": text})

    def exec_Let(self, node, env):
        if node.name in env.consts:
            self.error(node, f"'{node.name}' is a constant (const), so it can't be declared again")
        if node.name in env.vars and not isinstance(env.vars[node.name], Builtin):
            if env is not self.globals:
                self.error(node, f"'{node.name}' is already declared in this scope; "
                                 f"use '{node.name} = ...' to change it")
        env.define(node.name, self.eval_value(node.value, env, node.name))

    def exec_Const(self, node, env):
        if node.name in env.consts:
            self.error(node, f"'{node.name}' is already a constant")
        if node.name in env.vars and env is not self.globals \
                and not isinstance(env.vars[node.name], Builtin):
            self.error(node, f"'{node.name}' is already declared in this scope")
        env.define(node.name, self.eval_value(node.value, env, node.name))
        env.consts.add(node.name)

    def exec_MatrixDecl(self, node, env):
        rows = self.eval(node.rows, env)
        cols = self.eval(node.cols, env)
        for what, n in (("rows", rows), ("columns", cols)):
            if not isinstance(n, int) or isinstance(n, bool) or n < 1:
                self.error(node, f"The number of {what} must be a whole number of 1 or more, "
                                 f"got {to_str(n, True)}")
        if len(node.data) != rows:
            self.error(node, f"{node.name}({rows} * {cols}) needs {rows} rows, but "
                             f"{len(node.data)} {'is' if len(node.data) == 1 else 'are'} given")
        data = []
        for i, row_node in enumerate(node.data, 1):
            row = self.eval(row_node, env)
            if len(row) != cols:
                self.error(row_node, f"row{i} has {len(row)} values, but {node.name}({rows} * {cols}) "
                                     f"needs {cols} in every row")
            data.append(row)
        try:
            matrix = Matrix.build(data)
        except DSLRuntimeError as exc:
            self.error(node, exc.message)
        self.assign_name(node, env, node.name, matrix)

    def exec_ChainEnd(self, node, env):
        return None

    def exec_ErrNameDecl(self, node, env):
        env.define(node.name, ErrorCheck(node.name, node.params, node.clauses, env,
                                         node.checks, self.file))

    def run_check(self, check, args, node):
        """Negative(x, y): the first check that fires runs its handler; true if one did."""
        if len(args) != len(check.params):
            self.error(node, f"{check.name}() takes {len(check.params)} arguments, got {len(args)}")
        scope = Environment(check.closure)
        for name, value in zip(check.params, args):
            scope.define(name, value)
        if check.checks:
            caught = self.check_params(check, scope, node)
            if caught is not None:
                self.handle(*caught, scope)
                return True
        for _, arg, handler, _ in check.clauses:
            if truthy(self.eval(arg, scope)):
                self.handle(handler, f"{check.name}(...) check failed", scope)
                return True
        return False

    def exec_FnDecl(self, node, env):
        env.define(node.name, Function(node.name, node.params, node.body, env, self.file,
                                       node.checks))

    def exec_Return(self, node, env):
        raise ReturnSignal(UNDEFINED if node.value is None else self.eval(node.value, env))

    def eval_Seq(self, node, env):
        """a || b: each in turn; the group's value is the last one's."""
        value = None
        for part in node.parts:
            value = self.eval(part, env)
        return value

    def eval_Returned(self, node, env):
        """returned f(2): call it with everything it would show (print, inline,
        clr_scrn) and its waits left out, and give back what it returns."""
        self.silent += 1
        try:
            return self.eval(node.call, env)
        finally:
            self.silent -= 1

    def exec_If(self, node, env):
        for cond, body in node.branches:
            if truthy(self.eval(cond, env)):
                self.execute_block(body, Environment(env, block=True))
                return
        if node.else_body is not None:
            self.execute_block(node.else_body, Environment(env, block=True))

    def exec_While(self, node, env):
        while truthy(self.eval(node.cond, env)):
            try:
                self.execute_block(node.body, Environment(env, block=True))
            except BreakSignal:
                break
            except ContinueSignal:
                continue

    def exec_LoopBlock(self, node, env):
        times = self.eval(node.times, env)
        if isinstance(times, float) and times.is_integer():
            times = int(times)
        if isinstance(times, bool) or not isinstance(times, int) or times < 0:
            self.error(node, f"loopbl needs a whole number of times, 0 or more, not {to_str(times, True)}: "
                             "loopbl(3) { ... }", "TypeError")
        for count in range(1, times + 1):
            self.tick(node)
            scope = Environment(env, block=True)
            scope.define("blcntr", count)          # which time this is: 1, 2, 3, ...
            try:
                self.execute_block(node.body, scope)
            except BreakSignal:
                break
            except ContinueSignal:
                continue

    def exec_For(self, node, env):
        iterable = self.eval(node.iterable, env)
        if isinstance(iterable, dict):
            iterable = list(iterable.keys())
        elif isinstance(iterable, tuple):
            iterable = list(iterable)
        elif isinstance(iterable, str):
            iterable = list(iterable)
        elif hasattr(iterable, "dsl_iter"):
            iterable = iterable.dsl_iter()
        elif not isinstance(iterable, list):
            self.error(node, f"Cannot loop over a {type_name(iterable)}")
        for item in list(iterable):
            scope = Environment(env, block=True)
            self.bind_loop(node, scope, item)
            try:
                self.execute_block(node.body, scope)
            except BreakSignal:
                break
            except ContinueSignal:
                continue

    def bind_loop(self, node, scope, item):
        """for x in ...: x = item.  for key, value in ...: unpack the item."""
        if node.names is None:
            scope.define(node.var, item)
            return
        if isinstance(item, tuple):
            item = list(item)
        if not isinstance(item, list):
            self.error(node, f"for {', '.join(node.names)} in ... needs each item to be a list of "
                             f"{len(node.names)}, like the (key, value) pairs of d.items(); "
                             f"this item is a {type_name(item)}", "TypeError")
        if len(item) != len(node.names):
            self.error(node, f"for {', '.join(node.names)} in ... needs {len(node.names)} values "
                             f"in each item, but one has {len(item)}: {to_str(item, True)}",
                       "ValueError")
        for name, value in zip(node.names, item):
            scope.define(name, value)

    def exec_Try(self, node, env):
        """try { } except ValueError as e { } except { } finally { }

        The first `except` whose type matches runs, with `err` (and the
        `as` name) holding the message.  `finally` always runs last."""
        try:
            try:
                self.execute_block(node.body, Environment(env, block=True))
            except DSLLimitError:
                raise                                   # the sandbox's limits can't be caught
            except DSLRuntimeError as exc:
                for kind, alias, body in node.handlers:
                    if kind in (None, "Error", exc.error_type):
                        scope = Environment(env, block=True)
                        scope.define("err", ErrorText(exc.message))
                        if alias:
                            scope.define(alias, ErrorText(exc.message))
                        self.execute_block(body, scope)
                        break
                else:
                    raise
        finally:
            if node.finally_body is not None:
                self.execute_block(node.finally_body, Environment(env, block=True))

    # -- waits, interfaces and modules -------------------------------------
    def wait(self, node, env, ms_node=None):
        self.pause(node, self.eval(ms_node or node.ms, env))

    def pause(self, node, ms):
        if not isinstance(ms, (int, float)) or isinstance(ms, bool):
            self.error(node, f"time() needs a number of milliseconds, not a {type_name(ms)}")
        if ms != ms or ms < 0:
            self.error(node, "time() can't be negative")
        if ms > MAX_WAIT_MS:
            self.error(node, f"time() is limited to {MAX_WAIT_MS} ms (10 minutes)")
        if self.timeline.now + ms > MAX_TOTAL_WAIT_MS:
            raise DSLLimitError("All the waits together come to more than an hour",
                                node.line, node.col)
        if self.silent:                          # returned f(...) doesn't wait
            return
        depth = self.depth                       # each animation has its own call depth
        self.timeline.wait(ms)
        self.depth = depth
        self.waited_ms = self.timeline.now

    # -- animations ----------------------------------------------------------
    def eval_Animate(self, node, env):
        return Animation(node, env)

    def exec_Start(self, node, env):
        """-- animate ... / a chain on a -- line: start it; the script goes on."""
        self.start_animation(self.eval(node.animation, env), node)

    def start_animation(self, animation, node):
        if not isinstance(animation, Animation):
            self.error(node, f"Only an animation can be played, not a {type_name(animation)}", "TypeError")
        animation.playing = [t for t in animation.playing if not t.done]
        task = self.timeline.spawn(lambda: self.play(animation, node))
        animation.playing.append(task)
        return None

    def wait_for(self, animation, node):
        """name.wait(): the running task waits (on the clock) until name has
        finished; one that isn't playing yet starts now."""
        if self.timeline.current in animation.playing:
            self.error(node, "An animation can't wait for itself to end")
        if not any(not t.done for t in animation.playing):
            self.start_animation(animation, node)
        depth = self.depth
        for task in list(animation.playing):
            self.timeline.join(task)
        self.depth = depth
        self.waited_ms = self.timeline.now
        return None

    def play(self, animation, node):
        """Play an animation in the running task: every line in turn, then
        the block's loop() while ... again."""
        self.depth = 0
        node = animation.node
        local = Environment(animation.closure, block=True)
        times = 1
        while True:
            local.define("times", times)
            if times > 1:
                if not truthy(self.eval(node.loop, local)):
                    return
                self.tick(node)
            for line in node.lines:
                self.exec_Steps(line, local)
            if node.loop is None:
                return
            times += 1

    def exec_Steps(self, node, env):
        """One line of steps; loop() while ... plays it again (`times` is the round)."""
        if node.loop is None:
            for step in node.steps:
                self.step(step, env, node)
            return None
        local = Environment(env, block=True)
        times = 1
        while True:
            local.define("times", times)
            if times > 1:
                if not truthy(self.eval(node.loop, local)):
                    if node.clear_at_end:               # the animation is over
                        self.emit({"type": "clear"})
                    return None
                self.tick(node)
            for step in node.steps:
                self.step(step, local, node)
            times += 1

    def step(self, step, env, node):
        kind = step[0]
        if kind == "clear":
            self.emit({"type": "clear"})
        elif kind == "wait":
            self.pause(node, self.eval(step[1], env))
        elif kind == "do":
            self.execute(step[1], env)
        elif kind == "after":
            self.pause(node, self.eval(step[1], env))
            if isinstance(step[2], list):               # after time(ms) { block }
                self.execute_block(step[2], Environment(env, block=True))
            else:
                self.step(step[2], env, node)
        else:                                           # ("show", expr, ms)
            self.show_step(step[1], step[2], env, node)

    def show_step(self, expr, ms_node, env, node):
        """Something to show on the same line ("inline" text items), then its wait."""
        value = self.eval(expr, env)
        ms = None if ms_node is None else self.eval(ms_node, env)
        if isinstance(value, Animation):                # animate ... inside: played in its place
            self.play(value, node)
        elif isinstance(value, list):                   # "...".char(): one item at a time
            if isinstance(ms, list) and len(ms) != len(value):
                self.error(node, f"time() has {len(ms)} waits for {len(value)} things to "
                                 "show: give one wait for each", "ValueError")
            for i, item in enumerate(value):
                self.emit({"type": "text", "text": to_str(item), "inline": True})
                if ms is not None:
                    self.pause(node, ms[i] if isinstance(ms, list) else ms)
            return
        elif value is not None and value is not UNDEFINED:
            if isinstance(ms, list):
                self.error(node, "time([...]) gives a wait for each thing to show, so show a "
                                 'list, e.g. -- animate "...".char() after time([300, 500, 900])',
                           "TypeError")
            self.emit({"type": "text", "text": to_str(value), "inline": True})
        if ms is not None:
            if isinstance(ms, list):
                self.error(node, "time([...]) gives a wait for each thing to show, so show a list", "TypeError")
            self.pause(node, ms)

    def eval_GroupDecl(self, node, env):
        """interface Name { ... } as a value, e.g. in a dict: {"cls": interface Point { ... }}."""
        parent = None
        if node.parent is not None:              # interface Admin(User): find User
            scope = env.lookup(node.parent)
            parent = scope.vars[node.parent] if scope else None
            if not isinstance(parent, Group):
                what = "nothing by that name" if scope is None else f"a {type_name(parent)}"
                self.error(node, f"Interface {node.name} extends {node.parent}, but {node.parent} is {what}: "
                                 f"define interface {node.parent} {{ ... }} first"
                           + (suggest(node.parent, env.all_names()) if scope is None else ""), "NameError")
        return Group(node.name, node.fields, {m.name: m for m in node.methods}, env, self.file, parent)

    def exec_GroupDecl(self, node, env):
        env.define(node.name, self.eval_GroupDecl(node, env))

    def instantiate(self, group, args, node, named=None):
        instance = Instance(group)
        for name, default in group.fields:
            value = None if default is None else self.eval(default, group.home.get(name, group).closure)
            instance.fields[name] = name if is_self_str(value) else value   # title = self_str: "title"
        if "__cstr__" in group.methods:
            self.call(group.bind(instance, "__cstr__"), args, node, named)
        else:
            self.default_cstr(group, instance, args, named or {}, node)
        return instance

    def default_cstr(self, group, instance, args, named, node):
        """The __cstr__ every interface has when it doesn't write one: the values
        fill the fields in order (Point(3, 4) sets x and y), or by name
        (Point(y = 4)); plain values fill the fields not named, in order
        (Point(y = 4, 3) sets x = 3); a field left out keeps its default."""
        names = [name for name, _ in group.fields]
        shown = f"{group.name}({', '.join(names)})"
        for name in named:
            if name not in names:
                self.error(node, f"{group.name} has no field called '{name}'. Its fields: "
                                 f"{', '.join(names) or 'none'}" + suggest(name, names))
        free = [name for name in names if name not in named]   # Point(y = 4, 3): x = 3
        if len(args) > len(free):
            self.error(node, f"{shown} takes at most {len(names)} value{'' if len(names) == 1 else 's'}, "
                             f"got {len(args) + len(named)}"
                       + (f" ({', '.join(named)} given by name)" if named else "")
                       + ("" if names else f": {group.name} has no fields, so write {group.name}()"))
        for name, value in [*zip(free, args), *named.items()]:
            instance.fields[name] = value

    def exec_ModuleDecl(self, node, env):
        """module name : start ... end -- nothing runs yet: name.run() runs the body."""
        module = Module(node.name, {})

        def start(call_node):
            scope = Environment(env)
            try:
                self.execute_block(node.body, scope)
            except ReturnSignal:
                self.error(node, "'return' can't be used directly inside a module")
            except (BreakSignal, ContinueSignal):
                self.error(node, "'break'/'continue' can't be used directly inside a module")
            if "run" in scope.vars:
                self.error(node, f"A module can't define 'run': {node.name}.run() is what runs the module. "
                                 "Give it another name, such as start or main")
            module.members = scope.vars             # shared: tools.factor = 10 reaches its functions
                                                    # (run() again: a fresh scope, a fresh start)
            module.ran = True
            return module                           # anim.run().countdown(3)
        module.start, module.ran = start, False
        env.define(node.name, module)

    def not_run(self, node, module):
        self.error(node, f"The module '{module.name}' hasn't run yet: call {module.name}.run() first. "
                         "A module's code runs only when you call run()", "AttributeError")

    def exec_FromModule(self, node, env):
        """from tools --> greet, add: those members, called as greet() and add().
        Without self the name tools is hidden here afterwards (tools.x is an
        error that says to add self); with self it stays."""
        scope = env.lookup(node.name)
        if scope is None:
            self.error(node, f"Undefined module '{node.name}'." + suggest(node.name, env.all_names()))
        module = scope.vars[node.name]
        module = module.module if isinstance(module, HiddenModule) else module
        if not isinstance(module, Module):
            self.error(node, f"'{node.name}' is a {type_name(module)}, not a module")
        if not module.ran:
            self.not_run(node, module)
        for name in node.names:
            if name not in module.members:
                self.error(node, f"The module '{node.name}' has no '{name}'."
                           + (suggest(name, module.members) or
                              f" It has: {', '.join(module.members) or 'nothing'}"), "ImportError")
        for name in node.names:
            env.define(name, module.members[name])
        env.define(node.name, module if node.keep else HiddenModule(module, node.names))

    def exec_Use(self, node, env):
        scope = env.lookup(node.name)
        if scope is None:
            self.error(node, f"Undefined module '{node.name}'." + suggest(node.name, env.all_names()))
        module = scope.vars[node.name]
        module = module.module if isinstance(module, HiddenModule) else module
        if not isinstance(module, Module):
            self.error(node, f"'{node.name}' is a {type_name(module)}, not a module")
        if not module.ran:
            self.not_run(node, module)
        for name, value in module.members.items():
            env.define(name, value)

    def exec_Import(self, node, env):
        module = self.import_module(node)
        if node.names is None:                      # import tools [as t]
            env.define(node.alias or node.module, module)
        elif node.names == ["*"]:                   # from tools import *
            for name, value in module.members.items():
                if not name.startswith("_"):
                    env.define(name, value)
        else:                                       # from tools import a, b
            for name in node.names:
                if name not in module.members:
                    self.error(node, f"The saved script \"{module.name}\" has no '{name}'."
                               + suggest(name, module.members), "ImportError")
                env.define(name, module.members[name])

    def import_module(self, node):
        """Find, run (once) and return the saved script `node.module` names.

        `import requests` is the built-in web module, as in Python."""
        builtin_module = self._builtins.get(node.module)
        if isinstance(builtin_module, Module):
            return builtin_module
        if self.importer is None:
            self.error(node, "import works with your saved scripts: run this in DSL Studio "
                             "(or, in the terminal, keep name.bdai next to this file)",
                       "ImportError")
        found = self.importer(node.module)
        if found is None:
            self.error(node, f"There is no saved script called \"{node.module}\". "
                             "Save it in DSL Studio first (My scripts)", "ImportError")
        name, source = found
        if name in self._modules:
            return self._modules[name]
        if name in self._importing:
            chain = " -> ".join(self._importing + [name])
            self.error(node, f"Import cycle: {chain}. Two scripts can't import each other",
                       "ImportError")
        try:
            program = parse(source)
        except DSLSyntaxError as exc:
            self.error(node, f"The saved script \"{name}\" has a mistake on line {exc.line}: "
                             f"{exc.message}", "ImportError")
        base = Environment()
        base.vars = dict(self._builtins)            # built-ins only: not this script's names
        scope = Environment(base)
        caller_file, self.file = self.file, name
        self._importing.append(name)
        try:
            self.execute_block(program.body, scope)
        except ReturnSignal:
            self.error(node, f"'return' can't be used outside a function (in \"{name}\")")
        except (BreakSignal, ContinueSignal):
            self.error(node, f"'break'/'continue' can't be used outside a loop (in \"{name}\")")
        except DSLError as exc:
            self.relocate(exc, node, name)
            raise
        finally:
            self._importing.pop()
            self.file = caller_file
        module = Module(name, scope.vars)
        self._modules[name] = module
        return module

    @staticmethod
    def relocate(exc, node, origin):
        """An error from another script: point at the line here that led to it."""
        if exc.line is not None:
            where = "this script" if origin is None else f'"{origin}"'
            exc.message = f"{exc.message} (in {where}, line {exc.line})"
            exc.args = (exc.message,)
        exc.line, exc.col = node.line, node.col

    def exec_Break(self, node, env):
        raise BreakSignal()

    def exec_Continue(self, node, env):
        raise ContinueSignal()

    # -- expressions --------------------------------------------------------
    def eval(self, node, env):
        self.tick(node)
        return getattr(self, "eval_" + type(node).__name__)(node, env)

    def eval_Number(self, node, env):
        return node.value

    def eval_UnitNumber(self, node, env):
        return N.make(node.unit, node.value)

    def eval_String(self, node, env):
        return node.value

    def eval_Bool(self, node, env):
        return node.value

    def eval_Null(self, node, env):
        return None

    def eval_Undefined(self, node, env):
        return UNDEFINED

    def eval_Name(self, node, env):
        scope = env.lookup(node.id)
        if scope is None and node.id == "this":
            self.error(node, "this is the dict it is written in: { a: 1, b: this.a + 1 }. "
                             "Outside a dict { } there is no this", "NameError")
        if scope is None:
            self.error(node, f"Undefined variable '{node.id}'."
                       + (renamed(node.id) or suggest(node.id, env.all_names())))
        value = scope.vars[node.id]
        if isinstance(value, HiddenModule):
            names = ", ".join(value.names)
            self.error(node, f"'{node.id}' was brought in with from {node.id} --> {names}, which "
                             f"brings only {names}. To use {node.id} itself as well, write "
                             f"from {node.id} --> {names}, self", "NameError")
        return value

    def eval_ListLit(self, node, env):
        return [self.eval(item, env) for item in node.items]

    def eval_DictLit(self, node, env):
        out = DSLDict()
        env = Environment(env)
        env.define("this", out)                     # { a: 1, b: this.a + 1 }: the dict itself
        for key, value in node.pairs:
            if not isinstance(key, Key):            # "a", 1, (1, 2), nq c: the key is a value
                key = self.eval(key, env)
                try:
                    check_key(key)
                except DSLRuntimeError as exc:
                    self.error(node, exc.message, exc.error_type)
            if isinstance(value, A.FnLit) and value.name == "<lambda>" and isinstance(key, str):
                value = A.FnLit(value.params, value.body, str.__str__(key), value.checks,
                                line=value.line, col=value.col)   # {method: define() { }}: named method
            item = self.eval(value, env)
            if is_self_str(item):                      # {colour: self_str}: "colour"
                if not isinstance(key, str):
                    self.error(node, f"self_str needs a name to give, and {to_str(key, True)} is not a name",
                               "TypeError")
                item = str.__str__(key)
            out[key] = item
        return out

    def eval_TupleLit(self, node, env):
        return tuple(self.eval(item, env) for item in node.items)

    def eval_KeyLit(self, node, env):
        return Key(node.name)

    def eval_JsonLit(self, node, env):
        try:
            return JSONValue(to_json(self.eval(node.expr, env)))
        except DSLRuntimeError as exc:
            self.error(node, exc.message, exc.error_type)

    def eval_NamedArg(self, node, env):
        self.error(node, "name = value only goes inside dict(...)")

    def exec_Unpack(self, node, env):
        value = self.eval(node.value, env)
        if isinstance(value, (dict, DSLSet)) or not isinstance(value, (list, tuple, str)):
            self.error(node, f"{', '.join(node.names)} = ... needs a tuple or list of {len(node.names)} "
                             f"values, not a {type_name(value)}", "TypeError")
        if len(value) != len(node.names):
            self.error(node, f"{', '.join(node.names)} = ... needs {len(node.names)} values, "
                             f"but got {len(value)}: {to_str(value, True)}", "ValueError")
        for name, item in zip(node.names, value):
            self.assign_name(node, env, name, item)

    def eval_SetLit(self, node, env):
        try:
            return DSLSet(self.eval(item, env) for item in node.items)
        except DSLRuntimeError as exc:
            self.error(node, exc.message)

    def eval_ListComp(self, node, env):
        iterable = self.eval(node.iterable, env)
        try:
            values = list(items_of(iterable, "A list comprehension"))
        except DSLRuntimeError as exc:
            self.error(node, exc.message)
        out = []
        for item in values:
            scope = Environment(env, block=True)
            self.bind_loop(node, scope, item)
            if node.cond is None or truthy(self.eval(node.cond, scope)):
                out.append(self.eval(node.expr, scope))
                if len(out) > 1_000_000:
                    self.error(node, "List too large (over 1,000,000 items)")
        return out

    def eval_Template(self, node, env):
        out = []
        for part in node.parts:
            if isinstance(part, str):
                out.append(part)
                continue
            expr, spec = part
            value = self.eval(expr, env)
            if not spec:
                out.append(to_str(value))
                continue
            try:
                if isinstance(value, (int, float, str)) and not isinstance(value, bool):
                    out.append(format(value, spec))
                else:
                    out.append(format(to_str(value), spec))
            except ValueError:
                self.error(node, f"Can't use the format ':{spec}' on a {type_name(value)}")
        return "".join(out)

    def eval_Input(self, node, env):
        prompt = "" if node.prompt is None else to_str(self.eval(node.prompt, env))
        answer = self.read_input(prompt, node)
        try:
            return convert_input(answer, node.kind, lambda msg: self.error(node, msg))
        except DSLRuntimeError as exc:
            exc.answer = answer                 # for `if ValueError and age != "skip"`
            raise

    def read_input(self, prompt: str, node) -> str:
        if self.on_input is not None:                      # a terminal: ask for real
            asked = time.perf_counter()
            try:
                answer = self.on_input(prompt)
            except EOFError:
                self.error(node, "No more input")
            self._deadline += time.perf_counter() - asked  # waiting for a person isn't running
            return answer
        if not self.input_lines:
            if self.ask:                                   # DSL Studio: ask in the console
                raise NeedInput(prompt)
            self.error(node, "The script asks for input, but no answer is left")
        answer = self.input_lines.pop(0)
        self.print(prompt + answer, answer=answer)         # show it as a terminal would
        return answer

    def eval_FnLit(self, node, env):
        return Function(node.name, node.params, node.body, env, self.file, node.checks)

    def eval_NumberName(self, node, env):
        return NumberText(node.name)

    def eval_NumberNameVar(self, node, env):
        """n{c}: c holds a number name ("e", "pi", ... or n"e") -- the same as writing n"e"."""
        value = self.eval(A.Name(node.var, line=node.line, col=node.col), env)
        name = value.strip().lower() if isinstance(value, str) else None
        if name not in NUMBER_NAMES:
            self.error(node, f"n{{{node.var}}}: {node.var} is {to_str(value, True)}, not a number name. "
                             "It can be: " + ", ".join(NUMBER_NAMES), "ValueError")
        return NumberText(name)

    def eval_Unary(self, node, env):
        value = self.eval(node.operand, env)
        if isinstance(value, S.Symbolic):
            try:
                return S.unary(node.op, value)
            except DSLRuntimeError as exc:
                self.error(node, exc.message, exc.error_type)
        if node.op == "not":
            return not truthy(value)
        if node.op == "±":                             # ±3 is both 3 and -3
            return [value, self.binary_op(node, "-", 0, value)]
        if isinstance(value, FixedFloat) and node.op == "-":
            return FixedFloat(-float(value), value.digits)      # -x.2f is still shown with 2 decimals
        if N.is_special(value):
            return -value
        if not isinstance(value, (int, float)) or isinstance(value, bool):
            self.error(node, f"Cannot negate a {type_name(value)}")
        return -value

    def eval_Logical(self, node, env):
        left = self.eval(node.left, env)
        if node.op == "and":
            return self.eval(node.right, env) if truthy(left) else left
        return left if truthy(left) else self.eval(node.right, env)

    def eval_Binary(self, node, env):
        left = self.eval(node.left, env)
        right = self.eval(node.right, env)
        return self.binary_op(node, node.op, left, right)

    def eval_Chain(self, node, env):
        left = self.eval(node.operands[0], env)
        result = True
        for op, operand in zip(node.ops, node.operands[1:]):
            right = self.eval(operand, env)
            result = self.binary_op(node, op, left, right)
            if not truthy(result):
                return result
            left = right
        return result

    def binary_op(self, node, op, a, b):
        if op in ("===", "!=="):                        # strict: the same kind of value, and equal
            same = type_name(a) == type_name(b) and (
                to_str(a, True) == to_str(b, True) if isinstance(a, S.Symbolic)
                else truthy(self.binary_op(node, "==", a, b)))
            return same if op == "===" else not same
        if op == "in" and isinstance(b, S.Terms):       # n in terms(x)
            try:
                return S.express(a, b)
            except DSLRuntimeError as exc:
                self.error(node, exc.message, exc.error_type)
        if isinstance(a, S.Symbolic) or isinstance(b, S.Symbolic):   # 3 * x, x ** 2: a formula
            try:
                return S.binary(op, a, b)
            except DSLRuntimeError as exc:
                self.error(node, exc.message, exc.error_type)
        if op == "±":                                   # 4 ± 2 is both 6 and 2
            return [self.binary_op(node, "+", a, b), self.binary_op(node, "-", a, b)]
        num = (int, float)
        is_num = (isinstance(a, num) and not isinstance(a, bool)
                  and isinstance(b, num) and not isinstance(b, bool))
        if N.is_special(a) or N.is_special(b):        # complex, hyperbolic, dual
            try:
                result = N.number_op(op, a, b)
            except DSLRuntimeError as exc:
                self.error(node, exc.message, exc.error_type)
            if result is not None:
                return result
        if isinstance(a, DSLSet) or isinstance(b, DSLSet):
            result = set_op(op, a, b)
            if result is not None:
                return result
        if isinstance(a, Matrix) or isinstance(b, Matrix):
            try:
                result = matrix_op(op, a, b)
            except DSLRuntimeError as exc:
                self.error(node, exc.message)
            except (OverflowError, ValueError) as exc:
                self.error(node, f"Math error: {exc}")
            if result is not None:
                return result
        if op == "!":
            self.error(node, f"'!' finds what two sets share; here it got a {type_name(a)} "
                             f"and a {type_name(b)}. For 'not', write not x")
        if op == "@":
            self.error(node, f"'@' multiplies matrices; here it got a {type_name(a)} "
                             f"and a {type_name(b)}")
        try:
            if op == "+":
                if is_num:
                    return a + b
                if isinstance(a, str) or isinstance(b, str):
                    return to_str(a) + to_str(b)       # friendly string building
                if isinstance(a, list) and isinstance(b, list):
                    return a + b
                if isinstance(a, tuple) and isinstance(b, tuple):
                    return a + b
                if isinstance(a, dict) and isinstance(b, dict):
                    return DSLDict({**a, **b})
            elif op == "-" and is_num:
                return a - b
            elif op == "*":
                if is_num:
                    return a * b
                if isinstance(a, (str, list, tuple)) and isinstance(b, int) and not isinstance(b, bool):
                    if len(a) * b > 1_000_000:
                        self.error(node, "Result would be too large")
                    return a * b
            elif op == "/" and is_num:
                if b == 0:
                    self.error(node, "Division by zero")
                result = a / b
                return int(result) if isinstance(a, int) and isinstance(b, int) and result.is_integer() else result
            elif op == "%" and is_num:
                if b == 0:
                    self.error(node, "Modulo by zero")
                return a % b
            elif op == "**" and is_num:
                # Whole numbers can grow without limit (2 ** 10000000 would eat
                # the memory); decimals just overflow, which is caught below.
                if isinstance(a, int) and isinstance(b, int) and abs(b) > 1000 and abs(a) > 1:
                    self.error(node, "Exponent too large")
                if a == 0 and b < 0:
                    self.error(node, "0 can't be raised to a negative power", "ZeroDivisionError")
                try:
                    result = a ** b
                except OverflowError:
                    self.error(node, f"{format_number(a)} ** {format_number(b)} is too large", "ValueError")
                if isinstance(result, complex):
                    self.error(node, f"{format_number(a)} ** {format_number(b)} has no real answer",
                                     "ValueError")
                return result
            elif op == "==":
                return loose_equal(a, b)
            elif op == "!=":
                return not loose_equal(a, b)
            elif op in ("<", ">", "<=", ">="):
                if is_num or (isinstance(a, str) and isinstance(b, str)) \
                        or (isinstance(a, tuple) and isinstance(b, tuple)):
                    try:
                        return {"<": a < b, ">": a > b, "<=": a <= b, ">=": a >= b}[op]
                    except TypeError:
                        self.error(node, f"Can't compare {to_str(a, True)} and {to_str(b, True)}: "
                                         "their items are different kinds", "TypeError")
            elif op == "in":
                if isinstance(b, (DSLSet, Matrix)):
                    return a in b.dsl_iter() if isinstance(b, Matrix) else a in b
                if isinstance(b, dict):
                    try:
                        return dict_has(b, a)               # exactly that key: "c" isn't c
                    except TypeError:
                        return False                        # a list is never a key
                if isinstance(b, (list, str, tuple)):
                    if isinstance(b, str) and not isinstance(a, str):
                        self.error(node, "Left side of 'in <string>' must be a string")
                    return a in b
        except (OverflowError, ValueError) as exc:
            self.error(node, f"Math error: {exc}")
        self.error(node, f"Unsupported operation: {type_name(a)} {op} {type_name(b)}")

    def eval_Index(self, node, env):
        obj = self.eval(node.obj, env)
        if isinstance(node.index, A.Slice):
            return self.slice(node, obj, env)
        index = self.eval(node.index, env)
        if isinstance(obj, DSLSet):
            self.error(node, "A set has no order, so it has no [index]. "
                             "Use 'x in my_set', or loop over it")
        if isinstance(obj, (list, str, tuple)):
            if not isinstance(index, int) or isinstance(index, bool):
                self.error(node, f"{type_name(obj).capitalize()} index must be a whole number, got {type_name(index)}")
            if not -len(obj) <= index < len(obj):
                self.error(node, f"Index {index} out of range (length {len(obj)})")
            return obj[index]
        if isinstance(obj, dict):
            return self.dict_item(node, obj, index)
        if hasattr(obj, "dsl_index"):
            try:
                return obj.dsl_index(index)
            except DSLRuntimeError as exc:
                if exc.line is None:
                    self.error(node, exc.message)
                raise
        self.error(node, f"Cannot index into a {type_name(obj)}")

    def dict_item(self, node, d, key, dotted=False):
        """d[key] (or d.key): only that exact key.  "c" and the non-quoted key c
        are different keys, so the error says which one is there."""
        try:
            value = dict_get(d, key)
        except TypeError:
            self.error(node, f"A {type_name(key)} can't be a dict key: it can change. Use a tuple instead",
                       "TypeError")
        if value is not MISSING:
            return value
        name = node.name if dotted else None
        if isinstance(key, Key) and dict_has(d, str(key)):
            self.error(node, f'"{key}" is a quoted key, so read it with brackets: d["{key}"]. '
                             f"Dots read non-quoted keys ({{{key}: ...}})", "KeyError")
        if isinstance(key, str) and not isinstance(key, Key) and dict_has(d, Key(key)):
            self.error(node, f"{key} is a non-quoted key, so read it with a dot: d.{key} "
                             f'(or d[nq {key}]). "{key}" in quotes is a different key', "KeyError")
        what = f"'{name}'" if dotted else key_text(key)
        self.error(node, f"Key {what} not found." + suggest(str(key), [str(k) for k in d]), "KeyError")

    def slice(self, node, obj, env):
        """x[start:stop:step], exactly as in Python."""
        parts = []
        for part in (node.index.start, node.index.stop, node.index.step):
            value = None if part is None else self.eval(part, env)
            if value is not None and (not isinstance(value, int) or isinstance(value, bool)):
                self.error(node, f"Slice positions must be whole numbers, got {type_name(value)}")
            parts.append(value)
        if parts[2] == 0:
            self.error(node, "A slice step can't be 0")
        if isinstance(obj, (list, str, tuple)):
            return obj[slice(*parts)]
        if isinstance(obj, Matrix):
            rows = obj.rows[slice(*parts)]
            if not rows:
                self.error(node, "That slice has no rows")
            return Matrix([list(r) for r in rows])
        self.error(node, f"Cannot slice a {type_name(obj)}")

    def eval_Member(self, node, env):
        return self.member_of(node, self.eval_link(node.obj, env))

    def eval_link(self, node, env):
        """One link of a chain, p.up().show(): a method of an object made from an
        interface that gives nothing back (null) hands on the object itself, so
        the next .method() runs on it too.  (x = p.up() on its own is still null.)"""
        if isinstance(node, A.Call) and isinstance(node.callee, A.Member):
            receiver = self.eval_link(node.callee.obj, env)
            result = self.call_node(node, self.member_of(node.callee, receiver), env)
            nothing = result is None or result is UNDEFINED
            return receiver if nothing and isinstance(receiver, Instance) else result
        return self.eval(node, env)

    def member_of(self, node, obj):
        """obj.name, with obj already worked out."""
        if isinstance(obj, dict):
            value = dict_get(obj, Key(node.name))       # d.c: the non-quoted key c
            if value is not MISSING:
                return value
            method = bound_method(obj, node.name)       # d.keys(), d.dumps() ...
            if method is not None:
                return method
            self.dict_item(node, obj, Key(node.name), dotted=True)
        if isinstance(obj, (list, str)) and node.name == "length":
            return len(obj)
        if isinstance(obj, complex) and node.name in ("real", "imag", "re", "im"):
            return N._clean(obj.real if node.name in ("real", "re") else obj.imag)
        method = bound_method(obj, node.name)
        if method is not None:
            return method
        names = method_names(obj)
        if names:
            hint = renamed(node.name, RENAMED_METHODS) if RENAMED_METHODS.get(node.name) in names else ""
            self.error(node, f"A {type_name(obj)} has no method '{node.name}'."
                       + (hint or suggest(node.name, names) or f" It has: {', '.join(names)}"))
        if isinstance(obj, Module) and not obj.ran and node.name != "run":
            self.not_run(node, obj)
        if hasattr(obj, "dsl_member"):
            try:
                return obj.dsl_member(node.name)
            except KeyError:
                fields = getattr(obj, "dsl_fields", ())
                self.error(node, f"{type_name(obj)} has no field '{node.name}'. "
                                 f"Fields: {', '.join(fields)}")
        if isinstance(obj, list) and node.name == "length":
            return len(obj)
        if isinstance(obj, str) and node.name == "length":
            return len(obj)
        self.error(node, f"A {type_name(obj)} has no field '{node.name}'")

    def eval_Assign(self, node, env):
        target = node.target
        if node.op == "=" and isinstance(target, A.Name):
            value = self.eval_value(node.value, env, target.id)
        else:
            value = self.eval(node.value, env)
            if node.op == "=" and is_self_str(value):
                if isinstance(target, A.Member):      # self.title = self_str: "title"
                    value = target.name
                elif isinstance(target, A.Index):     # d["size"] = self_str: "size"
                    key = self.eval(target.index, env)
                    if not isinstance(key, str):
                        self.error(node, f"self_str needs a name to give, and {to_str(key, True)} is not "
                                         "a name: d[\"size\"] = self_str gives \"size\"", "TypeError")
                    value = str.__str__(key)
        if node.op != "=":                       # x += 1  ->  x = x + 1
            current = self.eval(target, env)
            value = self.binary_op(node, node.op[0], current, value)
        if isinstance(target, A.Name):
            self.assign_name(node, env, target.id, value)
        elif isinstance(target, A.Index):
            obj = self.eval(target.obj, env)
            if isinstance(target.index, A.Slice):
                self.error(node, "Can't assign to a slice; change the items one by one")
            key = self.eval(target.index, env)
            if isinstance(obj, Matrix):
                try:
                    row = obj.dsl_index(key)
                    if not isinstance(value, list) or len(value) != len(row):
                        raise DSLRuntimeError(f"A row of this matrix must be a list of "
                                              f"{len(row)} numbers")
                    i = int(key) % len(obj.rows)
                    old, obj.rows[i] = obj.rows[i], list(value)
                    try:
                        obj.check()
                    except DSLRuntimeError:
                        obj.rows[i] = old
                        raise
                except DSLRuntimeError as exc:
                    self.error(node, exc.message)
            elif isinstance(obj, list):
                if not isinstance(key, int) or not -len(obj) <= key < len(obj):
                    self.error(node, f"Index {to_str(key)} out of range")
                obj[key] = value
            elif isinstance(obj, dict):
                try:
                    obj[check_key(key)] = value
                except DSLRuntimeError as exc:
                    self.error(node, exc.message, exc.error_type)
            elif isinstance(obj, tuple):
                self.error(node, "A tuple can't be changed. Make a new one, or use a list", "TypeError")
            else:
                self.error(node, f"Cannot assign into a {type_name(obj)}")
        else:  # Member
            obj = self.eval(target.obj, env)
            if isinstance(obj, dict):
                obj[Key(target.name)] = value             # d.c = 3: the non-quoted key c
            elif hasattr(obj, "dsl_set"):
                obj.dsl_set(target.name, value)
            else:
                self.error(node, f"Cannot set field on a {type_name(obj)}")
        return value

    def eval_Piecewise(self, node, env):
        for cond, value in node.pieces:
            if truthy(self.eval(cond, env)):
                return self.eval(value, env)
        if node.other is not None:
            return self.eval(node.other, env)
        self.error(node, "No piece of the piecewise fits here; add an else: piece for the rest",
                   "ValueError")

    def eval_Conditional(self, node, env):
        return self.eval(node.then if truthy(self.eval(node.cond, env)) else node.other, env)

    def eval_value(self, node, env, name):
        """The value for `name = node` (or let / const): a question with checks
        keeps asking until the answer passes them."""
        if isinstance(node, A.Guard) and is_question(node.expr):
            return self.ask_until_valid(node, env, name)
        value = self.eval(node, env)
        if is_self_str(value):
            return name                                # hello = self_str: "hello"
        if value is S.UNNAMED or (isinstance(value, Builtin) and value.name == "inline_var"):
            return S.Symbolic.symbol(name).named(name)   # x = inline_var: the maths symbol x
        if value is S.UNNAMED_CONST or (isinstance(value, Builtin) and value.name == "inline_const"):
            return S.Symbolic.symbol(name, const=True).named(name)   # c = inline_const: a constant
        if isinstance(value, S.Symbolic):
            return value.named(name)                  # y = x ** 2 + c: 3 * y later shows 3y
        return value

    def ask_until_valid(self, node, env, name):
        """name = ? "..." *{{if Error(len(name) < 2) print("Too short")}}*

        On a question, the checks look at the ANSWER: each Error(...) runs
        after it is typed, with `name` holding it.  A check that fires (a
        true condition, an answer equal to Error(value), or an error such as
        ValueError from input_type = int) runs its handler, which usually
        prints what was wrong, and the question is asked again -- unless the
        handler ends with `-> terminate`, which stops the script instead.
        """
        while True:
            self.tick(node)
            caught = None
            try:
                answer = self.eval(node.expr, env)
            except DSLLimitError:
                raise
            except DSLRuntimeError as exc:
                if exc.error_type == "EOFError":
                    raise                           # out of answers: asking again can't help
                scope = Environment(env, block=True)
                scope.define(name, getattr(exc, "answer", None))    # the text that was typed
                found = self.matching_clause(node.clauses, exc.error_type, scope)
                if found is None:
                    raise
                if found is ALLOWED:                # if ValueError and ...: false, so it's fine
                    return getattr(exc, "answer", None)
                caught = (found, exc.message)
            if caught is None:
                scope = Environment(env, block=True)
                scope.define(name, answer)          # the checks see the answer under its name
                for kind, arg, handler, _ in node.clauses:
                    if arg is None:
                        continue
                    check = self.eval(arg, scope)
                    if check is True or (not isinstance(check, bool) and same_value(answer, check)):
                        caught = (handler, "Error(...) condition was true" if check is True
                                  else f"The answer was {to_str(check, True)}")
                        break
            if caught is None:
                return answer
            self.handle(*caught, env)               # say what was wrong, then ask again

    def matching_clause(self, clauses, error_type, scope):
        """The handler of the first clause that catches error_type, or None.

        `if ValueError and cond`: only when cond is true.  If a clause names the
        error but its condition is false, and nothing else catches it, the
        answer is ALLOWED: on a parameter or a question the value is let through."""
        allowed = False
        for kind, arg, handler, when in clauses:
            if arg is not None or kind not in ("Error", error_type):
                continue
            if when is None or truthy(self.eval(when, scope)):
                return handler
            allowed = True
        return ALLOWED if allowed else None

    def check_params(self, callee, scope, node):
        """define f(items: list *{{if ValueError print("...")}}*): check each argument.

        A wrong type is a ValueError.  Returns (handler, message) for the check
        that caught a problem, or None when every argument passes."""
        for name, check in callee.checks.items():
            if name == "->":                          # what it gives back: checked after the body
                continue
            value = scope.vars[name]
            if check.kind is not None and not is_type(value, check.kind):
                exc = DSLRuntimeError(f"'{name}' should be {article(check.kind)}, got "
                                      f"{article(type_name(value))} ({to_str(value, True)})",
                                      node.line, node.col, "ValueError")
                found = self.matching_clause(check.clauses, "ValueError", scope)
                if found is None:
                    raise exc
                if found is not ALLOWED:
                    return found, exc.message
            for kind, arg, handler, _ in check.clauses:
                if arg is None:
                    continue
                result = self.eval(arg, scope)
                if result is True or (not isinstance(result, bool) and same_value(value, result)):
                    return handler, ("Error(...) condition was true" if result is True
                                     else f"'{name}' was {to_str(result, True)}")
        return None

    def check_return(self, callee, returns, value, scope, node):
        """define f(x { if FunctionReturnError 0 }) --> int: a value of another kind
        is a FunctionReturnError; a handler for it gives what f gives back instead."""
        if returns.kind is None or is_type(value, returns.kind):
            return value
        want = returns.kind if returns.kind in ("null", "undefined") else article(returns.kind)
        got = to_str(value, True) if value is None or value is UNDEFINED \
            else f"{article(type_name(value))} ({to_str(value, True)})"
        message = f"{callee.name}() should give back {want}, but it gave {got}"
        handler = self.matching_clause(returns.clauses, "FunctionReturnError", scope)
        if handler is ALLOWED:                      # FunctionReturnError and <false>: let it through
            return value
        if handler is None:
            raise DSLRuntimeError(message, node.line, node.col, "FunctionReturnError")
        return self.handle(handler, message, scope)

    def eval_Preset(self, node, env):
        return node.value

    def each_part(self, node, env):
        """and*{ }*: try each part of the expression on its own (each argument of
        a call, each side of an operator, each item of a list), so every error
        gets its handler; then, if none failed, the whole."""
        expr = node.expr
        if isinstance(expr, A.Call):
            parts = [a.value if isinstance(a, A.NamedArg) else a for a in expr.args]
        elif isinstance(expr, A.Binary):
            parts = [expr.left, expr.right]
        elif isinstance(expr, A.ListLit):
            parts = list(expr.items)
        else:
            return self.eval(expr, env)
        values, failed, result = [], False, None
        for part in parts:
            try:
                values.append(A.Preset(self.eval(part, env), line=part.line, col=part.col))
            except DSLLimitError:
                raise
            except DSLRuntimeError as exc:
                handler = self.matching_clause(node.clauses, exc.error_type, env)
                if handler is None or handler is ALLOWED:
                    raise
                result, failed = self.handle(handler, exc.message, env), True
                values.append(None)
        if failed:                                  # the whole can't run without its parts
            return result
        from dataclasses import replace
        if isinstance(expr, A.Call):
            args = [replace(a, value=v) if isinstance(a, A.NamedArg) else v for a, v in zip(expr.args, values)]
            return self.eval(replace(expr, args=args), env)
        if isinstance(expr, A.Binary):
            return self.eval(replace(expr, left=values[0], right=values[1]), env)
        return self.eval(replace(expr, items=values), env)

    def eval_Guard(self, node, env):
        # Error(x) checks are worked out first.  true/false is a condition:
        # if it is true the expression doesn't run at all.
        watched = []
        for name, arg, handler, _ in node.clauses:
            if arg is None:
                continue
            try:
                value = self.eval(arg, env)
            except DSLRuntimeError as exc:
                if exc.error_type != "NameError" or isinstance(exc, DSLLimitError):
                    raise
                # x = ? "..." *{{if Error(len(x) < 2) ...}}*: x has no value yet.
                raise DSLRuntimeError(
                    exc.message + " Error(...) conditions are checked before the expression "
                    "runs, so they can't see the value it is about to give a variable. "
                    "(On a question they can: name = ? \"Name: \" *{{if Error(len(name) < 2) "
                    "print(\"Too short\")}}* checks the answer and asks again)",
                    exc.line, exc.col, "NameError") from None
            if isinstance(value, bool):
                if value:
                    return self.handle(handler, "Error(...) condition was true", env)
            else:
                watched.append((value, handler))
        check = [value for value, _ in watched]
        self.print_checks.append(check)
        caught = None                               # (handler, message) to run
        try:
            result = self.each_part(node, env) if node.mode == "and" else self.eval(node.expr, env)
        except CustomMatch as match:
            if match.owner is not check:
                raise
            handler = next(h for v, h in watched if v is match.value)
            caught = (handler, f"It was about to print {to_str(match.value, True)}")
        except DSLLimitError:
            raise                                   # the sandbox's limits can't be caught
        except DSLRuntimeError as exc:
            self.print_checks.pop()
            check = None                            # popped already
            handler = self.matching_clause(node.clauses, exc.error_type, env)
            if handler is None or handler is ALLOWED:
                raise                               # an expression has no value to let through
            caught = (handler, exc.message)
        finally:
            if check is not None:
                self.print_checks.pop()             # before the handler runs: it may print
        if caught:
            return self.handle(*caught, env)
        for value, handler in watched:              # Error(value): the result is value
            if same_value(result, value):
                return self.handle(handler, f"The result was {to_str(value, True)}", env)
        return result

    def handle(self, handler, message, env):
        """Run an error handler.  Inside it, `err` is the error message."""
        scope = Environment(env, block=True)
        scope.define("err", ErrorText(message))
        if handler is None:                         # *{{if Negative(a, b)}}*: it said it already
            return None
        if isinstance(handler, A.Terminate):        # ... -> terminate: run it, then stop
            if handler.handler is not None:
                self.eval(handler.handler, scope)
            raise TerminateSignal(handler.line)
        return self.eval(handler, scope)

    def eval_Terminate(self, node, env):
        raise TerminateSignal(node.line)

    def assign_name(self, node, env, name, value):
        """x = value: change x where it lives, or make a new variable."""
        scope = env.lookup(name)
        if scope is not None and name in scope.consts:
            self.error(node, f"'{name}' is a constant (const), so it can't be changed")
        if scope is None or isinstance(scope.vars[name], Builtin):
            env.home().define(name, value)       # new (or shadows a built-in), like Python
        else:
            scope.vars[name] = value

    def eval_Call(self, node, env):
        return self.call_node(node, self.eval(node.callee, env), env)

    def call_node(self, node, callee, env):
        if any(isinstance(arg, A.NamedArg) for arg in node.args):
            return self.dict_call(node, callee, env)
        args = [self.eval(arg, env) for arg in node.args]
        self.call_env = env               # the caller's scope, for algebra to find constants
        return self.call(callee, args, node)

    def dict_call(self, node, callee, env):
        """dict(a = 1, nq b = 2): "a" is a quoted key, b a non-quoted one.
        add(b = 5): a named argument to a function you made."""
        if isinstance(callee, (Function, Group)):
            positional, named = [], {}
            for arg in node.args:
                if isinstance(arg, A.NamedArg):
                    if arg.bare:
                        self.error(arg, "nq only goes in dict(...): write name = value", "TypeError")
                    if arg.name in named:
                        self.error(arg, f"'{arg.name}' is given twice", "TypeError")
                    named[arg.name] = self.eval(arg.value, env)
                else:                               # f(2, b = 3, 5): plain values can come after named ones
                    positional.append(self.eval(arg, env))
            self.call_env = env
            if isinstance(callee, Group):
                return self.instantiate(callee, positional, node, named)
            return self.call(callee, positional, node, named)
        params = getattr(callee.fn, "dsl_params", None) if isinstance(callee, Builtin) else None
        if params:                                  # random(second = 100): a built-in's named argument
            self.call_env = env
            return self.call(callee, self.builtin_args(node, callee, params, env), node)
        if not (isinstance(callee, Builtin) and callee.name == "dict"):
            self.error(node, "name = value arguments only go to dict(...) and to functions you made "
                             "with define or ==>")
        positional = [self.eval(a, env) for a in node.args if not isinstance(a, A.NamedArg)]
        out = self.call(callee, positional, node)
        for arg in node.args:
            if isinstance(arg, A.NamedArg):
                out[Key(arg.name) if arg.bare else str(arg.name)] = self.eval(arg.value, env)
        return out

    def eval_RandomMany(self, node, env):
        """rdignum(6) * 100: 100 random numbers, no two the same if there are enough."""
        callee = self.eval(node.call.callee, env)
        plan = getattr(callee.fn, "dsl_plan", None) if isinstance(callee, Builtin) else None
        if plan is None:                            # random is your own function here: a plain *
            return self.eval(A.Binary("*", node.call, node.count, line=node.line, col=node.col), env)
        params = callee.fn.dsl_params
        args = self.builtin_args(node.call, callee, params, env)
        if not callee.min_args <= len(args) <= callee.max_args:
            self.error(node.call, f"{callee.name}() takes {callee.min_args}-{callee.max_args} arguments, got {len(args)}")
        count = self.eval(node.count, env)
        from .builtins import random_many
        try:
            return random_many(self, plan, args, count)
        except DSLRuntimeError as exc:
            self.error(node, exc.message, exc.error_type)

    def builtin_args(self, node, callee, params, env):
        """A built-in's arguments, with name = value ones put in their places."""
        args, named = [], {}
        for arg in node.args:
            if isinstance(arg, A.NamedArg):
                if arg.bare or arg.name not in params:
                    self.error(arg, f"{callee.name}() has no parameter called '{arg.name}'. "
                                    f"Its parameters are: {', '.join(params)}", "TypeError")
                if arg.name in named:
                    self.error(arg, f"'{arg.name}' is given twice", "TypeError")
                named[arg.name] = self.eval(arg.value, env)
            else:
                args.append(self.eval(arg, env))
        if not named:
            return args
        free = [p for p in params if p not in named]      # the plain values fill the rest, in order
        if len(args) > len(free):
            self.error(node, f"{callee.name}() takes at most {len(params)} arguments, got "
                             f"{len(args) + len(named)} ({', '.join(named)} given by name)", "TypeError")
        values = dict(zip(free, args), **named)
        last = max(params.index(p) for p in values)
        return [values.get(p) for p in params[:last + 1]]

    # -- calling functions --------------------------------------------------
    @staticmethod
    def fill_params(params, defaults, args, named):
        """Which parameter each value goes to: {name: value}, or None if the
        values don't fit.  Named values take their parameters; the plain ones
        fill the rest in order, the parameters without a default first, so with
        f(a, b = 2, c), f(3, 2) is a = 3, c = 2 and b keeps its default.  More
        values than that go to the earliest parameters with a default."""
        free = [p for p in params if p not in named]
        required = [p for p in free if p not in defaults]
        if not len(required) <= len(args) <= len(free):
            return None
        spare = len(args) - len(required)
        chosen = []
        for p in free:
            if p not in defaults:
                chosen.append(p)
            elif spare:
                chosen.append(p)
                spare -= 1
        return {**dict(zip(chosen, args)), **named}
    def call(self, callee, args, node, named=None):
        if isinstance(callee, ErrorText):           # err("...") inside a handler
            callee = self._builtins["err"]
        if isinstance(callee, Builtin) and callee.category == "math" \
                and any(isinstance(a, S.Symbolic) for a in args):
            try:
                return S.call(callee.name, args)       # sqrt(x) with x = inline_var: a formula
            except DSLRuntimeError as exc:
                self.error(node, exc.message, exc.error_type)
        if isinstance(callee, Builtin):
            if len(args) < callee.min_args or (callee.max_args is not None
                                               and len(args) > callee.max_args):
                expected = (str(callee.min_args) if callee.min_args == callee.max_args else
                            f"{callee.min_args}+" if callee.max_args is None else
                            f"{callee.min_args}-{callee.max_args}")
                self.error(node, f"{callee.name}() takes {expected} arguments, got {len(args)}")
            try:
                return callee.fn(self, args, node)
            except DSLError as exc:
                if exc.line is None:
                    exc.line, exc.col = node.line, node.col
                raise
            except (ValueError, TypeError, ZeroDivisionError, KeyError, IndexError) as exc:
                self.error(node, f"{callee.name}(): {exc}")
        if isinstance(callee, Function):
            defaults = {n: c.default for n, c in callee.checks.items() if c.default is not None}
            named = named or {}
            for name in named:
                if name not in callee.params:
                    self.error(node, f"{callee.name}() has no parameter called '{name}'. "
                                     f"Its parameters are: {', '.join(callee.params) or 'none'}", "TypeError")
            given = len(args) + len(named)
            filled = self.fill_params(callee.params, defaults, args, named)
            if filled is None:
                need = len(callee.params) - len(defaults)
                expected = str(need) if not defaults else f"{need}-{len(callee.params)}"
                free = [p for p in callee.params if p not in named]
                missing = [p for p in free if p not in defaults][len(args):]
                extra = f" (missing: {', '.join(missing)})" if missing and given else ""
                if named and len(args) > len(free):
                    extra += f" ({', '.join(named)} given by name)"
                self.error(node, f"{callee.name}() takes {expected} arguments, got {given}{extra}")
            self.depth += 1
            if self.depth > self.max_depth:
                self.depth = 0
                raise DSLLimitError(f"Maximum recursion depth ({self.max_depth}) exceeded",
                                    node.line, node.col)
            scope = Environment(callee.closure)
            for name, value in filled.items():
                scope.define(name, value)
            caller_file, self.file = self.file, callee.origin
            try:
                for name in callee.params:           # the rest: their defaults, worked out now,
                    if name not in filled:           # so b = a * 2 can use a
                        scope.define(name, self.eval(defaults[name], scope))
                if callee.checks:
                    caught = self.check_params(callee, scope, node)
                    if caught is not None:          # say what was wrong; the body doesn't run
                        self.handle(*caught, scope)
                        return UNDEFINED
                try:
                    self.execute_block(callee.body, scope)
                    value = UNDEFINED     # no return: undefined, as in JavaScript
                except ReturnSignal as ret:
                    value = ret.value
                returns = callee.checks.get("->")
                return value if returns is None else self.check_return(callee, returns, value, scope, node)
            except DSLError as exc:
                if callee.origin != caller_file:    # its line is in the other script
                    self.relocate(exc, node, callee.origin)
                raise
            finally:
                self.depth -= 1
                self.file = caller_file
        if isinstance(callee, Group):
            return self.instantiate(callee, args, node)
        if isinstance(callee, ErrorCheck):
            return self.run_check(callee, args, node)
        self.error(node, f"{type_name(callee)} is not callable")


ALLOWED = object()      # matching_clause(): the error's `and` condition let the value through

# What a parameter's type can be (define f(x: list)), and the test for each.
# Any other name is compared with type(x): an interface's name, dataset, model, ...
TYPE_TESTS = {
    "any": lambda v: True,
    "null": lambda v: v is None,
    "undefined": lambda v: v is UNDEFINED,
    "list": lambda v: isinstance(v, list),
    "str": lambda v: isinstance(v, str), "string": lambda v: isinstance(v, str),
    "text": lambda v: isinstance(v, str),
    "int": lambda v: isinstance(v, int) and not isinstance(v, bool),
    "float": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
    "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
    "num": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
    "bool": lambda v: isinstance(v, bool),
    "dict": lambda v: isinstance(v, dict),
    "tuple": lambda v: isinstance(v, tuple),
    "set": lambda v: isinstance(v, DSLSet),
    "matrix": lambda v: isinstance(v, Matrix),
    "function": lambda v: isinstance(v, (Function, Builtin)),
    "null": lambda v: v is None,
    "null_type": lambda v: v is None,
}


def is_type(value, kind: str) -> bool:
    test = TYPE_TESTS.get(kind)
    if test:
        return test(value)
    if isinstance(value, Instance):              # an Admin is a User too, if Admin extends User
        return any(g.name == kind for g in value.group.lineage())
    return type_name(value) == kind


def article(word: str) -> str:
    """'a list', 'an int'."""
    return ("an " if word[:1].lower() in "aeiou" else "a ") + word


def import_key(name: str) -> str:
    """How `import` matches a saved name: case, spaces, dashes and a .bdai
    ending don't matter, so `import my_tools` finds "My Tools"."""
    name = name.strip().lower()
    if name.endswith(".bdai"):
        name = name[:-5]
    return "_".join(name.replace("-", " ").replace("_", " ").split())


def importer_for(scripts: dict[str, str]):
    """An importer over {saved name: source}: an exact name wins, then import_key."""
    by_key = {}
    for saved in sorted(scripts):
        by_key.setdefault(import_key(saved), saved)

    def importer(name: str):
        saved = name if name in scripts else by_key.get(import_key(name))
        return None if saved is None else (saved, scripts[saved])
    return importer


def is_question(node) -> bool:
    """`? "prompt"` or input("prompt")."""
    return isinstance(node, A.Input) or (isinstance(node, A.Call) and isinstance(node.callee, A.Name)
                                         and node.callee.id == "input" and len(node.args) <= 1)


def same_value(a, b) -> bool:
    """== without Python's true == 1."""
    if isinstance(a, bool) != isinstance(b, bool):
        return False
    try:
        return a == b
    except Exception:                               # noqa: BLE001
        return False


def convert_input(answer: str, kind: str, fail):
    """Turn typed text into the input_type asked for (str, int, float, number or num, bool).

    number and num are the same: any number, whole (5) or not (2.5)."""
    text = answer.strip()
    if kind == "str":
        return answer
    if kind == "bool":
        if text.lower() in ("true", "yes", "y", "1"):
            return True
        if text.lower() in ("false", "no", "n", "0"):
            return False
        fail(f"Expected yes or no (input_type = bool), got {answer!r}")
    try:
        if kind == "int":
            return int(text)
        number = float(text)
        if kind in ("number", "num") and number.is_integer() and "." not in text and "e" not in text.lower():
            return int(text)
        return number
    except ValueError:
        what = "a whole number" if kind == "int" else "a number"
        fail(f"Expected {what} (input_type = {kind}), got {answer!r}")


def run(source: str, stdin: str | None = None, **limits) -> dict:
    """Convenience: run a program in a fresh interpreter."""
    return Interpreter(**limits).run(source, stdin)
