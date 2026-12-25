---
title: Calculus and algebra
summary: derivative, integral, limit, solve, sums, and the algebra module for equations written as text.
minutes: 14
---
# Calculus and algebra

## Calculus

```bdai
f = (x) ==> x ** 3 - 2 * x
print("slope at 2:", derivative(f, 2))
print("second derivative at 2:", derivative(f, 2, 2))
print("area from 0 to 2:", integral(f, 0, 2))
print("area under e^-x² everywhere:", integral((x) ==> exp(-x * x), -inf, inf))
```

| Function | Gives |
|---|---|
| `derivative(f, x, n?)` | the slope (the n-th derivative, up to 4) |
| `integral(f, a, b)` | the area under f; ends can be `inf` |
| `limit(f, a, side?)` | what f(x) gets close to as x → a (`"left"`/`"right"`) |
| `solve(f, guess)` or `solve(f, a, b)` | an x where f(x) = 0 |
| `gradient(f, [x, y, ...])` | every partial derivative |
| `sigma(f, from, to)`, `product(f, from, to)` | Σ and Π over whole numbers |

```bdai
print(limit((x) ==> sin(x) / x, 0))
print(limit((x) ==> (1 + 1 / x) ** x, inf))
print(solve((x) ==> x ** 2 - 2, 1))
print(sigma((k) ==> k ** 2, 1, 10), product((k) ==> k, 1, 5))
print(gradient((x, y) ==> x * x * y, [3, 2]))
```

They work with `piecewise` and chained comparisons too:

```bdai
f = (x) ==> piecewise {
  x < 0: x ** 2
  0 <= x <= 10: x
  else: 2 * x
}
plot({f: f, "slope": (x) ==> derivative(f, x)}, -5, 15, {title: "A piecewise function"})
```

## The algebra module

Write equations as text, the way you would on paper: `3x` and `2(x + 1)` multiply, and `^` works like `**`.

```bdai
print(algebra.solve("3x = 2"))
print(algebra.solve("x**2 - 5x + 6 = 0"))
print(algebra.solve("3x**2 + 4x + 3 = 0"))
print(algebra.solve(["x + y = 10", "x - y = 4"]))
print(algebra.solve("2x + 3y = 6", "x"))
print(algebra.expand("(x + 2)(x - 3)"), "|", algebra.factor("x**3 - 7x - 6"))
```

`algebra.steps` shows the working, then gives the answers:

```bdai
roots = algebra.steps("3x**2 + 4x - 3 = 0")
print("The positive one:", [r for r in roots if r > 0])
```

The answers carry the working, so `inline` can typeset it, one step a line. `{print: false}` leaves out the plain-text copy:

```bdai
eq = "x + 2 = 4"
steps = algebra.steps(eq, {print: false})
inline @{eq}
inline "Solved solution: ", @{steps[0]}
inline @{steps}
inline @{algebra.steps("3x**2 + 4x - 3 = 0", {print: false})}
```

A letter made with `inline_const` is a constant: a fixed number you don't know. `algebra.solve` solves for the other letter and gives the answer in terms of it:

```bdai
c = inline_const
print(algebra.solve("3x + c = 6"))
print(algebra.solve("x**2 + c*x - 6 = 0"))
s = algebra.solve("c*x = 6")
inline x = @{s[0]}
inline @{algebra.steps("c*x = 6", {print: false})}
```

**Your turn:** a ball thrown up at 20 m/s is at height `20t - 4.9t**2`. Use `algebra.solve` to find when it lands, then `plot` its height.
