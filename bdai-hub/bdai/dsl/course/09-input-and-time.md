---
title: Input, timing and animation
summary: Asking questions with ?, waiting, clearing the screen and animating with -- blink.
minutes: 12
---
# Input, timing and animation

## Asking a question

`? "prompt"` asks in the console: type your answer there and press Enter. `input_type` says what kind of answer to accept: `str` (the default), `int`, `float`, `num` (any number) or `bool` (yes/no).

```bdai answers=Asha|12
name = ? "What's your name? "
age = ? "How old are you? " input_type = int
print(t"Hi {name}! In ten years you'll be {age + 10}.")
```

A check on a question keeps asking until the answer passes:

```bdai answers=abc|-4|12
age = ? "Age: " input_type = int *{{if ValueError print("A whole number, please") elif Error(age < 0) print("Can't be negative")}}*
print("Thanks,", age)
```

## Waiting and clearing

```bdai
print("Get ready...")
-- delay time(1500)
print("Go!")
-- after time(1000) clr_scrn
print("The screen was cleared")
```

`time(ms)` is in milliseconds (1000 = one second). `-- after time(ms)` waits, then runs one statement or a `{ block }`. `clr_scrn` clears the output.

## -- blink: animation on one line

`-- blink` shows its parts one after another **on the same line**. A part can be something to show (with `after time(ms)` to wait after it), `clr_scrn`, or `delay time(ms)` (a pause showing nothing). `loop() while ...` at the end repeats it, and `times` is the round number:

```bdai
-- blink "Loading" after time(300), "." after time(300), "." after time(300), "." after time(300), clr_scrn, loop() while times <= 3
print("Loaded!")
```

A list part shows its items one at a time. `"text".char()` gives the list of characters:

```bdai
-- blink "Hello, world!".char() after time(80)
```

```bdai
-- blink "...".char() after time(1000/3), clr_scrn, delay time(1000/3), loop() while times <= 5
```

Waits are recorded when the script runs and played back in DSL Studio; the **Stop** button ends a playback early.

**Your turn:** animate a countdown from 5 to 1 with `-- blink`, clearing the screen between numbers.
