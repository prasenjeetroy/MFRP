---
title: Groups and modules
summary: Making your own kinds of object with group, and organising code with modules and import.
minutes: 12
---
# Groups and modules

## group: your own kind of object

A `group` is like a class in Python: it bundles **fields** (values) and **methods** (functions). `__constructor__` runs when you make one, and `self` is the object itself:

```bdai
group Dog {
  let name = ""
  let tricks = []
  define __constructor__(name) {
    self.name = name
  }
  define learn(trick) {
    self.tricks.send(trick)
  }
  define show() {
    print(t"{self.name} knows: {self.tricks}")
  }
}
rex = Dog("Rex")
rex.learn("sit")
rex.learn("roll over")
rex.show()
```

A short group fits on **one line**: members are separated by `;`, and `@name(...) ==> ...` is a method (`@constructor` is the constructor):

```bdai
group Counter --> let count = 0; @constructor(start) ==> self.count = start; @up() ==> self.count += 1; @value() ==> self.count
c = Counter(10)
c.up()
c.up()
print(c.value())
```

## module: a named box of code

```bdai
module geometry : start
  define area(w, h) { return w * h }
  define perimeter(w, h) { return 2 * (w + h) }
end
print(geometry.area(3, 4), geometry.perimeter(3, 4))
use geometry          # copy every member in
print(area(5, 5))
```

The code between `start` and `end` runs once, where the module is written. Whatever it defines (functions, `let` values, groups) is kept under the module's name, so names inside it don't clash with names outside, and `use` copies them all in when you want them without the prefix. An animation toolkit:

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
    -- blink text.char() after time(60)
    print("")
  }
end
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

**Your turn:** make a `BankAccount` group with `deposit`, `withdraw` (refusing to go below 0 with `err(true, ...)`) and `balance` methods.
