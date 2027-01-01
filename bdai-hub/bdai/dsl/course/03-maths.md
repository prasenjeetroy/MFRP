---
title: Numbers and maths
summary: Operators, maths functions, roots, whole-number tools, and inline maths notation.
minutes: 18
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

`@( )` keeps a number as it was written. It works out and prints as its value, but `inline` shows it the way you wrote it:

```bdai
r = @(2 * pi)
print(r)             # 6.283185
inline @{r}          # 2π
inline @(3 * e) + @(2 * 2)   # 3e + 2 × 2
```

## Random numbers

`random(first, second, value, fdigits)` gives a random number from `first` to `second`, both included. The defaults are 0, 1 and `"int"`; `"float"` gives decimals (up to 6, or `fdigits` of them). `rdignum(digits)` gives a number with that many digits:

```bdai
print(random())                      # 0 or 1
print(random(1, 6))                  # a dice roll
print(random(10, 23, "float"))       # like 16.23433
print(random(0, 2, "float", 2))      # like 1.37
print(random(second = 100))          # named arguments work too
print(rdignum(10))                   # a ten-digit whole number
print(rdignum(10, "float", 2))       # 10 digits, then 2 decimals
n = rdignum(0) *{{if ValueError print("digits must be 1 or more")}}*
```

`rletter()` gives a random capital letter, and `ritem(list)` a random item from a list (or a random character from a string):

```bdai
print(rletter())                           # like "Q"
move = ritem(["rock", "paper", "scissors"])
print(move)
```

Write `* n` straight after `random(...)`, `rdignum(...)`, `rletter()` or `ritem(...)` to get a list of `n` of them. They are all different when there are enough to go round; otherwise some repeat. To multiply (or repeat) one random value instead, put it in brackets:

```bdai
code_arr = rdignum(6, "int") * 100   # 100 six-digit codes, no two the same
dice = random(1, 6) * 10             # 10 rolls: only 6 faces, so some repeat
tens = (random(1, 6)) * 10           # one roll, times 10
letters = rletter() * 5              # 5 different letters, like ["K", "B", "W", "A", "R"]
team = ritem(["Ana", "Ben", "Cy", "Dee"]) * 2   # 2 different people
same = (rletter()) * 3               # one letter three times, like "MMM"
```

`lcode` turns a letter into its place in the alphabet, and a place back into a letter:

```bdai
print(lcode("A"), lcode("z"))        # 1 26
print(lcode(3))                      # C
print([lcode(c) for c in "HI"])      # [8, 9]
```

Arguments that don't make sense (`first` bigger than `second`, 0 digits, a `value` other than `"int"` or `"float"`, `ritem([])`, `lcode("AB")`, `lcode(27)`) are a `ValueError`. `seed(n)` makes the random picks the same on every run.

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

## Maths notation with inline

`inline` writes an expression as real maths, the way a textbook or a calculator shows it: a square root gets a radical sign with a bar over it, `/` becomes a stacked fraction, `**` a raised power, and `pi` becomes π. It is drawn in a maths font (STIX Two Math).

```bdai
inline (-b + sqrt(b ** 2 - 4 * a * c)) / (2 * a)
inline a ** 2 + b ** 2 = c ** 2
inline root(27, 3) + abs(x - 1) + theta_1
```

`inline` only *writes* the expression, so `a`, `b`, `x` need no values. Put `= ...` after it to write an equation. End it with a bare `=` and it is worked out, like pressing = on a calculator. You can put `\\` after that `=` to make it clear nothing more comes; it is optional, and the line works the same without it:

```bdai
inline sqrt(2) * pi =
inline 1 / 3 + 1 / 6 = \\
r = 3
print("Area:", inline pi * r ** 2 = \\, "cm²")
```

A name with `_` gets a subscript (`x_1` is x₁), Greek names become letters (`alpha`, `theta`, `Delta`), and `integral`, `derivative`, `limit`, `sigma`, `exp`, `log`, `floor`, `factorial` and `comb` all get their textbook signs:

```bdai
inline integral((x) ==> exp(-x ** 2), -inf, inf) =
inline sigma((k) ==> 1 / k ** 2, 1, inf)
inline limit((x) ==> sin(x) / x, 0)
```

## Symbols and values in inline

Inside `inline`, a name is just a letter: `q = 3; inline q` shows q. To show a variable's *value*, wrap it in `@{...}`. `x = inline_var` makes `x` a maths symbol, so sums with it build a formula, and `in terms(x)` multiplies it out:

```bdai
q = 3
inline q
inline @{q}
x = inline_var
r = 3 * x
y = x ** 2
n = 3 * r + 4 * y
inline @{n} = 0
inline @{n in terms(x)} = 0
```

If something other than `x` is left, `in terms(x)` is a `TermError`, which a check can catch:

```bdai
x = inline_var
z = inline_var
w = x + z
v = w in terms(x) *{{if TermError print("w can't be written in terms of x alone")}}*
```

## Simplifying with [ ]

A formula held in a variable can be shown three ways:

```
x = inline_var
c = inline_const
y = x ** 2 + c
eq = 3 * x ** 2 + 2 * y + 3 * y + 2 * x + c
inline _ @{eq}       # 3x² + 2y + 3y + 2x + c: exactly as built
inline @{eq}         # 3x² + 5y + 2x + c: like terms collected, y stays y
inline [@{eq}]       # 8x² + 2x + 6c: y's formula put in, then simplified
```

On its own, `inline` shows the maths as you wrote it, except that arithmetic with plain numbers is worked out: `2 + 3` is 5, `2 ** 3` is 8, `6 / 4` is 3/2, `x * 2` is 2x and `4 * x / 2` is 2x. Terms with letters are not collected, nothing cancels and nothing is multiplied out. Put the maths in **square brackets** to simplify it as a whole: brackets are multiplied out, like terms collected, and common factors cancelled. For a variable's value, use `[@{...}]` (plain `[eq]` is just the letters eq in a list):

```bdai
inline x + 2 * x + 3                 # x + 2x + 3, as written
inline [x + 2 * x + 3]               # 3x + 3
inline [4 * x / (6 * x)]             # 2/3
inline [(x ** 2 - 1) / (x - 1)]      # x + 1
inline [(x + y) * a / ((x + y) * b)] # a/b: the shared bracket cancels
inline [(x ** 2 - y ** 2) / (x + y)] # x − y
x = inline_var
r = 3 * x + 3
inline @{x + 3 * r + 3}              # x + 3r + 3: r stays r
inline [@{x + 3 * r + 3}]            # 10x + 12
eq = "x + 2x = 4 + 2"
inline [@{eq}]                       # 3x = 6: each side simplified
```

The brackets only simplify: they never move terms across the `=` or solve the equation (that is `algebra.solve`).

## A box around the answer: inline sol

`inline sol` draws a **solution box** (with rounded corners) around the maths, the way an answer is boxed at the end of worked-out maths. Everything after `sol` is an ordinary inline, so `[ ]`, `_`, `@{...}` and a bare `=` work inside it:

```bdai
eq = eqtn 2 * x + x = 6 * 2
inline [@{eq}]                       # 3x = 12
answer = algebra.solve(eq, "x")[0]
inline "so", sol x = @{answer}       # so, then x = 4 in a box
print("Check:", inline sol sqrt(16) =)
```

Answers from `algebra.solve`, `trig.solve` and `calc.solve`, and the last line of `algebra.steps`, are boxed **by themselves** in `inline @{...}`, with no `sol` needed. The answers are shown with their letter, `x = π/6, 5π/6` (or `no solution`). With `algebra.steps`, only the last step, the answer, gets the box. `print` shows them as plain text, with no box:

```bdai
inline @{algebra.steps("2 * x + 2 = 4")}   # each step on its line, x = 1 boxed
inline @{trig.solve("2sin(x) = 1")}        # x = π/6, 5π/6 boxed
print(algebra.steps("2 * x + 2 = 4"))      # the working as text: no box
```

A variable called `sol` still works: `inline sol + 1` and `inline sol` alone are the letters sol.

## Equations with eqtn

`eqtn` makes an equation value, with as many `=` as you like. A letter with no value is a maths symbol inside it, so you don't need `inline_var` first:

```bdai
eq = eqtn x + 1 + y = 0
print(eq)                            # x + 1 + y = 0
print(algebra.solve(eq, "x"))        # ["-y - 1"]
both = eqtn x + y = 3 = 2 * x - y    # two equations: x + y = 3 and 3 = 2x − y
print(len(both), both[0])            # 3 x + y: its sides
print(algebra.solve(both))           # {x: 2, y: 1}
```

An `eqtn` shows the same three ways as a formula: `inline @{eq}`, `inline [@{eq}]` and `inline _ @{eq}`. Unlike a text equation, it uses your variables: with `y = x ** 2 + c`, `eqtn 3 * x ** 2 + 2 * y = 0` really has `x ** 2 + c` in it, so `algebra.solve` can solve it for x.

Several parts can share a line: a string is words, and `"=>"` is an arrow. `±` (or `+/-`) is plus-or-minus:

```bdai
inline "=>", x ** 2 + 200 * x + 12 * pi + 32i = 0
inline x = (-b ± sqrt(b ** 2 - 4 * a * c)) / (2 * a)
print(4 ± 2)
```

**Your turn:** find the largest prime below 1000 using `primes` and `max`, then write the formula for the area of a triangle, `inline 1 / 2 * b * h`, and work it out for b = 6 and h = 4.
