---
title: Functions
summary: define, short functions, functions as values, map/filter/reduce, the pipe and typed parameters.
minutes: 14
---
# Functions

## define

```bdai
define greet(name, greeting) {
  return t"{greeting}, {name}!"
}
print(greet("Asha", "Hello"))
```

`return` gives a value back, and the function stops there: nothing after it runs. A function without `return` gives back `undefined`, as in JavaScript.

`returned` finds what a call gives back **without showing anything**: whatever the function prints (or shows with `inline`, or clears) is left out, and its waits are skipped:

```bdai
define double(n) {
  print("working it out...")
  return n * 2
}
v = returned double(4)       # nothing printed
print(v)                     # 8
```

(Anything else the function does, like changing a list, still happens.)

## Default values and named arguments

`name = value` in the brackets gives a parameter a **default value**, used when the call leaves it out. In a call, `name = value` gives an argument by its name, in any order:

```bdai
define add(a = 1, b = 1) {
  return a + b
}
print(add(), add(5), add(2, 3))     # 2 6 5
print(add(b = 10))                  # 11: a keeps its default

define box(width, height = width * 2) {
  return t"{width} x {height}"
}
print(box(3), box(3, height = 1))   # 3 x 6  3 x 1
```

Any parameter can have a default, even one before a parameter without one. When a call gives fewer values than there are parameters, the parameters **without** a default are filled first, so there is no guessing which one a value is for:

```bdai
define fntn(a, b = 2, c) {
  print(a, b, c)
}
fntn(3, 2)           # 3 2 2: a = 3, c = 2, b keeps its default
fntn(1, 5, 9)        # 1 5 9: enough values for all three, in order
fntn(2, b = 3, 5)    # 2 3 5: b by name, the plain values fill a and c
```

Named values take their own parameters and the plain values fill the rest in order, so a plain value can come after a named one, as in `fntn(2, b = 3, 5)`. With spare values, the earliest parameters with a default get them.

A default is worked out at each call, so it can use the parameters before it (`height = width * 2`), and `items = []` gives a new list each time.

## Short functions

`(params) ==> expression` is a function in one line. With one parameter the brackets are optional:

```bdai
square = (x) ==> x * x
add = (a, b) ==> a + b
shout = s ==> s.upper() + "!"
print(square(7), add(2, 3), shout("hi"))
```

A one-line function can also **do** something, and `return` is optional. With one statement, a value is given back by itself (`() ==> null` gives null); something like `data.id = 7` just runs, and the function gives back `undefined`. Write `return` if you like: `() ==> return 5`.

**Several statements on one line** are separated by `|`. Then nothing is given back by itself, so use `return` for a value (a bare value at the end is an error that says so):

```bdai
greet = name ==> print("Hi", name) | return len(name)
print(greet("Asha"))        # Hi Asha, then 4
set_id = data ==> data.id = 7 | print("ID set")
```

`|` only separates the statements, like a new line: it doesn't give anything back. `;` still separates whole statements on a line, so `f = x ==> x + 1; print(f(2))` makes `f`, then prints 3.

`||` **groups** things, so a one-line `if` covers them all. With `|`, only the part next to the `if` depends on it:

```bdai
greet = s ==> print("Hello") || print("Hi") if s else print("String is empty")
greet("Asha")     # Hello, Hi
greet("")         # String is empty

greet2 = s ==> print("Hello") | print("Hi") if s else print("String is empty")
greet2("")        # Hello (always), then String is empty
```

A group gives back its last value: `x = 1 || 2` makes x 2.

**Several lines:** put a `{ block }` after `==>`, starting on a new line, and it works like a `define` body: `return` gives the value back.

```bdai
describe = (n) ==> {
  let kind = "even" if n % 2 == 0 else "odd"
  return t"{n} is {kind}"
}
print(describe(7))
print(map([1, 2, 3], (n) ==> {
  let sq = n * n
  return sq + 1
}))
```

A `{` that holds `name: value` pairs (or is empty) is still a dict, so `(n) ==> {name: n}` gives back a dict.

## Functions are values

You can store a function, pass it to another function and give one back:

```bdai
define twice(f, x) { return f(f(x)) }
print(twice((n) ==> n + 3, 10))

define multiplier(k) { return (x) ==> x * k }
triple = multiplier(3)
print(triple(5))
```

## map, filter, reduce and the pipe

`map(list, f)` changes every item, `filter(list, f)` keeps the ones where `f` is true, `reduce(list, f, start)` combines them. The **pipe** `x |> f(y)` means `f(x, y)`, so steps read from left to right:

```bdai
numbers = range(1, 11)
print(map(numbers, (n) ==> n * n))
print(filter(numbers, (n) ==> n % 2 == 0))
print(reduce(numbers, (total, n) ==> total + n, 0))

result = numbers |> filter((n) ==> n % 3 == 0) |> map((n) ==> n * 10)
print(result)
```

`sort` takes a key function too: `sort(words, (w) ==> len(w))`.

## Typed parameters

A parameter can say what kind of value it needs: `list`, `str`, `int`, `float`/`number`, `bool`, `dict`, `set`, `matrix`, `function`, `any`, or an interface's name (lesson 10). The wrong kind is a `ValueError`:

```bdai error
define average(values: list) {
  return sum(values) / len(values)
}
print(average([3, 4, 8]))
print(average("oops"))
```

## What a function gives back

`-->` after the brackets says what kind of value the function gives back. Giving back another kind is a `FunctionReturnError`:

```bdai error
define half(n) --> int {
  return n / 2
}
print(half(4))
print(half(3))
```

To **give back something special** instead, put a `{ }` check at the end of the brackets. Its value is what the function gives back when the kind is wrong:

```bdai
define half(n { if FunctionReturnError 0 }) --> int {
  return n / 2
}
print(half(4), half(3))        # 2 0

define greet(name { FunctionReturnError --> "nobody" }) --> str {
  if name { return "Hi " + name }
}
print(greet("Asha"), greet(""))   # Hi Asha nobody
```

The kinds are the same as for parameters, plus `null` and `undefined` (`--> undefined`: it gives nothing back). Interface methods can say it too: `@area() --> number { ... }`.

**Your turn:** write `compose(f, g)` that gives back a function doing `f(g(x))`, and try it with `sqrt` and `abs`.
