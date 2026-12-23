---
title: Errors and checks
summary: err and warn, try/except, the one-line *{{ }}* handlers, Error(condition) and err_name.
minutes: 14
---
# Errors and checks

When something goes wrong, BDAI Script raises an **error** with a type and a message, such as `ZeroDivisionError: line 3, col 12: Division by zero`. The types are `ZeroDivisionError`, `IndexError`, `KeyError`, `NameError`, `AttributeError`, `ValueError`, `TypeError`, `EOFError`, `AssertionError`, `ImportError`, `ConnectionError`, `TimeoutError` and `HTTPError`; `Error` means any of them.

## Raising your own

```bdai error
warn("This is a warning: yellow, and the script carries on")
err(true, "This is red too, and the script still carries on")
print("Still running")
err("This one stops the script", "ValueError")
print("Never printed")
```

`err(message, type?)` stops. `err(true, message)` shows the message in red and **keeps going**.

## try / except / finally

```bdai
try {
  print(10 / 0)
} except ZeroDivisionError as problem {
  print("Can't divide by zero:", problem)
} except {
  print("Something else went wrong")
} finally {
  print("This always runs")
}
```

The first `except` whose type matches runs. A plain `except` catches everything (it comes last), and `finally` always runs.

## One-line handlers: `*{{ }}*`

A handler written straight after the part it guards. If that part fails with the named error, the handler runs instead, and `err` holds the message:

```bdai
items = [1, 2, 3]
print(items[10]) *{{if IndexError print("No item there")}}*
print(10 / 0) *{{if ZeroDivisionError print(t"Oops: {err}")}}*
value = int("abc") *{{if ValueError 0}}*
print(value)
```

`Error(condition)` fires when **you** decide something is wrong, before the code even runs:

```bdai
a = 0
b = -1
print(a ** b) *{{if Error(a == 0 and b < 0) print("0 can't go to a negative power")}}*
```

Add `-> terminate` to stop the whole script after the handler.

## err_name: a check you can reuse

```bdai
err_name BothNegative(a, b) {
  *{{if Error((a and b) < 0) print("Both numbers are negative")}}*
}
print(BothNegative(-1, -5))
print(BothNegative(3, -5))
```

The call runs the check: if it fires, its handler runs and the call gives `true`, otherwise `false`.

**Your turn:** write a `safe_divide(a, b)` that gives `null` instead of failing when `b` is 0.
