---
title: Values and variables
summary: Numbers, text, true/false/null, variables, constants and template strings.
minutes: 10
---
# Values and variables

## The kinds of value

| Value | Examples |
|---|---|
| Whole numbers and decimals | `42`, `-7`, `3.14`, `1e6`, `10%e100` (10 × 10¹⁰⁰), `NaN` (not a number) |
| Text | `"hello"`, `'hi'` |
| True or false | `true`, `false` |
| Nothing | `null` |
| Never given a value | `undefined` |
| Lists, sets, dicts | `[1, 2, 3]`, `{1, 2}`, `{name: "Asha"}` (lesson 4) |

`type(null)` is `null_type` and `type(undefined)` is `undefined`. Both are falsy, like `0`, `""` and `NaN`, but they are different values: `null == undefined` is `false`. `NaN` is a number, and it is never equal to anything, not even itself (`NaN == NaN` is `false`). `%e` after a number means "times 10 to the power": `3%e2` is 300 and `1.5%e-7` is 0.00000015 (`10 % e`, with a space or no digits after it, is still the remainder after dividing by e).

BDAI Script has **one spelling for each thing**: `true`, `false` and `null`, not Python's `True`, `False` and `None`. Writing the other spelling gives an error that tells you what to write instead.

## Variables

`name = value` makes a variable, or changes it if it already exists:

```bdai
score = 10
score = score + 5
score += 1          # the same as score = score + 1
print(score)
```

`let` makes a variable that lives only inside its block (`{ ... }`), and `const` makes one that can never change:

```bdai error
const SPEED_OF_LIGHT = 299792458
print(SPEED_OF_LIGHT)
SPEED_OF_LIGHT = 1   # an error: a const can't be given a new value
```

`self_str` turns into the name it is stored under, as a string, so you don't write a name twice:

```bdai
hello = self_str              # "hello"
d = {colour: self_str}        # {colour: "colour"}
d["size"] = self_str          # d["size"] is "size"
print(hello, d)
```

Inside an interface it works for fields too: `title = self_str` and `self.kind = self_str` give `"title"` and `"kind"`. `self_str()` with brackets is the same.

## Template strings

A `t` before a string lets you put values inside `{ }`, like Python's f-strings. After a `:` you can say how to format the value:

```bdai
name = "Asha"
age = 12
print(t"{name} is {age}, and next year she'll be {age + 1}")
print(t"pi to two places: {3.14159:.2f}")
print(t"right-aligned: [{42:>6}]")
```

Three quotes make a **long string** that can run over several lines and hold `'` and `"` freely, as in Python. `t` works with them too:

```bdai
poem = '''Roses are red,
"Violets" are blue,
it's BDAI Script'''
print(poem)
name = "Asha"
print(t"""Dear {name},
  Welcome!""")
```

`{{` and `}}` give plain braces, and so do `\{` and `\}`: `t"\{x\} is {x}"` shows `{x} is 1`. A backslash escapes the next character: `"\""` is a quote, `"\n"` a new line, `"\t"` a tab.

## Showing a number with some decimals

`number.2f` shows a number with exactly 2 decimals; any count from `.0f` to `.6f` works (6 is the most a number shows). `.0f` shows it like a whole number, but it is still the same decimal number underneath:

```bdai
price = 3.1
print(price.2f)                  # 3.10
float_num = 3.14159
print(float_num.0f, float_num.4f) # 3 3.1416
print((2 / 3).3f, 10.2f)         # 0.667 10.00
half = 2.5.0f
print(half, half + 0.5)          # 3 3: it shows 3, but it is still 2.5
```

Halves round up: `2.5.0f` is 3 and `1.005.2f` is 1.01. The number stays shown that way when you keep it in a variable or a list. Working something out with it (`half + 0.5`) gives an ordinary number again. `.7f` and more are a SyntaxError.

## Changing kinds

```bdai
print(int("42") + 1, float("2.5") * 2, str(3) + "!", bool(0))
print(num(n"pi"), num(n"e"))      # n"pi" is the NAME of a number
```

`n"pi"`, `n"e"`, `n"tau"`, `n"phi"`, `n"inf"` and `n"nan"` name numbers. `num("pi")` is an error, because `"pi"` is just text.

When the name is in a variable, such as a parameter, write `n{variable}` (no space before the `{`):

```bdai
define constant(name) {
  return num(n{name})
}
print(constant("e"), constant("pi"))
```

**Your turn:** make a `const` for your birth year and use a template string to print how old you'll be in 2030.
