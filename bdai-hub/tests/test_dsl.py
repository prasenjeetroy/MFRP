"""
tests/test_dsl.py -- Lexer, parser, interpreter and sandbox tests for BDAI Script.
"""

import glob
import os
import unittest

from bdai.dsl import EXAMPLES, run
from bdai.dsl.lexer import tokenize
from bdai.dsl.parser import parse


def output(source):
    """Run `source` and return its printed text lines (fails the test on error)."""
    result = run(source)
    if not result["ok"]:
        raise AssertionError(result["error"]["pretty"])
    return [o["text"] for o in result["output"] if o["type"] == "text"]


def error_of(source):
    result = run(source)
    assert not result["ok"], f"expected an error from: {source!r}"
    return result["error"]


class LexerTests(unittest.TestCase):
    def types(self, src):
        return [(t.type, t.value) for t in tokenize(src) if t.type not in ("NEWLINE", "EOF")]

    def test_basic_tokens(self):
        self.assertEqual(self.types('let x = 3.5 # comment'),
                         [("KEYWORD", "let"), ("IDENT", "x"), ("OP", "="), ("NUMBER", 3.5)])

    def test_longest_operator_wins(self):
        ops = [v for t, v in self.types("a |> b ** c => d += e") if t == "OP"]
        self.assertEqual(ops, ["|>", "**", "=>", "+="])

    def test_string_escapes(self):
        self.assertEqual(self.types(r'"a\nb"'), [("STRING", "a\nb")])

    def test_newlines_inside_brackets_are_ignored(self):
        newlines = [t for t in tokenize("f(1,\n2,\n3)\n") if t.type == "NEWLINE"]
        self.assertEqual(len(newlines), 1)

    def test_positions(self):
        tok = tokenize("let a = 1\n  let b = 2")[5]
        self.assertEqual((tok.value, tok.line, tok.col), ("let", 2, 3))


class ParserTests(unittest.TestCase):
    def test_precedence(self):
        self.assertEqual(output("print(1 + 2 * 3, (1 + 2) * 3, 2 ** 3 ** 2, 1 - 2 - 3, -2 ** 2)"),
                         ["7 9 512 -4 -4"])

    def test_pipe_desugars_to_call(self):
        prog = parse("x |> f(1)")
        call = prog.body[0].expr
        self.assertEqual(type(call).__name__, "Call")
        self.assertEqual(len(call.args), 2)

    def test_syntax_error_has_position(self):
        err = error_of("let x = (1 + 2\nprint(x)")
        self.assertEqual(err["kind"], "SyntaxError")
        self.assertIsNotNone(err["line"])

    def test_else_if_and_elif(self):
        src = """
fn grade(n) {
  if n >= 90 { return "A" } elif n >= 80 { return "B" } else if n >= 70 { return "C" } else { return "F" }
}
print(grade(95), grade(85), grade(75), grade(10))
"""
        self.assertEqual(output(src), ["A B C F"])


class InterpreterTests(unittest.TestCase):
    def test_closures(self):
        src = """
fn counter() {
  let n = 0
  return fn() { n += 1; return n }
}
let c = counter()
c()
c()
print(c())
"""
        self.assertEqual(output(src), ["3"])

    def test_recursion(self):
        self.assertEqual(output("fn f(n) { if n < 2 { return n }\n return f(n-1) + f(n-2) }\nprint(f(15))"),
                         ["610"])

    def test_higher_order_builtins(self):
        src = 'print(range(10) |> filter(fn(n) => n % 2 == 0) |> map(fn(n) => n * n) |> sum())'
        self.assertEqual(output(src), ["120"])

    def test_loops_break_continue(self):
        src = """
let out = []
for i in range(10) {
  if i == 2 { continue }
  if i == 5 { break }
  push(out, i)
}
let j = 0
while true { j += 1; if j >= 3 { break } }
print(out, j)
"""
        self.assertEqual(output(src), ["[0, 1, 3, 4] 3"])

    def test_dicts_and_members(self):
        self.assertEqual(output('let d = {a: 1, "b c": 2}\nd.z = 3\nprint(d.a + d["b c"] + d.z, keys(d))'),
                         ['6 ["a", "b c", "z"]'])

    def test_strings(self):
        self.assertEqual(output('print(upper("hi") + "!", format("{} + {}", 1, 2), split("a,b", ","))'),
                         ['HI! 1 + 2 ["a", "b"]'])

    def test_scoping_rules(self):
        err = error_of("fn f() { let a = 1\n let a = 2 }\nf()")
        self.assertIn("already declared", err["message"])

    def test_did_you_mean(self):
        err = error_of("let length = 3\nprint(lenght)")
        self.assertIn("length", err["message"])

    def test_runtime_errors(self):
        for src, fragment in (("print(1 / 0)", "zero"), ("print([1, 2][5])", "range"),
                              ('print(1 - "a")', "unsupported"), ("len(1, 2)", "argument")):
            with self.subTest(src=src):
                err = error_of(src)
                self.assertIn(fragment, err["message"].lower())


class SandboxTests(unittest.TestCase):
    def test_infinite_loop_is_stopped(self):
        result = run("while true { }", max_steps=50_000)
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"]["kind"], "LimitError")

    def test_runaway_recursion_is_stopped(self):
        err = error_of("fn f(n) { return f(n + 1) }\nf(0)")
        self.assertIn("recursion", err["message"].lower())

    def test_output_flood_is_stopped(self):
        err = error_of("for i in range(100000) { print(i) }")
        self.assertEqual(err["kind"], "LimitError")

    def test_memory_bomb_is_refused(self):
        err = error_of('let s = "x" * 100000000')
        self.assertIn("too large", err["message"].lower())

    def test_no_python_escape(self):
        # There is no attribute access to Python internals: members only work on dicts.
        err = error_of('print("".__class__)')
        self.assertTrue(err["message"])


def items(source):
    """Run `source` and return its output as compact tuples: ("text", ...), ("wait", ms), ("clear",)."""
    result = run(source)
    if not result["ok"]:
        raise AssertionError(result["error"]["pretty"])
    out = []
    for o in result["output"]:
        if o["type"] == "text":
            out.append(("text", o["text"]))
        elif o["type"] == "wait":
            out.append(("wait", o["ms"]))
        else:
            out.append((o["type"],))
    return out


class TimingTests(unittest.TestCase):
    def test_the_examples_as_written(self):
        src = """print("first")
-- after time(5000) clr_scrn
# Clears screen after 5000 milliseconds (5 seconds), and then does the next work
print("second")
-- delay time(20000)
# Delays for 20000 milliseconds (20 seconds), and then does the after lines
print("third")
"""
        self.assertEqual(items(src), [("text", "first"), ("wait", 5000), ("clear",), ("text", "second"),
                                      ("wait", 20000), ("text", "third")])

    def test_after_takes_a_statement_or_a_block(self):
        src = """let x = 1
-- after time(10) x += 1
-- after time(20) {
  let y = 10
  print(x + y)
}
print(x)"""
        self.assertEqual(items(src), [("wait", 10), ("wait", 20), ("text", "12"), ("text", "2")])

    def test_waits_inside_loops_and_functions(self):
        src = """fn beep(n) {
  -- delay time(n * 100)
  return n
}
for i in range(1, 4) {
  -- after time(5) if i == 3 { break }
  print(beep(i))
}"""
        self.assertEqual(items(src), [("wait", 5), ("wait", 100), ("text", "1"),
                                      ("wait", 5), ("wait", 200), ("text", "2"), ("wait", 5)])

    def test_clr_scrn_with_or_without_brackets(self):
        self.assertEqual(items("clr_scrn\nclr_scrn()\nif true { clr_scrn }"), [("clear",)] * 3)

    def test_waits_do_not_block_the_server_but_clock_counts_them(self):
        result = run("let t = clock()\n-- delay time(600000)\nprint(clock() - t >= 600000)")
        self.assertTrue(result["ok"])
        self.assertLess(result["ms"], 2000)
        self.assertEqual(result["output"][-1]["text"], "true")

    def test_timing_errors(self):
        cases = {
            "-- delay time(-1)": "can't be negative",
            "-- delay time(600001)": "10 minutes",
            '-- delay time("soon")': "number of milliseconds",
            "-- after time(100)": "say what to do",
            "-- delay 100": "expected time(milliseconds)",
            "-- wait time(5)": "after '--' write",
            "for i in range(7) { -- delay time(600000) }": "more than an hour",
        }
        for src, fragment in cases.items():
            with self.subTest(src=src):
                err = error_of(src)
                self.assertIn(fragment, err["message"].lower())
                self.assertEqual(err["line"], 1)

    def test_double_minus_is_still_subtraction_inside_expressions(self):
        self.assertEqual(output("print(5 --3)\nlet x = 2 --2\nprint(x)\nprint(max(1,\n--4))"), ["8", "4", "4"])


class GroupTests(unittest.TestCase):
    def test_constructor_fields_and_methods(self):
        src = """group Point {
  let x = 0
  let y = 0
  fn __constructor__(x, y) {
    self.x = x
    self.y = y
  }
  fn length() { return (self.x ** 2 + self.y ** 2) ** 0.5 }
  fn moved(dx) { return Point(self.x + dx, self.y) }
}
let p = Point(3, 4)
print(p.length(), p.moved(1).x, p.x)
p.y = 0
print(p.length(), p, type(p), type(Point))"""
        self.assertEqual(output(src), ["5 4 3", '3 <Point x=3, y=0> Point group'])

    def test_defaults_are_fresh_for_every_object(self):
        src = """group Bag {
  let items = []
  fn add(x) { push(self.items, x) }
}
let a = Bag()
let b = Bag()
a.add(1)
print(len(a.items), len(b.items))"""
        self.assertEqual(output(src), ["1 0"])

    def test_the_example_shape(self):
        src = """group GroupName {
    fn __constructor__(prm) {
        self.prm = prm
    }
}
print(GroupName(7).prm)"""
        self.assertEqual(output(src), ["7"])

    def test_group_errors(self):
        cases = {
            "group G { }\nG(1)": "no __constructor__",
            "group G { fn __constructor__(a) { } }\nG()": "takes 1 arguments",
            "group G { let a = 1 }\nprint(G().b)": "has no field 'b'",
            "group G { print(1) }": "inside a group",
            "group G { let a = 1\nlet a = 2 }": "already has a member",
        }
        for src, fragment in cases.items():
            with self.subTest(src=src):
                self.assertIn(fragment, error_of(src)["message"].lower())


class ModuleTests(unittest.TestCase):
    def test_members_assignment_and_use(self):
        src = """module tools : start
  let factor = 2
  fn scale(n) { return n * factor }
end
print(tools.scale(5), tools.factor, tools)
tools.factor = 10
print(tools.scale(5))
use tools
print(scale(1), factor)"""
        self.assertEqual(output(src), ["10 2 <module tools>", "50", "10 10"])

    def test_the_example_shape(self):
        src = "module module_name : start\n# Write your code\nlet hi = \"hello\"\nend\nprint(module_name.hi)"
        self.assertEqual(output(src), ["hello"])

    def test_module_errors(self):
        cases = {
            "module m : start\nlet a = 1": "needs an 'end' line",
            "module m : begin\nend": "expected 'start'",
            "let x = 1\nuse x": "not a module",
            "use nothing": "undefined module",
            "module m : start\nreturn 1\nend": "directly inside a module",
            "module m : start\nend\nprint(m.zzz)": "has no field",
        }
        for src, fragment in cases.items():
            with self.subTest(src=src):
                self.assertIn(fragment, error_of(src)["message"].lower())


class ContextualKeywordTests(unittest.TestCase):
    def test_new_words_still_work_as_names(self):
        src = """let start = 1
let end = 2
let group = 3
let module = {a: 4}
let use = 5
let after = 6
let delay = 7
let time = 8
print(start + end + group + module.a + use + after + delay + time)
group = group + 1
print(group)"""
        self.assertEqual(output(src), ["36", "4"])


class MLBuiltinTests(unittest.TestCase):
    def test_train_and_evaluate(self):
        src = """
let parts = dataset("iris") |> shuffle(1) |> split(0.7)
let m = train("knn", parts[0], {k: 5, scale: true})
let r = evaluate(m, parts[1])
assert(r.accuracy > 0.85, "knn should learn iris")
print(predict(m, {sepal_length: 5.0, sepal_width: 3.5, petal_length: 1.4, petal_width: 0.2}))
"""
        self.assertEqual(output(src)[-1], "setosa")

    def test_dataset_access(self):
        src = 'let d = dataset("iris")\nprint(len(d), len(d.features), d[0].target, len(d["petal_length"]))'
        self.assertEqual(output(src), ["150 4 setosa 150"])

    def test_example_files_run(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        files = sorted(glob.glob(os.path.join(root, "examples", "*.bdai")))
        self.assertTrue(files)
        for path in files:
            with self.subTest(file=os.path.basename(path)), open(path, encoding="utf-8") as f:
                result = run(f.read(), max_seconds=60)
                self.assertTrue(result["ok"], result.get("error"))

    def test_every_example_runs(self):
        for name, example in EXAMPLES.items():
            with self.subTest(example=name):
                result = run(example["source"])
                self.assertTrue(result["ok"], result.get("error"))


if __name__ == "__main__":
    unittest.main()
