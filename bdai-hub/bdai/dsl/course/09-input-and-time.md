---
title: Input, timing and animation
summary: Asking questions with ?, waiting, clearing the screen, animating with animate and keeping values between runs with store.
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

## Chains: steps one after another

Steps separated by commas make a **chain**. A step can be `delay time(ms)` or `after time(ms)` (a wait), `after time(ms) something` (wait, then do it), `clr_scrn`, any statement such as `print(...)` or `x += 1`, or something to show on the same line (with `after time(ms)` to wait after it). `loop() while ...` at the end plays the chain again, and `times` is the round number.

`-- after time(ms) print("Hi")` is a shortcut for `-- delay time(ms), print("Hi")`. A chain **plays while the rest of the script goes on**: the two take turns on the same clock, so other code runs during the animation:

```bdai
-- after time(10) print("Hi"), after time(1000) clr_scrn, after time(1000), print("Hello"), loop() while times <= 3
print("This shows first: the script didn't wait")
-- delay time(1500)
print("1.5 seconds in")
```

## animate: animation on one line

`-- animate` plays a chain whose shown parts go **on the same line**:

```bdai
-- animate "Loading" after time(300), "." after time(300), "." after time(300), "." after time(300), clr_scrn, loop() while times <= 3
```

A list step shows its items one at a time. `"text".char()` gives the list of characters:

```bdai
-- animate "Hello, world!".char() after time(80)
```

```bdai
-- animate "...".char() after time(1000/3), clr_scrn, delay time(1000/3), loop() while times <= 5
```

For longer animations, an `animate { }` block has one chain a line, played in turn. `@loop() while ...` (or `loop() while ...` alone) on the last line plays the whole block again:

```bdai
-- animate {
  print("Hi"), delay time(1000)
  print("Hello"), delay time(1000)
  animate "...".char() after time(1000/3), after time(200) clr_scrn, loop() while times <= 2
  @loop() while times <= 2
}
```

An animation is a value too. `name = animate { ... }` keeps it without playing it; `name.run()` starts it, and `name.wait()` holds the script until it is over (starting it first if it isn't playing). A function can give one back, and calling it on its own line plays it:

```bdai
dot_load = tms ==> animate {
  for cntr in range(0, 101, 25) {
    print("." * (cntr / 5)); print(t"{cntr}% done"); -- delay time(300)
  }
  loop() while times <= tms
}
dot_load(2)

loading = animate "Loading" after time(300), "." after time(300), loop() while times <= 2, clr_scrn
loading.wait()
print("Loaded!")
```

Waits are recorded when the script runs and played back in DSL Studio; the **Stop** button ends a playback early.

## Keeping values between runs: store

Each run normally starts from nothing. Variables made in a `store { }` block keep their values **from one run to the next**:

```bdai
store {
  data = [1, 2, 3, 4, 5, 6]
  data.send(len(data) + 1)
}
print(data)    # first run: [1, 2, 3, 4, 5, 6, 7], next: [1, 2, 3, 4, 5, 6, 7, 8], ...
```

The first `name = ...` of each name in the block gives its **starting value**: it runs on the first run only, and later runs bring the stored value back instead. Everything else in the block runs every time. A stored name keeps whatever it holds at the end of the run, so you can change it after the block too:

```bdai
store { visits = 0 }
visits += 1
print(t"Run number {visits}")
```

- `store { }` lasts while the page is open: refreshing the page starts afresh.
- `store -> { }` keeps its values **for good**, even after a refresh or on another day.
- `remove` (or `reset()`) forgets everything stored, and the code after it still runs. `remove visits` forgets just that name.

**Code that runs only once:** give a `once` block a name. It runs on the first run, and later runs skip it:

```bdai
once Intro {
  print("Welcome! This shows on the first run only")
}
once Setup -> ==> print("Setting things up") | print("This really only runs once")
print("The rest runs every time")
```

- `once Intro { }` runs again after the page is refreshed; `once Setup -> { }` never does.
- On one line, write `==>` and separate the statements with `|`: `once Hi ==> print("Hi")`, or `once Hi -> ==> print("Hi")` for once ever.
- The name is a variable, `true` once the block has run. `remove Intro` lets the block run again (so does `Intro = false`), and `remove` or `reset()` resets every block.
- Inside a loop or a function, the block still runs only the first time it is reached.

`stored()` lists what is stored and where: `{data: "page", Intro: "page", visits: "forever"}`. `stored("page")` or `stored("forever")` gives just the names kept there.

You can store numbers, text, true/false, null, lists, tuples, sets, dicts and interface objects (define the interface before the store block). A function can't be stored. In the terminal, `store -> { }` is kept in a `.bdai_store.json` file next to the script.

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

Or on one line with `-- animate`, the numbers side by side:

```bdai
print("Starting in")
-- animate [t"{n} " for n in range(10, 0, -1)] after time(1000), "Go!"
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
