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
