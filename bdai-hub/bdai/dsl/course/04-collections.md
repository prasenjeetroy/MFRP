---
title: Text, lists, sets, dicts and matrices
summary: Storing many values, and the methods that work on them.
minutes: 14
---
# Text, lists, sets, dicts and matrices

## Text

Text has many methods. `char()` gives the list of its characters.

```bdai
s = "  Hello, BDAI  "
print(s.strip().upper(), s.strip().lower(), len(s))
print("a,b,c".split(","), "-".join(["x", "y", "z"]))
print("banana".replace("a", "o"), "banana".count("a"), "hello".char())
print("hello"[0], "hello"[-1], "hello"[1:4])
```

## Lists

A list keeps values in order. Indexes start at 0; `-1` is the last item.

```bdai
fruit = ["apple", "banana", "cherry"]
fruit.send("date")          # add at the end
fruit.delete("banana")      # remove the first "banana"
fruit.insert(0, "fig")      # index first, then the value
print(fruit, fruit[0], fruit[-1], fruit[1:3], len(fruit))
print("apple" in fruit, fruit.index("cherry"))
```

The methods are `send`, `delete`, `insert`, `pop`, `index`, `count`, `sort`, `reverse`, `extend`, `copy` and `clear`. (BDAI Script says `send` and `delete` where Python says `append` and `remove`.)

A line that **starts with a dot** carries on working on the same list, and `---` ends that:

```bdai
nums = [5, 3, 8]
nums.send(1)
.sort()
.reverse()
---
print(nums)
```

A **list comprehension** builds a list in one line:

```bdai
print([x * x for x in range(6)])
print([x for x in range(20) if x % 3 == 0])
```

## Sets

A set holds each value once. `+` joins two sets, `!` keeps what both share, `-` takes away, and `<=` asks "is this inside that?".

```bdai
a = {1, 2, 3, 4}
b = {3, 4, 5}
print(a + b, a ! b, a - b, {1, 2} <= a)
```

## Dicts

A dict maps keys to values, like a little record:

```bdai
person = {name: "Asha", age: 12}
person.city = "Pune"
print(person.name, person["age"], person.get("email", "none"))
for key, value in person.items() {
  print(key, "→", value)
}
```

## Matrices

`m(rows * columns) = row1: [...] row2: [...]` makes a matrix. `@` is the matrix product and `.T` the transpose.

```bdai
m(2 * 2) = row1: [1, 2] row2: [3, 4]
print(m @ m)
print(m.T, m.det(), m.inverse())
```

**Your turn:** make a dict for your favourite book (title, author, year), then print a sentence about it with a template string.
