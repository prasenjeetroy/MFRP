---
title: Loops
summary: for and while, range, unpacking, break and continue.
minutes: 10
---
# Loops

## for

`for name in something { ... }` runs the block once for each item of a list, set, dict, text or `range`:

```bdai
for i in range(1, 6) {
  print(i, "squared is", i * i)
}
for letter in "hey" {
  print(letter.upper())
}
```

`range(5)` is 0 to 4, `range(1, 6)` is 1 to 5, and `range(0, 10, 2)` counts in twos.

## Unpacking

A loop can take each item apart into several names:

```bdai
for i, fruit in enumerate(["apple", "pear"]) {
  print(i, fruit)
}
scores = {Asha: 91, Ravi: 78}
for name, score in scores.items() {
  print(t"{name}: {score}")
}
for a, b in zip([1, 2, 3], ["one", "two", "three"]) {
  print(a, b)
}
```

## while

`while condition { ... }` repeats as long as the condition is true:

```bdai
n = 1
while n < 100 {
  n = n * 2
}
print(n)
```

## loopbl: a block a number of times

`loopbl(times) { ... }` runs the block that many times. On one line, write `==>` and separate the statements with `|`:

```bdai
loopbl(3) {
  print("Hip hip hooray!")
}
total = 0
loopbl(4) ==> total += 5 | print(total)    # 5, 10, 15, 20
```

The number of times has to be a whole number, 0 or more (`loopbl(0)` runs nothing).

Inside the block, `blcntr` counts which time it is: 1, then 2, then 3...

```bdai
loopbl(3) ==> print(t"Lap {blcntr} of 3")
```

In a `loopbl` inside another, `blcntr` is the inner loop's count (save the outer one first, e.g. `row = blcntr`). After the loop, `blcntr` is gone.

## break and continue

`break` leaves the loop; `continue` skips to the next round:

```bdai
for n in range(1, 20) {
  if n % 2 == 0 { continue }
  if n > 9 { break }
  print(n)
}
```

The sandbox stops a script that runs too long, so a loop that never ends gives an error instead of hanging.

**Your turn:** print the first 10 numbers of the Fibonacci sequence (1, 1, 2, 3, 5, ...) with a `while` loop.
