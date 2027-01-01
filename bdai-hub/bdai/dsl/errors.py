"""
bdai.dsl.errors -- Friendly error messages.

A good language tells you WHERE and WHY something went wrong.  Every error
carries a line/column, and `format_with_source` draws a caret under the
offending spot:

    line 2, col 15: Undefined variable 'acuracy'. Did you mean 'accuracy'?
      print(acuracy)
            ^
"""

from __future__ import annotations

import difflib


class DSLError(Exception):
    """Base class for every error raised while running BDAI Script."""

    kind = "Error"

    def __init__(self, message: str, line: int | None = None, col: int | None = None):
        super().__init__(message)
        self.message = message
        self.line = line
        self.col = col

    def __str__(self) -> str:
        if self.line is not None:
            return f"line {self.line}, col {self.col}: {self.message}"
        return self.message

    def format_with_source(self, source: str) -> str:
        text = f"{self.kind}: {self}"
        if self.line is None:
            return text
        lines = source.splitlines()
        if 1 <= self.line <= len(lines):
            src_line = lines[self.line - 1]
            caret = " " * (max(self.col, 1) - 1 + 2) + "^"
            text += f"\n  {src_line}\n{caret}"
        return text

    def to_dict(self) -> dict:
        return {"kind": self.kind, "message": self.message, "line": self.line, "col": self.col}


class DSLSyntaxError(DSLError):
    kind = "SyntaxError"


# The error types a script can catch:   x / y *{{if ZeroDivisionError print("...")}}*
# They have Python's names, so what you learn here carries over.  `Error`
# catches every one of them.
ERROR_TYPES = ("Error", "ZeroDivisionError", "ValueError", "TypeError", "IndexError",
               "KeyError", "NameError", "AttributeError", "EOFError", "AssertionError",
               "ImportError", "ConnectionError", "TimeoutError", "HTTPError", "TermError",
               "FunctionReturnError", "StoreError")

# Which type a message belongs to, checked in order.
_ERROR_RULES = [
    ("ZeroDivisionError", ("by zero", "to a negative power")),
    ("IndexError", ("out of range",)),
    ("KeyError", ("not found", "has no key")),
    ("NameError", ("Undefined variable", "Undefined module")),
    ("AttributeError", ("has no method", "has no field")),
    ("EOFError", ("no answer is left", "No more input")),
    ("AssertionError", ("Assertion failed",)),
    ("ValueError", ("Expected a whole number", "Expected a number", "Expected yes or no",
                    "Cannot convert", "is not in the list", "is not in the set",
                    "can't be negative", "has no real answer", "Math error", "is undefined for")),
    ("TypeError", ("Unsupported operation", "is not callable", "arguments, got", "must be a",
                   "Cannot negate", "Cannot index", "Cannot loop", "Cannot slice", "needs a",
                   "Can't use", "Can't multiply")),
]


def classify(message: str) -> str:
    for name, parts in _ERROR_RULES:
        if any(part in message for part in parts):
            return name
    return "Error"


class DSLRuntimeError(DSLError):
    """An error while running.  `error_type` is its catchable name, such as
    ZeroDivisionError; it is also shown as the error's kind."""

    kind = "RuntimeError"

    def __init__(self, message: str, line: int | None = None, col: int | None = None,
                 error_type: str | None = None):
        super().__init__(message, line, col)
        self.error_type = error_type or classify(message)
        if self.error_type != "Error":
            self.kind = self.error_type


class RaisedError(DSLRuntimeError):
    """err("...") -- an error the script raised on purpose.  The console shows
    just its message (in red); try/except and *{{if Error ...}}* catch it."""

    def __init__(self, message: str, line: int | None = None, col: int | None = None,
                 error_type: str = "Error"):
        super().__init__(message, line, col, error_type)
        self.kind = error_type

    def format_with_source(self, source: str) -> str:
        return self.message

    def to_dict(self) -> dict:
        return {**super().to_dict(), "raised": True}


class DSLLimitError(DSLRuntimeError):
    """Raised when a script exceeds its time / step / output budget.

    Scripts run ON THE SERVER, so an infinite loop must never be able to
    freeze it.  This is called *sandboxing*.  It can't be caught by a
    script's error handling, so a script can't escape its limits.
    """

    kind = "LimitError"

    def __init__(self, message: str, line: int | None = None, col: int | None = None):
        super().__init__(message, line, col, error_type="LimitError")
        self.kind = "LimitError"


# Names BDAI Script has one spelling for: what to write instead.
RENAMED = {"True": "true", "False": "false", "None": "null", "reversed": "reverse",
           "sorted": "sort", "input": '? "prompt"'}
RENAMED_METHODS = {"append": "send", "add": "send", "remove": "delete"}


def renamed(name: str, table=None) -> str:
    """' Write true (BDAI Script's spelling).' for a name that has another spelling."""
    better = (table or RENAMED).get(name)
    if better is None:
        return ""
    if better.startswith("?"):
        return " To ask for input, write ? \"prompt\", e.g. name = ? \"Your name: \"."
    return f" BDAI Script writes '{better}' (one spelling for each thing)."


def suggest(name: str, candidates) -> str:
    """'Did you mean ...?' using fuzzy string matching from the stdlib."""
    match = difflib.get_close_matches(name, list(candidates), n=1, cutoff=0.7)
    return f" Did you mean '{match[0]}'?" if match else ""
