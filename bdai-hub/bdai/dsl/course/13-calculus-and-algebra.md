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

`algebra.steps` gives the working as text, one step a line, without printing it. `print` shows it as text; `inline @{...}` typesets it, one step a line. The answers come from `algebra.solve`:

```bdai
eq = "3x**2 + 4x - 3 = 0"
print(algebra.steps(eq))
roots = algebra.solve(eq)
print("The positive one:", [r for r in roots if r > 0])
```

```bdai
eq = "x**2 + 3*x**2 + 2*x"
solved = algebra.solve(eq, "x")
inline "Solve: ", @{eq}
inline "First solution:", @{solved[0]}
inline "Second solution:", @{solved[1]}
inline @{algebra.steps(eq)}
```

A letter made with `inline_const` is a constant: a fixed number you don't know. `algebra.solve` solves for the other letter and gives the answer in terms of it:

```bdai
c = inline_const
print(algebra.solve("3x + c = 6"))
print(algebra.solve("x**2 + c*x - 6 = 0"))
s = algebra.solve("c*x = 6")
inline x = @{s[0]}
inline @{algebra.steps("c*x = 6")}
```

An equation made with `eqtn` works too, and it can use your formulas: with `x = inline_var` and `y = x ** 2`, `algebra.solve(eqtn y + 2 * x = 3)` is `[-3, 1]`. An `eqtn` with more than one `=` is several equations solved together.

## Trig, exp and differential equations

`algebra.solve` works with polynomials. For anything with `sin`, `cos` and `tan`, use `trig.solve`: it gives every solution in one turn (0 to 2π), or in a range you give. Answers that are simple fractions of π print as numbers but show as π in `inline`:

```bdai
print(trig.solve("2sin(x) = 1"))          # [0.523599, 2.617994]
inline @{trig.solve("2sin(x) = 1")}       # x = π/6, 5π/6
inline sol @{trig.solve("2sin(x) = 1")}   # the same, in a solution box
print(trig.solve("sin(x) = cos(x)", [0, 10]))
```

`calc.solve` solves the rest: `exp`, `log`, `sqrt` and mixtures (every real solution from -100 to 100, or in your range), plus everything `trig.solve` and `algebra.solve` do:

```bdai
print(calc.solve("exp(x) = 5"))           # [1.609438]
print(calc.solve("x = cos(x)"))           # [0.739085]
inline sol @{calc.solve("exp(x) = 5")}    # x = 1.609438, boxed
inline sol @{trig.solve("sin(x) = 2")}    # no solution
```

In `inline`, an answer from `algebra.solve`, `trig.solve` or `calc.solve` shows as `x = π/6, 5π/6` with its letter, without list brackets, and `no solution` when the list is empty. `inline sol` boxes it. A differential equation's answer is a function, so show one of its values: `inline sol y(1) =`.

Give it a **differential equation** with where it starts and the values there, and it gives back the function. `y'` is the derivative (`dy/dx` works too); for `y''` give two starting values, `y` and `y'`:

```bdai
y = calc.solve("y' = y", 0, 1)            # y(0) = 1
print(y(1))                               # 2.718282: it is exp
s = calc.solve("y'' = -y", 0, [0, 1])     # s(0) = 0, s'(0) = 1: it is sin
plot(s, 0, 2 * pi)
```

**Your turn:** a ball thrown up at 20 m/s is at height `20t - 4.9t**2`. Use `algebra.solve` to find when it lands, then `plot` its height.
