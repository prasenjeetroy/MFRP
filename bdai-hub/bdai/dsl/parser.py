"""
bdai.dsl.parser -- Step 2: turn tokens into a syntax tree.

This is a RECURSIVE-DESCENT parser: one Python method per grammar rule,
each calling the rules below it.  Operator precedence falls out naturally
from the call order -- lower rules bind tighter.

Grammar (EBNF-ish, lowest precedence first):

    program    := statement* EOF
    statement  := let | fn_decl | return | if | while | for
                | "break" | "continue" | expression
    let        := "let" IDENT "=" expression
    fn_decl    := "fn" IDENT "(" params? ")" block
    if         := "if" expr block ("elif" expr block)* ("else" block)?
    while      := "while" expr block
    for        := "for" IDENT "in" expr block
    block      := "{" statement* "}"

    expression := assignment
    assignment := pipe (("=" | "+=" | "-=" | "*=" | "/=") assignment)?
    pipe       := or ("|>" or)*             a |> f(b)   ==>   f(a, b)
    or         := and ("or" and)*
    and        := not ("and" not)*
    not        := "not" not | comparison
    comparison := sum (("==" | "!=" | "<" | ">" | "<=" | ">=" | "in") sum)*
    sum        := product (("+" | "-") product)*
    product    := unary (("*" | "/" | "%") unary)*
    unary      := "-" unary | power
    power      := postfix ("**" unary)?     right-associative: 2**3**2 = 2**9
    postfix    := primary ( "(" args ")" | "[" expr "]" | "." IDENT )*
    primary    := NUMBER | STRING | "true" | "false" | "null" | IDENT
                | "(" expr ")" | list | dict | fn_literal
    fn_literal := "fn" "(" params? ")" ( block | "=>" expression )
"""

from __future__ import annotations

from . import ast as A
from .errors import DSLSyntaxError
from .lexer import Token, tokenize

COMPARISON_OPS = ("==", "!=", "<", ">", "<=", ">=")
ASSIGN_OPS = ("=", "+=", "-=", "*=", "/=")


class Parser:
    def __init__(self, tokens: list[Token]):
        self.tokens = tokens
        self.i = 0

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

    def statement(self):
        t = self.tok
        if t.type == "KEYWORD":
            handler = {
                "let": self.let_stmt, "fn": self.fn_stmt, "return": self.return_stmt,
                "if": self.if_stmt, "while": self.while_stmt, "for": self.for_stmt,
            }.get(t.value)
            if t.value == "fn" and self.tokens[self.i + 1].type != "IDENT":
                handler = None     # anonymous fn used as an expression statement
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

    def let_stmt(self):
        t = self.advance()
        name = self.expect_ident(" after 'let'")
        self.expect_op("=", f" after 'let {name}'")
        return self.node(A.Let, t, name, self.expression())

    def params(self) -> list[str]:
        self.expect_op("(", " to start the parameter list")
        params = []
        while not self.check_op(")"):
            name = self.expect_ident(" for a parameter")
            if name in params:
                self.error(f"Duplicate parameter '{name}'")
            params.append(name)
            if not self.check_op(")"):
                self.expect_op(",", " between parameters")
        self.advance()
        return params

    def fn_stmt(self):
        t = self.advance()
        name = self.expect_ident(" after 'fn'")
        params = self.params()
        return self.node(A.FnDecl, t, name, params, self.block(f"function '{name}'"))

    def return_stmt(self):
        t = self.advance()
        if self.check("NEWLINE") or self.check_op("}", ";") or self.check("EOF"):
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
                if self.check_kw("if"):     # allow "else if" as a synonym for elif
                    else_body = [self.if_stmt()]
                else:
                    else_body = self.block("else")
                break
            else:
                self.i = save               # not ours: give the newline back
                break
        return self.node(A.If, t, branches, else_body)

    def while_stmt(self):
        t = self.advance()
        return self.node(A.While, t, self.expression(), self.block("while"))

    def for_stmt(self):
        t = self.advance()
        var = self.expect_ident(" after 'for'")
        if not self.check_kw("in"):
            self.error("Expected 'in' in for loop, e.g.  for x in range(10) { ... }")
        self.advance()
        return self.node(A.For, t, var, self.expression(), self.block("for"))

    # -- expressions ----------------------------------------------------------
    def expression(self):
        return self.assignment()

    def assignment(self):
        left = self.pipe()
        if self.check_op(*ASSIGN_OPS):
            t = self.advance()
            if not isinstance(left, (A.Name, A.Index, A.Member)):
                self.error("Can only assign to a variable, list item or dict field", t)
            value = self.assignment()
            return self.node(A.Assign, t, left, t.value, value)
        return left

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
        left = self.sum()
        while self.check_op(*COMPARISON_OPS) or self.check_kw("in"):
            t = self.advance()
            op = "in" if t.value == "in" else t.value
            left = self.node(A.Binary, t, op, left, self.sum())
        return left

    def sum(self):
        left = self.product()
        while self.check_op("+", "-"):
            t = self.advance()
            left = self.node(A.Binary, t, t.value, left, self.product())
        return left

    def product(self):
        left = self.unary()
        while self.check_op("*", "/", "%"):
            t = self.advance()
            left = self.node(A.Binary, t, t.value, left, self.unary())
        return left

    def unary(self):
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
                    args.append(self.expression())
                    if not self.check_op(")"):
                        self.expect_op(",", " between arguments")
                self.advance()
                expr = self.node(A.Call, t, expr, args)
            elif self.check_op("["):
                t = self.advance()
                index = self.expression()
                self.expect_op("]", " to close the index")
                expr = self.node(A.Index, t, expr, index)
            elif self.check_op("."):
                t = self.advance()
                expr = self.node(A.Member, t, expr, self.expect_ident(" after '.'"))
            else:
                return expr

    def primary(self):
        t = self.tok
        if t.type == "NUMBER":
            self.advance()
            return self.node(A.Number, t, t.value)
        if t.type == "STRING":
            self.advance()
            return self.node(A.String, t, t.value)
        if t.type == "IDENT":
            self.advance()
            return self.node(A.Name, t, t.value)
        if t.type == "KEYWORD":
            if t.value in ("true", "false"):
                self.advance()
                return self.node(A.Bool, t, t.value == "true")
            if t.value == "null":
                self.advance()
                return self.node(A.Null, t)
            if t.value == "fn":
                return self.fn_literal()
        if self.check_op("("):
            self.advance()
            expr = self.expression()
            self.expect_op(")", " to close the parenthesis")
            return expr
        if self.check_op("["):
            return self.list_literal()
        if self.check_op("{"):
            return self.dict_literal()
        self.error(f"Unexpected {self.describe(t)}; expected a value")

    def list_literal(self):
        t = self.advance()
        items = []
        while not self.check_op("]"):
            items.append(self.expression())
            if not self.check_op("]"):
                self.expect_op(",", " between list items")
        self.advance()
        return self.node(A.ListLit, t, items)

    def dict_literal(self):
        t = self.advance()
        pairs = []
        self.skip_newlines()
        while not self.check_op("}"):
            key_tok = self.tok
            if key_tok.type in ("IDENT", "STRING", "KEYWORD"):
                key = str(self.advance().value)
            elif key_tok.type == "NUMBER":
                key = str(self.advance().value)
            else:
                self.error(f"Dict keys must be names or strings, found {self.describe(key_tok)}")
            self.expect_op(":", f" after dict key '{key}'")
            pairs.append((key, self.expression()))
            self.skip_newlines()
            if not self.check_op("}"):
                self.expect_op(",", " between dict entries")
                self.skip_newlines()
        self.advance()
        return self.node(A.DictLit, t, pairs)

    def fn_literal(self):
        t = self.advance()
        params = self.params()
        if self.check_op("=>"):
            self.advance()
            expr = self.expression()
            body = [A.Return(expr, line=t.line, col=t.col)]
        else:
            body = self.block("function")
        return self.node(A.FnLit, t, params, body)


def parse(source: str) -> A.Program:
    """Source text -> syntax tree.  Raises DSLSyntaxError on bad input."""
    return Parser(tokenize(source)).parse_program()
