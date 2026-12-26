# Building a language: the BDAI Script DSL

> How bdai/dsl turns text into running code: a lexer, a recursive-descent parser, an AST and a tree-walking interpreter with scopes, closures and sandbox limits.

DSL means **domain-specific language**: a small language for one job. SQL (queries), regular expressions (text patterns), CSS (styling) and Excel formulas are all DSLs. BDAI Script is a DSL for data pipelines. This lesson shows how it works inside. The same pipeline (lexer → parser → AST → interpreter) is how Python itself, JavaScript engines and SQL databases start.

```text
source text ──lexer──▶ tokens ──parser──▶ syntax tree (AST) ──interpreter──▶ result
"let x = 1+2"          LET IDENT(x) OP(=)   Let(x, Binary(+, 1, 2))           x = 3
                       NUMBER(1) OP(+) ...
```

In **DSL Studio**, the *Tokens* and *Syntax tree* tabs show the first two stages for any program you write. Click **Inspect** to see them.

## 1. The lexer (tokeniser): characters → tokens

`bdai/dsl/lexer.py` walks through the source one character at a time and groups characters into **tokens**:

| Input | Token |
|---|---|
| `let` | `KEYWORD let` |
| `petal_length` | `IDENT petal_length` |
| `3.14`, `1e-3` | `NUMBER 3.14` |
| `"hi\n"` | `STRING hi⏎` (escapes processed) |
| `\|>`, `**`, `+=`, `=>` | `OP` (longest match first) |
| a line break | `NEWLINE` (it ends a statement) |
| `# comment` | skipped |

Each token records its **line and column**, which is how error messages can point a caret at the exact spot:

```text
Line 3, col 14: Unknown variable 'lenght'. Did you mean 'length'?
  let n = lenght(xs)
          ^
```

The suggestion comes from `difflib.get_close_matches` in `bdai/dsl/errors.py`.

### The tricky part: newlines

Newlines end statements, but not *inside* brackets:

```bdai
let total = sum([
  1, 2,
  3
])
print(total)
```

The lexer keeps a **stack** of open brackets. While the top of the stack is `(` or `[`, newlines are ignored. Inside `{ }` they still count, because blocks contain statements. An early version used a simple depth counter and broke on `map(xs, define(x) { ... })`, a block nested inside a call. The stack fixed that.

A line that starts with `|>` or `.` continues the previous line, so pipelines can be written one step per line:

```bdai
range(1, 30)
  |> filter((n) ==> n % 7 == 0)
  |> map((n) ==> n * n)
  |> print()
```

## 2. The parser: tokens → tree

`bdai/dsl/parser.py` is a **recursive-descent** parser. Each grammar rule becomes one method, and each method calls the methods for the rules below it:

```text
expression := assignment
assignment := pipe ("=" assignment)?
pipe       := or ("|>" or)*
or         := and ("or" and)*
...
sum        := product (("+" | "-") product)*
product    := unary (("*" | "/" | "%") unary)*
unary      := "-" unary | power
power      := postfix ("**" unary)?
postfix    := primary ( "(" args ")" | "[" expr "]" | "." IDENT )*
primary    := NUMBER | STRING | IDENT | "(" expr ")" | list | dict | define
```

**Precedence comes from the call order.** `sum` calls `product` for each operand, so `*` binds tighter than `+`:

```python
def sum(self):
    left = self.product()
    while self.check_op("+", "-"):
        t = self.advance()
        left = self.node(A.Binary, t, t.value, left, self.product())  # loop = left-associative
    return left
```

`1 - 2 - 3` loops, giving `(1 - 2) - 3`. `2 ** 3 ** 2` **recurses** on the right, giving `2 ** (3 ** 2) = 512`. That is right-associative, as in maths and Python.

```bdai
print(1 - 2 - 3)      # -4
print(2 ** 3 ** 2)    # 512
print(-2 ** 2)        # -4: power binds tighter than unary minus, like Python
```

### Syntactic sugar: the pipe

`x |> f(a)` does not exist past the parser. It is **rewritten** into `f(x, a)`:

```python
if isinstance(right, A.Call):
    left = A.Call(right.callee, [left] + right.args)    # x |> f(a)  →  f(x, a)
else:
    left = A.Call(right, [left])                        # x |> f     →  f(x)
```

That is called *desugaring*. The interpreter only ever sees ordinary function calls. (BDAI Script keeps one spelling for each thing, so `else if` is a syntax error that says to write `elif`.)

### The AST

`bdai/dsl/ast.py` defines one `@dataclass` per kind of node: `Number`, `Name`, `Binary`, `Call`, `If`, `For`, `FnLit`, and so on. A tree for `print(x * 2)`:

```text
ExprStmt
└── Call
    ├── callee: Name(print)
    └── args:
        └── Binary(*)
            ├── Name(x)
            └── Number(2)
```

## 3. The interpreter: walking the tree

`bdai/dsl/interpreter.py` is a **tree-walking interpreter**. For each node type there is a method, `exec_If`, `eval_Binary` and so on, chosen by the node's class name:

```python
def eval(self, node, env):
    self.tick(node)
    return getattr(self, "eval_" + type(node).__name__)(node, env)

def eval_Binary(self, node, env):
    left = self.eval(node.left, env)
    right = self.eval(node.right, env)
    return self.binary_op(node.op, left, right, node)
```

This is the **visitor pattern** using Python's `getattr`.

### Scopes and closures

An `Environment` is a dict of variables plus a link to its **parent** scope. Looking up a name walks up the chain:

```python
def lookup(self, name):
    env = self
    while env is not None:
        if name in env.vars:
            return env
        env = env.parent
```

Every block (`if`, a loop body, a function call) gets a new child environment. A function value captures the environment **where it was defined**. That is lexical scoping, and it is what makes closures work:

```bdai
define make_account(balance) {
  return {
    deposit: define(x) { balance += x; return balance },
    get: () ==> balance
  }
}
let acct = make_account(100)
acct.deposit(50)
print("balance:", acct.get())
```

Both functions share the `balance` variable of the call that created them, so it is private state. Lesson 2 showed the Python version of this.

### return, break and continue are exceptions

`return` deep inside nested loops has to leave the whole function immediately. The interpreter raises `ReturnSignal(value)`, and the function-call code catches it. `break` and `continue` work the same way with `BreakSignal` and `ContinueSignal`. Raising an exception to unwind several levels at once is a standard technique for tree-walkers.

### Built-ins

Python functions are registered with `@builtin(name, min_args, max_args, category)` (lesson 2's registering decorator). The interpreter checks the number of arguments before calling. The docstrings feed `help()` and the searchable list in DSL Studio:

```bdai
help(train)
help(map)
```

ML values (`DatasetValue`, `ModelValue`) are Python objects that expose `dsl_member` and `dsl_index`, so `iris.features` and `iris["petal_length"]` work.

### Adding features: timers, groups and modules

Each new feature touches the same three stages. Here is how four of them were added.

**`-- delay time(2000)` and `-- after time(5000) clr_scrn`.** In the lexer, `--` is one token only at the *start* of a statement (`_at_statement_start`). Everywhere else it is still two minus signs, so `5 --3` is still 8. The parser then expects `after` or `delay`, then `time(...)`. These words are **contextual keywords**: they are only special right there, so a variable called `time` still works. The interpreter does *not* sleep. A sleeping script would tie up a server thread, so `exec_Delay` records `{"type": "wait", "ms": 2000}` in the output. DSL Studio plays the output back with the real pauses, and `clr_scrn` arrives as `{"type": "clear"}`. This "record now, replay later" design is how many game engines and test tools handle time.

**`group`** is BDAI Script's class:

```bdai
group Counter {
  let count = 0
  define __constructor__(start) { self.count = start }
  define up() {
    self.count += 1
    return self.count
  }
}
let c = Counter(10)
c.up()
print(c.up(), c)
```

Calling a group makes an `Instance`. Each field's default is evaluated again for every object, so two objects never share one list. A method is an ordinary `Function` whose closure has one extra variable, `self`. That is all a "bound method" is: the closure trick from section 3, used again.

**`module name : start ... end`** runs its body in a new scope and keeps that scope's variables as the module's members. Functions in the module share that scope. So after `tools.factor = 10`, `tools.scale(5)` sees the new value. `use tools` copies every member into the current scope.

## 4. The sandbox: running untrusted code safely

Anyone logged in can run code on the server, so the interpreter enforces limits (`bdai/dsl/interpreter.py`):

| Limit | Default | Prevents |
|---|---|---|
| steps | 2,000,000 | `while true { }` |
| time | 5 s | slow loops that stay under the step limit |
| call depth | 120 | runaway recursion |
| output | 2,000 items | printing forever |
| waits | 10 min each, 1 h per run | `-- delay` that never ends (waits are replayed, never slept on the server) |
| repetition / exponent size | capped | memory bombs such as `"x" * 1000000000` |

`tick()` counts every node evaluated and checks the clock every 2,000 steps.

```bdai
define forever(n) { return forever(n + 1) }
forever(0)
```

That program stops with a clean *recursion limit* error instead of crashing the server.

**Why not just `eval()` Python code?** Python's `eval` cannot be made safe: `().__class__.__base__.__subclasses__()` reaches anything on the system. Writing your own small language means the user can only do what you explicitly allowed. Spreadsheet formulas and many "rules engines" are built this way.

## 5. Tree-walker vs bytecode vs JIT

| Approach | Example | Speed |
|---|---|---|
| tree-walking | BDAI Script, early Ruby | slowest, simplest |
| compile to bytecode + VM | CPython, Lua | ~10× faster |
| JIT compile to machine code | V8 (JavaScript), PyPy | fastest |

CPython compiles your code to bytecode first. Try `import dis; dis.dis(lambda x: x * 2 + 1)` to see it.

## Exercises

1. Add a `**=` operator: lexer (`OPERATORS`), parser (`ASSIGN_OPS`), interpreter (`eval_Assign`).
2. Add a built-in `clamp(x, lo, hi)` to `bdai/dsl/builtins.py` with the `@builtin` decorator. It appears in DSL Studio's list automatically.
3. Add a `repeat n { ... }` statement: a keyword in the lexer, a `Repeat` AST node, `parse_repeat`, `exec_Repeat`.
4. Recommended reading: *Crafting Interpreters* by Robert Nystrom (free online). It builds this same architecture, then a bytecode VM.
