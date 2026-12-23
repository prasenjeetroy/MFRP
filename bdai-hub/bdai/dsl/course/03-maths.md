---
title: Numbers and maths
summary: Operators, maths functions, roots, constants and whole-number tools.
minutes: 10
---
# Numbers and maths

## Operators

| Operator | Meaning | Example |
|---|---|---|
| `+ - * /` | add, take away, times, divide | `7 / 2` is `3.5` |
| `%` | remainder | `7 % 2` is `1` |
| `**` | power | `2 ** 10` is `1024` |

Brackets work as in maths: `(1 + 2) * 3` is 9. Division by zero is a `ZeroDivisionError`.

```bdai
print(7 / 2, 7 % 2, 2 ** 10, (1 + 2) * 3)
print(round(3.14159, 2), abs(-5), min(4, 9, 2), max([4, 9, 2]))
```

## Maths functions

All the usual functions are built in. Angles are in radians; `degrees` and `radians` convert.

```bdai
print(sqrt(16), root(27, 3), root(100, 100))
print(sin(pi / 2), cos(0), tan(radians(45)), degrees(pi))
print(exp(1), log(e), log(8, 2), log10(1000))
print(floor(2.7), ceil(2.1), sign(-3), clamp(15, 0, 10), hypot(3, 4))
```

`root(x, n)` is any root: `root(27, 3)` is 3, and whole answers come out whole. There are inverse and hyperbolic functions too: `asin`, `acos`, `atan`, `atan2`, `sinh`, `cosh`, `tanh`, `asinh`, `acosh`, `atanh`, `sec`, `csc`, `cot`, plus `gamma` and `erf`.

The constants are `pi`, `e` and `inf` (infinity).

## Whole numbers

```bdai
print(factorial(5), gcd(12, 18), lcm(4, 6))
print(comb(5, 2), perm(5, 2))          # choose 2 of 5; arrange 2 of 5
print(is_prime(97), primes(30))
print(factors(360), divisors(12))
```

## Lists of numbers

```bdai
marks = [72, 85, 90, 85, 64]
print(sum(marks), mean(marks), mode(marks))
print(round(std(marks), 2), variance(marks))
print(linspace(0, 1, 5))
```

**Your turn:** find the largest prime below 1000 using `primes` and `max`.
