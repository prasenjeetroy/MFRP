---
title: Interfaces and modules
summary: Making your own kinds of object with interface, and organising code with modules and import.
minutes: 13
---
# Interfaces and modules

## interface: your own kind of object

An `interface` is like a class in Python: it bundles **fields** (values) and **methods** (functions). Inside an interface, a method is written `@name(...) { ... }` (not `define`). The constructor is `__cstr__`, written `@cstr(...)` for short: it runs when you make one, and `self` is the object itself:

```bdai
interface Dog {
  name = ""
  tricks = []
  @cstr(name) {
    self.name = name
  }
  @learn(trick) {
    self.tricks.send(trick)
  }
  @show() {
    print(t"{self.name} knows: {self.tricks}")
  }
}
rex = Dog("Rex")
rex.learn("sit")
rex.learn("roll over")
rex.show()
```

A method that is one value can be `@name(...) ==> value`:

```bdai
interface Point {
  x = 0
  y = 0
  @cstr(x, y) {
    self.x = x
    self.y = y
  }
  @dist() ==> sqrt(self.x ** 2 + self.y ** 2)
  @moved(dx) ==> Point(self.x + dx, self.y)
}
p = Point(3, 4)
print(p.dist(), p.moved(1).x)        # 5 4
```

`@cstr`, `@constructor` and `@__cstr__` all mean the constructor.

An interface that doesn't write a `__cstr__` still has one: the **default `__cstr__`** fills the fields in the order they are written, or by name, and a field left out keeps its default:

```bdai
interface Size {
  width = 1
  height = 1
  @area() ==> self.width * self.height
}
print(Size(3, 4).area())        # 12: width = 3, height = 4
print(Size(height = 5).area())  # 5: width keeps its default, 1
print(Size().area())            # 1
```

Methods can be **chained**: a line that starts with `.` carries on from the line above, and a method that gives nothing back hands on the object, so the next method runs on it too. `---` on its own line ends a chain:

```bdai
interface Counter {
  count = 0
  @up() { self.count += 1 }
  @show() { print("count:", self.count) }
}
c = Counter()
c.up()
.up()
.show()          # count: 2
---
c.up().show()    # count: 3
```

A short interface fits on **one line**: members are separated by `;`:

```bdai
interface Counter --> count = 0; @cstr(start) ==> self.count = start; @up() ==> self.count += 1; @value() ==> self.count
c = Counter(10)
c.up()
c.up()
print(c.value())
```

## Extending an interface

`interface Admin(User) { ... }` makes an interface that **extends** another: an `Admin` has all of `User`'s fields and methods, plus its own. When both have a member of the same name, `Admin`'s wins. Inside `Admin`'s methods, `super.name(...)` runs `User`'s version:

```bdai
interface User {
  name = ""
  @greet() ==> print(t"Hi, {self.name}")
  @role() ==> "user"
}
interface Admin(User) {
  level = 1
  @role() ==> "admin"
  @greet() {
    super.greet()
    print(t"You are an {self.role()}, level {self.level}")
  }
}
a = Admin("Asha", 3)      # User's fields come first: name, then level
a.greet()
print(type(a), isinstance(a, "User"))   # Admin true
```

An `Admin` counts as a `User` too: `isinstance(a, "User")` is true, and a parameter `u: User` takes it. `super.cstr(...)` runs the parent's constructor from your own `@cstr`. The one-line form works as well: `interface Admin(User) --> @role() ==> "admin"`. An interface extends one other, and that one can extend another in turn.

## module: a named box of code

```bdai
module geometry : start
  define area(w, h) { return w * h }
  define perimeter(w, h) { return 2 * (w + h) }
end
geometry.run()        # now its code runs
print(geometry.area(3, 4), geometry.perimeter(3, 4))
use geometry          # copy every member in
print(area(5, 5))
```

To bring in only some members, use `from name --> member1, member2` after `run()`. They are then used without the module's name, and the module's name itself is hidden, so nothing else comes in by accident. Add `self` to the list to keep the module's name too, for the other members:

```bdai
module tools : start
  factor = 10
  define scale(n) { return n * factor }
  define twice(n) { return n * 2 }
  define half(n) { return n / 2 }
end
tools.run()
from tools --> scale, twice, self
print(scale(3), twice(4))      # 30 8: no tools. needed
print(tools.half(4))           # 2: the rest, through tools
```

Without `self` (`from tools --> scale, twice`), `tools.half(4)` is an error that says to add `self`.

Writing a module doesn't run it: the code between `start` and `end` waits until you call `name.run()`. Until then, `name.area` or `use name` is an error that says to call `run()` first. After `run()`, whatever the module defined (functions, `let` values, interfaces) is kept under its name, so names inside it don't clash with names outside, and `use` copies them all in when you want them without the prefix. `run()` gives back the module, so `geometry.run().area(2, 3)` works, and calling it again starts the module afresh. A module can't define its own `run`.

An animation toolkit:

```bdai
module anim : start
  let speed = 1000
  countdown = (secs) ==> {
    for n in range(secs, 0, -1) {
      clr_scrn
      print(t"Starting in {n} ...")
      -- delay time(speed)
    }
    clr_scrn
    print("Go!")
  }
  define typewriter(text) {
    typing = animate text.char() after time(60), print("")
    typing.wait()
  }
end
anim.run()
anim.typewriter("Get ready")
anim.countdown(3)
```

A module lives inside one script. To share code between scripts, save it and `import` it (below).

## import: code from your saved scripts

**Save** a script in DSL Studio and any of your other scripts can use what it defines. If you saved this as `maths`:

```bdai norun
define sq(n) { return n * n }
cube = n ==> n * sq(n)
```

then another script can write:

```bdai norun
import maths                 # the whole script: maths.sq(4)
from maths import sq, cube   # just these names
import maths as m            # under another name: m.sq(3)
import "My maths" as mm      # a saved name with spaces
```

An imported script runs once per Run and sees only the built-ins, not the variables of the script that imports it.

**Your turn:** make a `BankAccount` interface with `deposit`, `withdraw` (refusing to go below 0 with `err(true, ...)`) and `balance` methods.
