// Tests for the BDAI Script interpreter. Run with:  node --test tests/
import assert from "node:assert/strict";
import { test } from "node:test";

import { BdaiError, parse, runBdai } from "../static/js/bdai-script.js";

/** Run a program with a fake screen and a fake clock. */
async function run(source, options = {}) {
  const screen = [];
  const log = [];          // everything that happened, in order
  let clock = 0;
  let open = false;         // is the last screen line still open (after a blink)?
  const result = await runBdai(source, {
    print: (text) => { screen.push(text); log.push(text); open = false; },
    append: (text) => {
      log.push(text);
      if (text === "\n") open = false;
      else if (open) screen[screen.length - 1] += text;
      else { screen.push(text); open = true; }
    },
    clear: () => { screen.length = 0; log.push("<clear>"); open = false; },
    sleep: async (ms) => { clock += ms; log.push(`<wait ${ms}>`); },
    stopped: options.stopped || (() => false),
    maxSteps: options.maxSteps ?? 100_000,
    input: async () => (options.answers?.length ? options.answers.shift() : null),
  });
  return { screen, log, clock, result };
}

async function fails(source, pattern, line, type) {
  await assert.rejects(run(source), (err) => {
    assert.ok(err instanceof BdaiError, `expected a BdaiError, got ${err}`);
    assert.match(err.message, pattern);
    if (line !== undefined) assert.equal(err.line, line);
    if (type !== undefined) assert.equal(err.type, type);
    return true;
  });
}

const screenOf = async (source, options) => (await run(source, options)).screen;

test("the examples from the request work as written", async () => {
  const { log, clock } = await run(`
print("first")
-- after time(5000) clr_scrn
# Clears screen after 5000 milliseconds (5 seconds), and then does the next work
print("second")
-- delay time(20000)
# Delays for 20000 milliseconds (20 seconds), and then does the after lines
print("third")

group GroupName {
    define __constructor__(prm) {
    }
}

module module_name : start

# Write your code

end
`);
  assert.deepEqual(log, ["first", "<wait 5000>", "<clear>", "second", "<wait 20000>", "third"]);
  assert.equal(clock, 25000);
});

test("after runs any statement or block once the wait is over", async () => {
  const { log } = await run(`
-- after time(10) print("hi")
-- after time(20) {
  print("a")
  print("b")
}
-- after time(2 * 15) clr_scrn()
`);
  assert.deepEqual(log, ["<wait 10>", "hi", "<wait 20>", "a", "b", "<wait 30>", "<clear>"]);
});

test("timing errors are clear", async () => {
  await fails("-- soon time(5)", /after time\(ms\)/, 1);
  await fails("-- delay 500", /time\(milliseconds\)/, 1);
  await fails("-- after time(5)", /what to do after the wait/, 1);
  await fails("-- delay time(-1)", /negative/, 1);
  await fails("-- delay time(999999999)", /10 minutes/, 1);
  await fails('-- delay time("soon")', /must be a number/, 1);
});

test("a minus sign is still a minus sign in the middle of a line", async () => {
  const { screen } = await run("let x = 5 - -3\nprint(x, 10--2)");
  assert.deepEqual(screen, ["8 12"]);
});

test("groups work like classes", async () => {
  const { screen } = await run(`
group Counter {
    let count = 0
    let label = "clicks"
    define __constructor__(start) {
        self.count = start
    }
    define add(n) {
        self.count += n
        return self
    }
    define describe() {
        return str(self.count) + " " + self.label
    }
}
let c = Counter(5)
c.add(2).add(3)
print(c.describe())
let other = Counter(1)
print(other.count, c.count, type(c))
print(c)
`);
  assert.deepEqual(screen, ["10 clicks", "1 10 Counter", '<Counter count=10, label="clicks">']);
});

test("group mistakes are reported", async () => {
  await fails("group P {\n define __constructor__(a) { }\n}\nP()", /takes 1 value but got 0/, 4);
  await fails("group P { }\nP(1)", /no __constructor__/, 2);
  await fails("group P { }\nlet p = P()\nprint(p.x)", /P has no field or function 'x'/, 3);
  await fails("print(self)", /only works inside a group/, 1);
  await fails("group P {\n print(1)\n}", /Inside a group/, 2);
});

test("modules group code and can be used by name or with use", async () => {
  const { screen } = await run(`
let greeting = "Hello"
module shapes : start
    let unit = "cm"
    define area(w, h) {
        return w * h
    }
    define label(w, h) {
        return greeting + ": " + str(area(w, h)) + " " + unit
    }
end
print(shapes.area(2, 3))
print(shapes.label(4, 5))
use shapes
print(area(1, 7), unit)
shapes.unit = "m"
print(shapes.unit)
`);
  assert.deepEqual(screen, ["6", "Hello: 20 cm", "7 cm", "m"]);
});

test("module mistakes are reported", async () => {
  await fails("module m : start\nprint(1)", /needs an 'end' line/, 1);
  await fails("module m start\nend", /':' after the module name/, 1);
  await fails("end", /'end' without/, 1);
  await fails("module m : start\nend\nprint(m.nope)", /has no 'nope'/, 3);
  await fails("let x = 1\nuse x", /not a module/, 2);
});

test("clr_scrn clears the screen", async () => {
  const { screen } = await run('print("gone")\nclr_scrn\nprint("kept")');
  assert.deepEqual(screen, ["kept"]);
});

test("everyday language features", async () => {
  const { screen } = await run(`
# variables, maths and text
let name = "BDAI"
let n = 7
print("Hi " + name, n * 2, n / 2, n % 3, 2 ** 10, 0.1 + 0.2)
print(len(name), name.upper(), "a,b".split(","), "x" * 3)

# lists, loops and conditions
let total = 0
for i in range(1, 6) {
    if i == 3 {
        continue
    } elif i == 5 {
        break
    }
    total += i
}
print(total)
let items = [3, 1, 2]
items.push(0)
print(items.sort(), items[0], items[-1], 2 in items, len(items))
let i = 0
while true {
    i += 1
    if i >= 4 { break }
}
print(i, not true, true and none, false or "fallback")

# dicts and functions
let scores = {"ana": 3, bo: 5}
scores["cy"] = 1
print(scores.bo, scores["ana"], keys(scores), "cy" in scores)
define fact(k) {
    if k <= 1 { return 1 }
    return k * fact(k - 1)
}
let twice = define(f, x) { return f(f(x)) }
print(fact(10), twice(define(v) { return v + 3 }, 1))
print(round(3.14159, 2), int("42") + 1, abs(-2), max([4, 9, 2]), min(4, 1))
`);
  assert.deepEqual(screen, [
    "Hi BDAI 14 3.5 1 1024 0.3",
    '4 BDAI ["a", "b"] xxx',
    "7",
    "[0, 1, 2, 3] 0 3 true 4",
    "4 false none fallback",
    '5 3 ["ana", "bo", "cy"] true',
    "3628800 7",
    "3.14 43 2 9 1",
  ]);
});

test("runtime errors point at the line", async () => {
  await fails("let a = 1\nprint(b)", /Unknown name 'b'/, 2);
  await fails("print(1 / 0)", /Division by zero/, 1);
  await fails("let l = [1]\nprint(l[3])", /outside the list/, 2);
  await fails('print(1 + "a" - 1)', /must be a number/, 1);
  await fails("let x = 5\nx()", /not a function/, 2);
  await fails("define f(a) { return a }\nf(1, 2)", /takes 1 value but got 2/, 2);
  await fails("define f() { return f() }\nf()", /Too many nested/);
  await fails('print("open', /closing quote/, 1);
  await fails("if true {\nprint(1)", /missing its closing/);
  await fails("let = 3", /variable name/, 1);
  await fails("break", /only allowed inside a loop/, 1);
  await fails("x $ 1", /Unexpected character/, 1);
});

test("endless loops can be stopped, and have a step limit", async () => {
  let checks = 0;
  const { result } = await run("while true { }", { stopped: () => ++checks > 50 });
  assert.equal(result.stopped, true);
  await assert.rejects(run("while true { }", { maxSteps: 1000 }), /too many steps/);
});

test("scripts can't reach JavaScript objects", async () => {
  await fails('print("x".constructor)', /text has no 'constructor'/, 1);
  await fails("print([].__proto__)", /list has no '__proto__'/, 1);
  await fails("let d = {}\nprint(d.toString)", /dict has no 'toString'/, 2);
  await fails("print(print.fn)", /function has no 'fn'/, 1);
});

test("parse gives a tree without running anything", () => {
  const tree = parse("-- delay time(1)\nclr_scrn");
  assert.deepEqual(tree.map((n) => n.kind), ["delay", "clear"]);
});

test("define makes a function, also inside a group", async () => {
  assert.deepEqual(await screenOf(`define function(param1, param2) {
    return t"{param1}, {param2}"
}
print(function("Hello", "UFGHSJ-JHDJDJJ"))`), ["Hello, UFGHSJ-JHDJDJJ"]);
  assert.deepEqual(await screenOf("group Box {\n  let n = 2\n  define twice() { return self.n * 2 }\n}\nprint(Box().twice())"), ["4"]);
});

test("short functions with ==>", async () => {
  assert.deepEqual(await screenOf("sq = n ==> n * n\nadd = (a, b) ==> a + b\nseven = () ==> 7\nprint(sq(4), add(2, 3), seven())"), ["16 5 7"]);
  assert.deepEqual(await screenOf("f = (x) => x + 1\nprint(f(1), (2 + 3) * 2)"), ["2 10"]);
});

test("one-line if, chained", async () => {
  assert.deepEqual(await screenOf('x = 7\nprint("big" if x > 5 else "small")\nprint("a" if false else "b" if false else "c")'), ["big", "c"]);
  await fails("x = 1 if true", /Expected 'else'/, 1, "SyntaxError");
});

test("None, True and False", async () => {
  assert.deepEqual(await screenOf("print(None == none, True, False)"), ["true true false"]);
});

test("the operate example", async () => {
  const src = `operate = (a, b, op) ==> a + b if op == "+" else a - b if op == "-" else a * b if op == "*" else a / b
*{{if ZeroDivisionError print("Cannot divide by zero")}}* if op == "/" else a ** b
*{{if Error(a == 0 and b < 0) print("Invalid operation")}}* if op == "^" else None
print(operate(2, 3, "+"), operate(2, 3, "-"), operate(2, 3, "*"), operate(6, 3, "/"), operate(2, 3, "^"))
operate(1, 0, "/")
operate(0, -1, "^")
print(operate(1, 2, "?"))`;
  assert.deepEqual(await screenOf(src), ["5 -1 6 2 8", "Cannot divide by zero", "Invalid operation", "none"]);
});

test("catching errors inside *{{ }}*", async () => {
  const src = `num1 = ? "Enter a number: " input_type = float
num2 = ? "Enter another number: " input_type = float
print(num1 / num2) *{{if ZeroDivisionError print("Can't divide by zero")}}*`;
  assert.deepEqual(await screenOf(src, { answers: ["5", "0"] }),
    ["Enter a number: 5", "Enter another number: 0", "Can't divide by zero"]);
  assert.deepEqual((await screenOf(src, { answers: ["5", "2"] })).at(-1), "2.5");
  // only the named error is caught; more clauses can follow
  await fails('[1][5] *{{if ZeroDivisionError print("no")}}*', /outside the list/, 1, "IndexError");
  assert.deepEqual(await screenOf('[1][5] *{{if ZeroDivisionError print("z") if IndexError print("i")}}*'), ["i"]);
  // Error catches anything; err holds the message; the handler's value is the result
  assert.deepEqual(await screenOf("missing *{{if Error print(err)}}*"), ["Unknown name 'missing'"]);
  assert.deepEqual(await screenOf("x = 1 / 0 *{{if ZeroDivisionError 0}}*\nprint(x)"), ["0"]);
  // a line starting with *{{ carries on the one above
  assert.deepEqual(await screenOf('define g(x) {\n  return 10 / x\n  *{{if ZeroDivisionError print("zero")}}*\n}\nprint(g(0), g(5))'),
    ["zero", "none 2"]);
});

test("handlers only go inside *{{ }}*", async () => {
  await fails('print(1 / 0) if ZeroDivisionError print("no")', /goes inside \*\{\{ \}\}\*/, 1, "SyntaxError");
  await fails('1 *{{if ValueError("x") print(1)}}*', /Only Error/, 1);
  await fails("1 / 0 *{{if ZeroDivisionError}}*", /Say what to do/, 1);
});

test("Error(condition) and Error(value)", async () => {
  assert.deepEqual(await screenOf('a = 0\nb = -1\nr = a ** b *{{if Error(a == 0 and b < 0) print("Invalid operation")}}*'), ["Invalid operation"]);
  assert.deepEqual(await screenOf('x = 5 *{{if Error(false) print("no")}}*\nprint(x)'), ["5"]);
  assert.deepEqual(await screenOf('x = 2 + 2 *{{if Error(4) print("four")}}*'), ["four"]);
  // Error("text") catches a print that would show exactly that text
  const src = 'a = "Hello"\nb = ", Hi"\nprint(t"{a}, {b}") *{{if Error("Hello, , Hi") print("Double commas")}}*\nprint("after")';
  assert.deepEqual(await screenOf(src), ["Double commas", "after"]);
  assert.deepEqual(await screenOf('print("Hello, Hi") *{{if Error("Hello,, Hi") print("no")}}*'), ["Hello, Hi"]);
});

test("errors have Python-style types, and limits can't be caught", async () => {
  await fails("print(1 / 0)", /Division by zero/, 1, "ZeroDivisionError");
  await fails("0 ** -1", /negative power/, 1, "ZeroDivisionError");
  await fails("(-8) ** 0.5", /no real answer/, 1, "ValueError");
  await fails('d = {a: 1}\nd["b"]', /no key/, 2, "KeyError");
  await fails('"a" - 1', /must be a number/, 1, "TypeError");
  await fails('num("abc")', /Can't turn/, 1, "ValueError");
  await fails("[1].nope()", /has no 'nope'/, 1, "AttributeError");
  await fails('x = ? "q"', /no answer/, 1, "EOFError");
  await fails('define f(n) { return f(n + 1) }\nf(0) *{{if Error print("caught")}}*', /Too many nested/, undefined, "LimitError");
});

test("t-strings, input types and escapes", async () => {
  assert.deepEqual(await screenOf('n = "Bo"\nprint(t"Hi {n}! {2 + 3} {3.14159:.2f} [{42:>5}] [{\'ab\':^6}] {1234567:,} {{x}}")'),
    ["Hi Bo! 5 3.14 [   42] [  ab  ] 1,234,567 {x}"]);
  assert.deepEqual(await screenOf('print("\\"", t"\\"{1}\\"", "a\\\\b")'), ['" "1" a\\b']);
  assert.deepEqual(await screenOf('a = ? "Age: " input_type = int\nok = ? "Sure? " input_type = bool\nname = input("Name: ")\nprint(a + 1, ok, name)',
    { answers: ["12", "yes", "Bhavyam"] }), ["Age: 12", "Sure? yes", "Name: Bhavyam", "13 true Bhavyam"]);
  await assert.rejects(run('a = ? "Age: " input_type = int', { answers: ["twelve"] }), (e) => e.type === "ValueError");
  await fails('a = ? "x" input_type = list', /input_type can be/, 1, "SyntaxError");
});

test("insert takes the index first, as in Python", async () => {
  assert.deepEqual(await screenOf("l = [1, 2, 3]\nl.insert(1, 25)\nl.insert(0, 0)\nl.insert(-1, 9)\nprint(l)"), ["[0, 1, 25, 2, 9, 3]"]);
});

test("blink shows parts on one line, waits, clears and loops", async () => {
  const { log, clock, screen } = await run(`-- blink "." after time(1000/3), "." after time(1000/3), "." after time (1000/3), clr_scrn, loop() while times <= 10
print("done")`);
  const round = [".", "<wait 333.3333333333333>", ".", "<wait 333.3333333333333>", ".", "<wait 333.3333333333333>", "<clear>"];
  assert.deepEqual(log, [...Array(10).fill(round).flat(), "done"]);
  assert.equal(Math.round(clock), 10_000);
  assert.deepEqual(screen, ["done"]);
});

test("blink: times is the round number, and the line stays open until a print", async () => {
  const { screen } = await run('-- blink t"{times}", "-", loop() while times <= 3\nprint("next")');
  assert.deepEqual(screen, ["1-2-3-", "next"]);
  const once = await run('-- blink "a" after time(10), "b"\nprint("c")');
  assert.deepEqual(once.screen, ["ab", "c"]);
  assert.equal(once.clock, 10);
  // times belongs to the blink, not the rest of the script
  await fails('-- blink "x", loop() while times < 2\nprint(times)', /Unknown name 'times'/, 2, "NameError");
});

test("blink mistakes are explained", async () => {
  await fails("-- blink", /Say what to show/, 1, "SyntaxError");
  await fails('-- blink ".", loop()', /Expected 'while' after loop\(\)/, 1);
  await fails('-- blink loop() while true, "."', /only clr_scrn can come/, 1);
  await fails('-- blink "." after 300', /Expected time\(milliseconds\)/, 1);
  await fails("-- flash", /'blink \.\.\.'/, 1);
});

test("an endless blink can be stopped", async () => {
  let checks = 0;
  const { result } = await run('-- blink "." after time(1), clr_scrn, loop() while true', { stopped: () => ++checks > 30 });
  assert.equal(result.stopped, true);
});

test("blink: clr_scrn after loop() clears once, when the animation is over", async () => {
  const { log, screen } = await run('print("Loading")\n--blink "." after time(100), ".." after time(100), loop() while times <= 2, clr_scrn\nprint("Ready")');
  assert.deepEqual(log, ["Loading", ".", "<wait 100>", "..", "<wait 100>", ".", "<wait 100>", "..", "<wait 100>", "<clear>", "Ready"]);
  assert.deepEqual(screen, ["Ready"]);
  // a clr_scrn part before loop() still clears every round
  const each = await run('-- blink "." after time(1), clr_scrn, loop() while times <= 3, clr_scrn');
  assert.equal(each.log.filter((x) => x === "<clear>").length, 4);
});

test("fn is gone: define makes every function", async () => {
  assert.deepEqual(await screenOf("sq = define(n) {\n    return n * n\n}\nprint(sq(4))\nfn = (x) ==> x * 10\nprint(fn(2))"),
    ["16", "20"]);
  await fails("fn add(a, b) { return a + b }", /define instead of fn/, 1, "SyntaxError");
  await fails("let f = fn (x) { return x }", /define instead of fn/, 1, "SyntaxError");
  await fails("group P {\n    fn show() { }\n}", /define instead of fn/, 2, "SyntaxError");
  await fails("f = define(x) ==> x", /one-expression function/, 1, "SyntaxError");
});

// A fake "My scripts" for import.
const SAVED = {
  maths: "define sq(n) { return n * n }\ncube = n ==> n * sq(n)\n_secret = 1\ndefine bad(x) {\n    return x / 0\n}\nprint(\"maths loaded\")",
  "My Tools": "import maths\ndefine twice(n) { return 2 * maths.sq(n) }",
  a: "import b", b: "import a",
  broken: "define f( {",
  peek: "define f() { return secret_of_main }",
};
const importKey = (name) => name.trim().toLowerCase().replace(/[\s_-]+/g, "_");
async function runWithSaved(source) {
  const screen = [];
  await runBdai(source, {
    print: (text) => screen.push(text),
    clear: () => { screen.length = 0; },
    sleep: async () => {},
    stopped: () => false,
    importer: async (name) => {
      const saved = Object.keys(SAVED).find((k) => k === name) ?? Object.keys(SAVED).find((k) => importKey(k) === importKey(name));
      return saved === undefined ? null : { name: saved, source: SAVED[saved] };
    },
  });
  return screen;
}
async function importFails(source, pattern, line, type) {
  await assert.rejects(runWithSaved(source), (err) => {
    assert.ok(err instanceof BdaiError, `expected a BdaiError, got ${err}`);
    assert.match(err.message, pattern);
    if (line !== undefined) assert.equal(err.line, line);
    if (type !== undefined) assert.equal(err.type, type);
    return true;
  });
}

test("import brings in functions from saved scripts", async () => {
  assert.deepEqual(await runWithSaved("import maths\nprint(maths.sq(4), maths.cube(2))\nimport maths as m\nprint(m.sq(3))"),
    ["maths loaded", "16 8", "9"]);                         // a script runs only once
  assert.deepEqual(await runWithSaved("from maths import sq, cube\nprint(sq(5), cube(3))"), ["maths loaded", "25 27"]);
  assert.deepEqual(await runWithSaved("from maths import *\nprint(cube(2))\nprint(_secret) *{{if NameError print(\"private\")}}*"),
    ["maths loaded", "8", "private"]);
  assert.deepEqual(await runWithSaved("import my_tools\nprint(my_tools.twice(3))"), ["maths loaded", "18"]);
  assert.deepEqual(await runWithSaved("import \"My Tools\" as t\nprint(t.twice(2))"), ["maths loaded", "8"]);
  assert.deepEqual(await runWithSaved("from \"my-tools\" import twice\nprint(twice(1))"), ["maths loaded", "2"]);
  assert.deepEqual(await screenOf("import = 1\nfrom = 2\nas = 3\nprint(import + from + as)"), ["6"]);
});

test("import mistakes are clear", async () => {
  await importFails("let x = 1\nimport nope", /no saved script called "nope"/, 2, "ImportError");
  await importFails("from maths import sqr", /has no 'sqr'/, 1, "ImportError");
  await importFails("import a", /Import cycle: a -> b -> a/, 1, "ImportError");
  await importFails("import broken", /"broken" has a mistake on line 1/, 1, "ImportError");
  await importFails("import \"My Tools\"", /as tools/, 1, "SyntaxError");
  await fails("import maths", /only DSL Studio/, 1, "ImportError");
  await importFails("from maths import bad\n\nprint(bad(1))", /Division by zero \(in "maths", line 5\)/, 3, "ZeroDivisionError");
  await importFails("secret_of_main = 42\nfrom peek import f\nprint(f())", /secret_of_main/, 3, "NameError");
  assert.deepEqual(await runWithSaved("from maths import bad\nprint(bad(1)) *{{if ZeroDivisionError print(\"caught\")}}*"),
    ["maths loaded", "caught"]);
});
