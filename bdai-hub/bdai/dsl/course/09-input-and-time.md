---
title: Input, timing and animation
summary: Asking questions with ?, waiting, clearing the screen and animating with -- blink.
minutes: 15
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

## Countdowns

A loop with `clr_scrn` and `-- delay` shows one number at a time:

```bdai
print("Starting in 10 ...")
-- delay time(1000)
for n in range(9, 0, -1) {
  clr_scrn
  print(n)
  -- delay time(1000)
}
clr_scrn
print("Go!")
```

The same as a function you can call with any number, using a block body after `==>`:

```bdai
countdown = (secs, label) ==> {
  print(t"{label} in {secs} ...")
  -- delay time(1000)
  for n in range(secs - 1, 0, -1) {
    clr_scrn
    print(n)
    -- delay time(1000)
  }
  clr_scrn
  print(t"{label}!")
}
countdown(5, "Launch")
```

Or on one line with `-- blink`, the numbers side by side:

```bdai
print("Starting in")
-- blink [t"{n} " for n in range(10, 0, -1)] after time(1000), "Go!"
```

A progress bar, redrawn each step:

```bdai
for p in range(0, 101, 10) {
  clr_scrn
  bar = "█" * int(p / 10) + "░" * int(10 - p / 10)
  print(t"Loading [{bar}] {p}%")
  -- delay time(200)
}
print("Done")
```

**Your turn:** make `countdown` take the wait as a third parameter, and count down from 3 twice as fast.
