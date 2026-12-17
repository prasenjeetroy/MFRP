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


class DSLRuntimeError(DSLError):
    kind = "RuntimeError"


class DSLLimitError(DSLRuntimeError):
    """Raised when a script exceeds its time / step / output budget.

    Scripts run ON THE SERVER, so an infinite loop must never be able to
    freeze it.  This is called *sandboxing*.
    """

    kind = "LimitError"


def suggest(name: str, candidates) -> str:
    """'Did you mean ...?' using fuzzy string matching from the stdlib."""
    match = difflib.get_close_matches(name, list(candidates), n=1, cutoff=0.7)
    return f" Did you mean '{match[0]}'?" if match else ""
