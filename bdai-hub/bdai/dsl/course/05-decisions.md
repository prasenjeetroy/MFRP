---
title: Making decisions
summary: if/elif/else, comparisons, chains, and/or groups, one-line if and piecewise.
minutes: 12
---
# Making decisions

## if, elif, else

```bdai
temperature = 31
if temperature > 30 {
  print("Hot")
} elif temperature > 15 {
  print("Warm")
} else {
  print("Cold")
}
```

There is one way to write "else if": `elif`.

## Comparisons

`==` equal, `!=` not equal, `<`, `>`, `<=`, `>=`, and `in` (is it inside a list, set, dict or text?). Join conditions with `and`, `or` and `not`.

`==` is **loose**, as in JavaScript: a string or a bool is turned into a number before comparing with a number, so `3 == "3"` and `"" == 0` and `true == 1` are true. `===` is **strict**: the two must also be the same kind of value, so `3 === "3"` is false. `!=` and `!==` are their opposites:

```bdai
print(3 == "3", 3 === "3")       # true false
print("" == 0, "" === 0)         # true false
print(null == undefined, null === undefined, NaN == NaN)   # true false false
print([1, 2] == [1, 2])          # true: lists and dicts compare their contents
```

**Chains** work as in Python, so you can write a range the way you would in maths:

```bdai
x = 7
print(0 <= x <= 10, 1 < 2 < 3 < 4, 10 > x > 8)
```

## and / or groups: a BDAI Script special

A **bracketed** `and`/`or` group spreads over the comparison after it. **`and` means both, `or` means either one**:

```bdai
a = -3
b = -8
print((a and b) < 0)    # both below 0?    a < 0 and b < 0
print((a or b) > 0)     # either above 0?  a > 0 or b > 0
print(5 in ([1, 2] or [5, 6]))
```

This is different from Python, which would compare the value of `a and b`. Without brackets nothing spreads: `a and b < 0` means `a and (b < 0)`.

## One-line if

`value_if_true if condition else value_if_false`, and these can be chained:

```bdai
n = 0
sign_word = "positive" if n > 0 else "negative" if n < 0 else "zero"
print(sign_word)
```

## piecewise

`piecewise` picks the **first** piece whose condition is true. It is an expression, so it fits neatly in a short function (lesson 7):

```bdai
grade = (mark) ==> piecewise {
  mark >= 90: "A"
  80 <= mark < 90: "B"
  70 <= mark < 80: "C"
  else: "Try again"
}
print(grade(95), grade(84), grade(71), grade(40))
```

Pieces go on separate lines, or are separated by `,` or `;`. Only the chosen piece is worked out, and `else:` (last) covers the rest.

**Your turn:** write a piecewise that turns a number of hours (0–23) into "night", "morning", "afternoon" or "evening".
