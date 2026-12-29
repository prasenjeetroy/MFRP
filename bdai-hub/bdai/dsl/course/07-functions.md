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

`return` gives a value back. A function without `return` gives back `null`.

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

**Your turn:** write `compose(f, g)` that gives back a function doing `f(g(x))`, and try it with `sqrt` and `abs`.
