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

## Short functions

`(params) ==> expression` is a function in one line. With one parameter the brackets are optional:

```bdai
square = (x) ==> x * x
add = (a, b) ==> a + b
shout = s ==> s.upper() + "!"
print(square(7), add(2, 3), shout("hi"))
```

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

A parameter can say what kind of value it needs: `list`, `str`, `int`, `float`/`number`, `bool`, `dict`, `set`, `matrix`, `function`, `any`, or a group's name (lesson 10). The wrong kind is a `ValueError`:

```bdai error
define average(values: list) {
  return sum(values) / len(values)
}
print(average([3, 4, 8]))
print(average("oops"))
```

**Your turn:** write `compose(f, g)` that gives back a function doing `f(g(x))`, and try it with `sqrt` and `abs`.
