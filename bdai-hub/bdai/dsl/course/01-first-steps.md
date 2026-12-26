---
title: First steps
summary: What BDAI Script is, how DSL Studio runs it, and your first program.
minutes: 8
---
# First steps

**BDAI Script** is a small programming language made for this Hub. It reads a lot like Python, with a few ideas of its own: animations with `-- blink`, error checks written right next to the code they guard, maths that knows about calculus, and one-line access to data and machine learning.

Your code never runs in your browser. DSL Studio sends it to the server, which **tokenises** it (cuts it into words), **parses** it into a syntax tree and **interprets** that tree in a sandbox with time and step limits. The **Inspect** button shows you the tokens and the tree.

## Running code

Every grey code box in this course has a **▶ Try it** button: it puts the code in the editor and runs it. Then change it and press **Run** (or **Ctrl+Enter**) to see what happens.

```bdai
print("Hello, BDAI!")
print("2 + 3 is", 2 + 3)
```

`print` shows its values on one line, separated by spaces.

## Comments

A `#` starts a comment that runs to the end of the line. `@#` … `#@` is a long comment: over as many lines as you like, or just part of one line, and the code after `#@` runs as usual. (`&#` … `#&` works the same way.)

```bdai
# This line is ignored
print("This runs")   # so is this part

@#
  Everything in here is skipped,
  however many lines it takes.
#@
x = 1 @# a note in the middle #@ + 2
print("Done", x)
```

## The editor helps you

- Brackets and quotes close themselves, and Enter keeps the indentation.
- A **red wavy line** marks a mistake in the code; a **yellow** one marks a name that is never made, usually a typo (`pritn` → *Did you mean 'print'?*). The list under the editor says what's wrong: click a row to jump there.
- The line you're typing on is left alone until you move off it, so half-typed code doesn't light up.

Try making a mistake on purpose:

```bdai error
pritn("Spot the typo")
```

## What's in this course

| Lesson | You'll learn |
|---|---|
| 2–4 | Values, variables, maths, text, lists, sets, dicts and matrices |
| 5–7 | Decisions, loops and functions |
| 8–10 | Errors, input, timing and animation, groups and modules |
| 11–13 | Special numbers, graphs and web pages, calculus and algebra |
| 14 | Data, machine learning and the web |

**Your turn:** change the first example so it prints your name and your age next year.
