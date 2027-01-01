---
title: Complex, hyperbolic and dual numbers
summary: Three number systems beyond the real line, and how dual numbers give exact derivatives.
minutes: 10
---
# Complex, hyperbolic and dual numbers

Write the unit straight after a number. All three kinds work with `+ - * / **` and with maths functions like `sqrt`, `exp`, `sin` and `log`.

| Kind | Unit | Rule | Example |
|---|---|---|---|
| Complex | `i` | `i * i = -1` | `3 + 4i` |
| Hyperbolic | `j` | `j * j = +1` | `3 + 4j` |
| Dual | `@e` (epsilon) | `@e * @e = 0` | `3 + 1@e` |

## Complex numbers

```bdai
z = 3 + 4i
print(z * z, abs(z), conj(z), z.real, z.imag)
print(sqrt(-4), exp(1i * pi), root(-8, 2))
```

`exp(1i * pi)` is `-1 + 0i`, Euler's identity (a result from a complex number stays complex, even when its `i` part is 0). Complex numbers have no order, so `z < 1` is an error; compare `abs(z)` instead.

## Hyperbolic numbers

```bdai
h = 3 + 4j
print(h * h, abs(h), hyperbolic(1, 2))
```

## Dual numbers and derivatives

With `@e * @e = 0`, putting `x + 1@e` into a function gives `f(x) + f'(x)@e`, so the slope comes out **exactly**:

```bdai
f = (x) ==> x ** 3 - 2 * x
print(f(2 + 1@e))            # 4 + 10@e: f(2) = 4, f'(2) = 10
print(derivative(f, 2))      # the same slope, worked out for you
```

`i` and `j` alone are still ordinary names: `4i` is a number, `i` is a variable. The three kinds can't be mixed in one sum.

**Your turn:** check that `(1 + 1i) ** 8` is 16.
