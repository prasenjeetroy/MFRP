"""
bdai.dsl.lexer -- Step 1 of running a language: turn characters into TOKENS.

Source code is just a string.  The lexer (a.k.a. tokenizer or scanner)
walks it one character at a time and groups characters into meaningful
chunks:

    let acc = 0.95   # comment
    ^^^ ^^^ ^ ^^^^
    LET IDENT = NUMBER          (whitespace and comments are dropped)

Each token remembers its line and column, so error messages can point at
the exact spot ("line 3, col 9: unexpected ')'").

Newlines matter in BDAI Script because they end statements, BUT:
  * newlines inside (...) and [...] are ignored, so long calls can wrap
    (but inside a { } block nested in a call, newlines count again)
  * a line that starts with `|>` or `.` continues the previous line, so
    pipelines can be written vertically:
        dataset("iris")
          |> shuffle()
          |> split(0.8)

`--` at the START of a statement is one token, the timing marker in
`-- delay time(2000)` and `-- after time(5000) clr_scrn`.  Anywhere else
it is still two minus signs, so `5 --3` is 5 - (-3) = 8.  `---` on a line
of its own ends a chain: the next line can't continue it with `.`.

`*{{` and `}}*` wrap an error handler:  a / b *{{if ZeroDivisionError ...}}*
A line starting with `*{{` continues the line above, like `|>` and `.`.
`*{ ... }*` is the short form (ZeroDivisionError --> handler, ...), and
`or*{` / `and*{` open it too; a line starting with one continues the line above.

`t"Hi {name}"` is a TEMPLATE token: the text between the quotes, which the
parser splits into plain text and the {expressions} to fill in.

`/# ... #/` is a LONG COMMENT: everything from /# to the next #/ is skipped,
over as many lines as it takes or within one line, and the code after #/ runs
as usual:  x = 1 /# note #/ + 2  is x = 3.  (The old @# ... #@ and &# ... #&
are SyntaxErrors that point to /#.)

Three quotes (three ' or three ") make a LONG STRING, as in Python: they can run over
several lines and hold ' and " freely.  t and three quotes is a long template.

`4i`, `4j` and `4@e` are complex, hyperbolic and dual numbers (UNITNUM
tokens): the unit comes straight after a number, so `i` alone is still an
ordinary name, and `m @ e` with spaces is still the matrix product.  @e is
the dual unit ε (4ε works too).  See bdai/dsl/numbers.py.

`n"pi"` is a NUMBER NAME: the name of a number (e, pi, tau, phi, inf, nan),
which num() turns into its value.  (num("pi") is an error: "pi" is text.)
`n{name}` (no spaces before the brace) is a number name held in the variable
`name`, e.g. a parameter: define f(c) { return num(n{c}) }  then f("e").
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

from .errors import DSLSyntaxError

KEYWORDS = {
    "let", "return", "if", "elif", "else", "while", "for", "in",
    "break", "continue", "true", "false", "null", "and", "or", "not", "piecewise", "inline", "eqtn", "undefined", "NaN",
}

# Longest operators first, so "**" is matched before "*".
OPERATORS = [
    "\\\\", "+/-", "*{{", "}}*", "*{", "}*", "==>", "-->", "||", "|>", "=>", "->", "**", "===", "!==", "==", "!=", "<=", ">=", "+=", "-=", "*=", "/=",
    "+", "-", "*", "/", "%", "<", ">", "=", "(", ")", "[", "]", "{", "}",
    ",", ":", ".", ";", "!", "?", "@", "±", "|",
]

# The names n"..." can hold, and their values.
NUMBER_NAMES = {
    "e": math.e, "pi": math.pi, "tau": math.tau, "phi": (1 + math.sqrt(5)) / 2,
    "inf": math.inf, "-inf": -math.inf, "nan": math.nan,
}

# x.2f: show x with 2 decimals (an FDIGITS token after the '.').
_FIXED = re.compile(r"\.(\d+)f(?![\w])")

# n{name}: the number name held in a variable (a NUMVAR token).
NUMVAR = re.compile(r"n\{\s*([A-Za-z_]\w*)\s*\}")

ESCAPES = {"n": "\n", "t": "\t", "\\": "\\", '"': '"', "'": "'", "0": "\0"}


@dataclass(frozen=True)
class Token:
    type: str      # NUMBER, UNITNUM, STRING, TEMPLATE, NUMNAME, NUMVAR, IDENT, KEYWORD, OP, NEWLINE, EOF
    value: object
    line: int
    col: int

    def __repr__(self) -> str:
        return f"Token({self.type}, {self.value!r}, {self.line}:{self.col})"


class Lexer:
    def __init__(self, source: str):
        self.src = source
        self.pos = 0
        self.line = 1
        self.col = 1
        self.tokens: list[Token] = []
        # Stack of open brackets.  Newlines are ignored while the innermost
        # open bracket is ( or [, but significant inside { } (code blocks).
        self.brackets: list[str] = []

    # -- character helpers --------------------------------------------------
    def peek(self, offset: int = 0) -> str:
        i = self.pos + offset
        return self.src[i] if i < len(self.src) else ""

    def advance(self) -> str:
        ch = self.src[self.pos]
        self.pos += 1
        if ch == "\n":
            self.line += 1
            self.col = 1
        else:
            self.col += 1
        return ch

    def error(self, msg: str):
        raise DSLSyntaxError(msg, self.line, self.col)

    def add(self, type_: str, value, line: int, col: int):
        self.tokens.append(Token(type_, value, line, col))

    # -- main loop ----------------------------------------------------------
    def tokenize(self) -> list[Token]:
        while self.pos < len(self.src):
            ch = self.peek()
            line, col = self.line, self.col
            if ch in " \t\r":
                self.advance()
            elif ch == "/" and self.peek(1) == "#":
                self._long_comment(line, col)
            elif ch in "&@" and self.peek(1) == "#":
                raise DSLSyntaxError(f"Long comments are written /# ... #/ now (not {ch}# ... #{ch})", line, col)
            elif ch == "#":
                while self.peek() and self.peek() != "\n":
                    self.advance()
            elif ch == "\n":
                self.advance()
                self._newline(line, col)
            elif ch == "." and self._fixed_digits(line, col):
                pass                                     # price.2f: shown with 2 decimals
            elif ch.isdigit() or (ch == "." and self.peek(1).isdigit()):
                self._number(line, col)
            elif ch in "\"'":
                self._string(line, col)
            elif ch == "t" and self.peek(1) and self.peek(1) in "\"'":
                self.advance()
                self._string(line, col, "TEMPLATE")
            elif ch == "n" and self.peek(1) and self.peek(1) in "\"'":
                self.advance()
                self._string(line, col, "NUMNAME")
                name = self.tokens[-1].value
                if name.strip().lower() not in NUMBER_NAMES:
                    raise DSLSyntaxError(f'n"{name}" is not a number name. n"..." can be: '
                                         + ", ".join(NUMBER_NAMES), line, col)
            elif ch == "n" and self.peek(1) == "{" and (m := NUMVAR.match(self.src, self.pos)) \
                    and not (self.pos and (self.src[self.pos - 1].isalnum() or self.src[self.pos - 1] in "_.")):
                for _ in range(m.end() - m.start()):
                    self.advance()
                self.add("NUMVAR", m.group(1), line, col)
            elif ch == "-" and self.peek(1) == "-" and self._at_statement_start():
                marker = "---" if self.peek(2) == "-" else "--"
                for _ in marker:
                    self.advance()
                self.add("OP", marker, line, col)
            elif ch.isalpha() or ch == "_":
                self._identifier(line, col)
            else:
                self._operator(line, col)
        self._newline(self.line, self.col)
        self.add("EOF", None, self.line, self.col)
        return self.tokens

    def _long_comment(self, line, col):
        """/# ... #/ -- skip it all, keeping the line count right."""
        end = self.src.find("#/", self.pos + 2)
        if end < 0:
            raise DSLSyntaxError("This long comment has no end: close /# with #/", line, col)
        while self.pos < end + 2:
            self.advance()

    def _newline(self, line, col):
        if self.brackets and self.brackets[-1] in "([":
            return
        if not self.tokens or self.tokens[-1].type == "NEWLINE":
            return                  # collapse blank lines
        if self.tokens[-1].type == "OP" and self.tokens[-1].value in ("{", ",", "|>", "=>"):
            return                  # obviously unfinished line
        if self.tokens[-1].type == "OP" and self.tokens[-1].value == "---":
            pass                    # `---` ends the chain: never continue past it
        elif self._next_line_continues():
            return
        self.add("NEWLINE", "\n", line, col)

    def _at_statement_start(self) -> bool:
        """Is the next token the first one of a statement?"""
        if self.brackets and self.brackets[-1] in "([":
            return False
        if not self.tokens:
            return True
        last = self.tokens[-1]
        if last.type == "OP" and last.value in ("==>", "=>"):
            # (x) ==> -- animate ...: a timing statement as a function's body
            rest = self.src[self.pos + 2:].lstrip(" \t")
            word = rest.split(None, 1)[0] if rest.strip() else ""
            return word in ("animate", "blink", "delay", "after")
        return last.type == "NEWLINE" or (last.type == "OP" and last.value in ("{", ";"))

    def _next_line_continues(self) -> bool:
        """Does the next non-blank, non-comment line start with |> or . ?"""
        i = self.pos
        while i < len(self.src):
            ch = self.src[i]
            if ch in " \t\r\n":
                i += 1
            elif self.src.startswith("/#", i):
                end = self.src.find("#/", i + 2)
                i = len(self.src) if end < 0 else end + 2
            elif ch == "#":
                while i < len(self.src) and self.src[i] != "\n":
                    i += 1
            else:
                rest = self.src[i:i + 2]
                return (rest == "|>" or self.src.startswith(("*{", "or*{", "and*{"), i)
                        or (ch == "." and not rest[1:].isdigit()))
        return False

    def _fixed_digits(self, line, col) -> bool:
        """x.2f, (a / b).0f: '.' then a FDIGITS token (how many decimals to show)."""
        m = _FIXED.match(self.src, self.pos)
        if not m or not self.tokens:
            return False
        last = self.tokens[-1]
        if not (last.type in ("IDENT", "NUMBER", "NUMNAME", "STRING", "NUMVAR", "FDIGITS")
                or (last.type == "KEYWORD" and last.value in ("NaN", "undefined", "true", "false", "null")) or (last.type == "OP" and last.value in (")", "]", "}"))):
            return False
        self.add("OP", ".", line, col)
        self.add("FDIGITS", int(m.group(1)), line, col + 1)
        for _ in range(m.end() - self.pos):
            self.advance()
        return True

    def _number(self, line, col):
        start = self.pos
        seen_dot = seen_exp = False
        while True:
            ch = self.peek()
            if ch.isdigit() or ch == "_":
                self.advance()
            elif ch == "." and not seen_dot and not seen_exp and self.peek(1).isdigit() \
                    and not (self.pos > start and _FIXED.match(self.src, self.pos)):   # 10.0f: 10, shown .0f
                seen_dot = True
                self.advance()
            elif ch == "e" and not seen_exp and (self.peek(1).isdigit() or
                                                  (self.peek(1) in "+-" and self.peek(2).isdigit())):
                seen_exp = True
                self.advance()
                if self.peek() in "+-":
                    self.advance()
            elif ch == "%" and self.peek(1) == "e" and not seen_exp and (
                    self.peek(2).isdigit() or (self.peek(2) in "+-" and self.peek(3).isdigit())):
                seen_exp = True                  # 10%e100 is 10 × 10 ** 100 (10 % e is still modulo)
                self.advance()
                self.advance()
                if self.peek() in "+-":
                    self.advance()
            else:
                break
        if self.peek() == "E" and not seen_exp and (self.peek(1).isdigit() or
                                                     (self.peek(1) in "+-" and self.peek(2).isdigit())):
            whole = self.src[start:self.pos]
            raise DSLSyntaxError(f"Powers of 10 are written with %e: {whole}%e{self.src[self.pos + 1:].split()[0]} "
                                 f"is {whole} × 10 ** {self.src[self.pos + 1:].split()[0]}", line, col)
        text = self.src[start:self.pos].replace("_", "").replace("%e", "e")
        value = float(text) if (seen_dot or seen_exp) else int(text)
        for unit in ("@e", "i", "j", "ε"):          # 4i complex, 4j hyperbolic, 4@e dual
            after = self.peek(len(unit))
            if self.src.startswith(unit, self.pos) and not (after.isalnum() or after == "_"):
                for _ in unit:
                    self.advance()
                self.add("UNITNUM", {"value": value, "unit": unit}, line, col)
                return
        self.add("NUMBER", value, line, col)

    def _string(self, line, col, type_="STRING"):
        quote = self.advance()
        long = self.peek() == quote and self.peek(1) == quote      # ''' or """: a long string
        if long:
            self.advance()
            self.advance()
        chars = []
        while True:
            if self.pos >= len(self.src) or (self.peek() == "\n" and not long):
                if long:
                    raise DSLSyntaxError(f"This long string has no end: close it with {quote * 3}", line, col)
                raise DSLSyntaxError("Unterminated string (missing closing quote)", line, col)
            ch = self.advance()
            if ch == quote and not long:
                break
            if ch == quote and self.src.startswith(quote * 2, self.pos):
                self.advance()
                self.advance()
                break
            if ch == "\\":
                esc = self.advance() if self.pos < len(self.src) else ""
                if esc in "{}" and esc:              # \{ and \}: a brace, never a {fill-in}
                    chars.append(esc * 2 if type_ == "TEMPLATE" else esc)   # t"": {{ is a plain {
                    continue
                if esc not in ESCAPES:
                    self.error(f"Unknown escape sequence '\\{esc}'")
                chars.append(ESCAPES[esc])
            else:
                chars.append(ch)
        self.add(type_, "".join(chars), line, col)

    def _identifier(self, line, col):
        start = self.pos
        while self.peek() and (self.peek().isalnum() or self.peek() == "_"):
            self.advance()
        word = self.src[start:self.pos]
        if word in ("or", "and") and self.src.startswith("*{", self.pos) \
                and not self.src.startswith("*{{", self.pos):
            self.advance()                          # or*{ ... }*, and*{ ... }*: an error handler
            self.advance()
            self.brackets.append("{")
            self.add("OP", word + "*{", line, col)
            return
        self.add("KEYWORD" if word in KEYWORDS else "IDENT", word, line, col)

    def _operator(self, line, col):
        for op in OPERATORS:
            if self.src.startswith(op, self.pos):
                for _ in op:
                    self.advance()
                if op == "*{{":
                    self.brackets.append("(")       # newlines don't end the handler
                elif op == "*{":
                    self.brackets.append("{")       # its parts can go on lines of their own
                elif op in "([{":
                    self.brackets.append(op)
                elif (op in ")]}" or op in ("}}*", "}*")) and self.brackets:
                    self.brackets.pop()
                self.add("OP", op, line, col)
                return
        self.error(f"Unexpected character {self.peek()!r}")


def tokenize(source: str) -> list[Token]:
    return Lexer(source).tokenize()
