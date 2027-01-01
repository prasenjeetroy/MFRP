"""
bdai.dsl.parser -- Step 2: turn tokens into a syntax tree.

This is a RECURSIVE-DESCENT parser: one Python method per grammar rule,
each calling the rules below it.  Operator precedence falls out naturally
from the call order -- lower rules bind tighter.

Grammar (EBNF-ish, lowest precedence first):

    program    := statement* EOF
    statement  := let | const | matrix | fn_decl | return | if | while | for
                | "break" | "continue" | timing | interface | module | use
                | "clr_scrn" | "---" | expression
    let        := "let" IDENT "=" expression
    const      := "const" IDENT "=" expression
    fn_decl    := "define" IDENT "(" params? ")" block     (fn is gone: define is the only way)
    params     := param ("," param)*
    param      := IDENT (":" IDENT)? guard?        items: list *{{if ValueError print("A list, please")}}*
    matrix     := IDENT "(" expr "*" expr ")" "=" ( "row1" ":" list ) ( "rowN" ":" list )*
    if         := "if" expr block ("elif" expr block)* ("else" block)?
    while      := "while" expr block
    for        := "for" IDENT ("," IDENT)* "in" expr block      for key, value in d.items()
    try        := "try" block ("except" ERROR_NAME? ("as" IDENT)? block)* ("finally" block)?
    block      := "{" statement* "}"

    timing     := "--" chain | "--" "animate" (animate_blk | chain)
    chain      := step ("," step)* ("," "loop" "(" ")" "while" expr ("," "clr_scrn")?)?
    step       := "clr_scrn" | ("delay" | "after") "time" "(" expr ")"
                | "after" "time" "(" expr ")" (block | step) | "animate" ...
                | expr ("after" "time" "(" expr ")")? | statement
    animate_blk:= "{" (chain NEWLINE)* ("@"? "loop" "(" ")" "while" expr)? "}"   (also an expression)
    interface  := "interface" IDENT ("(" IDENT ")")? ( "{" member* "}" | "-->" member (";" member)* )   (BDAI's class)
    member     := "let"? IDENT ("=" expr)? | "@" IDENT "(" params? ")" ( "==>" expr | block )
                                            methods use @ (not define); @cstr / @constructor is __cstr__
    err_name   := "err_name" IDENT "(" params? ")" "{" guard+ "}"   a stored, reusable check
    module     := "module" IDENT ":" "start" statement* "end"
    use        := "use" IDENT
    import     := "import" (IDENT | STRING "as" IDENT) ("as" IDENT)?
                | "from" (IDENT | STRING) "import" ("*" | IDENT ("," IDENT)*)
    from_mod   := "from" IDENT "-->" IDENT ("," IDENT)* ("," "self")?   members of a module that ran

`interface`, `module`, `use`, `import`, `from`, `as`, `start`, `end`, `after`, `delay`, `time`, `animate`, `loop`,
`const`, `define`,
`try`, `except`, `finally`, `err_name`,
`input_type`, `row1`, `row2`, ... and `clr_scrn` are CONTEXTUAL keywords: they are only special in exactly these
positions, so older scripts that use them as variable names still work.

    expression := assignment
    assignment := conditional (("=" | "+=" | "-=" | "*=" | "/=") assignment)?
    conditional:= pipe guard* ( "if" or "else" conditional )?        a if c else b
    guard      := "*{{" ("if" catch)+ "}}*"     a / b *{{if ZeroDivisionError print("...")}}*
    catch      := ERROR_NAME ("(" expr ")")? ("and" or)? ":"? pipe ("->" "terminate")?
                                            Error(x) only: a custom check; `and`: only when ...
    pipe       := or ("|>" or)*             a |> f(b)   ==>   f(a, b)
    or         := and ("or" and)*
    and        := not ("and" not)*
    not        := "not" not | comparison
    comparison := sum (("==" | "!=" | "===" | "!==" | "<" | ">" | "<=" | ">=" | "in") sum)*
                  == and != are loose (3 == "3"), === and !== strict (same kind too), as in JavaScript
                  (a and b) < 0 is a < 0 and b < 0: a bracketed and/or group spreads
    sum        := product (("+" | "-" | "!") product)*     ! is set intersection
    product    := unary (("*" | "/" | "%" | "@") unary)*   @ is matrix product
    unary      := "-" unary | power
    power      := postfix ("**" unary)?     right-associative: 2**3**2 = 2**9
    postfix    := primary ( "(" args ")" | "[" index "]" | "." IDENT )*
    index      := expr | expr? ":" expr? (":" expr?)?       a slice, as in Python
    primary    := NUMBER | UNITNUM | STRING | TEMPLATE | NUMNAME | "true" | "false" | "null" | IDENT
                | "(" expr ")" | list | list_comp | dict | set | define_lit | input | arrow
    arrow      := ( "(" params? ")" | IDENT ) ("==>" | "=>") ( conditional | timing )
    list_comp  := "[" expr "for" IDENT "in" expr ("if" expr)? "]"
    set        := "{" expr ("," expr)* "}"          ({} alone is an empty dict)
    input      := "?" sum? ("input_type" "=" IDENT)?
    define_lit := "define" "(" params? ")" block     a nameless function with a block body
"""

from __future__ import annotations

from . import ast as A
from .datatypes import Key
from .errors import ERROR_TYPES, DSLSyntaxError, suggest
from .lexer import Token, tokenize

COMPARISON_OPS = ("===", "!==", "==", "!=", "<", ">", "<=", ">=")
ASSIGN_OPS = ("=", "+=", "-=", "*=", "/=")
INPUT_TYPES = ("str", "int", "float", "number", "num", "bool")


def _move(node, line, col):
    """Put a t-string's {expression} (parsed on its own, from line 1) at its place in the script."""
    seen = set()

    def walk(n):
        if id(n) in seen:
            return
        seen.add(id(n))
        if isinstance(n, A.Node):
            if n.line is not None:
                n.col = (col + n.col - 1) if n.line == 1 and n.col is not None else n.col
                n.line = line + n.line - 1
            for value in vars(n).values():
                walk(value)
        elif isinstance(n, (list, tuple)):
            for item in n:
                walk(item)
        elif isinstance(n, dict):
            for item in n.values():
                walk(item)
    walk(node)


# What a statement does, rather than just being a value (for one-line ==> rules)
DOING = (A.Call, A.Assign, A.Inline, A.InlineLine, A.Animate, A.Start, A.Steps)


def doing(expr) -> bool:
    """Does this do something (a call, x = 1, ...), rather than just being a value?"""
    if isinstance(expr, A.Seq):
        return doing(expr.parts[-1])
    if isinstance(expr, A.Conditional):
        return doing(expr.then) and doing(expr.other)
    return isinstance(expr, DOING)


class Parser:
    def __init__(self, tokens: list[Token]):
        self.tokens = tokens
        self.i = 0
        self.inline_depth = 0          # inside an inline: @{...} is allowed

    # -- token helpers --------------------------------------------------------
    @property
    def tok(self) -> Token:
        return self.tokens[self.i]

    def check(self, type_: str, value=None) -> bool:
        t = self.tok
        return t.type == type_ and (value is None or t.value == value)

    def check_op(self, *ops) -> bool:
        return self.tok.type == "OP" and self.tok.value in ops

    def check_kw(self, *words) -> bool:
        return self.tok.type == "KEYWORD" and self.tok.value in words

    def advance(self) -> Token:
        t = self.tok
        if t.type != "EOF":
            self.i += 1
        return t

    def expect_op(self, op: str, context: str = "") -> Token:
        if not self.check_op(op):
            self.error(f"Expected '{op}'{context}, found {self.describe(self.tok)}")
        return self.advance()

    def expect_ident(self, context: str = "") -> str:
        if not self.check("IDENT"):
            self.error(f"Expected a name{context}, found {self.describe(self.tok)}")
        return self.advance().value

    def skip_newlines(self):
        while self.check("NEWLINE") or self.check_op(";"):
            self.advance()

    @staticmethod
    def describe(t: Token) -> str:
        if t.type == "EOF":
            return "end of file"
        if t.type == "NEWLINE":
            return "end of line"
        return f"'{t.value}'"

    def error(self, msg: str, tok: Token | None = None):
        tok = tok or self.tok
        raise DSLSyntaxError(msg, tok.line, tok.col)

    def node(self, cls, tok: Token, *args):
        return cls(*args, line=tok.line, col=tok.col)

    # -- program & statements ---------------------------------------------------
    def parse_program(self) -> A.Program:
        body = []
        self.skip_newlines()
        while not self.check("EOF"):
            body.append(self.statement())
            self.end_statement()
        return A.Program(body, line=1, col=1)

    def end_statement(self):
        if self.check("NEWLINE") or self.check_op(";"):
            self.skip_newlines()
        elif self.i > 0 and self.tokens[self.i - 1].type == "OP" and \
                self.tokens[self.i - 1].value == "}":
            pass    # `if x { ... } print(y)` -- a block's '}' may end a statement
        elif not (self.check("EOF") or self.check_op("}")):
            self.error(f"Expected end of statement, found {self.describe(self.tok)}. "
                       "Put each statement on its own line or separate them with ';'")

    def peek_tok(self, offset: int = 1) -> Token:
        return self.tokens[min(self.i + offset, len(self.tokens) - 1)]

    def at_end_of_statement(self, offset: int = 0) -> bool:
        t = self.peek_tok(offset)
        return t.type in ("NEWLINE", "EOF") or (t.type == "OP" and t.value in (";", "}"))

    def statement(self):
        t = self.tok
        if self.check("KEYWORD", "inline"):          # inline "=>", x = 2: parts on one line
            first = self.inline_math()
            if not self.check_op(","):
                return self.node(A.ExprStmt, t, first)
            parts = [first]
            while self.check_op(","):
                self.advance()
                parts.append(self.inline_body(self.tok))
            return self.node(A.ExprStmt, t, self.node(A.InlineLine, t, parts))
        if self.check_op("--"):
            return self.timing_stmt()
        if self.check_op("---"):
            self.advance()
            return self.node(A.ChainEnd, t)
        if t.type == "IDENT" and self.unpack_ahead():
            return self.unpack_stmt()
        if t.type == "IDENT":
            nxt, after_next = self.peek_tok(1), self.peek_tok(2)
            if t.value == "const" and nxt.type == "IDENT" and after_next.type == "OP" \
                    and after_next.value == "=":
                self.advance()
                name = self.advance().value
                self.advance()
                return self.node(A.Const, t, name, self.expression())
            if nxt.type == "OP" and nxt.value == "(" and self.looks_like_matrix():
                return self.matrix_stmt()
            if t.value == "define" and nxt.type == "IDENT" and after_next.type == "OP" \
                    and after_next.value == "(":
                return self.fn_stmt()           # define name(...) { ... }
            if self.old_fn():
                self.error("BDAI Script uses define instead of fn: define name(a, b) { ... }")
            if t.value in ("interface", "group") and nxt.type == "IDENT" and after_next.type == "OP" \
                    and after_next.value in ("{", "-->", "("):
                return self.group_stmt()        # interface Name { ... }
            if t.value == "err_name" and nxt.type == "IDENT" and after_next.type == "OP" \
                    and after_next.value == "(":
                return self.err_name_stmt()
            if t.value == "module" and nxt.type == "IDENT" and after_next.type == "OP" \
                    and after_next.value == ":":
                return self.module_stmt()
            if t.value == "import" and nxt.type in ("IDENT", "STRING"):
                return self.import_stmt()
            if t.value == "from" and nxt.type in ("IDENT", "STRING") \
                    and after_next.type == "IDENT" and after_next.value == "import":
                return self.from_import_stmt()
            if t.value == "from" and nxt.type == "IDENT" and after_next.type == "OP" \
                    and after_next.value == "-->":
                return self.from_module_stmt()
            if t.value == "store" and nxt.type == "OP" and (nxt.value == "{" or nxt.value == "->"
                                                            and after_next.type == "OP" and after_next.value == "{"):
                self.advance()
                forever = self.check_op("->")
                if forever:
                    self.advance()
                return self.node(A.Store, t, self.block("store"), forever)
            if t.value == "loopbl" and nxt.type == "OP" and nxt.value == "(":
                return self.loopbl_stmt()
            if t.value == "once" and (nxt.type == "IDENT" and after_next.type == "OP"
                                      and after_next.value in ("{", "->", "==>")
                                      or nxt.type == "OP" and nxt.value in ("{", "->", "==>")):
                return self.once_stmt()
            if t.value == "remove" and (self.at_end_of_statement(1) or nxt.type == "IDENT" and (
                    self.at_end_of_statement(2) or after_next.type == "OP" and after_next.value == ",")):
                self.advance()                      # remove, or remove a, b
                names = []
                while self.check("IDENT"):
                    names.append(self.advance().value)
                    if not self.check_op(","):
                        break
                    self.advance()
                    if not self.check("IDENT"):
                        self.error("Write a stored name after the comma: remove a, b")
                return self.node(A.Remove, t, names)
            if t.value == "use" and nxt.type == "IDENT" and self.at_end_of_statement(2):
                self.advance()
                return self.node(A.Use, t, self.advance().value)
            if t.value == "try" and nxt.type == "OP" and nxt.value == "{":
                return self.try_stmt()
            if t.value in ("except", "finally") and (nxt.type == "OP" and nxt.value == "{"
                                                      or t.value == "except" and nxt.type == "IDENT"
                                                      and nxt.value in ERROR_TYPES):
                self.error(f"'{t.value}' without a 'try' before it: try {{ ... }} except {{ ... }}")
            if t.value == "clr_scrn" and self.at_end_of_statement(1):
                # `clr_scrn` on its own means clr_scrn(): no brackets needed
                self.advance()
                call = self.node(A.Call, t, self.node(A.Name, t, "clr_scrn"), [])
                return self.node(A.ExprStmt, t, call)
        if t.type == "KEYWORD":
            handler = {
                "let": self.let_stmt, "return": self.return_stmt,
                "if": self.if_stmt, "while": self.while_stmt, "for": self.for_stmt,
            }.get(t.value)
            if handler:
                return handler()
            if t.value == "break":
                self.advance()
                return self.node(A.Break, t)
            if t.value == "continue":
                self.advance()
                return self.node(A.Continue, t)
            if t.value in ("else", "elif"):
                self.error(f"'{t.value}' without a matching 'if'")
        return self.node(A.ExprStmt, t, self.expression())

    def once_stmt(self):
        """once Name { ... } | once Name -> { ... } | once Name ==> a | b | once Name -> ==> a"""
        t = self.advance()                       # "once"
        if not self.check("IDENT"):
            self.error("Give the once block a name, so remove can let it run again: "
                       "once Intro { ... }, then remove Intro")
        name = self.advance().value
        forever = self.check_op("->")
        if forever:
            self.advance()
        body = self.block_or_line("once", f"once {name}{' ->' if forever else ''}")
        return self.node(A.Once, t, name, body, forever)

    def loopbl_stmt(self):
        """loopbl(times) { ... } | loopbl(times) ==> a | b"""
        t = self.advance()                       # "loopbl"
        self.advance()                           # "("
        if self.check_op(")"):
            self.error("Write how many times to loop: loopbl(3) { ... }")
        times = self.expression()
        self.expect_op(")", " after the number of times: loopbl(3) { ... }")
        return self.node(A.LoopBlock, t, times, self.block_or_line("loopbl", "loopbl(3)"))

    def block_or_line(self, what, head):
        """{ ... }, or ==> statements separated by |, after `head`."""
        if self.check_op("==>"):                 # one line: statements separated by |
            self.advance()
            if self.at_end_of_statement():
                self.error(f"Write what to run after ==>: {head} ==> print(\"Hi\")")
            body = [self.statement()]
            while self.check_op("|"):
                self.advance()
                if self.at_end_of_statement():
                    self.error("Write another statement after |, or leave the | out")
                body.append(self.statement())
            return body
        if not self.check_op("{"):
            self.error(f"Expected {{ or ==> after {head}: {head} {{ ... }} or {head} ==> print(\"Hi\")")
        return self.block(what)

    def block(self, what: str) -> list:
        self.expect_op("{", f" to start the {what} body")
        body = []
        self.skip_newlines()
        while not self.check_op("}"):
            if self.check("EOF"):
                self.error(f"Missing '}}' to close the {what} body")
            body.append(self.statement())
            self.end_statement()
        self.advance()
        return body

    # -- timing, interfaces and modules ---------------------------------------
    def timing_stmt(self):
        """-- delay time(ms) | -- after time(ms) ... | -- step, step, ..., loop() while ... | -- animate ...

        One wait (-- delay, or -- after with one thing to do) holds the script
        up, as written.  A chain of steps (commas, or a loop()) and -- animate
        start an animation: it plays while the script goes on."""
        t = self.advance()                       # the "--"
        if self.check("IDENT", "blink"):
            self.error('-- blink is now -- animate: -- animate "...".char() after time(300), clr_scrn, '
                       "loop() while times <= 5")
        if self.check("IDENT", "animate"):
            self.advance()
            return self.node(A.Start, t, self.animate_body(t))
        if not any(self.check("IDENT", w) for w in ("after", "delay")):
            self.error("After '--' write 'after time(ms) ...', 'delay time(ms)' or 'animate ...'")
        if not (self.peek_tok().type == "IDENT" and self.peek_tok().value == "time"):
            self.time_call(self.tok.value)       # -- delay 100: "Expected time(milliseconds) ..."
        if self.check("IDENT", "after") and self.peek_after_time_is_end():
            self.error("Say what to do after the wait, e.g. -- after time(5000) clr_scrn")
        chain = self.chain(t)
        if len(chain.steps) == 1 and chain.loop is None:
            return chain                         # one wait: the script waits
        return self.node(A.Start, t, self.node(A.Animate, t, [chain]))

    def peek_after_time_is_end(self) -> bool:
        """-- after time(100) with nothing after it."""
        if not (self.peek_tok().type == "IDENT" and self.peek_tok().value == "time"):
            return False
        depth, i = 0, 2
        while True:
            tok = self.peek_tok(i)
            if tok.type == "EOF":
                return False
            if tok.type == "OP" and tok.value == "(":
                depth += 1
            elif tok.type == "OP" and tok.value == ")":
                depth -= 1
                if depth == 0:
                    return self.at_end_of_statement(i + 1)
            i += 1

    def time_call(self, word):
        """time(ms), after the word that needs it."""
        if not self.check("IDENT", "time"):
            self.error(f"Expected time(milliseconds) after '{word}', e.g. -- {word} time(2000)")
        self.advance()
        self.expect_op("(", " after 'time'")
        ms = self.expression()
        self.expect_op(")", " to close time(...)")
        return ms

    def animate_body(self, t):
        """After the word animate: { one chain a line } or one chain."""
        if self.check_op("{"):
            return self.animate_block(t)
        if self.at_end_of_statement():
            self.error('Say what to animate, e.g. animate "...".char() after time(300), clr_scrn')
        return self.node(A.Animate, t, [self.chain(t)])

    def animate_block(self, t):
        """animate {
          print("Hi"), delay time(2000)
          "...".char() after time(300), loop() while times <= 3
          @loop() while times <= 5          # the whole block again (loop() alone on the last line too)
        }"""
        self.advance()                           # {
        lines, loop = [], None
        self.skip_separators()
        while not self.check_op("}"):
            if self.check("EOF"):
                self.error("Missing '}' to close the animate block")
            if loop is not None:
                self.error("loop() while ... for the whole animate block goes on its last line")
            if self.check_op("@") and self.peek_tok().type == "IDENT" and self.peek_tok().value == "loop":
                self.advance()
                loop = self.loop_part()
            elif self.check("IDENT", "loop") and self.peek_tok().type == "OP" and self.peek_tok().value == "(":
                loop = self.loop_part()
            else:
                lines.append(self.chain(self.tok))
            if not (self.check_op("}") or self.check("NEWLINE") or self.check_op(";")):
                self.error(f"Unexpected {self.describe(self.tok)} in the animate block: a line's steps "
                           "are separated by commas")
            self.skip_separators()
        self.advance()                           # }
        if not lines:
            self.error("An animate block needs something to do", t)
        return self.node(A.Animate, t, lines, loop)

    def skip_separators(self):
        while self.check("NEWLINE") or self.check_op(";"):
            self.advance()

    def loop_part(self):
        """loop() while cond"""
        self.advance()                           # loop
        self.advance()                           # (
        self.expect_op(")", " after loop(")
        if not self.check_kw("while"):
            self.error("Expected 'while' after loop(), e.g. loop() while times <= 10")
        self.advance()
        return self.expression()

    def chain(self, t):
        """step, step, ..., loop() while cond (, clr_scrn)

        A step: delay time(ms) or after time(ms) (a wait); after time(ms) <step or
        { block }> (wait, then do it); clr_scrn; animate ... (played in its
        place); something to show, with after time(ms) to wait after it; or
        any statement (print(...), x += 1, for ... { }).  loop() while ...
        at the end plays the line again; `times` is the round number."""
        steps, loop, clear_at_end = [], None, False
        while True:
            if self.check("IDENT", "loop") and self.peek_tok().type == "OP" and self.peek_tok().value == "(":
                if not steps:
                    self.error("Put what to repeat before loop() while ...")
                loop = self.loop_part()
                if self.check_op(","):
                    self.advance()
                    if not self.check("IDENT", "clr_scrn"):
                        self.error("After loop() while ... only clr_scrn can come (to clear the screen at the end)")
                    self.clr_scrn_word()
                    clear_at_end = True
                break
            steps.append(self.step())
            if not self.check_op(","):
                if not self.at_end_of_statement():
                    self.error(f"Unexpected {self.describe(self.tok)}: the steps of an animation are "
                               "separated by commas, and each is something to show (with after time(ms)), "
                               "a statement, clr_scrn, delay time(ms), after time(ms) ..., "
                               "or loop() while ... at the end")
                break
            self.advance()
            if self.at_end_of_statement():       # a comma after the last step is fine
                break
        return self.node(A.Steps, t, steps, loop, clear_at_end)

    def clr_scrn_word(self):
        self.advance()
        if self.check_op("("):
            self.advance()
            self.expect_op(")", " after clr_scrn(")

    def step(self):
        t = self.tok
        if self.check("IDENT", "clr_scrn") and (self.at_end_of_statement(1) or self.peek_tok().type == "OP"
                                                and self.peek_tok().value in (",", "(")):
            self.clr_scrn_word()
            return ("clear",)
        if self.check("IDENT", "delay") and self.peek_tok().type == "IDENT" and self.peek_tok().value == "time":
            self.advance()
            return ("wait", self.time_call("delay"))
        if self.check("IDENT", "after") and self.peek_tok().type == "IDENT" and self.peek_tok().value == "time":
            self.advance()
            ms = self.time_call("after")
            if self.check_op(",") or self.at_end_of_statement():
                return ("wait", ms)              # after time(2000), ...: a wait
            if self.check_op("{"):
                return ("after", ms, self.block("after"))
            return ("after", ms, self.step())
        if self.check("IDENT", "animate") and self.animate_ahead():
            self.advance()
            return ("show", self.animate_body(t), None)
        if self.at_end_of_statement():
            self.error('Say what to show or do, e.g. -- animate "." after time(300), clr_scrn')
        stmt = self.statement()
        if not isinstance(stmt, A.ExprStmt) or isinstance(stmt.expr, (A.Inline, A.InlineLine, A.Assign)):
            return ("do", stmt)
        ms = None
        if self.check("IDENT", "after"):
            self.advance()
            ms = self.time_call("after")
        return ("show", stmt.expr, ms)

    def animate_ahead(self) -> bool:
        """animate { ... } / animate "x" after ...: the word, not a variable called animate."""
        nxt = self.peek_tok()
        if nxt.line != self.tok.line or nxt.type in ("NEWLINE", "EOF"):
            return False
        return nxt.type != "OP" or nxt.value in ("{", "[")

    def import_stmt(self):
        """import tools  |  import tools as t  |  import "My Tools" as t"""
        t = self.advance()
        name_tok = self.advance()
        alias = None
        if self.check("IDENT", "as"):
            self.advance()
            alias = self.expect_ident(" after 'as'")
        elif name_tok.type == "STRING":
            self.error(f'Give it a name to use: import "{name_tok.value}" as tools')
        if not self.at_end_of_statement():
            self.error("Expected the end of the line after the import, e.g. import tools as t")
        return self.node(A.Import, t, name_tok.value, alias, None)

    def from_import_stmt(self):
        """from tools import greet, add  |  from tools import *"""
        t = self.advance()
        module = self.advance().value
        self.advance()                           # "import"
        if self.check_op("*"):
            self.advance()
            return self.node(A.Import, t, module, None, ["*"])
        names = [self.expect_ident(" after 'import' (a name, or * for everything)")]
        while self.check_op(","):
            self.advance()
            names.append(self.expect_ident(" after ','"))
        return self.node(A.Import, t, module, None, names)

    def from_module_stmt(self):
        """from tools --> greet, add  |  from tools --> greet, add, self (keeps tools too)"""
        t = self.advance()                       # "from"
        module = self.advance().value
        self.advance()                           # "-->"
        if self.at_end_of_statement():
            self.error(f"Write the members to bring in after -->: from {module} --> name1, name2")
        names, keep = [], False
        while True:
            tok = self.tok
            name = self.expect_ident(f" (a member of {module}, or self)")
            if name == "self":
                keep = True
            elif name in names:
                self.error(f"'{name}' is listed twice", tok)
            else:
                names.append(name)
            if not self.check_op(","):
                break
            self.advance()
        if not names:
            self.error(f"Name at least one member to bring in: from {module} --> name, self")
        if not self.at_end_of_statement():
            self.error(f"Separate the names with commas: from {module} --> name1, name2")
        return self.node(A.FromModule, t, module, names, keep)

    def group_stmt(self):
        """interface Name { ... }  or, on one line,
        interface Name --> @cstr(name) ==> self.name = name; @hi() ==> print("hi")"""
        t = self.advance()                       # "interface"
        name = self.advance().value
        if t.value == "group":
            self.error(f"group is called interface now: interface {name} {{ ... }}", t)
        parent = None
        if self.check_op("("):                   # interface Admin(User): Admin extends User
            self.advance()
            parent = self.expect_ident(f" inside the brackets: the interface {name} extends, "
                                       f"e.g. interface {name}(User) {{ ... }}")
            if self.check_op(","):
                self.error(f"An interface extends one other interface: interface {name}({parent}) {{ ... }}")
            self.expect_op(")", f" after interface {name}({parent}")
            if parent == name:
                self.error(f"Interface '{name}' can't extend itself")
        fields, methods, seen = [], [], set()

        def member():
            tok = self.tok
            member_name = self.group_member(name, fields, methods)
            if member_name in seen:
                self.error(f"Interface '{name}' already has a member called '{member_name}'", tok)
            seen.add(member_name)

        if self.check_op("-->"):                 # the one-line form
            self.advance()
            if self.at_end_of_statement():
                self.error(f"Write the members after -->, e.g. interface {name} --> "
                           "@cstr(x) ==> self.x = x; @show() ==> print(self.x)")
            member()
            while self.check_op(";") and self.member_starts(1):
                self.advance()
                member()
            return self.node(A.GroupDecl, t, name, fields, methods, parent)
        self.expect_op("{", f" after the interface name '{name}'")
        self.skip_newlines()
        while not self.check_op("}"):
            if self.check("EOF"):
                self.error(f"Interface '{name}' is missing its closing '}}'", t)
            member()
            self.end_statement()
            self.skip_newlines()
        self.advance()
        return self.node(A.GroupDecl, t, name, fields, methods, parent)

    def member_starts(self, offset=0) -> bool:
        """Does an interface member (@name, field = value, let; define name for its error) start at this token?"""
        t, nxt = self.peek_tok(offset), self.peek_tok(offset + 1)
        return ((t.type == "OP" and t.value == "@") or (t.type == "KEYWORD" and t.value == "let")
                or (t.type == "IDENT" and t.value == "define" and nxt.type == "IDENT")
                or (t.type == "IDENT" and nxt.type == "OP" and nxt.value == "="))

    def group_member(self, group, fields, methods) -> str:
        """One member: field = value (or let field = value), @name() { }, or @name() ==> expr."""
        member = self.tok
        if self.old_fn():
            self.error("BDAI Script uses define instead of fn: define name(a, b) { ... }")
        if self.check("IDENT", "define") and self.peek_tok().type == "IDENT":
            name = self.peek_tok().value
            name = "cstr" if name == "__constructor__" else name.strip("_") if name == "__cstr__" else name
            self.error(f"In an interface, methods are written with @, not define: @{name}(...) {{ ... }}")
        if self.check_op("@"):                   # @name(params) ==> expr  /  @name(params) { }
            self.advance()
            name = self.expect_ident(" after '@' (a method name, e.g. @show())")
            if name == "__constructor__":
                self.error("The constructor is called __cstr__ now: @__cstr__(...), or @cstr(...) for short")
            if name in ("constructor", "cstr"):
                name = "__cstr__"
            if not self.check_op("("):
                self.error(f"Write @{name}(...) with brackets, even with no parameters: @{name}()")
            params, checks = self.params()
            self.return_type(checks, f"@{name}")
            if self.check_op("==>", "=>"):
                arrow = self.advance()
                if self.check_op("--"):          # @wave() ==> -- animate ...
                    body = [self.timing_stmt()]
                else:                            # ==> self.x = x | self.y = y: | adds statements
                    body = self.one_line_body(self.one_line_stmts(arrow))   # return is optional
                    if self.check_op(";") and not self.member_starts(1) and not self.at_end_of_statement(1):
                        self.error(f"To add another statement to @{name}, use |: "
                                   f"@{name}() ==> a | b. A ; starts the next member", self.peek_tok())
            elif self.check_op("{"):
                body = self.block(f"method '{name}'")
            else:
                self.error(f"After @{name}(...) write ==> and what it does, "
                           f"e.g. @{name}() ==> print(\"hi\"), or a {{ block }}")
            methods.append(self.node(A.FnDecl, member, name, params, body, checks))
            return name
        if self.check_kw("let"):
            self.advance()
            name = self.expect_ident(" after 'let'")
            value = None
            if self.check_op("="):
                self.advance()
                value = self.expression()
            fields.append((name, value))
            return name
        if self.tok.type == "IDENT" and self.peek_tok().type == "OP" and self.peek_tok().value == "=":
            name = self.advance().value                   # field = value (no 'let' needed)
            self.advance()
            fields.append((name, self.expression()))
            return name
        self.error("Inside an interface, write 'field = value', '@name() { ... }' or "
                   f"'@name() ==> ...', not {self.describe(member)}")

    def err_name_stmt(self):
        """err_name Negative(a, b) { *{{if Error(a < 0 or b < 0) print("No negatives")}}* }"""
        t = self.advance()                       # "err_name"
        name = self.advance().value
        params, checks = self.params()
        if "->" in checks:
            self.error(f"err_name {name} gives true or false, so it has no return check")
        self.expect_op("{", f" to start err_name {name}'s checks")
        self.skip_newlines()
        clauses = []
        while self.check_op("*{{"):
            self.advance()
            got = self.catch_clauses()
            if not got:
                self.error("Inside *{{ }}* write a check, e.g. *{{if Error(a < 0) print(\"Negative\")}}*")
            self.expect_op("}}*", " to close the checks")
            clauses += got
            self.skip_newlines()
        if not self.check_op("}"):
            self.error(f"err_name {name} {{ }} holds only *{{{{ }}}}* checks, e.g. "
                       f"err_name {name}(a) {{ *{{{{if Error(a < 0) print(\"Negative\")}}}}* }}")
        self.advance()
        if not clauses:
            self.error(f"err_name {name} has no checks: put *{{{{if Error(...) ...}}}}* inside", t)
        for kind, arg, _, _ in clauses:
            if arg is None:
                self.error(f"Inside err_name, use Error(condition) checks; '{kind}' is caught where "
                           f"the value is made, e.g. x = ? \"...\" input_type = int *{{{{if {kind} ...}}}}*", t)
        return self.node(A.ErrNameDecl, t, name, params, clauses, checks)

    def module_stmt(self):
        t = self.advance()                       # "module"
        name = self.advance().value
        self.expect_op(":", " after the module name (module name : start)")
        if not self.check("IDENT", "start"):
            self.error("Expected 'start' (module name : start)")
        self.advance()
        body = []
        self.end_statement()
        while not (self.check("IDENT", "end") and self.at_end_of_statement(1)):
            if self.check("EOF"):
                self.error(f"Module '{name}' needs an 'end' line", t)
            body.append(self.statement())
            self.end_statement()
        self.advance()                           # "end"
        return self.node(A.ModuleDecl, t, name, body)

    def looks_like_matrix(self) -> bool:
        """Is this `name(rows * cols) = row1: ...`?  (Not a call like f(x).)"""
        depth, j = 0, self.i + 1
        while j < len(self.tokens):
            t = self.tokens[j]
            if t.type in ("NEWLINE", "EOF"):
                return False
            if t.type == "OP" and t.value in "([{":
                depth += 1
            elif t.type == "OP" and t.value in ")]}":
                depth -= 1
                if depth == 0:
                    break
            j += 1
        rest = self.tokens[j + 1:j + 5]
        if len(rest) < 3 or rest[0].type != "OP" or rest[0].value != "=":
            return False
        rest = [r for r in rest[1:] if r.type != "NEWLINE"]
        return (len(rest) >= 2 and rest[0].type == "IDENT" and rest[0].value.startswith("row")
                and rest[1].type == "OP" and rest[1].value == ":")

    def matrix_stmt(self):
        t = self.tok
        name = self.advance().value
        self.advance()                           # "("
        size = self.expression()
        self.expect_op(")", " after the matrix size")
        if not (isinstance(size, A.Binary) and size.op == "*"):
            self.error(f"Write the size as rows * columns, e.g. {name}(3 * 3)", t)
        self.expect_op("=")
        rows = []
        while True:
            save = self.i
            self.skip_newlines()
            label = f"row{len(rows) + 1}"
            if not (self.check("IDENT") and self.tok.value.startswith("row")
                    and self.peek_tok().type == "OP" and self.peek_tok().value == ":"):
                self.i = save                    # not a row: give the newline back
                break
            if self.tok.value != label:
                self.error(f"Expected {label}: here, found {self.tok.value}:")
            self.advance()
            self.advance()                       # ":"
            if not self.check_op("["):
                self.error(f"Write {label}'s values in brackets, e.g. {label}: [1, 2, 3]")
            rows.append(self.list_literal())
            if self.check_op(","):
                self.advance()
        if not rows:
            self.error(f"Give the rows after '=', e.g. {name}(2 * 2) = row1: [1, 2] row2: [3, 4]", t)
        return self.node(A.MatrixDecl, t, name, size.left, size.right, rows)

    def let_stmt(self):
        t = self.advance()
        name = self.expect_ident(" after 'let'")
        self.expect_op("=", f" after 'let {name}'")
        return self.node(A.Let, t, name, self.expression())

    def params(self) -> tuple[list[str], dict]:
        """(a, items: list, n: int *{{if ValueError print("n is a whole number")}}*, b = 1)

        Gives the names and {name: ParamCheck} for the ones with a type, checks
        or a default value (b = 1, or b: int = 1)."""
        self.expect_op("(", " to start the parameter list")
        params, checks = [], {}
        while not self.check_op(")"):
            t = self.tok
            if self.check_op("{"):                   # (a, b { if FunctionReturnError ... }) --> int
                after = self.peek_tok()
                if not (after.type == "KEYWORD" and after.value == "if"
                        or after.type == "IDENT" and after.value == "FunctionReturnError"):
                    self.error("Expected a parameter name or ')' to close the parameter list")
                self.advance()
                self.skip_newlines()
                if self.check_kw("if"):
                    clauses = self.catch_clauses()
                    self.skip_newlines()
                    self.expect_op("}", " to close the return check")
                else:
                    clauses = self.arrow_clauses("}", "{ ")
                for kind, *_ in clauses:
                    if kind != "FunctionReturnError":
                        self.error("The { } at the end of the brackets checks what the function gives "
                                   "back, so it catches FunctionReturnError: "
                                   "define f(x { if FunctionReturnError 0 }) --> int { ... }", t)
                checks["->"] = self.node(A.ParamCheck, t, None, clauses)
                if not self.check_op(")"):
                    self.error("The return check { ... } goes last, just before the )")
                break
            if self.check_op(",") and self.tokens[self.i - 1].type == "OP" and self.tokens[self.i - 1].value == ",":
                self.error("Two commas in a row: put one comma between parameters")
            name = self.expect_ident(" for a parameter")
            if name in params:
                self.error(f"Duplicate parameter '{name}'")
            params.append(name)
            kind, clauses = None, []
            if self.check_op(":"):
                self.advance()
                kind = self.expect_ident(f" after '{name}:' (a type, e.g. {name}: list)")
            default = None
            if self.check_op("="):                   # a = 1: the value when the call leaves it out
                self.advance()                       # (any parameter can have one, in any order)
                default = self.conditional()
            if self.check_op("*{{"):
                self.advance()
                clauses = self.catch_clauses()
                if not clauses:
                    self.error("Inside *{{ }}* write which error to catch, e.g. "
                               f"{name}: list *{{{{if ValueError print(\"{name} should be a list\")}}}}*")
                self.expect_op("}}*", " to close the error handler")
            if kind is not None or clauses or default is not None:
                checks[name] = self.node(A.ParamCheck, t, kind, clauses, default)
            if not self.check_op(")", "{"):             # (n { if FunctionReturnError 0 }): no comma needed
                self.expect_op(",", " between parameters")
        self.advance()
        return params, checks

    def fn_stmt(self):
        t = self.advance()                       # "define"
        name = self.expect_ident(f" after '{t.value}'")
        params, checks = self.params()
        self.return_type(checks, name)
        return self.node(A.FnDecl, t, name, params, self.block(f"function '{name}'"), checks)

    def return_type(self, checks: dict, name: str):
        """define f(x) --> int { }: the kind of value it gives back (checks["->"])."""
        if self.check_op("-->"):
            self.advance()
            if self.check("KEYWORD", "null") or self.check("KEYWORD", "undefined"):
                kind = self.advance().value          # --> null: it gives nothing back
            else:
                kind = self.expect_ident(f" after --> (the kind of value {name} gives back, e.g. --> int)")
            found = checks.get("->")
            checks["->"] = self.node(A.ParamCheck, found or self.tok, kind, found.clauses if found else [])
        elif "->" in checks:
            self.error(f"The return check needs the kind of value after the brackets: "
                       f"define {name}(x {{ if FunctionReturnError 0 }}) --> int {{ ... }}")

    def return_stmt(self):
        t = self.advance()
        if self.check("NEWLINE") or self.check_op("}", ";", "|") or self.check("EOF"):
            return self.node(A.Return, t, None)
        return self.node(A.Return, t, self.expression())

    def if_stmt(self):
        t = self.advance()
        branches = [(self.expression(), self.block("if"))]
        else_body = None
        while True:
            save = self.i
            self.skip_newlines()
            if self.check_kw("elif"):
                self.advance()
                branches.append((self.expression(), self.block("elif")))
            elif self.check_kw("else"):
                self.advance()
                if self.check_kw("if"):     # one spelling only: elif
                    self.error("Write 'elif', not 'else if' (one spelling only)")
                else_body = self.block("else")
                break
            else:
                self.i = save               # not ours: give the newline back
                break
        return self.node(A.If, t, branches, else_body)

    def try_stmt(self):
        """try { ... } except ValueError as e { ... } except { ... } finally { ... }"""
        t = self.advance()                       # "try"
        body = self.block("try")
        handlers, finally_body = [], None
        while True:
            save = self.i
            self.skip_newlines()
            if self.check("IDENT", "except") and finally_body is None:
                e = self.advance()
                kind = alias = None
                if self.check("IDENT") and self.tok.value in ERROR_TYPES:
                    kind = self.advance().value
                elif not self.check_op("{"):
                    self.error("After 'except' write an error type (or nothing, for every error), "
                               "e.g. except ZeroDivisionError { ... }; the types are: "
                               + ", ".join(ERROR_TYPES))
                if self.check("IDENT", "as"):
                    self.advance()
                    alias = self.expect_ident(" after 'as'")
                if self.check_op(":"):           # except ValueError: { ... } reads like Python
                    self.advance()
                if any(k is None for k, _, _ in handlers):
                    self.error("A plain 'except' catches every error, so it has to be the last one", e)
                handlers.append((kind, alias, self.block("except")))
            elif self.check("IDENT", "finally") and finally_body is None:
                self.advance()
                if self.check_op(":"):
                    self.advance()
                finally_body = self.block("finally")
                break
            else:
                self.i = save                    # not ours: give the newline back
                break
        if not handlers and finally_body is None:
            self.error("A 'try' block needs an 'except' (or 'finally') after it: "
                       "try { ... } except { print(err) }", t)
        return self.node(A.Try, t, body, handlers, finally_body)

    def loop_names(self, what):
        """x  or  key, value -- the name(s) after 'for'."""
        names = [self.expect_ident(f" after 'for'")]
        while self.check_op(","):
            self.advance()
            name = self.expect_ident(" after ','")
            if name in names:
                self.error(f"'{name}' is named twice in the {what}")
            names.append(name)
        return names

    def while_stmt(self):
        t = self.advance()
        return self.node(A.While, t, self.expression(), self.block("while"))

    def unpack_ahead(self) -> bool:
        """a, b = ... : names separated by commas, then a single =."""
        j = self.i
        if self.tokens[j + 1].type != "OP" or self.tokens[j + 1].value != ",":
            return False
        while self.tokens[j].type == "IDENT":
            nxt = self.tokens[j + 1]
            if nxt.type == "OP" and nxt.value == "=":
                return True
            if not (nxt.type == "OP" and nxt.value == ","):
                return False
            j += 2
        return False

    def unpack_stmt(self):
        """a, b = (1, 2)  /  a, b = b, a  (a swap)"""
        t = self.tok
        names = [self.advance().value]
        while self.check_op(","):
            self.advance()
            names.append(self.advance().value)
        self.expect_op("=")
        value = self.conditional()
        if self.check_op(","):                   # a, b = 1, 2: the right side is a tuple
            items = [value]
            while self.check_op(","):
                self.advance()
                items.append(self.conditional())
            value = self.node(A.TupleLit, t, items)
        return self.node(A.Unpack, t, names, value)

    def for_stmt(self):
        t = self.advance()
        names = self.loop_names("for loop")
        if not self.check_kw("in"):
            self.error("Expected 'in' in for loop, e.g.  for x in range(10) { ... }  "
                       "or  for key, value in d.items() { ... }")
        self.advance()
        return self.node(A.For, t, names[0], self.expression(), self.block("for"),
                         names if len(names) > 1 else None)

    # -- expressions ----------------------------------------------------------
    def expression(self):
        return self.assignment()

    def assignment(self):
        left = self.conditional()
        if self.check_op(*ASSIGN_OPS):
            t = self.advance()
            if not isinstance(left, (A.Name, A.Index, A.Member)):
                self.error("Can only assign to a variable, list item or dict field", t)
            value = self.assignment()
            return self.node(A.Assign, t, left, t.value, value)
        return left

    def conditional(self):
        expr = self.grouped()
        while self.check_op("*{{", "*{", "or*{", "and*{"):
            t = self.advance()
            if t.value == "*{{":                 # a / b *{{if ZeroDivisionError ...}}*
                clauses = self.catch_clauses()
                if not clauses:
                    self.error("Inside *{{ }}* write which error to catch, e.g. "
                               "*{{if ZeroDivisionError print(\"Can't divide by zero\")}}*")
                self.expect_op("}}*", " to close the error handler")
                expr = self.node(A.Guard, t, expr, clauses)
            else:                                # a / b *{ZeroDivisionError --> ..., ValueError --> ...}*
                clauses = self.arrow_clauses("}*", t.value)
                expr = self.node(A.Guard, t, expr, clauses, "and" if t.value == "and*{" else "or")
            nxt = self.peek_tok()                # ... }*, *{ ... }*: another handler
            if self.check_op(",") and nxt.type == "OP" and nxt.value in ("*{{", "*{", "or*{", "and*{"):
                self.advance()
        if not self.check_kw("if"):
            return expr
        t = self.tok
        name = self.peek_tok()
        if name.type == "IDENT" and name.value in ERROR_TYPES:
            self.error(f"An error handler goes inside *{{{{ }}}}*, e.g. "
                       f"x / y *{{{{if {name.value} print(\"Something went wrong\")}}}}*")
        self.advance()                           # x if cond else y
        cond = self.logic_or()
        if not self.check_kw("else"):
            self.error("Expected 'else': a one-line if is: value if condition else other_value")
        self.advance()
        return self.node(A.Conditional, t, cond, expr, self.conditional())

    def grouped(self):
        """a || b || c: one group, run in order (the if of a one-line if covers it all)."""
        t = self.tok
        parts = [self.pipe()]
        while self.check_op("||"):
            self.advance()
            if self.at_end_of_statement() or self.check_kw("if", "else"):
                self.error("Write something after ||, or leave the || out")
            if self.check_kw("return"):
                self.error("return can't go inside a || group: separate it with |, like print(1) | return 2")
            parts.append(self.pipe())
        return parts[0] if len(parts) == 1 else self.node(A.Seq, t, parts)

    def arrow_clauses(self, closer: str, opener: str = "*{") -> list:
        """ZeroDivisionError --> handler, ValueError and x > 0 --> handler, Error(x < 0) --> ...

        Separated by commas or new lines, up to `closer` (which is read too).
        A handler can end with -> terminate, or be just terminate."""
        example = f"{opener}ZeroDivisionError --> print(\"Can't divide by zero\"){closer}"
        clauses = []
        self.skip_newlines()
        while not self.check_op(closer):
            if self.check("EOF"):
                self.error(f"Missing {closer} to close the error handler")
            t = self.tok
            if not self.check("IDENT"):
                self.error(f"Start each part with the error to catch: {example}")
            arg = when = None
            if t.value in ERROR_TYPES:
                self.advance()
                if self.check_op("("):
                    if t.value != "Error":
                        self.error(f"Only Error(...) takes a value; write {t.value} on its own")
                    self.advance()
                    arg = self.expression()
                    self.expect_op(")", " to close Error(...)")
                if self.check_kw("and"):         # ValueError and x != "Hi" --> ...
                    if arg is not None:
                        self.error("Put the whole check inside Error(...), e.g. Error(x < 0 and x != -1)")
                    self.advance()
                    when = self.logic_or()
                name = t.value
            elif self.peek_tok().type == "OP" and self.peek_tok().value == "(":
                arg, name = self.postfix(), "Error"   # Negative(a, b) --> ...: a stored check
            else:
                self.error(f"'{t.value}' is not an error type. Start each part with one, "
                           f"e.g. {example}" + suggest(t.value, ERROR_TYPES))
            self.expect_op("-->", f" after {t.value} (then what to do), e.g. {example}")
            if self.check("IDENT", "terminate") and (self.at_end_of_statement(1)
                                                     or self.peek_tok().type == "OP"
                                                     and self.peek_tok().value in (",", closer)):
                handler = self.node(A.Terminate, self.advance(), None)
            else:
                if self.at_end_of_statement() or self.check_op(",", closer):
                    self.error(f"Say what to do when {t.value} happens, e.g. {example}")
                handler = self.pipe()
                if self.check_op("->"):          # ... print("No") -> terminate
                    arrow = self.advance()
                    if not self.check("IDENT", "terminate"):
                        self.error("After -> write terminate, e.g. ValueError --> print(\"No\") -> terminate")
                    self.advance()
                    handler = self.node(A.Terminate, arrow, handler)
            clauses.append((name, arg, handler, when))
            self.skip_newlines()
            if self.check_op(","):
                self.advance()
                self.skip_newlines()
            elif not self.check_op(closer) and self.tokens[self.i - 1].type != "NEWLINE":
                self.error(f"Separate the parts with commas (or put each on its own line): {example}")
        if not clauses:
            self.error(f"Write which error to catch inside the handler: {example}")
        self.advance()
        return clauses

    def catch_clauses(self) -> list:
        """"if" clause ("if" | "elif" clause)* -- only clauses naming an error type.

        clause := ERROR_NAME ("(" expr ")")? ("and" condition)? ":"? handler ("->" "terminate")?
        `elif` reads like Python's if/elif; it means the same as another `if`:
        the clauses are tried in order and the first that matches runs.
        `if ValueError and x != "Hi" ...` only counts the error when the
        condition is true: on a parameter or a question, a value it is false
        for is let through."""
        clauses = []
        if self.check_kw("elif"):
            self.error("The first check starts with 'if'; 'elif' comes after it, e.g. "
                       "*{{if ValueError print(\"Not a number\") elif Error(n < 0) print(\"Negative\")}}*")
        while (self.check_kw("if") or (clauses and self.check_kw("elif"))) \
                and self.peek_tok().type == "IDENT":
            if self.peek_tok().value not in ERROR_TYPES:
                after = self.peek_tok(2)
                if not (after.type == "OP" and after.value == "("):
                    break
                # if Negative(a, b): a stored check (err_name), or any function giving true/false
                self.advance()
                t = self.tok
                arg = self.postfix()
                handler = None
                if not (self.at_end_of_statement() or self.check_op("}}*", "->")
                        or self.check_kw("if", "elif")):
                    handler = self.pipe()
                if self.check_op("->"):
                    arrow = self.advance()
                    if not (self.tok.type == "IDENT" and self.tok.value == "terminate"):
                        self.error("After -> write terminate, e.g. *{{if Negative(a, b) -> terminate}}*")
                    self.advance()
                    handler = self.node(A.Terminate, arrow, handler)
                clauses.append(("Error", arg, handler, None))
                continue
            self.advance()
            t = self.advance()
            arg = None
            if self.check_op("("):
                if t.value != "Error":
                    self.error(f"Only Error(...) takes a value; write {t.value} on its own")
                self.advance()
                arg = self.expression()
                self.expect_op(")", " to close Error(...)")
            when = None
            if self.check_kw("and"):                 # if ValueError and x != "Hi" ...
                if arg is not None:
                    self.error("Put the whole check inside Error(...), e.g. Error(x < 0 and x != -1)")
                self.advance()
                when = self.logic_or()
            if self.check_op(":"):                   # if ValueError: print(...) reads like Python
                self.advance()
            if self.check_op("->"):                  # if Error(x) -> terminate: just stop
                handler = None
            elif self.at_end_of_statement() or self.check_op("}}*", "if"):
                self.error(f"Say what to do when {t.value} happens, e.g. "
                           f"if {t.value} print(\"Something went wrong\")")
            else:
                handler = self.pipe()
            if self.check_op("->"):                  # ... print("No") -> terminate
                arrow = self.advance()
                if not (self.tok.type == "IDENT" and self.tok.value == "terminate"):
                    self.error("After -> write terminate, e.g. "
                               "*{{if Error(x < 0) print(\"Negative\") -> terminate}}*")
                self.advance()
                handler = self.node(A.Terminate, arrow, handler)
            clauses.append((t.value, arg, handler, when))
        return clauses

    def after_parens(self, j: int):
        """The token after the ( ... ) that starts at token j, or None."""
        depth = 0
        while j < len(self.tokens):
            t = self.tokens[j]
            if t.type == "EOF":
                return None
            if t.type == "OP" and t.value in "([{":
                depth += 1
            elif t.type == "OP" and t.value in ")]}":
                depth -= 1
                if depth == 0:
                    return self.tokens[j + 1]
            j += 1
        return None

    def dict_ahead(self) -> bool:
        """After `==> {` and a new line: is this a dict ({ name: ... }) or an empty {}?"""
        j = self.i + 1
        while self.tokens[j].type == "NEWLINE":
            j += 1
        tok, nxt = self.tokens[j], self.tokens[min(j + 1, len(self.tokens) - 1)]
        if tok.type == "OP" and tok.value == "}":
            return True
        return tok.type in ("IDENT", "STRING", "NUMBER") and nxt.type == "OP" and nxt.value == ":"

    def arrow_after_parens(self) -> bool:
        """Is this ( ... ) the parameters of  (a, b) ==> a + b ?"""
        nxt = self.after_parens(self.i)
        return nxt is not None and nxt.type == "OP" and nxt.value in ("==>", "=>")

    def old_fn(self) -> bool:
        """Is this the old `fn name(...) {` or `fn(x) => ...` / `fn(x) { ... }`?
        (fn is an ordinary name now, so `fn(2)` is still a call.)"""
        if not self.check("IDENT", "fn"):
            return False
        nxt = self.peek_tok()
        if nxt.type == "IDENT":
            return True
        if nxt.type == "OP" and nxt.value == "(":
            after = self.after_parens(self.i + 1)
            return after is not None and after.type == "OP" and after.value in ("{", "=>", "==>")
        return False

    def arrow(self, params, t, checks=None):
        self.advance()                           # "==>" or "=>"
        if self.check_op("--"):                  # (x) ==> -- animate ...: a timing statement
            return self.node(A.FnLit, t, params, [self.timing_stmt()], "<lambda>", checks or {})
        if self.check_op("{") and (self.peek_tok().type == "NEWLINE" or self.peek_tok().line > self.tok.line) \
                and not self.dict_ahead():
            # (x) ==> {          a block of statements, as in define (return gives a value)
            #   ...
            # }                  (a dict or set over several lines still works: see dict_ahead)
            start = self.i
            try:
                body = self.block("function")
            except DSLSyntaxError as block_error:
                self.i = start                   # {
                try:                             #   1,      a set written over several lines
                    literal = self.conditional() #   2
                except DSLSyntaxError:           # }
                    raise block_error from None  # neither: the statements' error is the useful one
                return self.node(A.FnLit, t, params, [A.Return(literal, line=t.line, col=t.col)],
                                 "<lambda>", checks or {})
            return self.node(A.FnLit, t, params, body, "<lambda>", checks or {})
        return self.node(A.FnLit, t, params, self.one_line_body(self.one_line_stmts(t)),
                         "<lambda>", checks or {})

    def one_line_stmts(self, t):
        """A one-line ==>'s statements, separated by |:  print("Hi") | return x + 1.
        Each is return x, or something that does something (x = 1), or a value."""
        stmts = []
        while True:
            if self.check_kw("return"):
                stmts.append(self.return_stmt())
            elif stmts:
                stmts.append(self.statement())
            else:
                stmts.append(self.node(A.ExprStmt, t, self.assignment()))
            if not self.check_op("|"):
                return stmts
            self.advance()
            if self.at_end_of_statement():
                self.error("Write another statement after |, or leave the | out")

    def one_line_body(self, stmts):
        """A one-line ==>'s statements, with return optional: one statement that
        is a value gives it back (fn = () ==> null); one that does something
        (x = 1, or a call) gives back what it gives, or null for x = 1.  With
        several (a; b), nothing is given back by itself, so ending with a
        bare value is a mistake: write return."""
        if len(stmts) == 1:
            only = stmts[0]
            if isinstance(only, A.ExprStmt) and not isinstance(only.expr, A.Assign):
                return [A.Return(only.expr, line=only.line, col=only.col)]
            return stmts
        last = stmts[-1]
        if isinstance(last, A.ExprStmt) and not doing(last.expr):
            self.error("With several statements, nothing is given back by itself: "
                       "write return to give a value, like print(\"Hi\") | return x + 1",
                       Token("OP", "|", last.line, last.col))
        return stmts

    def pipe(self):
        left = self.logic_or()
        while self.check_op("|>"):
            t = self.advance()
            right = self.logic_or()
            # Desugar:  x |> f(a, b)  ->  f(x, a, b)      x |> f  ->  f(x)
            if isinstance(right, A.Call):
                left = A.Call(right.callee, [left] + right.args, line=t.line, col=t.col)
            else:
                left = A.Call(right, [left], line=t.line, col=t.col)
        return left

    def logic_or(self):
        left = self.logic_and()
        while self.check_kw("or"):
            t = self.advance()
            left = self.node(A.Logical, t, "or", left, self.logic_and())
        return left

    def logic_and(self):
        left = self.logic_not()
        while self.check_kw("and"):
            t = self.advance()
            left = self.node(A.Logical, t, "and", left, self.logic_not())
        return left

    def logic_not(self):
        if self.check_kw("not"):
            t = self.advance()
            return self.node(A.Unary, t, "not", self.logic_not())
        return self.comparison()

    def comparison(self):
        """a < b, and chains as in Python: 0 <= x <= 10 is 0 <= x and x <= 10,
        with x worked out once."""
        first = self.sum()
        operands, ops, toks = [first], [], []
        while self.check_op(*COMPARISON_OPS) or self.check_kw("in"):
            t = self.advance()
            ops.append("in" if t.value == "in" else t.value)
            toks.append(t)
            operands.append(self.sum())
        if not ops:
            return first
        if len(ops) == 1 or any(isinstance(o, A.Logical) for o in operands):
            # one comparison, or a chain with a bracketed and/or group in it:
            # each link on its own (a group spreads), joined by and
            result = None
            for i, op in enumerate(ops):
                link = self.spread(toks[i], op, operands[i], operands[i + 1])
                result = link if result is None else self.node(A.Logical, toks[i], "and", result, link)
            return result
        return self.node(A.Chain, toks[0], ops, operands)

    def spread(self, t, op, left, right):
        """A comparison with a bracketed and/or group spreads over the group:
        `and` means both, `or` means either one.

            (a and b) < 0    is   a < 0 and b < 0
            (a or b) == 5    is   a == 5 or b == 5
            x in (l1 or l2)  is   x in l1 or x in l2

        (Python would compare the value of `a and b` instead.)  Only a group in
        brackets spreads: `a and b < 0` is still a and (b < 0)."""
        if isinstance(left, A.Logical):
            return self.node(A.Logical, t, left.op, self.spread(t, op, left.left, right),
                             self.spread(t, op, left.right, right))
        if isinstance(right, A.Logical):
            return self.node(A.Logical, t, right.op, self.spread(t, op, left, right.left),
                             self.spread(t, op, left, right.right))
        return self.node(A.Binary, t, op, left, right)

    def sum(self):
        left = self.product()
        while self.check_op("+", "-", "!", "±", "+/-"):
            t = self.advance()
            op = "±" if t.value == "+/-" else t.value     # a ± b: both a + b and a - b
            left = self.node(A.Binary, t, op, left, self.product())
        return left

    def product(self):
        left = self.unary()
        while self.check_op("*", "/", "%", "@"):
            if self.check_op("@") and self.peek_tok().type == "OP" and self.peek_tok().value == "{":
                break                                    # inline a @{b}: not a matrix product
            t = self.advance()
            if t.value == "*" and isinstance(left, A.Call) and not getattr(left, "grouped", False) \
                    and isinstance(left.callee, A.Name) and left.callee.id in ("random", "rdignum", "rletter", "ritem") \
                    and not self.inline_depth:
                left = self.node(A.RandomMany, t, left, self.unary())     # rdignum(6) * 100: 100 numbers
                continue
            left = self.node(A.Binary, t, t.value, left, self.unary())
        return left

    def unary(self):
        if self.check_op("±", "+/-"):
            t = self.advance()
            return self.node(A.Unary, t, "±", self.unary())
        if self.check_op("-"):
            t = self.advance()
            return self.node(A.Unary, t, "-", self.unary())
        if self.check_op("+"):
            self.advance()
            return self.unary()
        return self.power()

    def power(self):
        base = self.postfix()
        if self.check_op("**"):
            t = self.advance()
            return self.node(A.Binary, t, "**", base, self.unary())
        return base

    def postfix(self):
        expr = self.primary()
        while True:
            if self.check_op("("):
                t = self.advance()
                args = []
                while not self.check_op(")"):
                    args.append(self.call_arg(expr))
                    if not self.check_op(")"):
                        self.expect_op(",", " between arguments")
                self.advance()
                expr = self.node(A.Call, t, expr, args)
            elif self.check_op("["):
                t = self.advance()
                index = None if self.check_op(":") else self.expression()
                if self.check_op(":"):           # a slice: x[start:stop:step]
                    self.advance()
                    stop = step = None
                    if not self.check_op(":", "]"):
                        stop = self.expression()
                    if self.check_op(":"):
                        self.advance()
                        if not self.check_op("]"):
                            step = self.expression()
                    index = self.node(A.Slice, t, index, stop, step)
                self.expect_op("]", " to close the index")
                expr = self.node(A.Index, t, expr, index)
            elif self.check_op(".") and self.peek_tok().type == "FDIGITS":
                t = self.advance()
                digits = self.advance().value
                if digits > 6:
                    self.error(f"A number shows at most 6 decimals: .{digits}f is too many (use .0f to .6f)", t)
                expr = self.node(A.Fixed, t, expr, digits)
            elif self.check_op("."):
                t = self.advance()
                expr = self.node(A.Member, t, expr, self.expect_ident(" after '.'"))
            else:
                return expr

    def call_arg(self, callee):
        """One argument.  dict(a = 1) and dict(nq a = 1) name a key; add(b = 5) names a parameter."""
        t = self.tok
        bare = t.type == "IDENT" and t.value == "nq" and self.peek_tok().type in ("IDENT", "KEYWORD")
        name_tok = self.peek_tok() if bare else t
        after = self.peek_tok(2 if bare else 1)
        named = name_tok.type in ("IDENT", "KEYWORD") and after.type == "OP" and after.value == "="
        is_dict = isinstance(callee, A.Name) and callee.id == "dict"
        if named and (bare or is_dict or name_tok.type == "IDENT"):
            if bare and not is_dict:
                self.error("Only dict() takes nq name = value: dict(nq a = 1)")
            if bare:
                self.advance()
            self.advance()
            self.advance()                       # the =
            return self.node(A.NamedArg, t, name_tok.value, self.conditional(), bare)
        return self.expression()

    def primary(self):
        t = self.tok
        if self.check("IDENT", "returned") and self.peek_tok().type in ("IDENT", "NUMBER", "STRING") \
                and self.peek_tok().line == t.line:
            self.advance()                       # returned f(2): only what f gives back
            call = self.postfix()
            if not isinstance(call, A.Call):
                self.error("returned goes before a function call: returned f(2)", t)
            return self.node(A.Returned, t, call)
        if self.check("IDENT", "animate") and self.animate_ahead():
            self.advance()                       # animate { ... }: an animation (played as a statement)
            return self.animate_body(t)
        if (self.check("IDENT", "interface") or self.check("IDENT", "group")) and self.peek_tok().type == "IDENT" \
                and self.peek_tok(2).type == "OP" and self.peek_tok(2).value in ("{", "-->", "("):
            return self.group_stmt()             # {"cls": interface Point { ... }}: an interface as a value
        if self.check_op(",") and self.i > 0:
            prev = self.tokens[self.i - 1]
            if prev.type == "OP" and prev.value == ",":
                self.error("Two commas in a row: put one comma between items "
                           "(one after the last item is fine, but optional)")
            if prev.type == "OP" and prev.value in ("(", "[", "{"):
                self.error("A comma needs an item before it: (4,) is a tuple of one, () is an empty one")
        if t.type == "NUMBER":
            self.advance()
            return self.node(A.Number, t, t.value)
        if t.type == "STRING":
            self.advance()
            return self.node(A.String, t, t.value)
        if t.type == "TEMPLATE":
            self.advance()
            return self.template(t)
        if t.type == "UNITNUM":                  # 4i, 4j, 4@e
            self.advance()
            return self.node(A.UnitNumber, t, t.value["value"], t.value["unit"])
        if t.type == "NUMNAME":
            self.advance()
            return self.node(A.NumberName, t, t.value.strip().lower())
        if t.type == "NUMVAR":                   # n{c}: the number name in variable c
            self.advance()
            return self.node(A.NumberNameVar, t, t.value)
        if self.check_op("?"):
            return self.input_expr()
        if self.check_op("."):
            self.error("Nothing before '.': a line that starts with '.' carries on from the "
                       "line above it, and '---' ends that")
        if self.check_op("!"):
            self.error("Write 'not x' for 'not'. '!' goes between two sets: a ! b is what they share")
        if t.type == "IDENT" and t.value == "nq" and self.peek_tok().type in ("IDENT", "KEYWORD") \
                and self.peek_tok().line == t.line:
            self.advance()                       # nq c: the non-quoted key c
            return self.node(A.KeyLit, t, str(self.advance().value))
        if t.type == "IDENT" and t.value == "JSON" and self.peek_tok().type == "OP" \
                and self.peek_tok().value in ("{", "[") and self.peek_tok().line == t.line:
            self.advance()                       # JSON {"a": 1}
            expr = self.primary()
            self.check_json(expr)
            return self.node(A.JsonLit, t, expr)
        if t.type == "IDENT":
            if t.value == "define" and self.peek_tok().type == "OP" and self.peek_tok().value == "(":
                return self.define_literal()       # define(x) { ... }: a nameless function
            if self.old_fn():
                self.error("BDAI Script uses define instead of fn: write (x) ==> x * 2, "
                           "or define(x) { ... } for a function with several lines")
            self.advance()
            if self.check_op("==>"):             # x ==> x * 2
                return self.arrow([t.value], t)
            return self.node(A.Name, t, t.value)
        if t.type == "KEYWORD":
            if t.value in ("true", "false"):
                self.advance()
                return self.node(A.Bool, t, t.value == "true")
            if t.value == "null":
                self.advance()
                return self.node(A.Null, t)
            if t.value == "undefined":
                self.advance()
                return self.node(A.Undefined, t)
            if t.value == "NaN":                 # not a number: NaN == NaN is false
                self.advance()
                return self.node(A.Number, t, float("nan"))
            if t.value == "piecewise":
                return self.piecewise()
            if t.value == "inline":
                return self.inline_math()
            if t.value == "eqtn":
                return self.eqtn()
        if self.check_op("@") and self.peek_tok().type == "OP" and self.peek_tok().value == "(":
            self.advance()                       # @(2 * pi): a number kept as written
            self.advance()
            expr = self.conditional()
            self.expect_op(")", " to close @(...)")
            return self.node(A.Hold, t, expr)
        if self.check_op("@") and self.peek_tok().type == "OP" and self.peek_tok().value == "{":
            if not self.inline_depth:
                self.error("@{...} puts a variable's value into an inline: inline @{q}. "
                           "Outside inline, write @(2 * pi) for a number kept as written")
            self.advance()
            self.advance()
            expr = self.conditional()
            self.expect_op("}", " to close @{...}")
            return self.node(A.Splice, t, expr)
        if self.check_op("(") and self.arrow_after_parens():
            params, checks = self.params()
            return self.arrow(params, t, checks)   # (a, b) ==> a + b
        if self.check_op("("):
            self.advance()
            if self.check_op(")"):               # () is the empty tuple
                self.advance()
                return self.node(A.TupleLit, t, [])
            expr = self.expression()
            if self.check_op(","):               # (1, 2) and (1,): a tuple
                items = [expr]
                while self.check_op(","):
                    self.advance()
                    if self.check_op(")"):
                        break
                    items.append(self.expression())
                self.expect_op(")", " to close the tuple")
                return self.node(A.TupleLit, t, items)
            self.expect_op(")", " to close the parenthesis")
            if isinstance(expr, A.Call):
                expr.grouped = True              # (random(1, 6)) * 10 multiplies
            return expr
        if self.check_op("["):
            return self.list_literal()
        if self.check_op("{"):
            return self.brace_literal()
        if self.check_op("\\\\"):
            self.error("\\\\ only goes after the bare = of an inline that is worked out: inline sqrt(2) = \\\\")
        self.error(f"Unexpected {self.describe(t)}; expected a value")

    def list_literal(self):
        t = self.advance()
        items = []
        if not self.check_op("]"):
            first = self.expression()
            if self.check_kw("for"):             # [x * 2 for x in nums if x > 1]
                self.advance()
                names = self.loop_names("list comprehension")
                if not self.check_kw("in"):
                    self.error("Expected 'in', e.g. [x * 2 for x in nums]")
                self.advance()
                iterable = self.logic_or()
                cond = None
                if self.check_kw("if"):
                    self.advance()
                    cond = self.logic_or()
                self.expect_op("]", " to close the list")
                return self.node(A.ListComp, t, first, names[0], iterable, cond,
                                 names if len(names) > 1 else None)
            items.append(first)
            if not self.check_op("]"):
                self.expect_op(",", " between list items")
        while not self.check_op("]"):
            items.append(self.expression())
            if not self.check_op("]"):
                self.expect_op(",", " between list items")
        self.advance()
        return self.node(A.ListLit, t, items)

    def inline_math(self):
        """inline <expression> [= <expression> ... | =] -- maths notation."""
        self.advance()
        return self.inline_body(self.tok)

    def eqtn(self):
        """eqtn x + 1 + y = 0, eqtn a = b = c: an equation, as many = as you like."""
        t = self.advance()
        if self.at_end_of_statement(0) or self.check_op(")", ",", "]"):
            self.error("eqtn needs an equation: eq = eqtn x + 1 + y = 0")
        sides = [self.conditional()]
        while self.check_op("="):
            self.advance()
            if self.at_end_of_statement(0) or self.check_op(")", ",", "]"):
                self.error("An eqtn needs something after each '=': eq = eqtn x + 1 = 0")
            sides.append(self.conditional())
        if len(sides) < 2:
            self.error("An eqtn has at least one '=': eq = eqtn x + 1 + y = 0")
        return self.node(A.Eqtn, t, sides)

    def inline_body(self, t):
        self.inline_depth += 1
        try:
            return self._inline_body(t)
        finally:
            self.inline_depth -= 1

    def _inline_body(self, t):
        if self.at_end_of_statement(0) or self.check_op(")", ",", "]"):
            self.error("inline needs something to write as maths: inline sqrt(a) + 1 / 2")
        if self.tok.type == "IDENT" and self.tok.value == "sol" and self.sol_ahead():
            self.advance()                       # inline sol x = 2: the answer, in a box
            inner = self._inline_body(t)
            inner.boxed = True
            return inner
        if self.tok.type == "IDENT" and self.tok.value == "_" and not self.at_end_of_statement(1):
            self.advance()                       # inline _ @{eq}: exactly as written
            inner = self._inline_body(t)
            inner.raw = True
            return inner
        if self.check_op("["):                   # inline [x + 2 * x]: simplified as a whole
            simplified = self.inline_simplified(t)
            if simplified is not None:
                return simplified
        expr = self.conditional()
        if self.check_op("\\\\"):
            self.error("\\\\ goes after a bare =, to work the inline out: inline 1 / 2 = \\\\")
        if not self.check_op("="):
            return self.node(A.Inline, t, expr)
        self.advance()
        if self.check_op("\\\\"):     # inline 1 / 3 = \\ : an optional mark that the = is bare
            self.advance()
            if not (self.at_end_of_statement(0) or self.check_op(")", ",", "]")):
                self.error("\\\\ ends an inline that is worked out: nothing can follow it but the end "
                           "of the line, a comma or a closing bracket")
            return self.node(A.Inline, t, expr, [], True)
        if self.at_end_of_statement(0) or self.check_op(")", ",", "]"):
            return self.node(A.Inline, t, expr, [], True)       # inline 1 / 3 + 1 / 6 =
        sides = [self.conditional()]
        while self.check_op("="):                                # inline x = (4 ± 2) / 2 = 3
            self.advance()
            sides.append(self.conditional())
        return self.node(A.Inline, t, expr, sides)

    def sol_ahead(self) -> bool:
        """inline sol x = 2 (the word sol, then the maths); inline sol + 1 is a variable called sol."""
        nxt = self.peek_tok()
        if nxt.line != self.tok.line or nxt.type in ("NEWLINE", "EOF"):
            return False
        return nxt.type != "OP" or nxt.value in ("[", "@", "√")

    def inline_simplified(self, t):
        """inline [x + 2 * x] or inline [@{eq}]: the maths in the square brackets
        is simplified (multiplied out, like terms collected, common factors
        cancelled).  Anything else -- [1, 2], or [eq] with one plain name or
        number -- is the list it always was (None)."""
        start = self.i
        try:
            self.advance()
            expr = self.conditional()
            sides = []
            while self.check_op("="):            # inline [2 * x + x = 6 * 2]
                self.advance()
                sides.append(self.conditional())
            self.expect_op("]", "")
            if not (self.at_end_of_statement(0) or self.check_op(")", ",", "]")):
                raise DSLSyntaxError("not a simplified inline", 0, 0)
            if not sides and isinstance(expr, (A.Name, A.Number)):
                raise DSLSyntaxError("one plain name or number: a list", 0, 0)
        except DSLSyntaxError:
            self.i = start
            return None
        return self.node(A.Inline, t, expr, sides, False, True)

    def piecewise(self):
        """piecewise { x < 0: -x, x < 2: x ** 2, else: 4 } -- one piece per
        line, or separated by , or ;"""
        t = self.advance()
        self.skip_newlines()
        self.expect_op("{", " after piecewise: piecewise { x < 0: -x, else: x }")
        pieces, other = [], None
        self.skip_newlines()
        while not self.check_op("}"):
            if other is not None:
                self.error("The else piece comes last in a piecewise")
            if self.check_kw("else"):
                self.advance()
                self.expect_op(":", " after else in a piecewise")
                other = self.expression()
            else:
                cond = self.expression()
                self.expect_op(":", " after a piecewise condition: condition: value")
                pieces.append((cond, self.expression()))
            had_gap = self.check("NEWLINE") or self.check_op(";")   # skip_newlines eats ; too
            self.skip_newlines()
            if self.check_op(","):
                self.advance()
                self.skip_newlines()
            elif not had_gap and not self.check_op("}"):
                self.error("Put each piecewise piece on its own line, or separate them with , or ;")
        self.advance()
        if not pieces:
            self.error("A piecewise needs at least one piece: condition: value")
        return self.node(A.Piecewise, t, pieces, other)

    def brace_literal(self):
        """{a: 1} is a dict, {1, 2} is a set, {} is an empty dict."""
        t = self.advance()
        self.skip_newlines()
        if self.check_op("}") or self.bare_key_ahead():
            return self.dict_literal(t)
        first = self.conditional()
        if self.check_op(":"):                   # {"a": 1}, {1: "x"}, {(1, 2): 3}
            return self.dict_literal(t, first)
        items = [first]
        self.skip_newlines()
        if not self.check_op("}"):
            self.expect_op(",", " between set items")
            self.skip_newlines()
        while not self.check_op("}"):
            items.append(self.expression())
            self.skip_newlines()
            if not self.check_op("}"):
                self.expect_op(",", " between set items")
                self.skip_newlines()
        self.advance()
        return self.node(A.SetLit, t, items)

    def bare_key_ahead(self) -> bool:
        """name: or name = : a non-quoted key."""
        nxt = self.peek_tok()
        if self.tok.type == "KEYWORD" and self.tok.value in ("true", "false", "null", "undefined", "NaN"):
            return False                         # {true: 1}: the value true is the key, as in Python
        return (self.tok.type in ("IDENT", "KEYWORD") and nxt.type == "OP" and nxt.value in (":", "=")
                and not (self.tok.type == "IDENT" and self.tok.value in ("nq", "JSON")
                         and nxt.value == "="))

    def dict_literal(self, t, first=None):
        """Entries are  name: value  or  name = value  (a non-quoted key, d.name),
        or  key: value  for any other key ("a", 1, (1, 2), nq c), separated by
        commas (a new line alone is not enough), with a comma after the last allowed."""
        pairs = []
        self.skip_newlines()
        while first is not None or not self.check_op("}"):
            if first is not None:
                key, first = first, None
                self.expect_op(":")
            elif self.bare_key_ahead():
                key = Key(str(self.advance().value))
                self.advance()                   # the : or =
            else:
                key = self.conditional()
                if self.check_op("="):
                    self.error("Only a name goes before = in a dict (my_function = define() {}); "
                               "for any other key write key: value")
                self.expect_op(":", " after the dict key")
            pairs.append((key, self.expression()))
            new_line = self.check("NEWLINE")
            self.skip_newlines()
            if self.check_op("}"):
                break
            if self.check_op(","):
                self.advance()
                self.skip_newlines()
            elif new_line:
                self.error("Put a comma between dict entries, even on separate lines: { a: 1, b: 2 } "
                           "(a comma after the last one is optional)")
            else:
                self.expect_op(",", " between dict entries")
        self.advance()
        return self.node(A.DictLit, t, pairs)

    def check_json(self, expr):
        """JSON {...}: written the JSON way, every key in quotes."""
        if isinstance(expr, A.DictLit):
            for key, value in expr.pairs:
                if isinstance(key, Key):
                    self.error(f'JSON keys go in quotes: write "{key}": ... (or use a dict and .dumps())', expr)
                if not isinstance(key, A.String):
                    self.error("JSON keys are text in quotes", expr)
                self.check_json(value)
        elif isinstance(expr, A.ListLit):
            for item in expr.items:
                self.check_json(item)
        elif not isinstance(expr, (A.String, A.Number, A.Unary, A.Name, A.Bool, A.Null)):
            self.error("JSON {...} holds JSON: text, numbers, true/false/null, [lists] and {objects}", expr)
        elif isinstance(expr, A.Name) and expr.id not in ("true", "false", "null"):
            self.error(f"JSON has no names: '{expr.id}' should be text in quotes, a number, "
                       "true, false or null", expr)

    def template(self, t):
        """Split t"Hi {name:>8}!" into ["Hi ", (Name name, ">8"), "!"]."""
        text, parts, buf, i = t.value, [], [], 0
        while i < len(text):
            ch = text[i]
            if ch in "{}" and text[i + 1:i + 2] == ch:          # {{ and }} are plain braces
                buf.append(ch)
                i += 2
                continue
            if ch == "}":
                self.error("A single '}' in a t-string: write '}}' for a plain brace", t)
            if ch != "{":
                buf.append(ch)
                i += 1
                continue
            depth, quote, colon, j = 0, None, None, i + 1
            while j < len(text):
                c = text[j]
                if quote:
                    quote = None if c == quote else quote
                elif c in "\"'":
                    quote = c
                elif c in "([{":
                    depth += 1
                elif c in ")]}":
                    if c == "}" and depth == 0:
                        break
                    depth -= 1
                elif c == ":" and depth == 0 and colon is None:
                    colon = j
                j += 1
            else:
                self.error("Missing '}' in a t-string", t)
            source = text[i + 1:colon if colon is not None else j]
            spec = text[colon + 1:j] if colon is not None else ""
            if not source.strip():
                self.error("Empty {} in a t-string: put a value inside, like {name}, "
                           "or write {{ for a plain brace", t)
            try:
                sub = Parser(tokenize(source))
                expr = sub.expression()
                sub.skip_newlines()
                if not sub.check("EOF"):
                    sub.error(f"Unexpected {sub.describe(sub.tok)}")
            except DSLSyntaxError as exc:
                raise DSLSyntaxError(f"In t-string {{{source.strip()}}}: {exc.message}",
                                     t.line, t.col) from None
            before = text[:i + 1]                    # where the { is in the script, so an error
            line = t.line + before.count("\n")       # inside it points there, not to "line 1"
            col = (len(before) - before.rfind("\n")) if "\n" in before else t.col + 1 + len(before)
            _move(expr, line, col)
            if buf:
                parts.append("".join(buf))
                buf = []
            parts.append((expr, spec))
            i = j + 1
        if buf:
            parts.append("".join(buf))
        return self.node(A.Template, t, parts)

    def input_expr(self):
        t = self.advance()                       # "?"
        prompt = None
        if not (self.at_end_of_statement() or self.check("IDENT", "input_type")
                or self.check_op(")", "]", ",")):
            prompt = self.sum()
        kind = "str"
        if self.check("IDENT", "input_type"):
            self.advance()
            self.expect_op("=", " after input_type")
            kind = self.expect_ident(" after 'input_type ='")
            if kind not in INPUT_TYPES:
                self.error(f"input_type can be {', '.join(INPUT_TYPES)}; not '{kind}'")
        return self.node(A.Input, t, prompt, kind)

    def define_literal(self):
        """define(a, b) { ... } -- a function without a name, as a value."""
        t = self.advance()
        params, checks = self.params()
        if self.check_op("=>", "==>"):
            self.error("For a one-expression function write (a, b) ==> a + b; "
                       "define(a, b) takes a { block }")
        return self.node(A.FnLit, t, params, self.block("function"), "<lambda>", checks)


def parse(source: str) -> A.Program:
    """Source text -> syntax tree.  Raises DSLSyntaxError on bad input."""
    return Parser(tokenize(source)).parse_program()
