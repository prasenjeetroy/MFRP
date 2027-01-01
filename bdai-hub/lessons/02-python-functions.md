# Python functions, the professional way

> Functions as values, closures, decorators, *args/**kwargs and higher-order functions — with real examples from this codebase.

You already know `def`. This lesson covers the function techniques that frameworks such as Flask, Django, FastAPI, scikit-learn and PyTorch are built on. All of them are used in the Hub's own source.

## 1. Functions are objects

In Python a function is an ordinary value. You can store it in a variable, put it in a list, pass it to another function or return it from one.

```python run
def shout(text):
    return text.upper() + "!"

speak = shout                  # no call: we copy the function itself
print(speak("hello"))          # HELLO!

ops = {"double": lambda x: x * 2, "square": lambda x: x ** 2}
print(ops["square"](7))        # 49
```

`bdai/ml/neural.py` uses this. `ACTIVATIONS` is a dict that maps a name to a *pair of functions*, the activation and its derivative. The network looks them up by name:

```python
ACTIVATIONS = {
    "relu":    (lambda z: z if z > 0 else 0.0,   lambda a: 1.0 if a > 0 else 0.0),
    "tanh":    (math.tanh,                        lambda a: 1.0 - a * a),
    ...
}
f, df = ACTIVATIONS[self.activation]
```

BDAI Script, the language in DSL Studio, treats functions the same way:

```bdai
define shout(text) { return upper(text) + "!" }
let speak = shout
print(speak("hello"))

let ops = {double: (x) ==> x * 2, square: (x) ==> x * x}
print(ops.square(7))
```

## 2. Parameters: defaults, keyword-only, *args, **kwargs

```python
def train(algorithm, data, *, epochs=100, verbose=False, **params):
    ...
```

| Syntax | Meaning |
|---|---|
| `algorithm, data` | positional or keyword |
| `epochs=100` | has a default |
| `*` (bare) | everything after it **must** be passed by keyword |
| `*args` | extra positional arguments, collected into a tuple |
| `**params` | extra keyword arguments, collected into a dict |

Keyword-only arguments make call sites readable: `train("knn", d, epochs=5)` cannot be confused with `train("knn", d, 5)`.

> **Pitfall: mutable defaults.** `def f(items=[])` creates the list *once*, when the function is defined, and every call shares it. Use `items=None` and then `items = items or []` inside the function.

`**meta` in `App.route` (in `bdai/web/framework.py`) lets one decorator accept any number of metadata flags:

```python
@app.get("/api/admin/users", auth=True, admin=True, summary="List all users")
```

`auth`, `admin` and `summary` all arrive in `meta`. The auth middleware reads `meta["auth"]`, and the API Explorer shows `meta["summary"]`.

## 3. Closures: functions that remember

A function defined inside another function can use the outer function's variables. It keeps them even after the outer function has returned.

```python run
def make_counter():
    count = 0
    def increment():
        nonlocal count         # we assign to the outer variable
        count += 1
        return count
    return increment

c = make_counter()
c(); c()
print(c())   # 3
```

The auth middleware in `bdai/web/security.py` is a closure. It needs the session store, so a factory function takes it as an argument:

```python
def auth_middleware(sessions):
    def middleware(req, nxt):
        token = req.cookies.get(SESSION_COOKIE)
        req.user = sessions.user_for(token) if token else None
        ...
        return nxt(req)
    return middleware

app.use(auth_middleware(ctx.sessions))
```

Run the same idea in BDAI Script:

```bdai
define make_multiplier(n) {
  return (x) ==> x * n
}
let triple = make_multiplier(3)
print(triple(14))
print(map([1, 2, 3], make_multiplier(10)))
```

## 4. Decorators

A decorator is a function that takes a function and returns a function, usually a wrapped version of it. `@deco` above a `def` is shorthand for `f = deco(f)`.

### A wrapping decorator

```python run
import functools, time

def timed(fn):
    @functools.wraps(fn)          # keep the name and docstring
    def wrapper(*args, **kwargs):
        start = time.perf_counter()
        try:
            return fn(*args, **kwargs)
        finally:
            print(f"{fn.__name__} took {(time.perf_counter() - start) * 1000:.1f} ms")
    return wrapper

@timed
def slow_sum(n):
    return sum(range(n))

print(slow_sum(1_000_000))        # first the timing line, then 499999500000
```

`*args, **kwargs` lets `wrapper` accept *any* arguments and pass them on unchanged.

### A registering decorator (with arguments)

The decorator in this codebase that you will use most does not wrap anything. It **records** the function and returns it unchanged. Because it takes arguments, there are three levels of functions:

```python run
import math
_REGISTRY = []                                                     # the built-ins BDAI Script knows

def builtin(name, min_args=0, max_args=None, category="core"):   # 1. takes options
    def decorator(fn):                                            # 2. takes the function
        _REGISTRY.append((name, fn, fn.__doc__, min_args, max_args, category))
        return fn                                                 # 3. hands it back
    return decorator

@builtin("sqrt", 1, 1, "math")
def _sqrt(interp, x):
    """Square root."""
    return math.sqrt(x)

name, fn, doc, *_ = _REGISTRY[0]
print(name, "-", doc, fn(None, 16))   # sqrt - Square root. 4.0
```

That is how every one of the 80+ built-ins in DSL Studio is registered (see `bdai/dsl/builtins.py`). Flask's `@app.route` and this project's `@app.get` work the same way.

## 5. Higher-order functions: map, filter, reduce, sorted

```python run
nums = [5, 3, 8, 1]
squares = list(map(lambda n: n * n, nums))
evens = [n for n in nums if n % 2 == 0]          # comprehensions are usually clearer
from functools import reduce
total = reduce(lambda acc, n: acc + n, nums, 0)
by_len = sorted(["kiwi", "banana", "fig"], key=len)
models = [{"name": "knn", "accuracy": 0.93}, {"name": "tree", "accuracy": 0.96}]
best = max(models, key=lambda m: m["accuracy"])
print(squares, evens, total, by_len, best["name"])
```

`key=` functions are everywhere in ML code. `grid_search` in `bdai/ml/model_selection.py` ranks its results with `results.sort(key=lambda r: r["mean"], reverse=True)`.

```bdai
let nums = [5, 3, 8, 1, 9, 2]
print("squares:", map(nums, (n) ==> n * n))
print("evens:  ", filter(nums, (n) ==> n % 2 == 0))
print("total:  ", reduce(nums, (acc, n) ==> acc + n, 0))
print("sorted by distance from 5:", sort(nums, (n) ==> abs(n - 5)))

# The pipe operator chains the same steps left to right
range(20) |> filter((n) ==> n % 3 == 0) |> map((n) ==> n * n) |> print()
```

## 6. Generators: lazy sequences

A function that uses `yield` returns an iterator. It computes each value only when asked for it, so it can describe very large or even infinite streams without using much memory.

```python run
def batches(rows, size):
    for i in range(0, len(rows), size):
        yield rows[i:i + size]

X = list(range(100))              # 100 stand-in rows
def update(batch):                # stand-in for one training step
    print("update on", len(batch), "rows")

for batch in batches(X, 32):      # mini-batch gradient descent (lesson 7)
    update(batch)
```

`KFold.split` in `bdai/ml/model_selection.py` is a generator that yields `(train_idx, test_idx)` pairs.

## 7. Introspection: functions that read functions

Python can inspect a function's signature while the program is running:

```python run
import inspect
print(list(inspect.signature(lambda a, b=2, *, c: 0).parameters))   # ['a', 'b', 'c']
```

`Estimator.param_names()` in `bdai/ml/base.py` reads each model's `__init__` signature to learn its hyper-parameters. That is how `get_params()`, `clone()` and saving models to the database work for every model without extra code. scikit-learn uses the same trick.

The `__init_subclass__` hook in the same file runs every time someone *defines* a subclass of `Estimator`. It adds the class to a registry, which is how a saved model is loaded back with `Estimator.from_dict()`.

## 8. Type hints

```python
def train_test_split(X, y, test_size: float = 0.2, random_state: int | None = 42,
                     stratify: bool = False):
```

That is the real signature from `bdai/ml/model_selection.py`. `int | None` means "an int, or None". Python ignores type hints when the code runs. They are documentation that your editor and tools such as `mypy` can check. FastAPI and Pydantic go further and *do* read them at runtime to validate requests.

## 9. Asking with input()

`input(prompt)` prints the prompt, waits for a line of text and gives it back as a string. When you press **▶ Run Python** below, the prompt appears in the output: type your answer there and press Enter. A function is the natural home for "ask until the answer is valid":

```python run
def ask_int(prompt, low, high):
    """Ask until the answer is a whole number from low to high."""
    while True:
        text = input(prompt)
        try:
            n = int(text)
        except ValueError:
            print("Please type a whole number.")
            continue
        if low <= n <= high:
            return n
        print(f"Pick a number from {low} to {high}.")

age = ask_int("Your age: ", 1, 120)
print(f"Next year you will be {age + 1}.")
```

BDAI Script does the same in one line: `age = ? "Your age: " input_type = int *{{if ValueError print("Please type a whole number.")}}*` asks again until the answer is a number.

## Exercises

1. Write a decorator `retry(times)` that calls a function again, up to `times` times, if it raises an exception.
2. In DSL Studio, write `compose(f, g)` that returns a function computing `f(g(x))`.
3. Open `bdai/web/framework.py` and find `_wrap`. Explain how `functools.reduce`-style folding builds the middleware chain. (Hint: read `App.handle`.)
4. Write a generator `windows(xs, n)` that yields every run of `n` neighbouring items. Moving averages use this.

```bdai
define compose(f, g) {
  return (x) ==> f(g(x))
}
let inc_then_double = compose((x) ==> x * 2, (x) ==> x + 1)
print(inc_then_double(5))   # expect 12
```
