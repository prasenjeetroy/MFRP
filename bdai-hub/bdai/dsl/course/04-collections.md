---
title: Text, lists, sets, dicts, tuples and matrices
summary: Storing many values, and the methods that work on them.
minutes: 18
---
# Text, lists, sets, dicts, tuples and matrices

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

The methods are `send`, `delete`, `insert`, `pop`, `index`, `count`, `sort`, `reverse`, `extend`, `join`, `copy` and `clear`. (BDAI Script says `send` and `delete` where Python says `append` and `remove`.)

`join` turns a list into one string. `.join()` glues the items together, `.join("-")` puts `-` between them, and `.join("-", 5)` puts it after every 5 items:

```bdai
letters = ["A", "B", "C", "D", "E", "F", "G"]
print(letters.join())          # ABCDEFG
print(letters.join("-"))       # A-B-C-D-E-F-G
print(letters.join("-", 5))    # ABCDE-FG
key = (rletter() * 20).join("-", 5)
print(key)                     # like KQZAW-MBTRE-XJOLC-YPDHN
```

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

A dict maps keys to values. It has **two kinds of key**. A key written without quotes is a field, read with a dot:

```bdai
person = {name: "Asha", age: 12}
person.city = "Pune"
print(person.name, person.age, person.get("email", "none"))
for key, value in person.items() {
  print(key, "→", value)
}
```

Every other key follows Python's rules: text in quotes, numbers, tuples, `true`/`false`/`null`. Read those with brackets. `"c"` and `c` are different keys, and using the wrong one tells you which to use. Functions can be values too, written `name = ...`. Entries are always separated by commas, even on separate lines (a new line alone is a `SyntaxError`); one comma after the last is fine but optional, in any list, tuple, set or dict:

```bdai
define shout(s) { return s.upper() }
my_dict = {
  "a": 2,
  c: 3,
  twice = (x) ==> x * 2,
  loud = shout,
  (1, 2): "a tuple key",
}
print(my_dict["a"], my_dict.c, my_dict.twice(4), my_dict.loud("hi"), my_dict[(1, 2)])
print(dict(a = 1), dict(nq a = 1))     # {"a": 1} and {a: 1}
```

Inside a dict, `this` is the dict itself, so an entry can use the ones before it, and a function in it can read the others without writing the dict's name:

```bdai
shop = {
  price: 20,
  count: 3,
  total: this.price * this.count,
  show: () ==> print("Total:", this.total),
}
shop.show()          # Total: 60
```

A value can be anything, even a function written with `define(...) { }` or a whole `interface`. A function stored in a dict is called with a dot, and an interface with brackets:

```bdai
tools = {
  scale: 10,
  method: define(n) {
    return n * this.scale
  },
  "cls": interface Point {
    x = 0
    @show() { print("Point at", self.x) }
  },
}
print(tools.method(3))       # 30
p = tools["cls"]()
p.show()                     # Point at 0
```

`.indent(n)` shows a dict one entry a line, indented `n` spaces (2 if you leave it out). It is still the same dict, so it can be used as before; only how it prints changes. Nested dicts and lists are laid out too:

```bdai
my_dict = {a: 10, b: 2, c: 3}
print(my_dict.indent(2))
/#
shows
{
  a: 10,
  b: 2,
  c: 3
}
#/
print(type(my_dict.indent(2)), my_dict.indent(2).a)    # dict 10
```

## Tuples

A tuple is like a list that can't change, so it can be a dict key. One item needs a comma: `(4,)` is a tuple, `(4)` is just 4.

```bdai
point = (3, 4)
x, y = point                 # unpack it
print(point[0], len(point), (4,), (4), type(point))
x, y = y, x                  # swap
print(x, y, tuple([1, 2]))
```

## JSON

`JSON {...}` is JSON written straight in (keys in quotes). `.parse()` turns it into a dict; `.dumps()` turns a dict into JSON:

```bdai
json_dict = JSON {"a": 1, "list": [true, null]}
python_dict = json_dict.parse()
print(python_dict["a"])
print({'a': 2, b: 3,}.dumps())          # {"a": 2, "b": 3}
print(json_dict.indent(2))               # still JSON, one entry a line
```

## Matrices

`m(rows * columns) = row1: [...] row2: [...]` makes a matrix. `@` is the matrix product and `.T` the transpose.

```bdai
m(2 * 2) = row1: [1, 2] row2: [3, 4]
print(m @ m)
print(m.T, m.det(), m.inverse())
```

**Your turn:** make a dict for your favourite book (title, author, year), then print a sentence about it with a template string.
