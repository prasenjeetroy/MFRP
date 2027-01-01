"""
bdai.dsl.datatypes -- sets, matrices, and the METHODS of built-in values.

BDAI Script values are mostly plain Python values: a list is a Python list,
a dict is a Python dict, text is a str.  This file adds two new kinds of
value, and gives every kind its methods:

    my_list.send("Ho-ho-ho!")          add to the end
    my_list.delete("Hi")               remove the first "Hi"
    my_list.insert(3, 25)              put 25 at index 3 (index first, as in Python)
    "hello".upper()                    text methods, as in Python
    {1, 2, 3} + {3, 4}                 a SET: no duplicates, no order
    m(2 * 2) = row1: [1, 2] row2: [3, 4]   a MATRIX: rows of numbers

How a method call works: `x.send(5)` first evaluates `x.send`.  For a list
that finds "send" in LIST_METHODS and returns a Builtin that already knows
its list (a "bound method"), and then the call passes it (5).

Methods that change a list or set give the same list or set back, so a line
starting with `.` can carry on working on it:

    my_list.send(4)
    .insert(3, 25)          # the same list: [... 4] with 25 at index 3
"""

from __future__ import annotations

import math

from .errors import DSLRuntimeError

MAX_MATRIX_CELLS = 10_000          # 100 x 100: keeps @, det() and inverse() fast


def _i():
    from . import interpreter     # late import: interpreter imports this module
    return interpreter


# ---------------------------------------------------------------------------
# Dicts, their two kinds of key, tuples and JSON
# ---------------------------------------------------------------------------

class Key(str):
    """A NON-QUOTED dict key: the c of {c: 3} (or c = 3, or dict(nq c = 3)).

    Read it as d.c.  It is not the same key as the text "c": {"c": 1, c: 2}
    has two entries, and d["c"] finds only the first, as 1 and "1" are two
    keys in Python.  `nq c` is this key as a value: nq c in d, d[nq c]."""

    __slots__ = ()
    dsl_type = "key"

    def __eq__(self, other):
        return isinstance(other, Key) and str.__eq__(self, other)

    def __ne__(self, other):
        return not self.__eq__(other)

    def __hash__(self):
        return hash(("key", str.__str__(self)))

    def __repr__(self):
        return str.__str__(self)


class DSLDict(dict):
    """A dict made in a script.  Scripts look keys up strictly (dict_get,
    dict_has): "title" and the non-quoted key title are different keys.  The
    built-ins, written in Python, may also find a non-quoted key by its text,
    so plot(f, {title: "Waves"}) still reads options.get("title")."""

    def __missing__(self, key):                   # d["title"] from Python code
        if type(key) is str and dict.__contains__(self, Key(key)):
            return dict.__getitem__(self, Key(key))
        raise KeyError(key)

    def get(self, key, default=None):
        if dict.__contains__(self, key):
            return dict.__getitem__(self, key)
        if type(key) is str:
            return dict.get(self, Key(key), default)
        return default

    def __contains__(self, key):
        return dict.__contains__(self, key) or (type(key) is str and dict.__contains__(self, Key(key)))

    def copy(self):
        return DSLDict(self)


MISSING = object()


def dict_get(d, key, default=MISSING):
    """A script's d[key]: only that exact key ("c" never finds the non-quoted c).
    A dict with its own lookup (response headers ignore case) keeps it."""
    if type(d) not in (dict, DSLDict):
        return d.get(key, default)
    return dict.get(d, key, default)


def dict_has(d, key) -> bool:
    if type(d) not in (dict, DSLDict):
        return key in d
    return dict.__contains__(d, key)


def key_text(key) -> str:
    """How a key is written: c for a non-quoted key, "c" for text, (1, 2) for a tuple."""
    return _i().to_str(key, True)


def record(d: dict) -> DSLDict:
    """A built-in's result, read with dots: {accuracy: 0.9}, so scores.accuracy works."""
    return DSLDict((Key(k) if isinstance(k, str) and k.isidentifier() else k, v) for k, v in d.items())


def py_keys(d: dict) -> dict:
    """For Python code: a dict whose non-quoted keys are plain text, so a built-in
    can check {max_depth: 3} against its list of option names."""
    return {str.__str__(k) if isinstance(k, Key) else k: v for k, v in d.items()}


def check_key(key):
    """A dict key must not be able to change, as in Python."""
    try:
        hash(key)
    except TypeError:
        kind = _i().type_name(key)
        raise DSLRuntimeError(f"A {kind} can't be a dict key: it can change. Use a tuple, text "
                              f"or a number instead, e.g. (1, 2) for [1, 2]", error_type="TypeError")
    if isinstance(key, tuple):
        for item in key:
            check_key(item)
    return key


class JSONValue:
    """JSON text, as a value: JSON {"a": 1}, d.dumps(), JSON("[1, 2]").
    print shows the text; .parse() gives back a dict or list."""

    dsl_type = "json"

    def __init__(self, text: str):
        self.text = text

    def dsl_str(self, nested=False):
        return self.text

    def __eq__(self, other):
        return isinstance(other, JSONValue) and other.text == self.text

    def __hash__(self):
        return hash(("json", self.text))

    def __repr__(self):
        return f"JSON {self.text}"


def _jsonable(value, where="the value"):
    import math as _math
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, Key):
        return str.__str__(value)
    if isinstance(value, (int, str)):
        return value
    if isinstance(value, float):
        if _math.isnan(value) or _math.isinf(value):
            raise DSLRuntimeError(f"JSON has no inf or nan ({where})", error_type="ValueError")
        return value
    if isinstance(value, (list, tuple)):
        return [_jsonable(v, where) for v in value]
    if isinstance(value, JSONValue):
        import json
        return json.loads(value.text)
    if isinstance(value, dict):
        out = {}
        for k, v in value.items():
            if isinstance(k, Key):
                k = str.__str__(k)
            elif isinstance(k, bool) or k is None:
                k = "true" if k is True else "false" if k is False else "null"
            elif isinstance(k, (int, float)):
                k = _i().to_str(k)
            elif not isinstance(k, str):
                raise DSLRuntimeError(f"A {_i().type_name(k)} can't be a JSON key: JSON keys are text "
                                      f"({key_text(k)})", error_type="TypeError")
            out[k] = _jsonable(v, f"the key {_i().to_str(k, True)}")
        return out
    raise DSLRuntimeError(f"{_i().article(_i().type_name(value)).capitalize()} can't go in JSON ({where}). JSON holds text, "
                          f"numbers, true/false/null, lists and dicts", error_type="TypeError")


def to_json(value, indent=None) -> str:
    import json
    return json.dumps(_jsonable(value), indent=indent, ensure_ascii=False)


def from_json(text: str):
    """JSON text -> BDAI values: objects become dicts with quoted keys, arrays lists."""
    import json

    def no_constant(name):
        raise ValueError(f"{name} is not JSON")
    try:
        return json.loads(text, object_pairs_hook=DSLDict, parse_constant=no_constant)
    except json.JSONDecodeError as exc:
        raise DSLRuntimeError(f"Not valid JSON: {exc.msg} (line {exc.lineno}, column {exc.colno})",
                              error_type="ValueError")
    except ValueError as exc:
        raise DSLRuntimeError(f"Not valid JSON: {exc}", error_type="ValueError")


def _is_num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _int(v, what) -> int:
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    if not isinstance(v, int) or isinstance(v, bool):
        raise DSLRuntimeError(f"{what} must be a whole number, got {_i().to_str(v, True)}")
    return v


def _tidy(v):
    """3.0 -> 3, so matrix results print like the numbers that went in."""
    return int(v) if isinstance(v, float) and v.is_integer() and abs(v) < 1e15 else v


# ---------------------------------------------------------------------------
# Sets
# ---------------------------------------------------------------------------

class DSLSet:
    """{1, 2, 3}: each value at most once, in the order it was first added.

    Python's own set would print strings in a different order on every run,
    so values are kept in a dict (which remembers insertion order).
    """

    dsl_type = "set"
    __hash__ = None

    def __init__(self, items=()):
        self._items: dict = {}
        for v in items:
            self.add(v)

    @staticmethod
    def _key(v):
        if isinstance(v, bool):
            return ("bool", v)                 # keep true apart from 1
        if _is_num(v):
            return ("num", v)                  # 1 and 1.0 are the same
        if v is None or isinstance(v, str):
            return ("val", v)
        raise DSLRuntimeError("A set can hold numbers, text, true/false and null, "
                              f"not a {_i().type_name(v)}")

    def add(self, v):
        self._items.setdefault(self._key(v), v)

    def remove(self, v, strict=True):
        try:
            del self._items[self._key(v)]
        except KeyError:
            if strict:
                raise DSLRuntimeError(f"{_i().to_str(v, True)} is not in the set") from None

    def __contains__(self, v):
        try:
            return self._key(v) in self._items
        except DSLRuntimeError:
            return False

    def values(self) -> list:
        return list(self._items.values())

    def __iter__(self):
        return iter(self.values())

    def __len__(self):
        return len(self._items)

    def __eq__(self, other):
        return isinstance(other, DSLSet) and self._items.keys() == other._items.keys()

    # set algebra --------------------------------------------------------------
    def union(self, other):
        return DSLSet(self.values() + other.values())

    def intersection(self, other):
        return DSLSet(v for v in self if v in other)

    def difference(self, other):
        return DSLSet(v for v in self if v not in other)

    def is_subset(self, other):
        return all(v in other for v in self)

    # hooks the interpreter uses -----------------------------------------------
    def dsl_iter(self):
        return self.values()

    def dsl_len(self):
        return len(self)

    def dsl_str(self, nested):
        if not self._items:
            return "set()"
        return "{" + ", ".join(_i().to_str(v, True) for v in self) + "}"


# ---------------------------------------------------------------------------
# Matrices
# ---------------------------------------------------------------------------

class Matrix:
    """A grid of numbers.  m[1] is row 1 (a list), m[1][2] one number."""

    dsl_type = "matrix"
    __hash__ = None

    def __init__(self, rows):
        self.rows = rows             # list of lists; m[i] hands out the real row

    @classmethod
    def build(cls, rows, what="matrix"):
        if not isinstance(rows, list) or not rows:
            raise DSLRuntimeError(f"A {what} needs at least one row")
        width = None
        out = []
        for r, row in enumerate(rows, 1):
            if isinstance(row, Matrix):
                raise DSLRuntimeError("A matrix can't hold another matrix")
            if not isinstance(row, list) or not row:
                raise DSLRuntimeError(f"Row {r} of the {what} must be a list of numbers")
            if width is None:
                width = len(row)
            elif len(row) != width:
                raise DSLRuntimeError(f"Row {r} has {len(row)} values but row 1 has {width}: "
                                      "every row of a matrix needs the same number")
            for v in row:
                if not _is_num(v):
                    raise DSLRuntimeError(f"Row {r} holds {_i().to_str(v, True)}: "
                                          "a matrix holds only numbers")
            out.append(list(row))
        if len(out) * width > MAX_MATRIX_CELLS:
            raise DSLRuntimeError(f"Matrix too large (at most {MAX_MATRIX_CELLS:,} numbers)")
        return cls(out)

    def check(self):
        """Rows are handed out live (m[0][1] = 5 works), so re-check before maths."""
        return Matrix.build(self.rows)

    @property
    def shape(self):
        return [len(self.rows), len(self.rows[0]) if self.rows else 0]

    def __eq__(self, other):
        return isinstance(other, Matrix) and self.rows == other.rows

    def transpose(self):
        m = self.check()
        return Matrix([list(col) for col in zip(*m.rows)])

    def matmul(self, other):
        a = self.check()
        if isinstance(other, list):                       # matrix @ vector
            b = Matrix.build([[v] for v in other], "vector") if other else None
            if b is None or a.shape[1] != b.shape[0]:
                raise DSLRuntimeError(f"Can't multiply a {_dims(a)} matrix by a list of "
                                      f"{len(other)}: the list needs {a.shape[1]} numbers")
            return [_tidy(row[0]) for row in a.matmul(b).rows]
        b = other.check()
        if a.shape[1] != b.shape[0]:
            raise DSLRuntimeError(f"Can't multiply {_dims(a)} by {_dims(b)}: the first one's "
                                  "columns must match the second one's rows")
        if a.shape[0] * b.shape[1] > MAX_MATRIX_CELLS:
            raise DSLRuntimeError("Result would be too large")
        cols = list(zip(*b.rows))
        return Matrix([[_tidy(sum(x * y for x, y in zip(row, col))) for col in cols]
                       for row in a.rows])

    def elementwise(self, other, fn, sym):
        a = self.check()
        if isinstance(other, Matrix):
            b = other.check()
            if a.shape != b.shape:
                raise DSLRuntimeError(f"Can't use {sym} on a {_dims(a)} and a {_dims(b)} matrix: "
                                      "the shapes must match")
            return Matrix([[_tidy(fn(x, y)) for x, y in zip(r1, r2)]
                           for r1, r2 in zip(a.rows, b.rows)])
        return Matrix([[_tidy(fn(x, other)) for x in row] for row in a.rows])

    def _square(self, what):
        m = self.check()
        if m.shape[0] != m.shape[1]:
            raise DSLRuntimeError(f"{what} needs a square matrix, this one is {_dims(m)}")
        return m

    def det(self):
        m = self._square("det()")
        a = [list(map(float, row)) for row in m.rows]
        n, d = len(a), 1.0
        for c in range(n):
            p = max(range(c, n), key=lambda r: abs(a[r][c]))
            if abs(a[p][c]) < 1e-12:
                return 0
            if p != c:
                a[c], a[p] = a[p], a[c]
                d = -d
            d *= a[c][c]
            for r in range(c + 1, n):
                f = a[r][c] / a[c][c]
                for k in range(c, n):
                    a[r][k] -= f * a[c][k]
        return _tidy(round(d, 10))

    def inverse(self):
        m = self._square("inverse()")
        n = len(m.rows)
        a = [list(map(float, row)) + [1.0 if i == j else 0.0 for j in range(n)]
             for i, row in enumerate(m.rows)]
        for c in range(n):
            p = max(range(c, n), key=lambda r: abs(a[r][c]))
            if abs(a[p][c]) < 1e-12:
                raise DSLRuntimeError("This matrix has no inverse (its det() is 0)")
            a[c], a[p] = a[p], a[c]
            pivot = a[c][c]
            a[c] = [v / pivot for v in a[c]]
            for r in range(n):
                if r != c and a[r][c]:
                    f = a[r][c]
                    a[r] = [x - f * y for x, y in zip(a[r], a[c])]
        return Matrix([[_tidy(round(v, 10)) for v in row[n:]] for row in a])

    # hooks the interpreter uses -----------------------------------------------
    def dsl_index(self, i):
        i = _int(i, "Row number")
        if not -len(self.rows) <= i < len(self.rows):
            raise DSLRuntimeError(f"Row {i} out of range (the matrix has {len(self.rows)} rows)")
        return self.rows[i]

    def dsl_iter(self):
        return list(self.rows)

    def dsl_len(self):
        return len(self.rows)

    def dsl_str(self, nested):
        cells = [[_i().format_number(v) if _is_num(v) else _i().to_str(v, True) for v in row]
                 for row in self.rows]
        if nested:
            return "[" + ", ".join("[" + ", ".join(r) + "]" for r in cells) + "]"
        width = max((len(c) for r in cells for c in r), default=1)
        lines = ["[" + ", ".join(c.rjust(width) for c in r) + "]" for r in cells]
        return "[" + ",\n ".join(lines) + "]"


def _dims(m) -> str:
    return f"{m.shape[0]}x{m.shape[1]}"


# ---------------------------------------------------------------------------
# Methods: x.name(...) for lists, text, dicts, sets and matrices
# ---------------------------------------------------------------------------
# Each entry: name -> (function(interp, value, args, node), min_args, max_args, doc)

def _method(table, name, lo=0, hi=None, doc=""):
    def register(fn):
        table[name] = (fn, lo, lo if hi is None else hi, doc)
        return fn
    return register


LIST_METHODS: dict = {}
STR_METHODS: dict = {}
DICT_METHODS: dict = {}
SET_METHODS: dict = {}
MATRIX_METHODS: dict = {}
TUPLE_METHODS: dict = {}
JSON_METHODS: dict = {}


def _alias(table, new, old):
    fn, lo, hi, doc = table[old]
    table[new] = (fn, lo, hi, doc.replace(f".{old}(", f".{new}(", 1) + f" (same as .{old})")


# -- lists ---------------------------------------------------------------------

@_method(LIST_METHODS, "send", 1, doc="list.send(x) -- add x at the end; gives the list back.")
def _l_send(interp, lst, args, node):
    lst.append(args[0])
    return lst


@_method(LIST_METHODS, "delete", 1, doc="list.delete(x) -- remove the first x; gives the list back.")
def _l_delete(interp, lst, args, node):
    if args[0] not in lst:
        raise DSLRuntimeError(f"{_i().to_str(args[0], True)} is not in the list")
    lst.remove(args[0])
    return lst


@_method(LIST_METHODS, "insert", 2, doc="list.insert(index, x) -- put x at that index "
                                        "(0 is the first place), as in Python; gives the list back.")
def _l_insert(interp, lst, args, node):
    lst.insert(_int(args[0], "The index"), args[1])
    return lst


@_method(LIST_METHODS, "pop", 0, 1, "list.pop(index?) -- remove and give back the last "
                                    "(or that) item.")
def _l_pop(interp, lst, args, node):
    if not lst:
        raise DSLRuntimeError("pop() from an empty list")
    i = _int(args[0], "The index") if args else -1
    if not -len(lst) <= i < len(lst):
        raise DSLRuntimeError(f"Index {i} out of range (length {len(lst)})")
    return lst.pop(i)


@_method(LIST_METHODS, "index", 1, doc="list.index(x) -- where x first appears (0 is the first place).")
def _l_index(interp, lst, args, node):
    if args[0] not in lst:
        raise DSLRuntimeError(f"{_i().to_str(args[0], True)} is not in the list")
    return lst.index(args[0])


@_method(LIST_METHODS, "count", 1, doc="list.count(x) -- how many times x appears.")
def _l_count(interp, lst, args, node):
    return lst.count(args[0])


@_method(LIST_METHODS, "sort", 0, 2, "list.sort(key_fn?, descending?) -- sort in place; "
                                     "gives the list back.")
def _l_sort(interp, lst, args, node):
    from .builtins import b_sort
    lst[:] = b_sort(interp, [lst] + args, node)
    return lst


@_method(LIST_METHODS, "join", 0, 2, "list.join(between = \"\", every = 1) -- the items as one string: "
                                     "[\"A\", \"B\", \"C\"].join(\"-\") is \"A-B-C\"; .join() glues them with "
                                     "nothing between; .join(\"-\", 2) puts \"-\" after every 2 items, so "
                                     "[\"A\", \"B\", \"C\", \"D\", \"E\"].join(\"-\", 2) is \"AB-CD-E\". "
                                     "every below 1 is a ValueError.")
def _l_join(interp, lst, args, node):
    between = args[0] if args else ""
    every = args[1] if len(args) > 1 else 1
    if not isinstance(between, str):
        raise DSLRuntimeError(f"join()'s between is a string, not {_i().to_str(between)}", error_type="TypeError")
    if isinstance(every, bool) or not isinstance(every, int) or every < 1:
        raise DSLRuntimeError(f"join()'s every is a whole number, 1 or more, not {_i().to_str(every)}",
                              error_type="ValueError")
    parts = [_i().to_str(v) for v in lst]
    return between.join("".join(parts[i:i + every]) for i in range(0, len(parts), every))


@_method(LIST_METHODS, "reverse", 0, doc="list.reverse() -- reverse in place; gives the list back.")
def _l_reverse(interp, lst, args, node):
    lst.reverse()
    return lst


@_method(LIST_METHODS, "extend", 1, doc="list.extend(other) -- add every item of other; "
                                        "gives the list back.")
def _l_extend(interp, lst, args, node):
    lst.extend(_items(args[0], "extend()"))
    return lst


@_method(LIST_METHODS, "copy", 0, doc="list.copy() -- a new list with the same items.")
def _l_copy(interp, lst, args, node):
    return list(lst)


@_method(LIST_METHODS, "clear", 0, doc="list.clear() -- remove every item; gives the list back.")
def _l_clear(interp, lst, args, node):
    lst.clear()
    return lst




# -- text ----------------------------------------------------------------------

def _text_method(name, lo, hi, doc, fn):
    def impl(interp, s, args, node):
        for a in args:
            if not isinstance(a, (str, int)) or isinstance(a, bool):
                raise DSLRuntimeError(f"text.{name}() got a {_i().type_name(a)}")
        return fn(s, *args)
    STR_METHODS[name] = (impl, lo, hi, doc)


for _name, _doc in [
    ("upper", "UPPER CASE"), ("lower", "lower case"), ("title", "Title Case Every Word"),
    ("capitalize", "First letter big, the rest small"), ("swapcase", "sWAP cASE"),
    ("isdigit", "true if every character is a digit"), ("isalpha", "true if every character is a letter"),
    ("isalnum", "true if only letters and digits"), ("isspace", "true if only spaces"),
    ("islower", "true if there are letters and all are small"),
    ("isupper", "true if there are letters and all are big"),
]:
    _text_method(_name, 0, 0, f"text.{_name}() -- {_doc}.", getattr(str, _name))

for _name, _doc in [("strip", "remove spaces (or the given characters) from both ends"),
                    ("lstrip", "... from the start"), ("rstrip", "... from the end")]:
    _text_method(_name, 0, 1, f"text.{_name}(chars?) -- {_doc}.", getattr(str, _name))

_text_method("char", 0, 0, "text.char() -- a list of the characters: \"abc\".char() is [\"a\", \"b\", \"c\"].",
             list)
_text_method("chars", 0, 0, "text.chars() -- the same as text.char().", list)
_text_method("split", 0, 1, "text.split(sep?) -- cut into a list at sep (default: spaces).",
             lambda s, sep=None: s.split(sep) if sep else s.split())
_text_method("replace", 2, 2, "text.replace(old, new) -- replace every old with new.", str.replace)
_text_method("startswith", 1, 1, "text.startswith(x) -- true if the text begins with x.", str.startswith)
_text_method("endswith", 1, 1, "text.endswith(x) -- true if the text ends with x.", str.endswith)
_text_method("find", 1, 1, "text.find(x) -- where x starts, or -1.", str.find)
_text_method("count", 1, 1, "text.count(x) -- how many times x appears.", str.count)
_text_method("zfill", 1, 1, "text.zfill(width) -- pad with zeros on the left: \"7\".zfill(3) is \"007\".",
             str.zfill)
_text_method("center", 1, 1, "text.center(width) -- pad with spaces on both sides.", str.center)
_text_method("ljust", 1, 1, "text.ljust(width) -- pad with spaces on the right.", str.ljust)
_text_method("rjust", 1, 1, "text.rjust(width) -- pad with spaces on the left.", str.rjust)


@_method(STR_METHODS, "join", 1, doc="text.join(list) -- glue the items with this text between: "
                                     "\", \".join([1, 2]) is \"1, 2\".")
def _s_join(interp, s, args, node):
    return s.join(_i().to_str(v) for v in _items(args[0], "join()"))


# -- dicts ---------------------------------------------------------------------

@_method(DICT_METHODS, "keys", 0, doc="dict.keys() -- a list of the keys.")
def _d_keys(interp, d, args, node):
    return list(d.keys())


@_method(DICT_METHODS, "values", 0, doc="dict.values() -- a list of the values.")
def _d_values(interp, d, args, node):
    return list(d.values())


@_method(DICT_METHODS, "items", 0, doc="dict.items() -- a list of (key, value) tuples.")
def _d_items(interp, d, args, node):
    return [(k, v) for k, v in d.items()]


@_method(DICT_METHODS, "get", 1, 2, "dict.get(key, default?) -- the value, or default "
                                    "(null) if the key is missing. d.get(nq c) for a non-quoted key.")
def _d_get(interp, d, args, node):
    value = dict_get(d, check_key(args[0]))
    return (args[1] if len(args) > 1 else None) if value is MISSING else value


@_method(DICT_METHODS, "pop", 1, 2, "dict.pop(key, default?) -- remove the key and give "
                                    "back its value.")
def _d_pop(interp, d, args, node):
    if dict_has(d, check_key(args[0])):
        return dict.pop(d, args[0])
    if len(args) > 1:
        return args[1]
    raise DSLRuntimeError(f"Key {_i().to_str(args[0], True)} not found")


@_method(DICT_METHODS, "update", 1, doc="dict.update(other) -- copy other's keys in; "
                                        "gives the dict back.")
def _d_update(interp, d, args, node):
    if not isinstance(args[0], dict):
        raise DSLRuntimeError("update() needs a dict")
    d.update(args[0])
    return d


@_method(DICT_METHODS, "setdefault", 2, doc="dict.setdefault(key, value) -- set the key only "
                                            "if it is missing; give back its value.")
def _d_setdefault(interp, d, args, node):
    return d.setdefault(args[0], args[1])


@_method(DICT_METHODS, "copy", 0, doc="dict.copy() -- a new dict with the same entries.")
def _d_copy(interp, d, args, node):
    return DSLDict(d)


@_method(DICT_METHODS, "dumps", 0, 1, "dict.dumps(indent?) -- the dict as JSON text: "
                                      "{'a': 2, b: 3}.dumps() is {\"a\": 2, \"b\": 3}. A non-quoted key "
                                      "becomes text; dumps(2) lays it out over lines, indented 2.")
def _d_dumps(interp, d, args, node):
    indent = args[0] if args else None
    if indent is not None and (not isinstance(indent, int) or isinstance(indent, bool) or not 0 <= indent <= 8):
        raise DSLRuntimeError("dumps(indent) needs a whole number from 0 to 8")
    return JSONValue(to_json(d, indent))


# -- tuples --------------------------------------------------------------------

@_method(TUPLE_METHODS, "count", 1, doc="tuple.count(x) -- how many times x is in the tuple.")
def _t_count(interp, t, args, node):
    return t.count(args[0])


@_method(TUPLE_METHODS, "index", 1, doc="tuple.index(x) -- where x first is in the tuple.")
def _t_index(interp, t, args, node):
    if args[0] not in t:
        raise DSLRuntimeError(f"{_i().to_str(args[0], True)} is not in the tuple", error_type="ValueError")
    return t.index(args[0])


# -- JSON ----------------------------------------------------------------------

@_method(JSON_METHODS, "parse", 0, doc="json.parse() -- the JSON as BDAI values: an object is a dict "
                                       "with quoted keys (d[\"a\"]), an array a list.")
def _j_parse(interp, j, args, node):
    return from_json(j.text)


def _indent_width(args, kind):
    n = args[0] if args else 2
    if isinstance(n, bool) or not isinstance(n, int) or not 0 <= n <= 10:
        raise DSLRuntimeError(f"{kind}.indent(n) takes a whole number of spaces, 0 to 10, like indent(2)",
                              error_type="ValueError")
    return n


@_method(DICT_METHODS, "indent", 0, 1, "dict.indent(n = 2) -- the same dict, shown one entry a line, "
                                       "indented n spaces (nested dicts and lists too). It stays a dict; "
                                       "its values can be anything: numbers, functions, interfaces.")
def _d_indent(interp, d, args, node):
    import copy
    out = copy.copy(d)                          # still a dict (or a record): only how it prints changes
    out.indent = _indent_width(args, "dict")
    return out


@_method(JSON_METHODS, "indent", 0, 1, "json.indent(n = 2) -- the same JSON, laid out one entry a line, "
                                       "indented n spaces. It stays JSON.")
def _j_indent(interp, j, args, node):
    import json as _json
    return JSONValue(_json.dumps(_json.loads(j.text), indent=_indent_width(args, "json"), ensure_ascii=False))


@_method(DICT_METHODS, "clear", 0, doc="dict.clear() -- remove every entry; gives the dict back.")
def _d_clear(interp, d, args, node):
    d.clear()
    return d


# -- sets ----------------------------------------------------------------------

@_method(SET_METHODS, "send", 1, doc="set.send(x) -- add x (if it isn't there yet); gives the set back.")
def _st_send(interp, st, args, node):
    st.add(args[0])
    return st


@_method(SET_METHODS, "delete", 1, doc="set.delete(x) -- remove x; gives the set back.")
def _st_delete(interp, st, args, node):
    st.remove(args[0])
    return st


@_method(SET_METHODS, "discard", 1, doc="set.discard(x) -- remove x if it is there; no error if not.")
def _st_discard(interp, st, args, node):
    st.remove(args[0], strict=False)
    return st


def _other_set(v, what):
    if isinstance(v, DSLSet):
        return v
    return DSLSet(_items(v, what))


for _name, _fn, _doc in [
    ("union", DSLSet.union, "everything in either (same as a + b)"),
    ("intersection", DSLSet.intersection, "what both have (same as a ! b)"),
    ("difference", DSLSet.difference, "what this has and other doesn't (same as a - b)"),
    ("issubset", DSLSet.is_subset, "true if other has everything this has (same as a <= b)"),
    ("issuperset", lambda a, b: b.is_subset(a), "true if this has everything other has (a >= b)"),
]:
    SET_METHODS[_name] = ((lambda f, n: lambda interp, st, args, node:
                           f(st, _other_set(args[0], f"{n}()")))(_fn, _name),
                          1, 1, f"set.{_name}(other) -- {_doc}.")


@_method(SET_METHODS, "copy", 0, doc="set.copy() -- a new set with the same values.")
def _st_copy(interp, st, args, node):
    return DSLSet(st.values())


@_method(SET_METHODS, "clear", 0, doc="set.clear() -- remove every value; gives the set back.")
def _st_clear(interp, st, args, node):
    st._items.clear()
    return st




# -- matrices ------------------------------------------------------------------

MATRIX_FIELDS = {
    "shape": lambda m: m.check().shape,
    "T": lambda m: m.transpose(),
}

for _name, _fn, _doc in [
    ("transpose", Matrix.transpose, "rows become columns (also m.T)"),
    ("det", Matrix.det, "the determinant (square matrices)"),
    ("inverse", Matrix.inverse, "the inverse: m @ m.inverse() is the identity"),
    ("trace", lambda m: _tidy(sum(m._square("trace()").rows[i][i] for i in range(len(m.rows)))),
     "the sum of the diagonal"),
    ("flatten", lambda m: [v for row in m.check().rows for v in row], "every number, row by row, in one list"),
    ("tolist", lambda m: [list(r) for r in m.check().rows], "a list of row lists"),
    ("sum", lambda m: _tidy(sum(v for row in m.check().rows for v in row)), "add up every number"),
    ("copy", lambda m: Matrix.build(m.rows), "a new matrix with the same numbers"),
]:
    MATRIX_METHODS[_name] = ((lambda f: lambda interp, m, args, node: f(m))(_fn),
                             0, 0, f"matrix.{_name}() -- {_doc}.")


@_method(MATRIX_METHODS, "row", 1, doc="matrix.row(i) -- a copy of row i (0 is the first).")
def _m_row(interp, m, args, node):
    return list(m.dsl_index(args[0]))


@_method(MATRIX_METHODS, "col", 1, doc="matrix.col(j) -- column j as a list (0 is the first).")
def _m_col(interp, m, args, node):
    j = _int(args[0], "Column number")
    m = m.check()
    if not -m.shape[1] <= j < m.shape[1]:
        raise DSLRuntimeError(f"Column {j} out of range (the matrix has {m.shape[1]} columns)")
    return [row[j] for row in m.rows]


def method_table(value):
    if isinstance(value, list):
        return LIST_METHODS
    if isinstance(value, str):
        return STR_METHODS
    if isinstance(value, dict):
        return DICT_METHODS
    if isinstance(value, DSLSet):
        return SET_METHODS
    if isinstance(value, Matrix):
        return MATRIX_METHODS
    if isinstance(value, tuple):
        return TUPLE_METHODS
    if isinstance(value, JSONValue):
        return JSON_METHODS
    return None


def bound_method(value, name):
    """x.name for a built-in kind of value: a Builtin that already knows x (or, for
    m.shape and m.T, the value itself), or None if there is no such method."""
    if isinstance(value, Matrix) and name in MATRIX_FIELDS:
        return MATRIX_FIELDS[name](value)              # m.shape and m.T are values
    table = method_table(value)
    if table is None or name not in table:
        return None
    fn, lo, hi, doc = table[name]
    kind = _i().type_name(value)
    return _i().Builtin(f"{kind}.{name}", lambda interp, args, node: fn(interp, value, args, node),
                        doc, lo, hi, "method")


def method_names(value) -> list:
    names = list(method_table(value) or ())
    if isinstance(value, Matrix):
        names = list(MATRIX_FIELDS) + names
    return names


def method_docs() -> list[dict]:
    """Every method, for help() and the DSL Studio reference."""
    out = []
    for kind, table in [("list", LIST_METHODS), ("text", STR_METHODS), ("dict", DICT_METHODS),
                        ("set", SET_METHODS), ("matrix", MATRIX_METHODS), ("tuple", TUPLE_METHODS),
                        ("json", JSON_METHODS)]:
        for name, (_, _, _, doc) in table.items():
            out.append({"name": f"{kind}.{name}", "doc": doc, "category": "methods"})
    return out


# ---------------------------------------------------------------------------
# Helpers shared with builtins.py
# ---------------------------------------------------------------------------

def _items(value, what="argument") -> list:
    """The items of anything you can loop over, as a list."""
    if isinstance(value, list):
        return value
    if isinstance(value, tuple):
        return list(value)
    if isinstance(value, str):
        return list(value)
    if isinstance(value, dict):
        return list(value.keys())
    if isinstance(value, (DSLSet, Matrix)):
        return value.dsl_iter()
    raise DSLRuntimeError(f"{what} needs something to go through (a list, set, text, dict "
                          f"or matrix), not a {_i().type_name(value)}")


items_of = _items


def matrix_op(op, a, b):
    """Maths with matrices: + - * / elementwise (or with a number), @ the matrix product."""
    if op == "@":
        if isinstance(a, Matrix) and isinstance(b, (Matrix, list)):
            return a.matmul(b)
        return None
    fns = {"+": lambda x, y: x + y, "-": lambda x, y: x - y,
           "*": lambda x, y: x * y, "/": lambda x, y: x / y}
    if op not in fns:
        return None
    if isinstance(a, Matrix) and (isinstance(b, Matrix) or _is_num(b)):
        if op == "/" and (b == 0 if _is_num(b) else any(v == 0 for r in b.rows for v in r)):
            raise DSLRuntimeError("Division by zero")
        return a.elementwise(b, fns[op], op)
    if _is_num(a) and isinstance(b, Matrix) and op in "+*":
        return b.elementwise(a, fns[op], op)
    if _is_num(a) and isinstance(b, Matrix) and op == "-":
        return b.elementwise(a, lambda x, y: y - x, op)
    return None


def set_op(op, a, b):
    """+ union, ! intersection, - difference, <= subset, < proper subset (and >= >)."""
    if not (isinstance(a, DSLSet) and isinstance(b, DSLSet)):
        return None
    return {
        "+": lambda: a.union(b), "!": lambda: a.intersection(b), "-": lambda: a.difference(b),
        "<=": lambda: a.is_subset(b), "<": lambda: a.is_subset(b) and len(a) < len(b),
        ">=": lambda: b.is_subset(a), ">": lambda: b.is_subset(a) and len(b) < len(a),
    }.get(op, lambda: None)()


__all__ = ["DSLSet", "Matrix", "bound_method", "method_names", "method_docs", "items_of",
           "matrix_op", "set_op", "math"]
