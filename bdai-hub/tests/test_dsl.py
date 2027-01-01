"""
tests/test_dsl.py -- Lexer, parser, interpreter and sandbox tests for BDAI Script.
"""

import glob
import math
import os
import unittest

from bdai.dsl import EXAMPLES, Interpreter, run
from bdai.dsl.lexer import tokenize
from bdai.dsl.parser import parse
from bdai.dsl.lint import check as lint_check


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

    def test_elif_is_the_only_spelling(self):
        src = """
define grade(n) {
  if n >= 90 { return "A" } elif n >= 80 { return "B" } elif n >= 70 { return "C" } else { return "F" }
}
print(grade(95), grade(85), grade(75), grade(10))
"""
        self.assertEqual(output(src), ["A B C F"])
        err = error_of('if 1 { print(1) } else if 2 { print(2) }')
        self.assertEqual((err["kind"], err["message"]), ("SyntaxError", "Write 'elif', not 'else if' (one spelling only)"))


class InterpreterTests(unittest.TestCase):
    def test_closures(self):
        src = """
define counter() {
  let n = 0
  return define() { n += 1; return n }
}
let c = counter()
c()
c()
print(c())
"""
        self.assertEqual(output(src), ["3"])

    def test_recursion(self):
        self.assertEqual(output("define f(n) { if n < 2 { return n }\n return f(n-1) + f(n-2) }\nprint(f(15))"),
                         ["610"])

    def test_higher_order_builtins(self):
        src = 'print(range(10) |> filter((n) ==> n % 2 == 0) |> map((n) ==> n * n) |> sum())'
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
                         ['6 [a, "b c", z]'])

    def test_strings(self):
        self.assertEqual(output('print(upper("hi") + "!", format("{} + {}", 1, 2), split("a,b", ","))'),
                         ['HI! 1 + 2 ["a", "b"]'])

    def test_scoping_rules(self):
        err = error_of("define f() { let a = 1\n let a = 2 }\nf()")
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
        err = error_of("define f(n) { return f(n + 1) }\nf(0)")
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
        src = """define beep(n) {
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
        src = """interface Point {
  let x = 0
  let y = 0
  @cstr(x, y) {
    self.x = x
    self.y = y
  }
  @length() { return (self.x ** 2 + self.y ** 2) ** 0.5 }
  @moved(dx) { return Point(self.x + dx, self.y) }
}
let p = Point(3, 4)
print(p.length(), p.moved(1).x, p.x)
p.y = 0
print(p.length(), p, type(p), type(Point))"""
        self.assertEqual(output(src), ["5 4 3", '3 <Point x=3, y=0> Point interface'])

    def test_defaults_are_fresh_for_every_object(self):
        src = """interface Bag {
  let items = []
  @add(x) { push(self.items, x) }
}
let a = Bag()
let b = Bag()
a.add(1)
print(len(a.items), len(b.items))"""
        self.assertEqual(output(src), ["1 0"])

    def test_the_example_shape(self):
        src = """interface GroupName {
    @cstr(prm) {
        self.prm = prm
    }
}
print(GroupName(7).prm)"""
        self.assertEqual(output(src), ["7"])

    def test_group_errors(self):
        cases = {
            "interface G { }\nG(1)": "has no fields, so write g()",
            "interface G { @cstr(a) { } }\nG()": "takes 1 arguments",
            "interface G { let a = 1 }\nprint(G().b)": "has no field 'b'",
            "interface G { print(1) }": "inside an interface",
            "interface G { let a = 1\nlet a = 2 }": "already has a member",
        }
        for src, fragment in cases.items():
            with self.subTest(src=src):
                self.assertIn(fragment, error_of(src)["message"].lower())


class ModuleTests(unittest.TestCase):
    def test_members_assignment_and_use(self):
        src = """module tools : start
  let factor = 2
  define scale(n) { return n * factor }
end
tools.run()
print(tools.scale(5), tools.factor, tools)
tools.factor = 10
print(tools.scale(5))
use tools
print(scale(1), factor)"""
        self.assertEqual(output(src), ["10 2 <module tools>", "50", "10 10"])

    def test_the_example_shape(self):
        src = "module module_name : start\n# Write your code\nlet hi = \"hello\"\nend\nmodule_name.run()\nprint(module_name.hi)"
        self.assertEqual(output(src), ["hello"])

    def test_module_errors(self):
        cases = {
            "module m : start\nlet a = 1": "needs an 'end' line",
            "module m : begin\nend": "expected 'start'",
            "let x = 1\nuse x": "not a module",
            "use nothing": "undefined module",
            "module m : start\nreturn 1\nend\nm.run()": "directly inside a module",
            "module m : start\nend\nm.run()\nprint(m.zzz)": "has no field",
            "module m : start\nlet a = 1\nend\nprint(m.a)": "hasn't run yet: call m.run() first",
            "module m : start\nlet a = 1\nend\nuse m": "hasn't run yet",
            "module m : start\ndefine run() { return 1 }\nend\nm.run()": "can't define 'run'",
        }
        for src, fragment in cases.items():
            with self.subTest(src=src):
                self.assertIn(fragment, error_of(src)["message"].lower())


class ModuleRunTests(unittest.TestCase):
    def test_runs_only_on_run(self):
        src = 'module t : start\n  print("t runs")\n  define twice(n) { return n * 2 }\nend\nprint("before")\nt.run()\nprint(t.twice(4))'
        self.assertEqual(output(src), ["before", "t runs", "8"])
        self.assertEqual(output('module t : start\n  print("t runs")\nend'), [])          # never run

    def test_run_gives_the_module_and_starts_afresh(self):
        src = "module t : start\n  let n = 0\n  define twice(x) { return x * 2 }\nend\nprint(t.run().twice(5))\nt.n = 9\nt.run()\nprint(t.n)"
        self.assertEqual(output(src), ["10", "0"])


class LongStringAndCommentTests(unittest.TestCase):
    def test_long_strings(self):
        self.assertEqual(output("s = \'\'\'one\ntwo\'\'\'\nprint(s)"), ["one\ntwo"])
        self.assertEqual(output('print("""She said "hi", it\'s fine""")'), ['She said "hi", it\'s fine'])
        self.assertEqual(output('n = "A"\nprint(t"""Hi {n},\nbye""")'), ["Hi A,\nbye"])
        self.assertEqual(output("print(len(\'\'), len(\"\"))"), ["0 0"])
        self.assertIn("long string has no end", error_of("s = \'\'\'open\nprint(1)")["message"])
        self.assertEqual(error_of("print(\'\'\'a\nb\'\'\')\nbad here")["line"], 3)

    def test_at_comments(self):
        self.assertEqual(output("x = 1 /# note #/ + 2\nprint(x)"), ["3"])
        self.assertEqual(output("/# many\n  lines\n#/\nprint(3)"), ["3"])
        self.assertEqual(output("/#print(1)#/ print(2)"), ["2"])
        self.assertEqual(output("x = 8 / 2 /# half #/\nprint(x)"), ["4"])
        self.assertEqual(output('print("/# kept #/")'), ["/# kept #/"])
        self.assertIn("close /# with #/", error_of("/# open\nprint(1)")["message"])
        for old in ("x = 1 @# note #@ + 2", "x = 1 &# old #& + 1"):
            self.assertIn("written /# ... #/ now", error_of(old)["message"])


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
                result = run(example["source"], example.get("stdin"))
                self.assertTrue(result["ok"], result.get("error"))



def run_with(source, stdin):
    from bdai.dsl import run as _run
    return _run(source, stdin)


class VariableTests(unittest.TestCase):
    def test_plain_assignment_declares(self):
        self.assertEqual(output('variable = "my variable"\nprint(variable)'), ["my variable"])

    def test_assignment_changes_the_outer_variable(self):
        self.assertEqual(output("x = 1\ndefine bump() { x = x + 1 }\nbump()\nbump()\nprint(x)"), ["3"])

    def test_new_variable_in_a_block_outlives_the_block(self):
        self.assertEqual(output("if true { found = 5 }\nprint(found)"), ["5"])
        self.assertEqual(output("for i in range(3) { last = i }\nprint(last)"), ["2"])

    def test_let_still_stays_in_its_block(self):
        self.assertIn("Undefined variable", error_of("if true { let inner = 1 }\nprint(inner)")["message"])

    def test_new_variable_in_a_function_is_local(self):
        self.assertIn("Undefined variable", error_of("define f() { local = 1 }\nf()\nprint(local)")["message"])

    def test_assignment_can_shadow_a_builtin(self):
        self.assertEqual(output("count = 0\ncount += 2\nprint(count)"), ["2"])

    def test_const(self):
        self.assertEqual(output("const var = 3\nprint(var * 2)"), ["6"])
        for change in ("var = 4", "var += 1", "let var = 5", "const var = 6"):
            err = error_of(f"const var = 3\n{change}")
            self.assertIn("constant", err["message"])
            self.assertEqual(err["line"], 2)

    def test_const_is_still_a_normal_name_elsewhere(self):
        self.assertEqual(output("const = 7\nprint(const)"), ["7"])


class TemplateStringTests(unittest.TestCase):
    def test_values_are_filled_in(self):
        self.assertEqual(output('name = "Ada"\nprint(t"Hi {name}, 2 + 3 = {2 + 3}!")'),
                         ["Hi Ada, 2 + 3 = 5!"])

    def test_format_specs_and_braces(self):
        self.assertEqual(output('x = 3.14159\nprint(t"{x:.2f}|{7:>3}|{{x}}|{[1, 2][-1]}|{true}")'),
                         ["3.14|  7|{x}|2|true"])

    def test_errors_point_at_the_string(self):
        self.assertIn("In t-string {1 +}", error_of('print(t"{1 +}")')["message"])
        self.assertIn("Empty {}", error_of('print(t"{}")')["message"])
        self.assertIn("Missing '}'", error_of('print(t"{x")')["message"])

    def test_t_alone_is_still_a_name(self):
        self.assertEqual(output("t = 4\nprint(t * 2)"), ["8"])


class InputTests(unittest.TestCase):
    def test_answers_come_in_order_and_are_echoed(self):
        r = run_with('n = ? "Enter a number: " input_type = int\n'
                     'name = ? "Name: "\nprint(t"{name} entered {n * 2}")', "21\nBhavyam")
        self.assertTrue(r["ok"], r["error"])
        self.assertEqual([o["text"] for o in r["output"]],
                         ["Enter a number: 21", "Name: Bhavyam", "Bhavyam entered 42"])

    def test_input_types(self):
        r = run_with("print(? input_type = float, ? input_type = bool, ? input_type = number,"
                     " ? input_type = number, ?)", "2.5\nyes\n7\n7.5\nplain")
        self.assertEqual(r["output"][-1]["text"], "2.5 true 7 7.5 plain")

    def test_bad_answer(self):
        r = run_with('n = ? "Age: " input_type = int', "twelve")
        self.assertIn("Expected a whole number", r["error"]["message"])

    def test_no_answer_left(self):
        self.assertIn("no answer is left", error_of('x = ? "Name: "')["message"])

    def test_console_asks_when_out_of_answers(self):
        # DSL Studio's console: out of answers, the script stops and says what it asks.
        src = 'age = ? "Age: " input_type = int\nprint(age + 1)\nname = ? "Name: "\nprint(name, random(0, 100))'
        seed = {}
        def ask(answers):
            interp = Interpreter()
            interp.ask = True
            r = interp.run(src, answers, seed.get("n"))
            seed.setdefault("n", r["seed"])          # DSL Studio passes the first run's seed back
            return r
        r = ask([])
        self.assertTrue(r["ok"])
        self.assertEqual((r["input"], r["output"]), ({"prompt": "Age: "}, []))
        r = ask(["12"])
        self.assertEqual(r["input"], {"prompt": "Name: "})
        self.assertEqual(r["output"], [{"type": "text", "text": "Age: 12", "answer": "12"},
                                       {"type": "text", "text": "13"}])
        first = ask(["12", "Bo"])
        self.assertIsNone(first["input"])
        self.assertTrue(first["ok"], first["error"])
        self.assertEqual(first["output"][:2], r["output"])          # the replay prints the same
        self.assertEqual(first["output"], ask(["12", "Bo"])["output"])   # random() too
        self.assertEqual(ask([""])["output"][0]["text"], "Age: ")     # an empty answer is still an answer
        self.assertIn("Expected a whole number", ask(["twelve"])["error"]["message"])

    def test_error_condition_before_a_value_explains_why(self):
        # Not a question: Error(...) is checked first, so `total` has no value yet.
        err = error_of('total = 10 / 4 *{{if Error(total > 3) print("Too big")}}*')
        self.assertEqual(err["kind"], "NameError")
        self.assertIn("checked before the expression runs", err["message"])

    def test_checks_on_a_question_look_at_the_answer_and_ask_again(self):
        src = ('name = ? "Name: " *{{if Error(len(name) < 2) print("Too short")}}*\n'
               'age = ? "Age: " input_type = int *{{if ValueError print("Enter an integer")\n'
               '                                   if Error(age < 1) print(t"No: {err}")}}*\n'
               'print(t"{name} {age}")')
        r = run_with(src, "B\nBo\nx\n0\n12")
        self.assertTrue(r["ok"], r["error"])
        self.assertEqual([o["text"] for o in r["output"]],
                         ["Name: B", "Too short", "Name: Bo", "Age: x", "Enter an integer",
                          "Age: 0", "No: Error(...) condition was true", "Age: 12", "Bo 12"])
        # let, const and Error(value) work the same way
        r = run_with('let a = ? "A: " *{{if Error("") print("empty")}}*\n'
                     'const b = ? "B: " *{{if Error(b == a) print("same")}}*\nprint(a, b)', "\nx\nx\ny")
        self.assertEqual([o["text"] for o in r["output"]],
                         ["A: ", "empty", "A: x", "B: x", "same", "B: y", "x y"])
        # out of answers is an error, not an endless loop
        r = run_with('n = ? "N: " *{{if Error print("again")}}*', "")
        self.assertIn("no answer is left", r["error"]["message"])
        # DSL Studio: a rejected answer asks again in the console
        interp = Interpreter()
        interp.ask = True
        r = interp.run('n = ? "N: " *{{if Error(len(n) < 2) print("Too short")}}*', ["B"])
        self.assertEqual((r["input"], [o["text"] for o in r["output"]]),
                         ({"prompt": "N: "}, ["N: B", "Too short"]))

    def test_asking_again_in_a_loop_checks_the_answer(self):
        src = ('name = ? "Name: "\nwhile len(name) < 2 {\n  print("Too short")\n  name = ? "Name: "\n}\n'
               'age = null\nwhile age == null {\n'
               '  age = ? "Age: " input_type = int *{{if ValueError print("Enter an integer")}}*\n}\n'
               'print(t"{name} {age}")')
        r = run_with(src, "B\nBo\nx\n12")
        self.assertTrue(r["ok"], r["error"])
        self.assertEqual([o["text"] for o in r["output"]],
                         ["Name: B", "Too short", "Name: Bo", "Age: x", "Enter an integer", "Age: 12", "Bo 12"])

    def test_elif_between_checks(self):
        src = ('age = ? "Age: " input_type = int *{{if ValueError print("Enter an integer") '
               'elif Error(age < 1 or age >= 120) print("Enter age between 1 and 120")}}*\nprint(age)')
        r = run_with(src, "x\n0\n130\n25")
        self.assertTrue(r["ok"], r["error"])
        self.assertEqual([o["text"] for o in r["output"]],
                         ["Age: x", "Enter an integer", "Age: 0", "Enter age between 1 and 120",
                          "Age: 130", "Enter age between 1 and 120", "Age: 25", "25"])
        r = run_with('x = 1 / 0 *{{if ZeroDivisionError print("zero")\n    elif Error print("other")}}*', "")
        self.assertEqual([o["text"] for o in r["output"]], ["zero"])          # the first match runs
        self.assertIn("'elif' comes after", error_of('x = 1 / 0 *{{elif Error print("a")}}*')["message"])

    def test_terminate_stops_the_script_instead_of_asking_again(self):
        src = ('age = ? "Age: " input_type = int *{{if ValueError print("Enter an integer")\n'
               '    if Error(age < 0) print("Negative, stopping") -> terminate}}*\nprint(t"Age {age}")')
        r = run_with(src, "x\n-3\n5")
        self.assertTrue(r["ok"], r["error"])                    # stopped on purpose, not an error
        self.assertEqual(r["terminated"], {"line": 2})
        self.assertEqual([o["text"] for o in r["output"]],
                         ["Age: x", "Enter an integer", "Age: -3", "Negative, stopping"])
        self.assertIsNone(run_with(src, "7")["terminated"])

    def test_terminate_works_on_any_check_and_without_a_handler(self):
        r = run_with('x = 10 / 0 *{{if ZeroDivisionError print(t"Oops: {err}") -> terminate}}*\n'
                     'print("never")', "")
        self.assertEqual(([o["text"] for o in r["output"]], r["terminated"]), (["Oops: Division by zero"], {"line": 1}))
        r = run_with('define f() {\n  return 1 / 0 *{{if Error -> terminate}}*\n}\nprint("a")\nf()\nprint("b")', "")
        self.assertEqual(([o["text"] for o in r["output"]], r["ok"]), (["a"], True))
        self.assertIn("After -> write terminate", error_of('x = 1 *{{if Error(true) print("a") -> stop}}*')["message"])

    def test_asking_is_not_an_error_a_handler_can_catch(self):
        interp = Interpreter()
        interp.ask = True
        r = interp.run('x = ? "Name: " *{{if Error print("caught")}}*\nprint("after")', [])
        self.assertEqual((r["input"], r["output"]), ({"prompt": "Name: "}, []))

    def test_unknown_input_type(self):
        self.assertIn("input_type can be", error_of("x = ? input_type = date")["message"])


class ListMethodTests(unittest.TestCase):
    def test_join(self):
        self.assertEqual(output('l = ["A", "B", "C", "D", "E", "F", "G"]\nprint(l.join())\nprint(l.join("-"))\n'
                                'print(l.join("-", 5))\nprint(l.join(" ", 2))\nprint([1, 2].join(", "), [].join("-") == "")'),
                         ["ABCDEFG", "A-B-C-D-E-F-G", "ABCDE-FG", "AB CD EF G", "1, 2 true"])
        key = output('k = (rletter() * 20).join("-", 5)\nprint(k, len(k), len(set(k.split("-").join())))')[0].split()
        self.assertEqual(key[1:], ["23", "20"])
        self.assertIn("ValueError", error_of('["a"].join("-", 0)')["pretty"])
        self.assertIn("TypeError", error_of('["a"].join(5)')["pretty"])

    def test_send_delete_insert(self):
        self.assertEqual(output('l = [1, "Hi", 2]\nl.send("Ho")\nl.delete("Hi")\nl.insert(1, 25)\nprint(l)'),
                         ['[1, 25, 2, "Ho"]'])

    def test_a_dot_line_carries_on_and_three_dashes_end_it(self):
        self.assertEqual(output("l = [1, 2]\nl.send(3) # add\n.insert(0, 0)\n---\nprint(l)"),
                         ["[0, 1, 2, 3]"])
        self.assertIn("Nothing before '.'", error_of("l = [1]\nl.send(2)\n---\n.send(3)")["message"])

    def test_python_methods(self):
        self.assertEqual(output("l = [3, 1, 2, 1]\nprint(l.count(1), l.index(2), l.pop(), l.copy().sort(), l)\n"
                                "l.send(9).reverse()\nprint(l)\nl.extend([4]).delete(9)\nprint(l, l.length)"),
                         ["2 2 1 [1, 2, 3] [3, 1, 2]", "[9, 2, 1, 3]", "[2, 1, 3, 4] 4"])

    def test_changing_methods_give_back_the_same_list(self):
        self.assertEqual(output("a = [1]\nb = a.send(2)\nb.send(3)\nprint(a)"), ["[1, 2, 3]"])

    def test_slices_and_negative_indexes(self):
        self.assertEqual(output('l = [0, 1, 2, 3, 4]\nprint(l[1:3], l[:2], l[3:], l[::2], l[::-1], l[-1], "hello"[1:4])'),
                         ["[1, 2] [0, 1] [3, 4] [0, 2, 4] [4, 3, 2, 1, 0] 4 ell"])

    def test_comprehension(self):
        self.assertEqual(output("print([x * x for x in range(6) if x % 2 == 0], [c for c in \"ab\"])"),
                         ['[0, 4, 16] ["a", "b"]'])

    def test_helpful_errors(self):
        self.assertIn("is not in the list", error_of("[1].delete(5)")["message"])
        self.assertIn("has no method 'sned'. Did you mean 'send'?", error_of("[1].sned(5)")["message"])


class SetTests(unittest.TestCase):
    def test_literal_removes_duplicates(self):
        self.assertEqual(output('s = {1, 2, 2, "a", true}\nprint(s, len(s), 2 in s, type(s), {})'),
                         ['{1, 2, "a", true} 4 true set {}'])

    def test_operators(self):
        self.assertEqual(output("a = {1, 2, 3}\nb = {3, 4}\nprint(a + b, a ! b, a - b, {1} <= a, a < a, a <= a, a > {1})"),
                         ["{1, 2, 3, 4} {3} {1, 2} true false true true"])

    def test_methods(self):
        self.assertEqual(output("s = {1}\ns.send(2)\n.send(2)\n.delete(1)\nprint(s, set([3, 3]), set(), sort({3, 1, 2}))"),
                         ["{2} {3} set() [1, 2, 3]"])
        self.assertIn("no order", error_of("s = {1}\nprint(s[0])")["message"])
        self.assertIn("can hold", error_of("s = {[1]}")["message"])

    def test_bang_needs_sets(self):
        self.assertIn("For 'not'", error_of("print([1] ! [1])")["message"])


class DictMethodTests(unittest.TestCase):
    def test_methods(self):
        self.assertEqual(output('d = {a: 1}\nd.update({b: 2})\nprint(d.keys(), d.values(), d.items(), d.get("z", 0), '
                                'd.pop(nq a), d, dict([["k", 1]]))'),
                         ['[a, b] [1, 2] [(a, 1), (b, 2)] 0 1 {b: 2} {"k": 1}'])

    def test_a_key_wins_over_a_method(self):
        self.assertEqual(output("d = {keys: 5}\nprint(d.keys)"), ["5"])


class MatrixTests(unittest.TestCase):
    SRC = "my_matrix(3 * 3) = row1: [1, 2, 3] row2: [4, 5, 6] row3: [7, 8, 9]\n"

    def test_declaration_and_printing(self):
        self.assertEqual(output(self.SRC + "print(my_matrix)\nprint(my_matrix.shape, my_matrix[1][2], type(my_matrix))"),
                         ["[[1, 2, 3],\n [4, 5, 6],\n [7, 8, 9]]", "[3, 3] 6 matrix"])

    def test_rows_on_separate_lines(self):
        self.assertEqual(output("m(2 * 2) =\n  row1: [1, 2]\n  row2: [3, 4]\nprint(m.T.tolist())"),
                         ["[[1, 3], [2, 4]]"])

    def test_maths(self):
        self.assertEqual(output("a(2 * 2) = row1: [1, 2] row2: [3, 4]\n"
                                "print((a @ a).tolist(), (a + a).tolist(), (a * 2).tolist(), a @ [1, 1], "
                                "a.det(), (a @ a.inverse()).tolist(), a.trace(), a.sum(), a.col(0))"),
                         ["[[7, 10], [15, 22]] [[2, 4], [6, 8]] [[2, 4], [6, 8]] [3, 7] -2 [[1, 0], [0, 1]] 5 10 [1, 3]"])

    def test_changing_a_cell(self):
        self.assertEqual(output("m = identity(2)\nm[0][1] = 5\nm[1] = [7, 8]\nprint(m.tolist())"),
                         ["[[1, 5], [7, 8]]"])

    def test_size_is_checked(self):
        self.assertIn("needs 3 rows", error_of("m(3 * 2) = row1: [1, 2] row2: [3, 4]")["message"])
        self.assertIn("row2 has 3 values", error_of("m(2 * 2) = row1: [1, 2] row2: [3, 4, 5]")["message"])
        self.assertIn("Expected row2", error_of("m(2 * 2) = row1: [1, 2] row3: [3, 4]")["message"])
        self.assertIn("rows * columns", error_of("m(4) = row1: [1, 2]")["message"])
        self.assertIn("shapes must match", error_of("print(identity(2) + identity(3))")["message"])
        self.assertIn("only numbers", error_of('m(1 * 1) = row1: ["a"]')["message"])

    def test_a_call_is_still_a_call(self):
        self.assertEqual(output("define f(x) { return x }\nprint(f(2 * 3))"), ["6"])


class PythonBuiltinTests(unittest.TestCase):
    def test_conversions(self):
        self.assertEqual(output('print(float("2.5"), list("ab"), list({1, 2}), sort([3, 1], null, true), reverse([1, 2]))'),
                         ['2.5 ["a", "b"] [1, 2] [3, 1] [2, 1]'])

    def test_more(self):
        self.assertEqual(output('print(any([0, 1]), all([1, 0]), chr(65), ord("A"), divmod(17, 5), bin(5), hex(255), '
                                'isinstance([], "list"), "-".join(["a", "b"]), "hi".upper(), "  x ".strip(), "7".zfill(3))'),
                         ['true false A 65 [3, 2] 0b101 0xff true a-b HI x 007'])

    def test_help_lists_methods(self):
        from bdai.dsl.builtins import catalog
        names = {c["name"] for c in catalog()}
        self.assertTrue({"list.send", "set.union", "matrix.det", "text.upper", "sort", "reverse"} <= names)
        self.assertFalse({"input", "sorted", "reversed", "list.append", "set.add"} & names)


class UserExampleTests(unittest.TestCase):
    def test_the_example_from_the_request(self):
        src = '''
variable = "my variable"
const var = 3
my_list = [1, 2, 3, 4, 5, true, false, 6.5, "Hello", "Hi", "BDAIScript", 97, "Coding is fun!!!"]
my_set = {1, 2, 3, 4, 5, 6}
my_list.send("Ho-ho-ho!") # adds value "Ho-ho-ho" at the end
my_list.delete("Hi") # Removes "Hi"
.insert(3, 25)
---
my_matrix(3 * 3) = row1: [1, 2, 3] row2: [4, 5, 6] row3: [7, 8, 9]
my_input = ? "Enter a number: " input_type = int
print(t"You entered {my_input}")
print(my_list[3], my_list[-1], len(my_set), my_matrix[2][0])
'''
        r = run_with(src, "42")
        self.assertTrue(r["ok"], r["error"])
        self.assertEqual([o["text"] for o in r["output"]],
                         ["Enter a number: 42", "You entered 42", "25 Ho-ho-ho! 6 7"])


def timeline(src):
    """What a run shows, in order: text, +ms for a wait, | for a clear."""
    r = run(src)
    if not r["ok"]:
        raise AssertionError(r["error"]["pretty"])
    return [o["text"] if o["type"] == "text" else f"+{o['ms']:g}" if o["type"] == "wait" else "|"
            for o in r["output"]]


class GroupAtMethodTests(unittest.TestCase):
    def test_cstr_and_at_methods(self):
        src = ("interface Point {\n  x = 0\n  y = 0\n  @cstr(x, y) {\n    self.x = x\n    self.y = y\n  }\n"
               "  @dist() ==> sqrt(self.x ** 2 + self.y ** 2)\n}\nprint(Point(3, 4).dist())")
        self.assertEqual(output(src), ["5"])
        for spelling in ("@cstr(n)", "@constructor(n)", "@__cstr__(n)"):
            self.assertEqual(output(f"interface C {{ {spelling} {{ self.n = n }} }}\nprint(C(2).n)"), ["2"], spelling)

    def test_default_cstr_fills_the_fields(self):
        src = ('interface Point {\n  x = 0\n  y = 0\n  @show() ==> print(t"({self.x}, {self.y})")\n}\n'
               'Point(3, 4).show()\nPoint(y = 4).show()\nPoint().show()\nPoint(1).show()')
        self.assertEqual(output(src), ["(3, 4)", "(0, 4)", "(0, 0)", "(1, 0)"])
        self.assertEqual(output("interface Q --> a = 1; b = 2; @sum() ==> self.a + self.b\nprint(Q(10).sum(), Q(b = 5).sum())"),
                         ["12 6"])
        self.assertEqual(output("interface L { items = [] }\na = L()\na.items.send(1)\nprint(L().items)"), ["[]"])

    def test_default_cstr_mistakes(self):
        self.assertIn("P(x) takes at most 1 value, got 2", error_of("interface P { x = 0 }\nP(1, 2)")["message"])
        self.assertIn("no field called 'z'", error_of("interface P { x = 0 }\nP(z = 1)")["message"])
        self.assertIn("got 2 (x given by name)", error_of("interface P { x = 0 }\nP(1, x = 2)")["message"])

    def test_group_is_now_interface(self):
        self.assertEqual(output("interface P { x = 0 }\nprint(P(2).x, type(P), P)"), ["2 interface <interface P>"])
        self.assertIn("interface P { ... }", error_of("group P { x = 0 }")["message"])
        self.assertIn("interface Q { ... }", error_of("group Q --> x = 0")["message"])
        self.assertEqual(output("group = 5\nprint(group)"), ["5"])                  # just a name now

    def test_a_default_can_come_before_a_plain_parameter(self):
        src = ('define greet(greeting = "Hi", name) {\n  print(t"{greeting}, {name}")\n}\n'
               'greet("Hello", "Asha")\ngreet(name = "Ravi")\ngreet(greeting = "Hey", name = "Mo")')
        self.assertEqual(output(src), ["Hello, Asha", "Hi, Ravi", "Hey, Mo"])
        self.assertEqual(output('define greet(greeting = "Hi", name) { print(greeting, name) }\ngreet("Asha")'),
                         ["Hi Asha"])                       # the one without a default is filled first
        self.assertEqual(output("interface P {\n  @cstr(x = 0, y) { self.x = x; self.y = y }\n}\n"
                                "print(P(y = 5).x, P(1, 2).y)"), ["0 2"])
        self.assertEqual(output("f = (a = 1, b) ==> a + b\nprint(f(b = 2), f(5, 5), f(2))"), ["3 10 3"])

    def test_plain_values_fill_the_parameters_without_defaults_first(self):
        src = ("define fntn(a, b = 2, c) {\n  print(a, b, c)\n}\n"
               "fntn(3, 2)\nfntn(2, b = 3, 5)\nfntn(1, 2, 3)\nfntn(c = 9, 1)")
        self.assertEqual(output(src), ["3 2 2", "2 3 5", "1 2 3", "1 2 9"])
        src = "define f(a, b = 2, c = 4, d) { print(a, b, c, d) }\nf(1, 2)\nf(1, 2, 3)\nf(1, 2, 3, 4)"
        self.assertEqual(output(src), ["1 2 4 2", "1 2 4 3", "1 2 3 4"])   # spare values: earliest defaults
        self.assertIn("(missing: c)", error_of("define f(a, b = 2, c) { }\nf(1)")["message"])
        self.assertIn("got 4", error_of("define f(a, b = 2, c) { }\nf(1, 2, 3, 4)")["message"])
        self.assertEqual(output("define box(w, h = w * 2) { print(w, h) }\nbox(3)\nbox(h = 1, 5)"), ["3 6", "5 1"])
        self.assertEqual(output("interface P { x = 0\n y = 0 }\np = P(y = 4, 3)\nprint(p.x, p.y)"), ["3 4"])
        self.assertEqual(output("print(random(second = 6, 1) <= 6)"), ["true"])

    def test_old_spellings_say_what_to_write(self):
        self.assertIn("@show(...)", error_of("interface A {\n  define show() { print(1) }\n}")["message"])
        self.assertIn("@cstr(...)", error_of("interface A {\n  define __constructor__(x) { }\n}")["message"])
        self.assertIn("__cstr__", error_of("interface A { @__constructor__(x) { } }")["message"])
        self.assertEqual(output("interface D { x = 1 }\nprint(D(3).x)"), ["3"])     # the default __cstr__
        self.assertEqual(output("define twice(n) { return n * 2 }\nprint(twice(4))"), ["8"])   # define stays outside groups


class ArrowAssignTests(unittest.TestCase):
    def test_a_one_line_arrow_can_set_something(self):
        self.assertEqual(output("f = d ==> d.id = 1\nd = {id: undefined}\nprint(f(d), d)"), ["undefined {id: 1}"])
        self.assertEqual(output("f = d ==> {\n  d.id = 5\n}\nd = {id: undefined}\nf(d)\nprint(d)"), ["{id: 5}"])


class OneLineArrowTests(unittest.TestCase):
    def test_bar_separates_the_statements_and_return_is_optional(self):
        self.assertEqual(output("f = x ==> x + 1; print(f(2))"), ["3"])          # ; ends the line's statement
        self.assertEqual(output('f = x ==> print("Hi") | return x + 1\nprint(f(2))'), ["Hi", "3"])
        self.assertEqual(output("fn = () ==> null\nprint(fn())\ng = () ==> return 5\nprint(g())"), ["null", "5"])
        self.assertEqual(output('f = x ==> return x | print("never")\nprint(f(3))'), ["3"])   # return stops
        self.assertEqual(output("f = (a, b) ==> print(a) | print(b)\nf(1, 2)"), ["1", "2"])

    def test_several_statements_need_return_for_a_value(self):
        self.assertIn('print("Hi") | return x + 1', error_of('f = x ==> print("Hi") | x + 1')["message"])
        self.assertIn('return', error_of('fn = () ==> print("Hi") | null')["message"])
        self.assertIn("after |", error_of("f = () ==> 1 |")["message"])
        self.assertIn("use |", error_of("interface G --> @a() ==> print(1); print(2)")["message"])

    def test_no_return_is_undefined(self):
        self.assertEqual(output("define h() { print(1) }\nprint(h())\ndefine e() { return }\nprint(e())"),
                         ["1", "undefined", "undefined"])

    def test_returned_gives_only_what_comes_back(self):
        src = 'define g(n) {\n  print("working")\n  -- delay time(500)\n  return n * 2\n}\nv = returned g(4)\nprint(v, returned g(1) + 1)'
        r = run(src)
        self.assertEqual([o.get("text") for o in r["output"]], ["8 3"])           # nothing printed, no wait
        self.assertEqual(output("define h() { print(1) }\nprint(returned h())"), ["undefined"])
        self.assertEqual(output("returned = 5\nprint(returned)"), ["5"])          # still a name otherwise
        self.assertIn("before a function call", error_of("print(returned 5)")["message"])


class ExtendTests(unittest.TestCase):
    USER = ('interface User {\n  let name = ""\n  @greet() ==> print(t"Hi, {self.name}")\n  @role() ==> "user"\n}\n'
            'interface Admin(User) {\n  let level = 1\n  @role() ==> "admin"\n'
            '  @greet() {\n    super.greet()\n    print(t"{self.role()} {self.level}")\n  }\n}\n')

    def test_an_interface_can_extend_another(self):
        src = self.USER + ('a = Admin("Asha", 3)\na.greet()\n'
                           'print(type(a), isinstance(a, "User"), isinstance(User("B"), "Admin"), a)\n'
                           'define check(u: User) { print("ok", u.role()) }\ncheck(a)')
        self.assertEqual(output(src), ["Hi, Asha", "admin 3", 'Admin true false <Admin name="Asha", level=3>',
                                       "ok admin"])
        self.assertEqual(output("interface U {\n  @cstr(name) ==> self.name = name\n}\n"
                                "interface V(U) {\n  @cstr(name, n) {\n    super.cstr(name)\n    self.n = n\n  }\n}\n"
                                "v = V(\"R\", 2)\nprint(v.name, v.n)"), ["R 2"])
        self.assertEqual(output("interface P { let x = 0 }\ninterface Q(P) { let y = 0 }\n"
                                "interface R(Q) { @sum() ==> self.x + self.y }\nprint(R(2, 3).sum())"), ["5"])
        self.assertEqual(output("interface U { let a = 1 }\ninterface V(U) { let a = 5 }\nprint(V().a)"), ["5"])
        self.assertEqual(output('interface User {}; interface Admin(User) {}\nprint(type(Admin()))'), ["Admin"])
        self.assertEqual(output('interface U --> @hi() ==> print("hi")\ninterface V(U) --> @bye() ==> print("bye")\n'
                                'v = V()\nv.hi()\nv.bye()'), ["hi", "bye"])
        self.assertEqual(lint_check(self.USER), [])

    def test_mistakes(self):
        self.assertIn("Nope is nothing by that name", error_of("interface A(Nope) { }")["message"])
        self.assertIn("x is a number", error_of("x = 1\ninterface A(x) { }")["message"])
        self.assertIn("extends one other", error_of("interface A(B, C) { }")["message"])
        self.assertIn("can't extend itself", error_of("interface A(A) { }")["message"])

    def test_escaped_braces(self):
        self.assertEqual(output('x = 1\nprint(t"a \\{x\\} {x} {{y}}")'), ["a {x} 1 {y}"])
        self.assertEqual(output('print("a \\{b\\}")'), ["a {b}"])


class ShortHandlerTests(unittest.TestCase):
    def test_short_handlers(self):
        self.assertEqual(output('x = 0; print(1/x) or*{ZeroDivisionError --> print("zero"), ValueError --> print("v")}*'),
                         ["zero"])
        self.assertEqual(output('y = int("abc") *{ValueError --> 0}*\nprint(y)'), ["0"])
        self.assertEqual(output('x = 0\nprint(1/"a") *{\n  ZeroDivisionError --> print("zero")\n'
                                '  Error --> print(t"other: {err}")\n}*'), ["other: " + error_of('print(1/"a")')["message"]])
        self.assertEqual(output('print(1/0) *{ValueError --> print("v")}*, *{ZeroDivisionError --> print("z")}*'), ["z"])
        self.assertEqual(output('print(1/0)\n  *{ZeroDivisionError --> print("next line")}*'), ["next line"])
        self.assertEqual(output('print(1/0) *{ZeroDivisionError --> terminate}*\nprint("never")'), [])
        self.assertEqual(output('x = -1\nprint(x) *{Error(x < 0) --> print("negative")}*'), ["negative"])
        self.assertEqual(output('print(1/0) *{{if ZeroDivisionError print("old")}}*'), ["old"])   # the long form stays

    def test_and_handles_every_error_or_the_first(self):
        clauses = '{ZeroDivisionError --> print("zero"), TypeError --> print("type")}*'
        self.assertEqual(output('x = 0; print(1/"a", 1/x) or*' + clauses), ["type"])
        self.assertEqual(output('x = 0; print(1/"a", 1/x) *' + clauses), ["type"])
        self.assertEqual(output('x = 0; print(1/"a", 1/x) and*' + clauses), ["type", "zero"])
        self.assertEqual(output('x = 0; y = (1/"a") + (1/x) and*{Error --> 9}*\nprint(y)'), ["9"])
        self.assertEqual(output('print(2 + 3) and*{Error --> print("x")}*'), ["5"])      # nothing failed: it runs
        self.assertEqual(error_of('print(1/"a", 1/0) and*{TypeError --> 1}*')["kind"], "ZeroDivisionError")

    def test_return_types(self):
        self.assertEqual(output("define half(n { if FunctionReturnError 0 }) --> int {\n  return n / 2\n}\n"
                                "print(half(4), half(3))"), ["2 0"])
        self.assertEqual(output('define greet(name { FunctionReturnError --> "nobody" }) --> str {\n'
                                '  if name { return "Hi " + name }\n}\nprint(greet("Asha"), greet(""))'), ["Hi Asha nobody"])
        e = error_of("define half(n) --> int {\n  return n / 2\n}\nprint(half(3))")
        self.assertEqual((e["kind"], e["message"]),
                         ("FunctionReturnError", "half() should give back an int, but it gave a number (1.5)"))
        self.assertEqual(output('define f() --> undefined { print("x") }\nf()'), ["x"])
        self.assertIn("should give back null, but it gave undefined", error_of("define f() --> null { }\nf()")["message"])
        self.assertEqual(output("interface P {\n  let n = 1\n  @get() --> int ==> self.n\n}\nprint(P().get())"), ["1"])
        self.assertIn("catches FunctionReturnError", error_of("define f(x { if ValueError 0 }) --> int { }")["message"])
        self.assertIn("needs the kind of value", error_of("define f(x { if FunctionReturnError 0 }) { }")["message"])

    def test_mistakes(self):
        self.assertIn("is not an error type", error_of("print(1/0) *{Zerro --> 1}*")["message"])
        self.assertIn("Expected '-->'", error_of("print(1/0) *{ZeroDivisionError 1}*")["message"])
        self.assertIn("Say what to do", error_of("print(1/0) *{ZeroDivisionError -->}*")["message"])
        self.assertIn("Missing }*", error_of("print(1/0) *{ZeroDivisionError --> 1")["message"])


class LoopBlockTests(unittest.TestCase):
    def test_loopbl_runs_a_block_that_many_times(self):
        self.assertEqual(output('loopbl(3) {\n  print("hi")\n}'), ["hi"] * 3)
        self.assertEqual(output("n = 0\nloopbl(4) ==> n += 5 | print(n)"), ["5", "10", "15", "20"])
        self.assertEqual(output("n = 0\nloopbl(10) {\n  if n == 2 { break }\n  n = n + 1\n}\nprint(n)"), ["2"])
        self.assertEqual(output("loopbl(0) ==> print(1)\nloopbl(2.0) ==> print(2)"), ["2", "2"])
        self.assertEqual(output('loopbl(2) ==> loopbl(2) ==> print("x")'), ["x"] * 4)

    def test_blcntr_counts_the_times(self):
        self.assertEqual(output('loopbl(3) ==> print(t"Lap {blcntr} of 3")'), ["Lap 1 of 3", "Lap 2 of 3", "Lap 3 of 3"])
        self.assertEqual(output("loopbl(2) {\n  row = blcntr\n  loopbl(2) ==> print(row, blcntr)\n}"),
                         ["1 1", "1 2", "2 1", "2 2"])
        self.assertEqual(output("loopbl(3) {\n  blcntr = 10\n  print(blcntr)\n}"), ["10"] * 3)   # the count goes on
        self.assertIn("Undefined variable 'blcntr'", error_of("loopbl(2) ==> print(1)\nprint(blcntr)")["message"])
        self.assertEqual(lint_check("loopbl(2) ==> print(blcntr)"), [])

    def test_mistakes(self):
        self.assertIn("whole number of times", error_of("loopbl(-1) ==> print(1)")["message"])
        self.assertIn("whole number of times", error_of('loopbl("3") { }')["message"])
        self.assertIn("how many times", error_of("loopbl() { }")["message"])
        self.assertIn("Expected { or ==>", error_of("loopbl(3)")["message"])


class StoreTests(unittest.TestCase):
    def runs(self, src, n, saved=None):
        """Run src n times, each run starting from what the last one stored."""
        interp, outs = Interpreter(), []
        if saved:
            interp.saved = saved
        for _ in range(n):
            interp.output = []
            r = interp.run(src)
            self.assertTrue(r["ok"], r["error"])
            outs.append([o["text"] for o in r["output"]])
        return outs, r["store"]

    def test_the_first_set_happens_once_the_rest_every_run(self):
        outs, store = self.runs("store {\n  data = [1, 2, 3]\n  data.send(len(data) + 1)\n}\nprint(data)", 3)
        self.assertEqual(outs, [["[1, 2, 3, 4]"], ["[1, 2, 3, 4, 5]"], ["[1, 2, 3, 4, 5, 6]"]])
        self.assertEqual(store, {"page": {"data": [1, 2, 3, 4, 5, 6]}, "forever": {}})
        outs, _ = self.runs("store { n = 0 }\nn += 1\nprint(n)", 3)     # changed after the block: kept too
        self.assertEqual(outs, [["1"], ["2"], ["3"]])
        outs, _ = self.runs("store {\n  n = 0\n  n = n + 10\n}\nprint(n)", 2)   # only the first n = is skipped
        self.assertEqual(outs, [["10"], ["20"]])

    def test_forever_values_and_objects(self):
        src = ('interface Pet {\n  let name = ""\n  let fed = 0\n}\n'
               'store -> {\n  pet = Pet("Rex")\n  seen = {1, 2}\n  info = {a: (1, 2), "b": 2.5.1f}\n}\n'
               'pet.fed += 1\nprint(pet.name, pet.fed, type(pet), seen, info)')
        outs, store = self.runs(src, 2)
        self.assertEqual(outs[1], ['Rex 2 Pet {1, 2} {a: (1, 2), "b": 2.5}'])
        self.assertEqual(set(store["forever"]), {"pet", "seen", "info"})
        self.assertEqual(store["page"], {})
        self.assertIn("no interface Gone", error_of_store("store -> { x = 1 }", "Gone"))

    def test_remove_and_reset(self):
        src = "store { n = 0 }\nn += 1\nprint(n)\nif n == 2 {\n  reset()\n  print(\"reset\")\n}\nprint(\"after\")"
        outs, store = self.runs(src, 3)
        self.assertEqual(outs, [["1", "after"], ["2", "reset", "after"], ["1", "after"]])
        outs, store = self.runs("store {\n  a = 1\n  b = 2\n}\nremove a", 1)
        self.assertEqual(store["page"], {"b": 2})
        outs, store = self.runs("store { a = 1 }\nremove", 1)
        self.assertEqual(store["page"], {})
        self.assertEqual(output("remove = 5\nprint(remove)"), ["5"])     # still a name you can use

    def test_what_cant_be_stored(self):
        self.assertIn("a function can't be stored", error_of("store { f = x ==> x }")["message"])
        self.assertIn("holds itself", error_of("store {\n  a = [1]\n  a.send(a)\n}")["message"])
        self.assertEqual(error_of("store { f = x ==> x }")["kind"], "StoreError")

    def test_once_blocks(self):
        src = ('once Intro {\n  print("Welcome!")\n}\n'
               'once Setup -> ==> print("set up") | print("for good")\n'
               'for k in range(3) {\n  once InLoop ==> print("loop start")\n}\n'
               'print("main", Intro, Setup)')
        outs, store = self.runs(src, 2)
        self.assertEqual(outs, [["Welcome!", "set up", "for good", "loop start", "main true true"], ["main true true"]])
        self.assertEqual(store, {"page": {"Intro": True, "InLoop": True}, "forever": {"Setup": True}})
        outs, _ = self.runs('once A ==> print("again")\nremove A', 2)          # removed: it runs again
        self.assertEqual(outs, [["again"], ["again"]])
        outs, _ = self.runs('once A ==> print("again")\nA = false', 2)         # a variable: false runs it again
        self.assertEqual(outs, [["again"], ["again"]])
        self.assertIn("Give the once block a name", error_of("once { print(1) }")["message"])
        self.assertIn("after ==>", error_of("once A ==>")["message"])
        self.assertEqual(output("once = 3\nprint(once)"), ["3"])
        self.assertEqual(lint_check("once Intro { print(1) }\nprint(Intro)"), [])

    def test_stored_lists_what_is_stored(self):
        src = ('store { data = [1] }\nstore -> { visits = 0 }\nonce Intro ==> print("hi")\n'
               'print(stored())\nprint(stored("page"), stored("forever"))\nremove data\nprint(stored())')
        outs, _ = self.runs(src, 1)
        self.assertEqual(outs[0], ["hi", '{data: "page", Intro: "page", visits: "forever"}',
                                   '["data", "Intro"] ["visits"]', '{Intro: "page", visits: "forever"}'])
        self.assertEqual(output("print(stored())"), ["{}"])
        self.assertIn('"page" or "forever"', error_of('stored("disk")')["message"])

    def test_waiting_for_an_answer_keeps_nothing_yet(self):
        interp = Interpreter()
        interp.ask = True
        r = interp.run('store { n = 0 }\nn += 1\nname = ? "Name: "\nprint(n)', [])
        self.assertIsNone(r["store"])                 # it runs again with the answer
        r = interp.run('store { n = 0 }\nn += 1\nname = ? "Name: "\nprint(n)', ["Asha"])
        self.assertEqual(r["store"]["page"], {"n": 1})


def error_of_store(src, interface):
    interp = Interpreter()
    interp.saved = {"page": {}, "forever": {"x": {"$": "object", "interface": interface, "fields": {}}}}
    return interp.run(src)["error"]["message"]


class GroupBarTests(unittest.TestCase):
    def test_double_bar_groups_under_one_if(self):
        src = ('greet = string ==> print("Hello") || print("Hi") if string else print("String is empty")\n'
               'greet("Asha")\ngreet("")')
        self.assertEqual(output(src), ["Hello", "Hi", "String is empty"])
        src = ('greet = string ==> print("Hello") | print("Hi") if string else print("String is empty")\n'
               'greet("")')                                    # | : Hello always, the if covers only Hi
        self.assertEqual(output(src), ["Hello", "String is empty"])
        self.assertEqual(output('print("a") || print("b") if false else print("c") || print("d")'), ["c", "d"])
        self.assertEqual(output("x = 1 || 2\nprint(x)"), ["2"])            # a group's value: the last one's

    def test_mistakes(self):
        self.assertIn("after ||", error_of("f = () ==> 1 ||")["message"])
        self.assertIn("separate it with |", error_of("f = s ==> print(1) || return 2")["message"])
        self.assertIn("return", error_of("f = x ==> print(1) | 5 if x else 6")["message"])


class MethodChainTests(unittest.TestCase):
    def test_a_method_giving_nothing_hands_on_the_object(self):
        src = ("interface P {\n  n = 0\n  @up() { self.n += 1 }\n  @get() ==> self.n\n  @show() { print(self.n) }\n}\n"
               "p = P()\np.up()\n.up()\n.show()\n---\nq = P()\nq.up().show()\nx = p.up()\nprint(x, p.up().get())")
        self.assertEqual(output(src), ["2", "1", "undefined 4"])

    def test_other_chains_are_unchanged(self):
        self.assertEqual(output('print("ab".upper().lower())'), ["ab"])
        self.assertEqual(output("l = [3, 1]\nl.sort()\n.send(5)\nprint(l)"), ["[1, 3, 5]"])


class TemplateErrorPlaceTests(unittest.TestCase):
    def test_an_error_inside_braces_points_at_its_line(self):
        err = error_of('x = 1\nprint(t"a {y} b")')
        self.assertEqual((err["kind"], err["line"], err["col"]), ("NameError", 2, 11))
        err = error_of('x = 1\ns = t"""one\ntwo {x + nope}"""')
        self.assertEqual((err["line"], err["col"]), (3, 10))
        err = error_of('interface P { x = 0 }\np = P()\nprint(t"{p.missing}")')
        self.assertEqual(err["line"], 3)


class FromModuleTests(unittest.TestCase):
    TOOLS = ("module tools : start\n  factor = 10\n  define scale(n) { return n * factor }\n"
             "  define twice(n) { return n * 2 }\n  define half(n) { return n / 2 }\nend\n")

    def test_some_members_without_the_module_name(self):
        self.assertEqual(output(self.TOOLS + "tools.run()\nfrom tools --> scale, twice\nprint(scale(3), twice(4))"),
                         ["30 8"])
        message = error_of(self.TOOLS + "tools.run()\nfrom tools --> scale, twice\nprint(tools.half(4))")["message"]
        self.assertIn("from tools --> scale, twice, self", message)
        self.assertEqual(error_of(self.TOOLS + "tools.run()\nfrom tools --> scale\nprint(half(4))")["kind"], "NameError")

    def test_self_keeps_the_module(self):
        src = self.TOOLS + "tools.run()\nfrom tools --> scale, twice, self\nprint(scale(3), twice(4), tools.half(4), tools.factor)"
        self.assertEqual(output(src), ["30 8 2 10"])
        src = self.TOOLS + "tools.run()\nfrom tools --> factor\nprint(factor)\nfrom tools --> half, self\nprint(half(9), tools.twice(1))"
        self.assertEqual(output(src), ["10", "4.5 2"])          # a later from can still reach it

    def test_mistakes(self):
        self.assertIn("call tools.run() first", error_of(self.TOOLS + "from tools --> scale")["message"])
        err = error_of(self.TOOLS + "tools.run()\nfrom tools --> scael")
        self.assertEqual((err["kind"], "scale" in err["message"]), ("ImportError", True))
        self.assertIn("at least one member", error_of(self.TOOLS + "tools.run()\nfrom tools --> self")["message"])
        self.assertIn("commas", error_of(self.TOOLS + "tools.run()\nfrom tools --> scale twice")["message"])
        self.assertIn("not a module", error_of("x = 3\nfrom x --> a")["message"])


class SelfStrTests(unittest.TestCase):
    def test_the_name_as_a_string(self):
        self.assertEqual(output('hello = self_str # "hello"\nprint(hello, type(hello))'), ["hello string"])
        self.assertEqual(output("const GREETING = self_str\nlet colour = self_str()\nprint(GREETING, colour)"),
                         ["GREETING colour"])
        src = "interface Book {\n  title = self_str\n  @cstr() { self.kind = self_str }\n}\nb = Book()\nprint(b.title, b.kind)"
        self.assertEqual(output(src), ["title kind"])
        self.assertEqual(output('d = {colour: self_str, "size": self_str, n: 1}\nd["shape"] = self_str\nprint(d)'),
                         ['{colour: "colour", "size": "size", n: 1, "shape": "shape"}'])
        self.assertIn("not a name", error_of("d = {}\nd[1] = self_str")["message"])


class IndentTests(unittest.TestCase):
    def test_the_example_from_the_request(self):
        r = run("my_dict = {a: 10, b: 2, c: 3}\nprint(my_dict.indent(2))\nprint(my_dict, type(my_dict.indent(2)), my_dict.indent(2).a)")
        self.assertEqual([o["text"] for o in r["output"]], ["{\n  a: 10,\n  b: 2,\n  c: 3\n}", "{a: 10, b: 2, c: 3} dict 10"])

    def test_nested_json_and_mistakes(self):
        self.assertEqual(output('print({info: {age: 9}, tags: [{x: 1}], nums: [1, 2], e: {}}.indent(1))'),
                         ["{\n info: {\n  age: 9\n },\n tags: [\n  {\n   x: 1\n  }\n ],\n nums: [1, 2],\n e: {}\n}"])
        self.assertEqual(output('j = JSON {"a": [1]}\nprint(j.indent(2), type(j.indent()))'),
                         ['{\n  "a": [\n    1\n  ]\n} json'])
        self.assertIn("0 to 10", error_of("print({a: 1}.indent(11))")["message"])
        self.assertEqual(output("d = {indent: 5}\nprint(d.indent)"), ["5"])          # a key comes first

    def test_functions_and_groups_as_values(self):
        src = """tools = {
  scale: 10,
  method: define(n) {
    return n * this.scale
  },
  "cls": interface Point {
    x = 0
    @show() { print("Point at", self.x) }
  },
}
print(tools.method(3))
tools["cls"]().show()
print(tools.indent(2))"""
        self.assertEqual(output(src), ["30", "Point at 0",
                                       '{\n  scale: 10,\n  method: <function method(n)>,\n  "cls": <interface Point>\n}'])


class LooseAndStrictEqualityTests(unittest.TestCase):
    def test_the_examples_from_the_request(self):
        src = 'cmp1 = 3 == "3"\ncmp2 = 3 === "3"\ncmp3 = "" == 0\ncmp4 = "" === 0\nprint(cmp1, cmp2, cmp3, cmp4)'
        self.assertEqual(output(src), ["true false true false"])

    def test_javascript_rules(self):
        self.assertEqual(output('print(3 != "3", 3 !== "3", 3 === 3.0, true == 1, true === 1, "0" == false)'),
                         ["false true true true false true"])
        self.assertEqual(output('print(null == undefined, null === undefined, null == 0, null == false, NaN == NaN, NaN !== NaN)'),
                         ["true false false false false true"])
        self.assertEqual(output('print("abc" == 0, " 3 " == 3, "1e3" == 1000, "1_000" == 1000, "Infinity" == inf)'),
                         ["false true true false true"])
        self.assertEqual(output('print([1, 2] == [1, 2], [1] === [1], {a: 1} == {a: 1}, "a" === "a", [1] == 1)'),
                         ["true true true true false"])                 # contents, not "the same object"

    def test_shown_in_inline(self):
        self.assertEqual([o["text"] for o in run("inline a === b\ninline a !== b")["output"]], ["a ≡ b", "a ≢ b"])


class FixedDecimalTests(unittest.TestCase):
    def test_how_many_decimals_to_show(self):
        self.assertEqual(output("float_num = 3.14159\nprint(float_num.2f, float_num.0f, float_num.6f, float_num.1f)"),
                         ["3.14 3 3.141590 3.1"])
        self.assertEqual(output("x = 5\nprint(x.2f, (x / 3).3f, (2 * pi).4f, 10.0f, 10.2f, 3.14159.2f)"),
                         ["5.00 1.667 6.2832 10 10.00 3.14"])
        self.assertEqual(output('print(n"pi".2f, -1.5.2f, -0.001.2f, inf.2f, NaN.2f, .5 + 0.2)'),
                         ["3.14 -1.50 0.00 inf NaN 0.7"])

    def test_halves_round_up(self):
        self.assertEqual(output("print(2.5.0f, 3.5.0f, -2.5.0f, 1.005.2f, 2.675.2f)"), ["3 4 -3 1.01 2.68"])

    def test_zero_decimals_is_still_a_float(self):
        self.assertEqual(output("x = 2.6\ny = x.0f\nprint(y, y + 0.4, type(y), [y], {a: y}, t\"{y}\")"),
                         ["3 3 number [3] {a: 3} 3"])
        self.assertEqual(output("y = 2.6.0f\nprint(y * 1, y.2f, y.2f.0f)"), ["2.6 2.60 3"])

    def test_mistakes(self):
        self.assertIn("at most 6 decimals", error_of("print((1/3).7f)")["message"])
        self.assertIn("this is a string", error_of('print("a".2f)')["message"])
        self.assertEqual(error_of("print(true.2f)")["kind"], "TypeError")

    def test_in_inline(self):
        texts = lambda src: [o["text"] for o in run(src)["output"]]
        self.assertEqual(texts("x = 2.5\ninline x.2f\ninline x.2f =\ninline @{x.2f}\ninline (1/3).2f ="),
                         ["x", "x = 2.50", "2.50", "1/3 = 0.33"])


class AnimateTests(unittest.TestCase):
    def test_delay_and_after_hold_the_script(self):
        self.assertEqual(timeline('-- delay time(2000)\nprint("Hi")'), ["+2000", "Hi"])
        self.assertEqual(timeline('-- after time(2000) print("Hi")\nprint("next")'), ["+2000", "Hi", "next"])

    def test_a_chain_plays_while_the_script_goes_on(self):
        src = ('-- after time(10) print("Hi"), after time(2000) clr_scrn, after time(2000), print("\\"Hello\\""), '
               'loop() while times <= 2\nprint("main goes on")\n-- delay time(3000)\nprint("main at 3 s")')
        self.assertEqual(timeline(src), ["main goes on", "+10", "Hi", "+2000", "|", "+990", "main at 3 s",
                                         "+1010", '"Hello"', "+10", "Hi", "+2000", "|", "+2000", '"Hello"'])
        # -- delay time(ms), step: the same as -- after time(ms) step, but the script goes on
        self.assertEqual(timeline('-- delay time(5), print("Hi")\nprint("first")'), ["first", "+5", "Hi"])

    def test_the_example_from_the_request(self):
        src = ('-- animate "." after time(1000/3), "." after time(1000/3), "." after time (1000/3), '
               'clr_scrn, loop() while times <= 10\nprint("done")')
        r = run(src)
        self.assertTrue(r["ok"], r["error"])
        third = 1000 / 3
        one_round = [("text", ".", True), ("wait", third), ("text", ".", True), ("wait", third),
                     ("text", ".", True), ("wait", third), ("clear",)]
        got = [(o["type"], o["text"], o["inline"]) if o["type"] == "text" and o.get("inline")
               else (o["type"], o["ms"]) if o["type"] == "wait" else (o["type"],) if o["type"] == "clear"
               else (o["type"], o["text"]) for o in r["output"]]
        self.assertEqual(got, [("text", "done")] + one_round * 10)
        self.assertEqual(error_of('-- blink "."')["message"][:30], "-- blink is now -- animate: --")

    def test_an_animate_block(self):
        src = """-- animate {
  print("Hi"), delay time(2000)
  print("Hello"), delay time(2000)
  animate "..".char() after time(100), after time(200) clr_scrn, loop() while times <= 2
  @loop() while times <= 2
}
print("main")"""
        one = ["Hi", "+2000", "Hello", "+2000"] + [".", "+100", ".", "+100", "+200", "|"] * 2
        self.assertEqual(timeline(src), ["main"] + one * 2)

    def test_kept_run_and_wait(self):
        src = """animation = animate {
  print("tick"), delay time(100)
}
print(type(animation), animation)
animation.run()
animation.run()
print("started")
animation.wait()
print("both done")
animation.wait()
print("again")"""
        self.assertEqual(timeline(src), ["animation <animation>", "started", "tick", "tick", "+100", "both done",
                                         "tick", "+100", "again"])

    def test_a_function_that_gives_an_animation(self):
        src = """dot_load = tms ==> animate {
  for cntr in range(0, 101, 50) {
    print("." * (cntr / 10)); print(t"{cntr}% done"); -- delay time(100)
  }
  loop() while times <= tms
}; dot_load(2)
print("main first")"""
        one = ["", "0% done", "+100", ".....", "50% done", "+100", "..........", "100% done", "+100"]
        self.assertEqual(timeline(src), ["main first"] + one * 2)

    def test_steps_change_variables_on_the_clock(self):
        src = ("x = 0\n-- animate x += 1, delay time(10), loop() while times <= 3\n"
               "-- delay time(15)\nprint(x)\n-- delay time(100)\nprint(x)")
        self.assertEqual(timeline(src), ["+10", "+5", "2", "+5", "+10", "+85", "3"])

    def test_two_at_once_take_turns_on_the_clock(self):
        src = '-- animate "a" after time(10), "b"\n-- animate "1" after time(5), "2" after time(10), "3"'
        self.assertEqual(timeline(src), ["a", "1", "+5", "2", "+5", "b", "+5", "3"])

    def test_delay_inside_an_animation(self):
        r = run('-- animate "...".char() after time(1000/3), clr_scrn, delay time(1000/3), loop() while times <= 2')
        self.assertTrue(r["ok"], r["error"])
        third = 1000 / 3
        one_round = [("text", "."), ("wait", third)] * 3 + [("clear",), ("wait", third)]   # blank for a third
        got = [(o["type"], o["text"]) if o["type"] == "text" else (o["type"], o["ms"]) if o["type"] == "wait"
               else (o["type"],) for o in r["output"]]
        rounded = lambda items: [(k, round(v[0], 3)) if k == "wait" else (k, *v) for k, *v in items]
        self.assertEqual(rounded(got), rounded(one_round * 2))
        self.assertEqual(output('delay = 5\n-- animate delay'), ["5"])          # still a name otherwise
        self.assertEqual(output('animate = 5\nprint(animate + 1)'), ["6"])

    def test_mistakes_say_what_goes_in_an_animation(self):
        for src in ('-- animate "a" after time(10) "b"', '-- animate "a", delay 5'):
            with self.subTest(src=src):
                self.assertIn("the steps of an animation are separated by commas", error_of(src)["message"])

    def test_times_is_the_round_number_and_stays_inside(self):
        r = run('-- animate t"{times}", "-", loop() while times <= 3')
        self.assertEqual("".join(o["text"] for o in r["output"]), "1-2-3-")
        self.assertTrue(all(o.get("inline") for o in r["output"]))
        self.assertEqual(error_of('-- animate "x", loop() while times < 2\nprint(times)')["kind"], "NameError")

    def test_mistakes_are_explained(self):
        self.assertIn("Say what to animate", error_of("-- animate")["message"])
        self.assertIn("Expected 'while'", error_of('-- animate ".", loop()')["message"])
        self.assertIn("before loop()", error_of('-- animate loop() while true, "."')["message"])
        self.assertIn("time(milliseconds)", error_of('-- animate "." after 300')["message"])
        self.assertIn("'animate ...'", error_of("-- flash")["message"])
        self.assertIn("needs something to do", error_of("-- animate { }")["message"])
        self.assertIn("Division by zero", error_of('-- animate 1 / 0 after time(5)\n-- delay time(100)\nprint("no")')["message"])

    def test_a_final_clr_scrn_clears_once_after_the_animation(self):
        src = ('print("Loading")\nloading = animate "." after time(100), ".." after time(100), '
               'loop() while times <= 2, clr_scrn\nloading.wait()\nprint("Ready")')
        self.assertEqual(items(src), [("text", "Loading"), ("text", "."), ("wait", 100), ("text", ".."), ("wait", 100),
                                      ("text", "."), ("wait", 100), ("text", ".."), ("wait", 100), ("clear",),
                                      ("text", "Ready")])
        # a clr_scrn step before loop() still clears every round
        each = items('-- animate "." after time(1), clr_scrn, loop() while times <= 3, clr_scrn')
        self.assertEqual(each.count(("clear",)), 4)

    def test_an_endless_animation_hits_a_limit(self):
        self.assertEqual(error_of('-- animate "." after time(1000), clr_scrn, loop() while true')["kind"], "LimitError")


class LintTests(unittest.TestCase):
    def test_a_name_alone_is_not_flagged_until_it_is_used(self):
        from bdai.dsl.lint import check
        self.assertEqual(check("x = 1\ntotal"), [])                 # `total = ...` being typed
        probs = check("x = 1\ntotl\nprint(totl + x)")
        self.assertEqual([(p["line"], p["col"]) for p in probs], [(3, 7)])

    def test_syntax_errors_and_unknown_names(self):
        from bdai.dsl.lint import check
        self.assertEqual(check('print("a"')[0]["kind"], "SyntaxError")
        probs = check('pritn("hi")\nx = 1\nprint(x, y)')
        self.assertEqual([(p["line"], p["col"], p["length"]) for p in probs], [(1, 1, 5), (3, 10, 1)])
        self.assertIn("Did you mean 'print'?", probs[0]["message"])

    def test_names_made_anywhere_are_known(self):
        from bdai.dsl.lint import check
        src = """define f(a) { return a + later }
later = 2
sq = n ==> n * n
for i in range(3) { print(i, sq(i), [k for k in [1]]) }
interface P { let x = 0
  @show() { print(self.x) } }
const C = 1
m(1 * 1) = row1: [1]
-- animate t"{times}", loop() while times <= 2
r = 1 / 0 *{{if Error print(err)}}*
print(f(1), P, C, m, null, true, pi)"""
        self.assertEqual(check(src), [])

    def test_examples_are_all_listed_in_order(self):
        # Each example needs its own key: a repeated key silently replaces the
        # earlier example while keeping its place in the list.
        import re
        from pathlib import Path
        keys = re.findall(r'^    "(\w+)": \{$', Path("bdai/dsl/__init__.py").read_text(), re.M)
        self.assertEqual(len(keys), len(set(keys)), keys)
        numbers = [int(e["title"].split(".")[0]) for e in EXAMPLES.values()]
        self.assertEqual(numbers, list(range(1, len(EXAMPLES) + 1)))

    def test_every_example_is_clean(self):
        from bdai.dsl.lint import check
        for key, example in EXAMPLES.items():
            self.assertEqual(check(example["source"]), [], key)


class FunctionTests(unittest.TestCase):
    def test_fn_is_gone_and_define_does_everything(self):
        self.assertEqual(output("define add(a, b) { return a + b }\nprint(add(1, 2))"), ["3"])
        self.assertEqual(output("sq = define(n) {\n  return n * n\n}\nprint(sq(4), sq)"), ["16 <function <lambda>(n)>"])
        for old in ("fn add(a, b) { return a + b }", "x = fn(n) => n * 2", "y = fn(n) { return n }",
                    "interface P {\n  fn show() { print(1) }\n}"):
            err = error_of(old)
            self.assertEqual(err["kind"], "SyntaxError", old)
            self.assertIn("define instead of fn", err["message"])
        self.assertIn("(a, b) ==> a + b", error_of("f = define(x) => x")["message"])
        # fn is an ordinary name now
        self.assertEqual(output("fn = (x) ==> x * 10\nprint(fn(2))"), ["20"])

    def test_define_is_a_function(self):
        src = 'define function(param1, param2) {\n  return t"{param1}, {param2}"\n}\nprint(function("Hello", "UFGHSJ-JHDJDJJ"))'
        self.assertEqual(output(src), ["Hello, UFGHSJ-JHDJDJJ"])

    def test_define_inside_a_group(self):
        src = 'interface Box {\n  let n = 2\n  @twice() { return self.n * 2 }\n}\nprint(Box().twice())'
        self.assertEqual(output(src), ["4"])

    def test_short_functions(self):
        self.assertEqual(output("sq = n ==> n * n\nadd = (a, b) ==> a + b\nprint(sq(4), add(2, 3))"), ["16 5"])
        self.assertEqual(output("none = () ==> 7\nprint(none(), [1, 2] |> map(x ==> x + 1))"), ["7 [2, 3]"])

    def test_one_line_if(self):
        self.assertEqual(output('x = 7\nprint("big" if x > 5 else "small")'), ["big"])
        self.assertEqual(output('print("a" if false else "b" if false else "c")'), ["c"])

    def test_one_line_if_needs_else(self):
        self.assertIn("Expected 'else'", error_of("x = 1 if true")["message"])

    def test_one_spelling_for_each_thing(self):
        # true/false/null, sort, reverse, ? "prompt", send/delete stay; the other spellings are gone
        self.assertEqual(output("print(null == null, true, false)"), ["true true false"])
        for src, better in (("print(True)", "'true'"), ("print(False)", "'false'"), ("x = None", "'null'"),
                            ("print(reversed([1]))", "'reverse'"), ("print(sorted([1]))", "'sort'"),
                            ('n = input("A")', '? "prompt"'), ("l = [1]\nl.append(2)", "'send'"),
                            ("s = {1}\ns.add(2)", "'send'"), ("l = [1]\nl.remove(1)", "'delete'"),
                            ("s = {1}\ns.remove(1)", "'delete'")):
            with self.subTest(src=src):
                self.assertIn(better, error_of(src)["message"])
        from bdai.dsl.lint import check
        self.assertIn("'true'", check("print(True)")[0]["message"])
        self.assertEqual(output('print(reverse({1, 2}), reverse("abc"), sort("cab"), sort({"b": 1, "a": 2}))'),
                         ['[2, 1] cba ["a", "b", "c"] ["a", "b"]'])

    def test_the_operate_example(self):
        src = ('operate = (a, b, op) ==> a + b if op == "+" else a - b if op == "-" else a * b if op == "*" else a / b\n'
               '*{{if ZeroDivisionError print("Cannot divide by zero")}}* if op == "/" else a ** b '
               '*{{if Error(a == 0 and b < 0) print("Invalid operation")}}* if op == "^" else null\n'
               'print(operate(2, 3, "+"), operate(2, 3, "-"), operate(2, 3, "*"), operate(6, 3, "/"), operate(2, 3, "^"))\n'
               'operate(1, 0, "/")\noperate(0, -1, "^")\nprint(operate(1, 2, "?"))')
        self.assertEqual(output(src), ["5 -1 6 2 8", "Cannot divide by zero", "Invalid operation", "null"])


class EscapeTests(unittest.TestCase):
    def test_backslash_escapes(self):
        self.assertEqual(output(r'print("\"")'), ['"'])
        self.assertEqual(output(r"print('it\'s', " + r'"a\\b")'), ["it's a\\b"])
        self.assertEqual(output(r'print("x\ty\nz")'), ["x\ty\nz"])
        self.assertEqual(output('name = "Bo"\n' + r'print(t"\"{name}\" said \\hi\\")'), ['"Bo" said \\hi\\'])


class ErrorHandlingTests(unittest.TestCase):
    def test_catch_zero_division_from_input(self):
        src = ('num1 = ? "Enter a number" input_type = float\nnum2 = ? "Enter another number" input_type = float\n'
               'print(num1 / num2) *{{if ZeroDivisionError print("Can\'t divide by zero")}}*')
        r = run_with(src, "5\n0")
        self.assertTrue(r["ok"], r["error"])
        self.assertEqual(r["output"][-1]["text"], "Can't divide by zero")
        r = run_with(src, "5\n2")
        self.assertEqual(r["output"][-1]["text"], "2.5")

    def test_only_the_named_error_is_caught(self):
        self.assertEqual(error_of('[1][5] *{{if ZeroDivisionError print("no")}}*')["kind"], "IndexError")
        self.assertEqual(output('[1][5] *{{if ZeroDivisionError print("z") if IndexError print("i")}}*'), ["i"])

    def test_error_catches_everything_and_err_holds_the_message(self):
        self.assertEqual(output('d = {a: 1}\nd["b"] *{{if Error print(t"caught: {err}")}}*'),
                         ["caught: " + error_of('d = {a: 1}\nd["b"]')["message"]])
        self.assertEqual(output("missing *{{if NameError print(err)}}*"), ["Undefined variable 'missing'."])

    def test_value_comes_from_the_handler(self):
        self.assertEqual(output('x = 1 / 0 *{{if ZeroDivisionError 0}}*\nprint(x)'), ["0"])

    def test_inline_guard_and_continuation_line(self):
        self.assertEqual(output('r = 1 / 0 *{{if Error print("oops")}}*\nprint(r)'), ["oops", "null"])
        src = 'define g(x) {\n  return 10 / x\n  *{{if ZeroDivisionError print("zero")}}*\n}\nprint(g(0), g(5))'
        self.assertEqual(output(src), ["zero", "null 2"])

    def test_error_with_a_condition(self):
        src = 'a = 0\nb = -1\nr = a ** b *{{if Error(a == 0 and b < 0) print("Invalid operation")}}*'
        self.assertEqual(output(src), ["Invalid operation"])
        self.assertEqual(output("x = 5 *{{if Error(false) print(\"no\")}}*\nprint(x)"), ["5"])

    def test_custom_error_matches_printed_text(self):
        src = 'a = "Hello"\nb = ", Hi"\nprint(t"{a}{b}") *{{if Error("Hello, Hi") print("Matched")}}*\nprint("after")'
        self.assertEqual(output(src), ["Matched", "after"])
        # The request's own example prints "Hello, , Hi", so "Hello,, Hi" doesn't match:
        src = 'a = "Hello"\nb = ", Hi"\nprint(t"{a}, {b}") *{{if Error("Hello,, Hi") print("Double commas")}}*'
        self.assertEqual(output(src), ["Hello, , Hi"])

    def test_custom_error_matches_a_value(self):
        self.assertEqual(output('x = 2 + 2 *{{if Error(4) print("four")}}*'), ["four"])
        self.assertEqual(output('x = 2 + 3 *{{if Error(4) print("four")}}*\nprint(x)'), ["5"])

    def test_limits_cannot_be_caught(self):
        self.assertEqual(error_of('define f(n) { return f(n + 1) }\nf(0) *{{if Error print("caught")}}*')["kind"],
                         "LimitError")

    def test_uncaught_errors_show_their_type(self):
        err = error_of("print(1 / 0)")
        self.assertEqual(err["kind"], "ZeroDivisionError")
        self.assertTrue(err["pretty"].startswith("ZeroDivisionError: line 1"))
        self.assertEqual(error_of("0 ** -1")["kind"], "ZeroDivisionError")
        self.assertEqual(error_of("(-8) ** 0.5")["kind"], "ValueError")

    def test_only_error_takes_a_value(self):
        self.assertIn("Error", error_of('1 *{{if ValueError("x") print(1)}}*')["message"])

    def test_handler_is_required(self):
        error_of("1 / 0 *{{if ZeroDivisionError}}*")

    def test_handlers_only_go_inside_the_braces(self):
        err = error_of('print(1 / 0) if ZeroDivisionError print("no")')
        self.assertEqual(err["kind"], "SyntaxError")
        self.assertIn("inside *{{ }}*", err["message"])


class ImportTests(unittest.TestCase):
    SAVED = {
        "maths": "define sq(n) { return n * n }\ncube = n ==> n * sq(n)\n_secret = 1\n"
                 "define bad(x) { return x / 0 }\nprint(\"maths loaded\")\n",
        "My Tools": "import maths\ndefine twice(n) { return 2 * maths.sq(n) }\n",
        "a": "import b\n", "b": "import a\n",
        "broken": "define f( {\n",
        "peek": "define f() { return secret_of_main }\n",
    }

    def go(self, source):
        from bdai.dsl import Interpreter, importer_for
        interp = Interpreter()
        interp.importer = importer_for(self.SAVED)
        return interp.run(source)

    def out(self, source):
        r = self.go(source)
        self.assertTrue(r["ok"], r["error"] and r["error"]["pretty"])
        return [o["text"] for o in r["output"] if o["type"] == "text"]

    def err(self, source):
        r = self.go(source)
        self.assertFalse(r["ok"])
        return r["error"]

    def test_import_a_saved_script_as_a_module(self):
        self.assertEqual(self.out("import maths\nprint(maths.sq(4), maths.cube(2))\n"
                                  "import maths as m\nprint(m.sq(3))"),
                         ["maths loaded", "16 8", "9"])           # it runs once

    def test_from_import_names_and_star(self):
        self.assertEqual(self.out("from maths import sq, cube\nprint(sq(5), cube(3))"),
                         ["maths loaded", "25 27"])
        self.assertEqual(self.out("from maths import *\nprint(cube(2))\n"
                                  'print(_secret) *{{if NameError print("private")}}*'),
                         ["maths loaded", "8", "private"])

    def test_saved_names_match_loosely_and_in_quotes(self):
        self.assertEqual(self.out("import my_tools\nprint(my_tools.twice(3))")[-1], "18")
        self.assertEqual(self.out('import "my-tools" as t\nprint(t.twice(1))')[-1], "2")
        self.assertEqual(self.out('import "My Tools" as t\nprint(t.twice(2))')[-1], "8")
        self.assertEqual(self.out('from "My Tools" import twice\nprint(twice(2))')[-1], "8")
        e = self.err('import "My Tools"')
        self.assertEqual(e["kind"], "SyntaxError")
        self.assertIn('as tools', e["message"])

    def test_import_mistakes_are_import_errors(self):
        e = self.err("x = 1\nimport nope")
        self.assertEqual((e["kind"], e["line"]), ("ImportError", 2))
        self.assertIn('no saved script called "nope"', e["message"])
        self.assertIn("has no 'sqr'", self.err("from maths import sqr")["message"])
        self.assertIn("Import cycle: a -> b -> a", self.err("import a")["message"])
        self.assertIn('"broken" has a mistake on line 1', self.err("import broken")["message"])
        self.assertIn("import works with your saved scripts", error_of("import maths")["message"])
        self.assertEqual(self.out("print(1) *{{if Error print(2)}}*\n"
                                  'from maths import bad\nprint(bad(1)) *{{if ZeroDivisionError print("caught")}}*'),
                         ["1", "maths loaded", "caught"])

    def test_errors_inside_an_imported_script_point_here(self):
        e = self.err("from maths import bad\n\nprint(bad(1))")
        self.assertEqual((e["kind"], e["line"]), ("ZeroDivisionError", 3))
        self.assertIn('(in "maths", line 4)', e["message"])

    def test_an_imported_script_cannot_see_the_importers_variables(self):
        e = self.err("secret_of_main = 42\nfrom peek import f\nprint(f())")
        self.assertEqual(e["kind"], "NameError")

    def test_import_from_and_as_are_still_names(self):
        self.assertEqual(output("import = 1\nfrom = 2\nas = 3\nprint(import + from + as)"), ["6"])

    def test_checker_knows_imported_names(self):
        from bdai.dsl import importer_for
        from bdai.dsl.lint import check
        imp = importer_for(self.SAVED)
        self.assertEqual(check("import maths\nfrom maths import sq\nprint(maths.cube(sq(2)))", imp), [])
        self.assertEqual(check("from maths import *\nprint(cube(2))", imp), [])
        probs = check("from maths import *\nprint(n, _secret)", imp)
        self.assertEqual([p["message"][:18] for p in probs], ["Unknown name 'n'.", "Unknown name '_sec"])
        self.assertEqual(check("from maths import *\nprint(anything)"), [])      # can't know: no warning
        self.assertEqual([p["kind"] for p in check("import nope", imp)], ["ImportError"])

    def test_terminal_imports_files_next_to_the_script(self):
        import io, tempfile
        from contextlib import redirect_stdout
        from bdai.dsl.__main__ import main
        with tempfile.TemporaryDirectory() as folder:
            with open(os.path.join(folder, "My Maths.bdai"), "w", encoding="utf-8") as f:
                f.write("define sq(n) { return n * n }")
            main_file = os.path.join(folder, "main.bdai")
            with open(main_file, "w", encoding="utf-8") as f:
                f.write("from my_maths import sq\nprint(sq(9))")
            buf = io.StringIO()
            with redirect_stdout(buf):
                code = main(["--fast", main_file])
        self.assertEqual((code, buf.getvalue().strip()), (0, "81"))


if __name__ == "__main__":
    unittest.main()


class Part2Tests(unittest.TestCase):
    """Multi-blink, for k, v, typed parameters, try/except, err/warn, n"pi", /# #/."""

    def shown(self, source):
        """The console as one string: inline text joined, each wait as [ms]."""
        result = run(source)
        if not result["ok"]:
            raise AssertionError(result["error"]["pretty"])
        out = ""
        for item in result["output"]:
            if item["type"] == "wait":
                out += f"[{item['ms']:.0f}]"
            elif item["type"] == "text":
                out += item["text"] if item.get("inline") else ("\n" if out else "") + item["text"]
        return out

    def test_char_and_multi_animate(self):
        self.assertEqual(output('print("abc".char(), "ab".chars())'), ['["a", "b", "c"] ["a", "b"]'])
        self.assertEqual(self.shown('-- animate "...".char() after time(1000/3)'), ".[333].[333].[333]")
        self.assertEqual(self.shown('-- animate "abc".char() after time([100, 200, 300])'),
                         "a[100]b[200]c[300]")
        self.assertIn("3 waits for 2", error_of('-- animate "ab".char() after time([1, 2, 3])')["message"])
        self.assertIn("show a list", error_of('-- animate "ab" after time([1, 2])')["message"])

    def test_arrow_function_with_a_timing_body_and_a_typed_parameter(self):
        src = ('animate = (characters: list *{{if ValueError: print("\'characters\' is not a list.")}}*) '
               '==> -- animate characters after time([1000, 3532, 2422])\n'
               'animate("...".char())\nanimate("no")')
        self.assertEqual(self.shown(src), "'characters' is not a list..[1000].[3532].[2422]")   # it plays alongside
        self.assertEqual(output("f = x ==> --x\nprint(f(3))"), ["3"])       # still minus minus

    def test_for_with_several_names(self):
        src = ('my_dict = {"a": 1, "b": 6}\n'
               'for key, value in my_dict.items() {print(key.capitalize() + ":", value)}\n'
               'print([k for k, v in my_dict.items() if v > 5])\n'
               'for i, x in enumerate(["p", "q"]) { print(i, x) }')
        self.assertEqual(output(src), ["A: 1", "B: 6", '["b"]', "0 p", "1 q"])
        self.assertIn("needs 2 values", error_of("for a, b in [[1, 2, 3]] { }")["message"])
        self.assertIn("is a number", error_of("for a, b in [1] { }")["message"])
        self.assertIn("named twice", error_of("for a, a in [] { }")["message"])

    def test_typed_parameters(self):
        self.assertEqual(output('define f(n: int, s: str) { print(n, s) }\nf(1, "a")'), ["1 a"])
        e = error_of('define f(n: int) { }\nf("1")')
        self.assertEqual((e["kind"], e["line"]), ("ValueError", 2))
        self.assertIn("'n' should be an int, got a string", e["message"])
        self.assertEqual(output('define f(x: number) { print(x) }\nf(2.5)\nf(2)'), ["2.5", "2"])
        caught = output('define f(n: int) { print("ran") }\ntry { f(true) } except ValueError { print(err) }')
        self.assertEqual(caught, ["'n' should be an int, got a bool (true)"])

    def test_custom_not_errors_let_a_value_through(self):
        src = ('define print_values(param: list *{{if ValueError and param != "Hi" '
               'print("\'param\' should be a list")}}*) { print("ran with", param) }\n'
               'print_values([1])\nprint_values("Hi")\nprint_values(5)')
        self.assertEqual(output(src), ["ran with [1]", "ran with Hi", "'param' should be a list"])
        r = run_with('age = ? "Age: " input_type = int *{{if ValueError and age != "skip" '
                     'print("A number please")}}*\nprint(age)', "abc\nskip")
        self.assertEqual([o["text"] for o in r["output"]],
                         ["Age: abc", "A number please", "Age: skip", "skip"])
        # On an expression there is no value to let through: the error stays
        self.assertEqual(error_of('x = 0\ny = 1 / x *{{if ZeroDivisionError and x > 5 print("big")}}*')["kind"],
                         "ZeroDivisionError")
        self.assertIn("inside Error(...)", error_of('x = 1 *{{if Error(x) and x print("a")}}*')["message"])

    def test_error_checks_on_a_parameter(self):
        src = ('define age(a: int *{{if Error(a < 0) print("Negative") -> terminate}}*) { print(a) }\n'
               'age(3)\nage(-1)\nprint("never")')
        r = run(src)
        self.assertEqual(([o["text"] for o in r["output"]], r["terminated"]), (["3", "Negative"], {"line": 1}))

    def test_try_except_finally(self):
        src = ('try {print(1/0)} except {print("caught:", err)}\n'
               'try { x = num("abc") } except ZeroDivisionError { print("no") } '
               'except ValueError as e { print("bad:", e) } finally { print("done") }\n'
               'try { print("fine") } finally { print("always") }')
        self.assertEqual(output(src), ["caught: Division by zero", 'bad: Cannot convert "abc" to a number',
                                       "done", "fine", "always"])
        self.assertEqual(error_of('try { [1][5] } except KeyError { }')["kind"], "IndexError")
        self.assertEqual(output("try {\n  print(1)\n}\nexcept {\n  print(2)\n}\nprint(3)"), ["1", "3"])
        self.assertIn("needs an 'except'", error_of("try { }")["message"])
        self.assertIn("has to be the last", error_of("try { } except { } except ValueError { }")["message"])
        self.assertIn("without a 'try'", error_of("except { }")["message"])
        limit = Interpreter(max_steps=500).run("try { while true { } } except { print(1) }")
        self.assertEqual(limit["error"]["kind"], "LimitError")         # limits can't be caught

    def test_err_and_warn(self):
        r = run('a = 1; b = 0; if b == 0 {err("Cannot divide by zero")}\nprint("not here")')
        self.assertFalse(r["ok"])
        self.assertEqual(r["output"], [])
        self.assertEqual((r["error"]["pretty"], r["error"]["raised"], r["error"]["line"]),
                         ("Cannot divide by zero", True, 1))
        self.assertEqual(output('try { err("custom", "KeyError") } except KeyError { print("got", err) }'),
                         ["got custom"])
        self.assertEqual(output('x = err("x") *{{if Error print("handled:", err)}}*'), ["handled: x"])
        self.assertEqual(error_of('print(1 / 0 *{{if Error err("inside")}}*)')["message"], "inside")
        self.assertIn("error type", error_of('err("x", "Nope")')["message"])
        r = run('warn("This is a warning")\nprint("after")')
        self.assertEqual([(o["text"], o.get("level")) for o in r["output"]],
                         [("This is a warning", "warn"), ("after", None)])

    def test_number_names(self):
        self.assertEqual(output('print(num(n"e"), num(n"pi"), int(n"pi"), float(n"tau"), n"pi")'),
                         ["2.718282 3.141593 3 6.283185 pi"])
        e = error_of('num("pi")')
        self.assertEqual(e["kind"], "ValueError")
        self.assertIn('write num(n"pi")', e["message"])
        self.assertIn("not a number name", error_of('n"two"')["message"])

    def test_number_name_from_a_variable(self):
        self.assertEqual(output('define constant(name) {\n  return num(n{name})\n}\n'
                                'print(constant("e"), constant("PI"))\nc = n"tau"\nprint(num(n{ c }))'),
                         ["2.718282 3.141593", "6.283185"])
        e = error_of('define f(x) { return num(n{x}) }\nf("abc")')
        self.assertEqual(e["kind"], "ValueError")
        self.assertIn('x is "abc", not a number name', e["message"])
        self.assertIn("'nope'", error_of("print(num(n{nope}))")["message"])
        # n with a space, or a block that isn't a bare name, is still n and a block
        self.assertEqual(output('n = 2\nwhile n {n -= 1}\nif n == 0{print("zero")}\nprint(n)'), ["zero", "0"])
        self.assertEqual(output('n = 1\nif n{print("block")}'), ["block"])

    def test_long_comments(self):
        self.assertEqual(output('/# a long\ncomment # with a hash\nover lines #/\nprint("hi" /# here #/)\nprint(2)'),
                         ["hi", "2"])
        self.assertEqual(error_of('print(1)\n/# not closed')["line"], 2)
        self.assertEqual(error_of('/# one\ntwo #/\nprint(x)')["line"], 3)    # lines still count


class Part3Tests(unittest.TestCase):
    """One-line groups, err_name (stored checks), input_type = num, requests."""

    def test_one_line_group(self):
        src = ('interface GroupName --> @constructor(name) ==> self.name=name; '
               '@any_function() ==> print("any_function") # \'@\' denotes a function\n'
               'g = GroupName("Asha")\nprint(g.name)\ng.any_function()\nprint(g)')
        self.assertEqual(output(src), ["Asha", "any_function", '<GroupName name="Asha">'])

    def test_one_line_methods_can_hold_several_statements(self):
        src = ('interface Point --> let y = 0; @constructor(x, y) ==> self.x = x | self.y = y; '
               '@dist() ==> (self.x ** 2 + self.y ** 2) ** 0.5\n'
               'print(Point(3, 4).dist())\nprint("after")')
        self.assertEqual(output(src), ["5", "after"])

    def test_at_members_in_a_group_block(self):
        src = ('interface Shape {\n  let sides = 0\n  @constructor(n: int) { self.sides = n }\n'
               '  @describe() ==> t"{self.sides} sides"\n  @twice() { return self.sides * 2 }\n}\n'
               'print(Shape(3).describe(), Shape(4).twice())')
        self.assertEqual(output(src), ["3 sides 8"])
        self.assertIn("'@name() ==> ...'", error_of('interface G --> print("x")')["message"])
        self.assertIn("already has a member", error_of("interface G --> @a() ==> 1; @a() ==> 2")["message"])
        self.assertIn("with brackets", error_of("interface G --> @a ==> 1")["message"])

    def test_err_name_called_like_a_function(self):
        src = ('err_name Negative(a, b){ # for params\n'
               '   *{{if Error(a <= 0 or b <= 0) print("Neither a nor b can be negative")}}*\n}\n'
               'print(Negative(1, 2))\nprint(Negative(-1, 2))\n'
               'define area(w, h) {\n  if Negative(w, h) { return null }\n  return w * h\n}\n'
               'print(area(2, 3), area(-2, 3), type(Negative))')
        self.assertEqual(output(src), ["false", "Neither a nor b can be negative", "true",
                                       "Neither a nor b can be negative", "6 null err_name"])

    def test_err_name_inside_a_handler(self):
        base = 'err_name Negative(a, b) { *{{if Error(a < 0 or b < 0) print("No negatives")}}* }\n'
        self.assertEqual(output(base + 'r = 10 / 2 *{{if Negative(-1, 5)}}*\nprint(r)'),
                         ["No negatives", "null"])             # it fired: 10 / 2 didn't run
        self.assertEqual(output(base + 'r = 10 / 2 *{{if Negative(1, 5)}}*\nprint(r)'), ["5"])
        r = run_with(base + 'n = ? "Number: " input_type = num *{{if ValueError print("Enter a number") '
                     'elif Negative(n, 1)}}*\nprint(n, type(n))', "abc\n-3\n2.5")
        self.assertEqual([o["text"] for o in r["output"]],
                         ["Number: abc", "Enter a number", "Number: -3", "No negatives", "Number: 2.5",
                          "2.5 number"])
        r = run(base + 'x = 1 *{{if Negative(-1, 0) -> terminate}}*\nprint("never")')
        self.assertEqual(([o["text"] for o in r["output"]], r["terminated"]), (["No negatives"], {"line": 2}))
        # any function that gives true/false works the same way
        self.assertEqual(output('define big(x) { return x > 5 }\ny = 1 *{{if big(9) print("too big")}}*'),
                         ["too big"])

    def test_err_name_mistakes(self):
        self.assertIn("use Error(condition)", error_of('err_name Bad(x) { *{{if ValueError print("x")}}* }')["message"])
        self.assertIn("has no checks", error_of("err_name Bad(x) { }")["message"])
        self.assertIn("takes 1 arguments", error_of("err_name A(x) { *{{if Error(x) -> terminate}}* }\nA()")["message"])
        r = run('err_name Small(x) { *{{if Error(x < 10) print("Too small") -> terminate}}* }\n'
                'Small(50)\nSmall(5)\nprint("never")')
        self.assertEqual(([o["text"] for o in r["output"]], r["terminated"]), (["Too small"], {"line": 1}))

    def test_input_type_num(self):
        r = run_with('a = ? "N: " input_type = num\nb = ? "N: " input_type = num\nprint(a, type(a), b)', "4\n2.5")
        self.assertEqual(r["output"][-1]["text"], "4 number 2.5")
        self.assertEqual(output('define f(x: num) { print(x) }\nf(1.5)'), ["1.5"])

    def test_lint_knows_the_new_names(self):
        from bdai.dsl import lint
        src = ('err_name Neg(a) { *{{if Error(a < 0) print("x")}}* }\nprint(Neg(1))\n'
               'interface G --> @constructor(v) ==> self.v = v\nprint(G(1).v, requests)')
        self.assertEqual(lint.check(src), [])


class RequestsTests(unittest.TestCase):
    """requests.get/post: tried against a little local server.  Scripts normally
    may only reach public addresses, so these tests allow local ones."""

    @classmethod
    def setUpClass(cls):
        import json
        import threading
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def reply(self, status, payload, headers=()):
                body = json.dumps(payload).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                for key, value in headers:
                    self.send_header(key, value)
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                if self.path.startswith("/redirect"):
                    self.send_response(302)
                    self.send_header("Location", "/moved")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                if self.path == "/big":
                    self.send_response(200)
                    self.end_headers()
                    self.wfile.write(b"x" * 2_000_001)
                    return
                self.reply(404 if self.path == "/missing" else 200,
                           {"path": self.path, "token": self.headers.get("X-Token")})

            def do_POST(self):
                data = self.rfile.read(int(self.headers["Content-Length"])).decode()
                self.reply(201, {"got": data, "type": self.headers["Content-Type"]})

        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def run_web(self, source, private=True):
        interp = Interpreter()
        interp.http.allow_private = private
        return interp.run(source.replace("BASE", self.base))

    def texts(self, source):
        result = self.run_web(source)
        if not result["ok"]:
            raise AssertionError(result["error"]["pretty"])
        return [o["text"] for o in result["output"]]

    def test_get_with_params_headers_and_json(self):
        src = ('import requests\nr = requests.get("BASE/users", {params: {q: "cats", page: 2}, '
               'headers: {"X-Token": "abc"}})\n'
               'print(r, r.status_code, r.ok, r.json()["path"], r.json()["token"], r.headers["content-type"])')
        self.assertEqual(self.texts(src),
                         ["<Response [200]> 200 true /users?q=cats&page=2 abc application/json"])

    def test_post_json_and_form(self):
        src = ('p = requests.post("BASE/p", {json: {name: "Asha", tags: {1, 2}}})\n'
               'print(p.status_code, p.json()["got"], p.json()["type"])\n'
               'print(requests.post("BASE/p", {data: {a: 1, b: true}}).json()["got"])')
        self.assertEqual(self.texts(src), ['201 {"name": "Asha", "tags": [1, 2]} application/json',
                                           "a=1&b=true"])

    def test_redirects_status_errors_and_from_import(self):
        src = ('from requests import get\nr = get("BASE/redirect")\nprint(r.json()["path"])\n'
               'm = get("BASE/missing")\nprint(m.ok)\n'
               'try { m.raise_for_status() } except HTTPError { print("HTTPError") }\n'
               'try { requests.head("BASE/x").json() } except ValueError { print(err) }')
        self.assertEqual(self.texts(src), ["/moved", "false", "HTTPError", "The response is not JSON (it starts: '')"])

    def test_limits(self):
        self.assertIn("too big", self.run_web('requests.get("BASE/big")')["error"]["message"])
        r = self.run_web('for i in range(25) { requests.get("BASE/") }')
        self.assertIn("at most 20 per run", r["error"]["message"])
        r = self.run_web('try { requests.get("http://127.0.0.1:1/") } except ConnectionError { print("down") }')
        self.assertEqual([o["text"] for o in r["output"]], ["down"])
        self.assertIn("Unknown option 'bogus'", self.run_web('requests.get("BASE/", {bogus: 1})')["error"]["message"])

    def test_private_addresses_are_refused_by_default(self):
        for url in ("BASE/", "http://localhost/", "http://169.254.169.254/latest/meta-data",
                    "http://10.1.2.3/", "http://[::1]/", "http://[::ffff:127.0.0.1]/"):
            error = self.run_web(f'requests.get("{url}")', private=False)["error"]
            self.assertEqual(error["kind"], "ConnectionError", url)
            self.assertIn("private or local address", error["message"])
        for url in ("file:///etc/passwd", "ftp://example.com/", "http://user:pw@example.com/"):
            self.assertEqual(self.run_web(f'requests.get("{url}")', private=False)["error"]["kind"], "ValueError")

    def test_a_redirect_to_a_private_address_is_refused(self):
        from bdai.dsl import http
        client = http.HttpClient()
        sent = []

        def fake_send(method, url, headers, body, timeout):
            sent.append(url)
            if len(sent) == 1:                      # the public site redirects inward
                return http.Response(302, "Found", http._Headers({"Location": "http://127.0.0.1/admin"}),
                                     b"", url, 1)
            return http.HttpClient._send(client, method, url, headers, body, timeout)
        client._send = fake_send
        with self.assertRaises(Exception) as caught:
            client.request("GET", "http://example.com/")
        self.assertIn("private or local address", str(caught.exception))

    def test_switched_off(self):
        interp = Interpreter()
        interp.http.enabled = False
        r = interp.run('requests.get("https://example.com")')
        self.assertIn("turned off", r["error"]["message"])


class GroupedComparisonTests(unittest.TestCase):
    def test_and_means_both_or_means_either(self):
        self.assertEqual(output('a = -1; b = 5\nprint((a and b) < 0, (a or b) < 0)'), ["false true"])
        self.assertEqual(output('a = -1; b = -5\nprint((a and b) < 0, (a or b) < 0)'), ["true true"])
        self.assertEqual(output('print((1 and 2 and 3) > 0, (1 and -2 and 3) > 0, 0 > (1 or -2))'),
                         ["true false true"])
        self.assertEqual(output('print(3 in ([1] or [3]), (1 or 2) == 2, (1 and (2 or -3)) > 0)'),
                         ["true true true"])
        self.assertEqual(output('print(1 and 2 < 0)'), ["false"])     # no brackets: 1 and (2 < 0)

    def test_in_a_stored_check(self):
        src = ('err_name Negative(a, b) {\n'
               '   *{{if Error((a or b) < 0) print("Neither a nor b can be negative")}}*\n}\n'
               'err_name BothNegative(a, b) { *{{if Error((a and b) < 0) print("Both negative")}}* }\n'
               'print(Negative(-1, 5), Negative(0, 5), BothNegative(-1, 5), BothNegative(-1, -5))')
        self.assertEqual(output(src), ["Neither a nor b can be negative", "Both negative",
                                       "true false false true"])


class NumberSystemTests(unittest.TestCase):
    """4i complex (i² = -1), 4j hyperbolic (j² = +1), 4@e dual (@e² = 0)."""

    def test_complex_numbers(self):
        self.assertEqual(output('z = 3 + 4i\nprint(z, z * z, abs(z), conj(z), z.real, z.imag, type(z))'),
                         ["3 + 4i -7 + 24i 5 3 - 4i 3 4 complex"])
        self.assertEqual(output('print(1i * 1i, -(1 + 2i), 1 / 1i, complex(1, -2), re(2 + 5i), im(2 + 5i))'),
                         ["-1 + 0i -1 - 2i -1i 1 - 2i 2 5"])
        self.assertEqual(output('print(round(exp(1i * pi), 10), round(arg(1i), 4), round(1.23456 + 2.34567i, 2))'),
                         ["-1 + 0i 1.5708 1.23 + 2.35i"])

    def test_sqrt_of_a_negative_is_complex(self):
        self.assertEqual(output('print(sqrt(-4), sqrt(-4) * sqrt(9), sqrt(-4 * 9), sqrt(-1) * sqrt(-1), sqrt(-1 * -1))'),
                         ["2i 6i 6i -1 + 0i 1"])

    def test_the_sqrt_rule_example_uses_and(self):
        # sqrt(a * b) = sqrt(a) * sqrt(b) fails only when BOTH are negative.
        src = ('err_name BothNegative(a, b) { *{{if Error((a and b) < 0) print("both negative")}}* }\n'
               'for a, b in [[4, 9], [-4, 9], [-1, -1]] {\n'
               '  print(a, b, BothNegative(a, b), sqrt(a * b) == sqrt(a) * sqrt(b))\n}')
        self.assertEqual(output(src), ["4 9 false true", "-4 9 false true", "both negative", "-1 -1 true false"])

    def test_hyperbolic_numbers(self):
        self.assertEqual(output('h = 3 + 4j\nprint(h, h * h, 1j * 1j, abs(5 + 3j), type(h), conj(h), hyperbolic(1, 2))'),
                         ["3 + 4j 25 + 24j 1 + 0j 4 hyperbolic 3 - 4j 1 + 2j"])
        err = error_of('print(1 / (2 + 2j))')
        self.assertEqual(err["kind"], "ZeroDivisionError")
        self.assertIn("zero divisor", err["message"])

    def test_dual_numbers_are_written_with_at_e(self):
        self.assertEqual(output('d = 3 + 1@e\nprint(d, d * d, d ** 3, 1@e * 1@e, type(d), dual(1, 2), 4ε)'),
                         ["3 + 1@e 9 + 6@e 27 + 27@e 0 + 0@e dual 1 + 2@e 4@e"])
        self.assertEqual(output('print(derivative((x) ==> x ** 2, 3), derivative((x) ==> sin(x), 0), '
                                'derivative((x) ==> 3 * x ** 3 + 2 * x, 2), derivative((x) ==> 7, 1))'),
                         ["6 1 38 0"])
        self.assertEqual(error_of('print(1 / (0 + 0@e))')["kind"], "ZeroDivisionError")

    def test_units_only_follow_a_number(self):
        # i, j and e are still ordinary names, and `@` with spaces is still the matrix product.
        self.assertEqual(output('i = 2\nj = 3\nfor k in range(2) { print(i * j + k) }'), ["6", "7"])
        self.assertEqual(output('e = [1, 2]\nm = matrix([[1, 0], [0, 2]])\nprint(m @ e, m@e)'), ["[1, 4] [1, 4]"])
        self.assertEqual(error_of('print(4ix)')["kind"], "SyntaxError")

    def test_kinds_and_order(self):
        self.assertEqual(output('print(1i == 1j, 2 + 0i == 2 + 0j, 2 + 0i == 2, 1i == "x", 2 * 1i == 2i)'),
                         ["false true true false true"])
        for src, kind in (('print(1i < 2i)', "TypeError"), ('print(1i + 1j)', "TypeError"),
                          ('print(floor(1i))', "TypeError"), ('print(arg(1j))', "TypeError")):
            with self.subTest(src=src):
                self.assertEqual(error_of(src)["kind"], kind)

    def test_html_output(self):
        r = run('html("<b>hi</b>")\nhtml("<i>x</i>", 300)\nprint("after")')
        self.assertTrue(r["ok"], r.get("error"))
        self.assertEqual(r["output"][:2], [{"type": "html", "html": "<b>hi</b>"},
                                           {"type": "html", "html": "<i>x</i>", "height": 300}])
        self.assertEqual(error_of('html("x", 10)')["kind"], "ValueError")


class PythonDisplayTests(unittest.TestCase):
    """The Python worker's display() and matplotlib backend, run in CPython
    with js.bdaiShow faked (python-worker.js holds them as strings)."""

    def setUp(self):
        import re, sys, tempfile, types
        from pathlib import Path
        src = Path("static/js/python-worker.js").read_text()
        block = lambda name: re.search(r"const %s = `(.*?)`;" % name, src, re.S).group(1)
        self.dir = tempfile.TemporaryDirectory()
        Path(self.dir.name, "bdai_display.py").write_text(block("DISPLAY_PY"))
        Path(self.dir.name, "bdai_mpl_backend.py").write_text(block("BACKEND_PY"))
        self.sent = []
        js = types.ModuleType("js")
        js.bdaiShow = lambda kind, payload, height: self.sent.append((kind, payload, height))
        self.saved = {k: sys.modules.get(k) for k in ("js", "bdai_display", "IPython", "IPython.display")}
        self.saved_meta, self.saved_path = list(sys.meta_path), list(sys.path)
        self.saved_env = os.environ.get("MPLBACKEND")
        for k in ("bdai_display", "IPython", "IPython.display"):
            sys.modules.pop(k, None)
        sys.modules["js"] = js
        exec(block("SETUP_PY").replace("/home/pyodide/.bdai", self.dir.name), {})
        import builtins
        self.display, self.HTML = builtins.display, builtins.HTML

    def tearDown(self):
        import builtins, sys
        sys.meta_path[:], sys.path[:] = self.saved_meta, self.saved_path
        for k, v in self.saved.items():
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v
        del builtins.display, builtins.HTML
        if self.saved_env is None:
            os.environ.pop("MPLBACKEND", None)
        else:
            os.environ["MPLBACKEND"] = self.saved_env
        self.dir.cleanup()

    def test_display_html(self):
        from IPython.display import HTML, display
        display(HTML("<b>hi</b>"), 42)
        self.display(self.HTML("<i>x</i>"))
        self.assertEqual(self.sent, [("html", "<b>hi</b>", 0), ("html", "<i>x</i>", 0)])

    def test_matplotlib_figures_are_sent_as_png(self):
        try:
            import matplotlib
        except ImportError:
            self.skipTest("matplotlib is not installed")
        import base64, subprocess, sys
        # A fresh process, so this backend is the one matplotlib picks.
        code = ("import os, sys, types\n"
                f"sys.path.insert(0, {self.dir.name!r})\n"
                "js = types.ModuleType('js'); js.bdaiShow = lambda k, p, h: print(k, p[:11])\n"
                "sys.modules['js'] = js\n"
                "os.environ['MPLBACKEND'] = 'module://bdai_mpl_backend'\n"
                "import matplotlib.pyplot as plt, bdai_display\n"
                "plt.plot([1, 2], [3, 4]); plt.show()\n"
                "plt.figure(); plt.bar(['a'], [1])\n"
                "bdai_display.flush_figures()\n"
                "import matplotlib; print(matplotlib.get_backend())\n")
        out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120)
        self.assertEqual(out.returncode, 0, out.stderr)
        png = base64.b64encode(b"\x89PNG\r\n\x1a\n").decode()[:11]     # every PNG starts so
        self.assertEqual(out.stdout.split("\n"), [f"image {png}", f"image {png}", "module://bdai_mpl_backend", ""])


class ErrKeepGoingTests(unittest.TestCase):
    def test_err_true_shows_red_and_carries_on(self):
        r = run('# error but doesn\'t terminate\nerr(true, "this is an error...")\nprint("Hi")')
        self.assertTrue(r["ok"], r.get("error"))
        self.assertEqual(r["output"], [{"type": "text", "text": "this is an error...", "level": "error"},
                                       {"type": "text", "text": "Hi"}])
        self.assertEqual(output('err(true, "bad", "ValueError")\nprint(1)'), ["bad", "1"])
        # err(false, ...) and plain err(...) still stop
        for src in ('err(false, "stop")\nprint("never")', 'err("stop")\nprint("never")'):
            r = run(src)
            self.assertEqual((r["output"], r["error"]["kind"], r["error"]["message"]), ([], "Error", "stop"))
        self.assertEqual(error_of('err(true)')["kind"], "TypeError")
        self.assertEqual(error_of('err("a", "ValueError", 3)')["kind"], "TypeError")


class RootTests(unittest.TestCase):
    def test_any_root(self):
        self.assertEqual(output('print(root(100, 100), root(27, 3), root(16, 4), root(2, 2), root(1000000, 6), '
                                'root(10 ** 30, 3), root(0, 5), root(32, -5), root(9, 0.5))'),
                         ["1.047129 3 2 1.414214 10 10000000000 0 0.5 81"])
        # odd roots of negatives are real; even ones are complex, like sqrt
        self.assertEqual(output('print(root(-8, 3), root(-27, 3) ** 3, root(-4, 2), root(-4, 2) == sqrt(-4), root(-16, 4))'),
                         ["-2 -27 2i true 1.414214 + 1.414214i"])
        self.assertEqual(output('print(root(8i, 3), root(5 + 4j, 2), root(4 + 1@e, 2), derivative((x) ==> root(x, 3), 8))'),
                         ["1.732051 + 1i 2 + 1j 2 + 0.25@e 0.083333"])
        for src, kind in (("root(8, 0)", "ZeroDivisionError"), ('root("a", 2)', "TypeError"),
                          ("root(8)", "TypeError"), ("root(3 + 4j, 2)", "ValueError")):
            with self.subTest(src=src):
                self.assertEqual(error_of(src)["kind"], kind)


class PlotTests(unittest.TestCase):
    def spec(self, src):
        r = run(src)
        self.assertTrue(r["ok"], r.get("error"))
        charts = [o["spec"] for o in r["output"] if o["type"] == "chart"]
        self.assertEqual(len(charts), 1)
        return charts[0]

    def test_a_function_over_a_range(self):
        s = self.spec('plot((x) ==> x ** 2, -3, 3, {title: "Squares", points: 7})')
        self.assertEqual((s["kind"], s["x"], s["series"], s["title"], s["x_label"]),
                         ("plot", [-3, -2, -1, 0, 1, 2, 3], {"f": [9, 4, 1, 0, 1, 4, 9]}, "Squares", "x"))
        s = self.spec('define sq(x) { return x * x }\nplot(sq)')
        self.assertEqual((s["x"][0], s["x"][-1], len(s["x"]), list(s["series"])), (-10, 10, 200, ["sq"]))

    def test_several_functions(self):
        self.assertEqual(list(self.spec('plot({sin: sin, cos: cos}, 0, 2 * pi)')["series"]), ["sin", "cos"])
        self.assertEqual(list(self.spec('f = (x) ==> x\nplot([f, (x) ==> 2 * x, sin])')["series"]), ["f1", "f2", "sin"])

    def test_gaps_breaks_and_spikes(self):
        s = self.spec('plot(sqrt, -1, 1, {points: 5})')        # sqrt of a negative: no point
        self.assertEqual(s["series"]["sqrt"][:2], [None, None])
        s = self.spec('plot((x) ==> 1 / x, -1, 1, {points: 5})')  # 1 / 0: a gap, not an error
        self.assertEqual(s["series"]["f"][2], None)
        s = self.spec('plot(tan, -3, 3)')
        self.assertEqual(len(s["breaks"]["tan"]), 2)             # at -pi / 2 and pi / 2
        self.assertLess(s["y_range"][1], 20)                     # the spikes are cut off
        s = self.spec('plot(exp, -10, 10)')
        self.assertEqual((s["breaks"], s["y_range"]), ({}, None))  # smooth: nothing cut or broken

    def test_mistakes(self):
        for src, kind in (('plot((x) ==> "a")', "TypeError"), ("plot(5)", "TypeError"), ("plot(sin, 3)", "TypeError"),
                          ("plot(sin, 3, 1)", "ValueError"), ("plot(sin, 0, 1, {points: 1})", "ValueError"),
                          ("plot((x, y) ==> x)", "TypeError")):
            with self.subTest(src=src):
                self.assertEqual(error_of(src)["kind"], kind)
        self.assertIn("failed at every x", error_of('plot((x) ==> err("no"))')["message"])


class Plot3DTests(unittest.TestCase):
    def spec(self, src):
        r = run(src)
        self.assertTrue(r["ok"], r.get("error"))
        return r["output"][0]["spec"]

    def test_a_surface(self):
        s = self.spec('plot3d((x, y) ==> x * y, -1, 1, {points: 5, title: "Saddle", z_label: "height"})')
        self.assertEqual((s["kind"], s["x"], s["y"], s["title"], s["x_label"], s["z_label"]),
                         ("surface", [-1, -0.5, 0, 0.5, 1], [-1, -0.5, 0, 0.5, 1], "Saddle", "x", "height"))
        self.assertEqual((s["z"][0], s["z"][4][4]), ([1, 0.5, 0, -0.5, -1], 1))   # z[j][i] is f(x[i], y[j])
        s = self.spec('plot3d((x, y) ==> x, 0, 1, {y_from: 5, y_to: 6, points: 5})')
        self.assertEqual((s["y"][0], s["y"][-1], len(s["x"])), (5, 6, 5))
        self.assertEqual((self.spec('plot3d((x, y) ==> 0)')["x"][0], len(self.spec('plot3d((x, y) ==> 0)')["x"])), (-5, 40))

    def test_holes_and_points(self):
        s = self.spec('plot3d((x, y) ==> sqrt(1 - x * x - y * y), -1, 1, {points: 5})')
        self.assertIsNone(s["z"][0][0])                          # outside the circle: a hole
        self.assertEqual(s["z"][2][2], 1)
        s = self.spec('plot3d([[0, 0, 0], [1, 2, 3]], {title: "P"})')
        self.assertEqual((s["kind"], s["points"], s["title"]), ("points3d", [[0, 0, 0], [1, 2, 3]], "P"))

    def test_mistakes(self):
        for src, kind in (("plot3d(5)", "TypeError"), ("plot3d([[1, 2]])", "TypeError"),
                          ("plot3d(sin, 1)", "TypeError"), ("plot3d((x, y) ==> x, 1, 0)", "ValueError"),
                          ("plot3d((x, y) ==> x, 0, 1, {points: 200})", "ValueError"),
                          ('plot3d((x, y) ==> "a")', "TypeError"), ("plot3d((x) ==> x)", "TypeError"),
                          ("plot3d([])", "ValueError")):
            with self.subTest(src=src):
                self.assertEqual(error_of(src)["kind"], kind)

    def test_3d_lines(self):
        s = self.spec('plot3d((t) ==> [t, 2 * t, 3], 0, 1, {points: 3, title: "L"})')
        self.assertEqual((s["kind"], s["t"], s["curves"], s["title"]),
                         ("line3d", [0, 0.5, 1], {"f": [[0, 0, 3], [0.5, 1, 3], [1, 2, 3]]}, "L"))
        s = self.spec("plot3d((t) ==> [cos(t), sin(t), t])")             # t from 0 to 2 pi, 300 points
        self.assertEqual((len(s["t"]), s["t"][-1]), (300, 2 * math.pi))
        s = self.spec("plot3d({a: (t) ==> [t, 0, 0], b: (t) ==> [0, t, sqrt(t)]}, -1, 1, {points: 3})")
        self.assertEqual(s["curves"], {"a": [[-1, 0, 0], [0, 0, 0], [1, 0, 0]], "b": [None, [0, 0, 0], [0, 1, 1]]})
        s = self.spec("plot3d([[0, 0, 0], [1, 1, 1]], {line: true})")    # points joined
        self.assertEqual((s["kind"], s["t"], s["curves"]), ("line3d", None, {"line": [[0, 0, 0], [1, 1, 1]]}))
        for src, kind in (("plot3d((t) ==> [t, t])", "TypeError"), ("plot3d((t) ==> [t, 1 / 0, t])", "ZeroDivisionError"),
                          ("plot3d((t) ==> [t, t, t], 0, 1, {points: 1})", "ValueError")):
            with self.subTest(src=src):
                self.assertEqual(error_of(src)["kind"], kind)


class VectorFieldTests(unittest.TestCase):
    def spec(self, src):
        r = run(src)
        self.assertTrue(r["ok"], r.get("error"))
        return r["output"][0]["spec"]

    def test_an_arrow_at_each_grid_point(self):
        s = self.spec('plot3d((x, y, z) ==> [-y, x, 0], -2, 2, {points: 3, title: "Whirl"})')
        self.assertEqual((s["kind"], len(s["arrows"]), s["title"], s["normalize"]), ("field3d", 27, "Whirl", False))
        self.assertEqual(s["arrows"][0], [-2, -2, -2, 2, -2, 0])             # [x, y, z, u, v, w]
        self.assertEqual(s["ranges"], {"x": [-2, 2], "y": [-2, 2], "z": [-2, 2]})
        s = self.spec("plot3d((x, y, z) ==> [x, y, z])")                    # -5 to 5, 7 a side
        self.assertEqual((len(s["arrows"]), s["ranges"]["x"]), (343, [-5, 5]))
        s = self.spec("plot3d((x, y, z) ==> [1, 0, 0], 0, 1, {points: 2, z_from: 5, z_to: 6, normalize: true})")
        self.assertEqual((s["ranges"]["z"], s["arrows"][0][:3], s["normalize"]), ([5, 6], [0, 0, 5], True))

    def test_no_arrow_where_there_is_no_value(self):
        s = self.spec("plot3d((x, y, z) ==> [1 / x, 0, 0], -1, 1, {points: 3})")
        self.assertEqual(len(s["arrows"]), 18)                               # none at x = 0

    def test_mistakes(self):
        for src, kind in (("plot3d((x, y, z) ==> [x, y], -1, 1)", "TypeError"),
                          ("plot3d((x, y, z) ==> [1 / 0, 0, 0])", "ZeroDivisionError"),
                          ("plot3d((x, y, z) ==> [x, y, z], 0, 1, {points: 20})", "ValueError"),
                          ("plot3d((x, y, z) ==> [x, y, z], 0, 1, {z_from: 5, z_to: 3})", "ValueError"),
                          ("plot3d((x, y, z) ==> [x, y, z], 1)", "TypeError")):
            with self.subTest(src=src):
                self.assertEqual(error_of(src)["kind"], kind)


class PiecewiseTests(unittest.TestCase):
    def test_first_true_piece(self):
        self.assertEqual(output("f = (x) ==> piecewise { x < 0: -x, x < 2: x ** 2, else: 4 }\n"
                                "print(f(-3), f(1.5), f(5))"), ["3 2.25 4"])
        self.assertEqual(output("define tax(n) {\n  return piecewise {\n    n <= 100: 0\n    n <= 500: (n - 100) * 0.2\n"
                                "    else: 80 + (n - 500) * 0.4\n  }\n}\nprint(tax(50), tax(300), tax(600))"), ["0 40 120"])
        self.assertEqual(output("g = (x) ==> piecewise { x < 0: 0; else: x }\nprint(g(-1), g(2))"), ["0 2"])

    def test_only_the_chosen_piece_runs(self):
        self.assertEqual(output("h = (x) ==> piecewise { x != 0: 1 / x, else: 0 }\nprint(h(0), h(4))"), ["0 0.25"])

    def test_no_piece_fits(self):
        self.assertEqual(error_of("s = (x) ==> piecewise { x > 0: 1 }\nprint(s(-1))")["kind"], "ValueError")
        spec = run("plot((x) ==> piecewise { x > 0: x }, -1, 1, {points: 5})")["output"][0]["spec"]
        self.assertEqual(spec["series"]["f"][:2], [None, None])            # a gap in the plot

    def test_mistakes(self):
        for src in ("f = piecewise { else: 1, 1 > 0: 2 }", "f = piecewise { }", "f = piecewise { 1 > 0: 1 2 > 0: 2 }",
                    "piecewise = 3"):
            with self.subTest(src=src):
                self.assertEqual(error_of(src)["kind"], "SyntaxError")


class CalculusTests(unittest.TestCase):
    def value(self, expr):
        return output(f"print({expr})")[0]

    def check(self, cases):
        for expr, want in cases:
            with self.subTest(expr=expr):
                self.assertEqual(self.value(expr), want)

    def test_derivative(self):
        self.check([("derivative((x) ==> x ** 2, 3)", "6"), ("derivative(sin, 0)", "1"), ("derivative(asin, 0.5)", "1.154701"),
                    ("derivative((x) ==> x ** 3, 1, 2)", "6"), ("derivative((x) ==> x ** 3, 1, 3)", "6"),
                    ("derivative((x) ==> x ** 4, 1, 4)", "24"), ("derivative(exp, 1, 2)", "2.718282"),
                    ("derivative((x) ==> abs(x), -2)", "-1"), ("derivative(floor, 0.5)", "0"),
                    ("derivative((x) ==> piecewise { x < 0: -x, else: x * x }, 3)", "6"),
                    ("derivative((x) ==> 7, 1)", "0")])
        self.assertEqual(error_of("print(derivative(sin, 0, 5))")["kind"], "ValueError")
        self.assertIn("no slope at -1", error_of("print(derivative(sqrt, -1))")["message"])

    def test_gradient(self):
        self.check([("gradient((x, y) ==> x * x * y, [3, 2])", "[12, 9]"),
                    ("gradient((x, y) ==> floor(x) + y * y, [0.5, 3])", "[0, 6]")])

    def test_integral(self):
        self.check([("integral((x) ==> x ** 2, 0, 3)", "9"), ("integral(sin, 0, pi)", "2"),
                    ("integral((x) ==> 1 / sqrt(x), 0, 1)", "2"), ("integral(log, 0, 1)", "-1"),
                    ("integral((x) ==> exp(-x), 0, inf)", "1"), ("abs(integral((x) ==> 1 / (1 + x * x), -inf, inf) - pi) < 1e-9", "true"),
                    ("integral((x) ==> exp(-x * x), -inf, inf) - sqrt(pi) < 1e-9", "true"),
                    ("integral((x) ==> x, 3, 0)", "-4.5"), ("integral(cos, 1, 1)", "0")])
        self.assertEqual(error_of("print(integral((x) ==> 1 / x, 0, 1))")["kind"], "ValueError")
        self.assertEqual(error_of("print(integral(sqrt, -1, 1))")["kind"], "ValueError")

    def test_limit(self):
        self.check([("limit((x) ==> sin(x) / x, 0)", "1"), ("limit((x) ==> (x * x - 1) / (x - 1), 1)", "2"),
                    ("limit((x) ==> (1 + 1 / x) ** x, inf)", "2.718282"), ('limit((x) ==> 1 / x, 0, "right")', "inf"),
                    ('limit((x) ==> 1 / x, 0, "left")', "-inf"), ('limit(sqrt, 0, "right")', "0"),
                    ("limit((x) ==> 1 / x, inf)", "0"), ("limit((x) ==> x ** 2, inf)", "inf"),
                    ("limit((x) ==> x * sin(1 / x), 0)", "0"), ("limit((x) ==> (exp(x) - 1) / x, 0)", "1")])
        self.assertIn("from the left", error_of("print(limit((x) ==> 1 / x, 0))")["message"])
        self.assertEqual(error_of("print(limit((x) ==> sin(1 / x), 0))")["kind"], "ValueError")
        self.assertEqual(error_of('print(limit(sin, 0, "up"))')["kind"], "ValueError")

    def test_solve(self):
        self.check([("solve((x) ==> x ** 2 - 2, 1)", "1.414214"), ("abs(solve(cos, 0, 3) - pi / 2) < 1e-11", "true"),
                    ("solve((x) ==> x ** 3 - x - 2, 1)", "1.52138"), ("abs(solve((x) ==> exp(x) - 5, 0, 5) - log(5)) < 1e-11", "true")])
        self.assertEqual(error_of("print(solve((x) ==> x * x + 1, 0))")["kind"], "ValueError")
        self.assertIn("opposite", error_of("print(solve(sin, 1, 2))")["message"])

    def test_sigma_and_product(self):
        self.check([("sigma((k) ==> k ** 2, 1, 4)", "30"), ("product((k) ==> k, 1, 5)", "120"),
                    ("sigma((k) ==> 1 / 2 ** k, 0, 50)", "2"), ("sigma((k) ==> k, 5, 1)", "0")])
        self.assertEqual(error_of('print(sigma((k) ==> "a", 1, 2))')["kind"], "TypeError")


class MoreMathTests(unittest.TestCase):
    def test_functions(self):
        got = output("print(asin(1) == pi / 2, acos(1), atan2(1, -1) == 3 * pi / 4, cosh(0), atanh(0.5), sec(0), cot(pi / 4))\n"
                     "print(erf(1), gamma(5), log2(8), log(8, 2), log(100, 10), log(e), degrees(pi), radians(180) == pi)\n"
                     "print(sign(-3), sign(0), clamp(15, 0, 10), hypot(3, 4), hypot([1, 2, 2]), inf > 10 ** 300, -inf)")
        self.assertEqual(got, ["true 0 true 1 0.549306 1 1", "0.842701 24 3 3 2 1 180 true", "-1 0 10 5 3 true -inf"])
        self.assertEqual(error_of("print(asin(2))")["kind"], "ValueError")     # sine never reaches 2

    def test_whole_numbers(self):
        got = output("print(factorial(5), factorial(0), gcd(12, 18), gcd([8, 12, 20]), lcm(4, 6), comb(5, 2), perm(5, 2))\n"
                     "print(is_prime(97), is_prime(1), primes(20), factors(60), divisors(12))")
        self.assertEqual(got, ["120 1 6 4 12 10 20", "true false [2, 3, 5, 7, 11, 13, 17, 19] [2, 2, 3, 5] [1, 2, 3, 4, 6, 12]"])
        for src, kind in (("factorial(-1)", "ValueError"), ("factorial(2.5)", "TypeError"), ("primes(10 ** 7)", "ValueError")):
            with self.subTest(src=src):
                self.assertEqual(error_of(f"print({src})")["kind"], kind)

    def test_lists_and_polynomials(self):
        got = output("print(linspace(0, 1, 5), variance([1, 2, 3, 4]), mode([1, 2, 2, 3]), mode([\"a\", \"b\", \"b\"]))\n"
                     "print(poly_roots([1, 0, -4]), poly_roots([1, 0, 1]), poly_roots([1, -6, 11, -6]), poly_roots([2, -3]))")
        self.assertEqual(got, ["[0, 0.25, 0.5, 0.75, 1] 1.25 2 b", "[-2, 2] [-1i, 1i] [1, 2, 3] [1.5]"])
        self.assertEqual(error_of("print(poly_roots([0, 5]))")["kind"], "ValueError")

    def test_power_of_decimals(self):
        self.assertEqual(output("print(1.0001 ** 5000 > 1)"), ["true"])        # decimals may have big exponents
        self.assertEqual(error_of("print(2 ** 2000)")["message"], "Exponent too large")
        self.assertEqual(error_of("print(10.0 ** 400)")["kind"], "ValueError")


class ChainedComparisonTests(unittest.TestCase):
    def test_chains_like_python(self):
        self.assertEqual(output("print(0 <= 5 <= 10, 0 <= 11 <= 10, 1 < 2 < 3 < 4, 3 > 2 > 1, 1 < 5 < 3, 1 == 1 == 1)"),
                         ["true false true true false true"])
        self.assertEqual(output("print(2 in [1, 2] == true)"), ["false"])     # (2 in l) and (l == true)

    def test_middle_once_and_stops_early(self):
        self.assertEqual(output("n = 0\ndefine bump() { n += 1\nreturn 5 }\nprint(0 < bump() < 10, n)"), ["true 1"])
        self.assertEqual(output("define loud() { print(\"ran\")\nreturn 1 }\nprint(1 > 2 < loud())"), ["false"])

    def test_in_piecewise_and_with_groups(self):
        self.assertEqual(output("f = x ==> piecewise {\n  x < 0: x ** 2,\n  0 <= x <= 10: x,\n  else: 2*x\n}\n"
                                "print(f(-2), f(5), f(20))"), ["4 5 40"])
        self.assertEqual(output("a = -1\nb = -2\nprint((a and b) < 0 < 5, -5 < (a or b) < 0)"), ["true true"])


class AlgebraTests(unittest.TestCase):
    def solved(self, *exprs):
        return output("\n".join(f"print({e})" for e in exprs))

    def test_one_variable(self):
        self.assertEqual(self.solved('algebra.solve("3x = 2")', 'algebra.solve("2x + 3 = x - 5")', 'algebra.solve("0.5x = 2")',
                                     'algebra.solve("2(x + 1) = 3(x - 1)")', 'algebra.solve("x/3 + 1 = 2")'),
                         ["[0.666667]", "[-8]", "[4]", "[5]", "[3]"])
        self.assertEqual(self.solved('algebra.solve("x**2 - 5x + 6 = 0")', 'algebra.solve("x^2 = 2")', 'algebra.solve("x**2 - 2x + 1")',
                                     'algebra.solve("3x**2 + 4x + 3 = 0")', 'algebra.solve("x + 1 = x + 2")'),
                         ["[2, 3]", "[-1.414214, 1.414214]", "[1]", "[-0.666667 - 0.745356i, -0.666667 + 0.745356i]", "[]"])

    def test_higher_degree(self):
        self.assertEqual(self.solved('algebra.solve("x**3 - 6x**2 + 11x - 6 = 0")', 'algebra.solve("x**4 = 16")',
                                     'algebra.solve("(x - 1)(x + 2)(2x - 3) = 0")', 'algebra.solve("x**3 = 8x")',
                                     'algebra.solve("x**3 - x - 2 = 0")[0]'),
                         ["[1, 2, 3]", "[-2, 2, -2i, 2i]", "[-2, 1, 1.5]", "[-2.828427, 0, 2.828427]", "1.52138"])

    def test_systems_and_subjects(self):
        self.assertEqual(self.solved('algebra.solve(["x + y = 3", "x - y = 1"])',
                                     'algebra.solve(["2a + b - c = 8", "-3a - b + 2c = -11", "-2a + b + 2c = -3"])',
                                     'algebra.solve("2x + 3y = 6", "x")'),
                         ["{x: 2, y: 1}", "{a: 2, b: 3, c: -1}", '["-3y/2 + 3"]'])

    def test_expand_and_factor(self):
        self.assertEqual(self.solved('algebra.expand("(x + 1)**2")', 'algebra.expand("(a + b)(a - b)")', 'algebra.expand("(x + y)^3")',
                                     'algebra.expand("x/2 + x/3")'),
                         ["x**2 + 2x + 1", "a**2 - b**2", "x**3 + 3x**2*y + 3x*y**2 + y**3", "5x/6"])
        self.assertEqual(self.solved('algebra.factor("x**2 - 5x + 6")', 'algebra.factor("2x**3 - 2x")', 'algebra.factor("x**2 + 1")',
                                     'algebra.factor("6x**2 - x - 2")', 'algebra.factor("x**3 - 2x**2 + x")', 'algebra.factor("x**4 - 1")'),
                         ["(x - 2)(x - 3)", "2x(x + 1)(x - 1)", "x**2 + 1", "(2x + 1)(3x - 2)", "x(x - 1)**2", "(x + 1)(x - 1)(x**2 + 1)"])

    def test_steps_give_the_working(self):
        self.assertEqual(output('r = algebra.steps("3x = 2")'), [])          # nothing printed
        self.assertEqual(output('r = algebra.steps("3x = 2")\nprint(r)'),
                         ["Solve 3x = 2\nEverything on one side: 3x - 2 = 0\n3x = 2\nx = 2 / 3\n"
                          "x = 2/3 (about 0.666667)"])
        self.assertEqual(output('print(type(algebra.steps("3x = 2")))'), ["string"])
        lines = output('print(algebra.steps("3x**2 + 4x + 3 = 0"))')[0].split("\n")
        self.assertIn("Discriminant b**2 - 4ac = -20: negative, so two complex solutions", lines)
        self.assertNotIn("Everything on one side: 3x**2 + 4x + 3 = 0", lines)        # already = 0

    def test_mistakes(self):
        for src, kind in (('algebra.solve("3x**2+4x=3=0")', "SyntaxError"), ('algebra.solve("1/x = 2")', "ValueError"),
                          ('algebra.solve("x + y = 2")', "ValueError"), ('algebra.solve("x = x")', "ValueError"),
                          ('algebra.solve("3x $ 2")', "SyntaxError"), ("algebra.solve(5)", "TypeError"),
                          ('algebra.solve(["x + y = 1", "2x + 2y = 2"])', "ValueError"),
                          ('algebra.solve(["x*y = 1", "x = 2"])', "ValueError"), ('algebra.expand("x = 2")', "ValueError"),
                          ('algebra.solve("(x + 1 = 2")', "SyntaxError"), ('algebra.solve("x = 2", "y")', "ValueError")):
            with self.subTest(src=src):
                self.assertEqual(error_of(f"print({src})")["kind"], kind)

    def test_help_lists_the_module(self):
        self.assertEqual(output("help(algebra)")[:2], ["module algebra:", "  algebra.solve(equation, variable?)"])


class CourseTests(unittest.TestCase):
    """The BDAI Course in DSL Studio: every code sample must still do what its lesson says."""

    def test_lessons_in_order(self):
        from bdai.dsl.course import lessons
        found = lessons()
        self.assertGreaterEqual(len(found), 14)
        self.assertEqual([l["number"] for l in found], list(range(1, len(found) + 1)))
        for lesson in found:
            with self.subTest(lesson=lesson["slug"]):
                self.assertTrue(lesson["title"] and lesson["summary"] and lesson["minutes"] > 0)
                self.assertTrue(lesson["markdown"].startswith("# "), "a lesson starts with its title")
                self.assertNotIn("---\ntitle:", lesson["markdown"])

    def test_every_sample_runs(self):
        from bdai.dsl.course import lessons, samples
        count = 0
        for lesson in lessons():
            for i, sample in enumerate(samples(lesson["markdown"])):
                if "norun" in sample["flags"]:
                    continue
                count += 1
                with self.subTest(lesson=lesson["slug"], sample=i, code=sample["code"][:60]):
                    result = run(sample["code"], sample["answers"])
                    if "error" in sample["flags"]:
                        self.assertFalse(result["ok"], "this sample shows an error on purpose")
                        self.assertNotEqual(result["error"]["kind"], "SyntaxError", "it must run, then fail")
                    else:
                        self.assertTrue(result["ok"], result["error"] and result["error"]["pretty"])
        self.assertGreater(count, 50)

    def test_norun_samples_still_parse(self):
        from bdai.dsl.course import lessons, samples
        for lesson in lessons():
            for sample in samples(lesson["markdown"]):
                if "norun" in sample["flags"]:
                    with self.subTest(code=sample["code"][:60]):
                        parse(sample["code"])


class InlineMathTests(unittest.TestCase):
    """inline: an expression written as maths notation (MathML + Unicode text)."""

    def math(self, src):
        result = run(src)
        self.assertTrue(result["ok"], result["error"] and result["error"]["pretty"])
        return [o for o in result["output"] if o["type"] == "math"]

    def text(self, src):
        return self.math(src)[0]["text"]

    def test_shapes(self):
        self.assertEqual(self.text("inline sqrt(a)"), "√a")
        self.assertEqual(self.text("inline (-b + sqrt(b ** 2 - 4 * a * c)) / (2 * a)"), "(−b + √(b² − 4ac))/(2a)")
        self.assertEqual(self.text("inline root(27, 3)"), "³√27")
        self.assertEqual(self.text("inline abs(x - 1) + floor(y) + factorial(n)"), "|x − 1| + ⌊y⌋ + n!")
        self.assertEqual(self.text("inline exp(-x ** 2) + log(x, 2) + asin(x)"), "e^(−x²) + log₂(x) + sin⁻¹(x)")
        self.assertEqual(self.text("inline theta_1 + alpha * x_2 + pi"), "θ₁ + αx₂ + π")
        self.assertEqual(self.text("inline integral((t) ==> t ** 2, 0, 1)"), "∫₀¹ t² dt")

    def test_brackets_come_back_only_where_needed(self):
        self.assertEqual(self.text("inline (a - b) * (c + d)"), "(a − b)(c + d)")
        self.assertEqual(self.text("inline a - (b - c) + (d + e)"), "a − (b − c) + d + e")
        self.assertEqual(self.text("inline (a / b) ** 2 + (-y) ** 2 + 2 * z + 3 * -x"), "(a/b)² + (−y)² + 2z + 3(−x)")
        self.assertEqual(self.text("inline 0 <= x <= 10"), "0 ≤ x ≤ 10")

    def test_mathml(self):
        part = self.math("inline sqrt(b ** 2 - 4) / (2 * a)")[0]["parts"][0]
        self.assertTrue(part["mathml"].startswith('<math displaystyle="true"><mfrac><msqrt>'))
        self.assertIn("<msup><mi>b</mi><mn>2</mn></msup>", part["mathml"])
        for src in ("inline sigma((k) ==> 1 / k, 1, n)", "inline piecewise { x < 0: -x, else: x }",
                    "inline [[1, 2], [3, 4]]", "inline comb(n, k)", "inline limit((x) ==> 1 / x, inf)"):
            with self.subTest(src=src):
                self.assertTrue(self.math(src)[0]["parts"][0]["mathml"].startswith("<math"))

    def test_text_is_escaped_in_mathml(self):
        mathml = self.math('inline "<b>hi</b>" + x')[0]["parts"][0]["mathml"]
        self.assertNotIn("<b>", mathml)
        self.assertIn("&lt;b&gt;", mathml)

    def test_equation_and_bare_equals(self):
        self.assertEqual(self.text("inline a ** 2 + b ** 2 = c ** 2"), "a² + b² = c²")
        self.assertEqual(self.text("inline 1 / 3 + 1 / 6 ="), "1/3 + 1/6 = 0.5")
        self.assertEqual(self.text("inline sqrt(2) * pi ="), "√2·π = 4.442883")
        self.assertEqual(self.text("inline 2 - 5 ="), "2 − 5 = −3")
        result = run("inline x ** 2 =")
        self.assertFalse(result["ok"])          # a bare = runs it, and x has no value

    def test_in_print_and_as_a_value(self):
        line = self.math('r = 3\nprint("Area:", inline pi * r ** 2 =, "cm²")')[0]
        self.assertEqual(line["text"], "Area: πr² = 28.274334 cm²")
        self.assertEqual([("mathml" in p) for p in line["parts"]], [False, True, False])
        result = run("f = inline x ** 2\nprint(type(f), str(f))")
        self.assertEqual(result["output"][0]["text"], "math x²")
        self.assertEqual(self.math("f = inline x ** 2\nf2 = f"), [])   # only shown when asked

    def test_mistakes(self):
        self.assertFalse(run("inline").get("ok"))
        result = run("inline {a: 1}")
        self.assertIn("a dict", result["error"]["message"])

    def test_letters_in_a_formula_are_not_unknown_names(self):
        self.assertEqual(lint_check("inline x ** 2 + y"), [])
        self.assertEqual(len(lint_check("inline x ** 2 =")), 1)      # a bare = runs it


class InlineMatrixAndIntegralTests(unittest.TestCase):
    def text(self, src):
        result = run(src)
        self.assertTrue(result["ok"], result["error"] and result["error"]["pretty"])
        return [o["text"] for o in result["output"] if o["type"] == "math"]

    def test_matrices(self):
        self.assertEqual(self.text("inline [[a, b], [c, d]]"), ["[a b; c d]"])
        self.assertEqual(self.text("inline det([[a, b], [c, d]]) = a * d - b * c"), ["|a b; c d| = ad − bc"])
        src = "M(2 * 2) = row1: [2, 0] row2: [0, 3]\nm(2 * 1) = row1: [5] row2: [6]\n"
        self.assertEqual(self.text(src + "inline M @ m =\ninline M.T + M.inverse() =\ninline M.det() ="),
                         ["M·m = [10; 18]", "Mᵀ + M⁻¹ = [2.5 0; 0 3.333333]", "det(M) = 6"])
        result = run(src + "inline M =")
        self.assertIn("<mtable><mtr><mtd><mn>2</mn>", result["output"][0]["parts"][0]["mathml"])

    def test_integrals(self):
        self.assertEqual(self.text("inline integral((x) ==> x ** 2, 0, 3) ="), ["∫₀³ x² dx = 9"])
        self.assertEqual(self.text("inline integral(sin, 0, pi) ="), ["∫₀^π sin(x) dx = 2"])
        self.assertEqual(self.text("inline integral((t) ==> exp(-t), 0, inf) ="), ["∫₀^∞ e^(−t) dt = 1"])
        self.assertEqual(self.text("inline integral((x) ==> x ** 2, a, b) = (b ** 3 - a ** 3) / 3"),
                         ["∫ₐ^b x² dx = (b³ − a³)/3"])
        self.assertEqual(self.text("inline integral((y) ==> integral((x) ==> x * y, 0, 1), 0, 2) ="),
                         ["∫₀² ∫₀¹ xy dx dy = 1"])
        self.assertEqual(self.text("inline integral((x) ==> x + 1, 0, 1)"), ["∫₀¹ (x + 1) dx"])



class InlineBackslashTests(unittest.TestCase):
    r"""inline x = \\ -- an optional \\ after a bare =, anywhere a bare = can go."""

    def test_optional_backslashes(self):
        for src, want in [(r"inline sqrt(2) * pi = \\", ["√2·π = 4.442883"]),
                          ("inline sqrt(2) * pi =", ["√2·π = 4.442883"]),
                          (r"inline 1 / 2 =\\", ["1/2 = 0.5"]),
                          ("inline 1 / 2 = \\\\\ninline 1 / 4 =", ["1/2 = 0.5", "1/4 = 0.25"]),
                          (r"inline 1 / 2 = \\; inline 1 / 4 = \\", ["1/2 = 0.5", "1/4 = 0.25"]),
                          ('r = 3\nprint("Area:", inline pi * r ** 2 = \\\\, "cm²")', ["Area: πr² = 28.274334 cm²"]),
                          ('r = 3\nprint("Area:", inline pi * r ** 2 =, "cm²")', ["Area: πr² = 28.274334 cm²"]),
                          (r"print(inline 1 / 2 = \\)", ["1/2 = 0.5"]),
                          ("x = [inline 1 / 2 = \\\\]\nprint(len(x))", ["1"])]:
            with self.subTest(src=src):
                result = run(src)
                self.assertTrue(result["ok"], result["error"] and result["error"]["pretty"])
                self.assertEqual([o["text"] for o in result["output"]], want)

    def test_misplaced_backslashes(self):
        for src in (r"inline 1 / 2 = \\ 3", r"x = 2 + \\", r"print(\\)", r"inline 1 / 2 \\"):
            with self.subTest(src=src):
                result = run(src)
                self.assertFalse(result["ok"])
                self.assertEqual(result["error"]["kind"], "SyntaxError")
        self.assertIn("bare =", run(r"x = 2 + \\")["error"]["message"])


class SpecialValueTests(unittest.TestCase):
    def test_null_undefined_nan(self):
        self.assertEqual(output("print(type(null), type(undefined), type(NaN), null, undefined, NaN)"),
                         ["null_type undefined number null undefined NaN"])
        self.assertEqual(output('print(undefined == undefined, undefined == null, undefined === null, NaN == NaN, '
                                'isinstance(null, "null_type"), isinstance(null, "null"))'),
                         ["true true false false true true"])           # == loose, === strict, as in JavaScript
        self.assertEqual(output('if not undefined and not NaN and not null { print("all falsy") }'), ["all falsy"])
        self.assertEqual(output("print([undefined, NaN], {a: undefined}, sqrt(NaN))"), ["[undefined, NaN] {a: undefined} NaN"])
        self.assertIn("can't go in JSON", error_of("print({a: undefined}.dumps())")["message"])
        self.assertEqual(run("inline undefined + NaN")["output"][0]["text"], "undefined + NaN")

    def test_e_notation(self):
        self.assertEqual(output("print(10%e100 == 10 * 10.0 ** 100, 3%e2, 1.5%e-7 * 1%e7, 2%e+3, 2e3, type(3%e2))"),
                         ["true 300 1.5 2000 2000 number"])
        self.assertEqual(output("print(10 % e == 10 % 2.718281828459045, 7 % 3)"), ["true 1"])   # still modulo
        self.assertIn("written with %e: 10%e100", error_of("print(10E100)")["message"])


class EquationSolverTests(unittest.TestCase):
    def test_trig_solve(self):
        self.assertEqual(output('print(trig.solve("2sin(x) = 1"), trig.solve("cos(x) = 0"), trig.solve("sin(x) = 2"))'),
                         ["[0.523599, 2.617994] [1.570796, 4.712389] []"])
        self.assertEqual(output('print(trig.solve("sin(x) = 1"), trig.solve("tan(x) = 0"))'),        # touching, and tan's jumps
                         ["[1.570796] [0, 3.141593]"])
        self.assertEqual(output('print(trig.solve("2sin(x)cos(x) = sin(x)"))'), ["[0, 1.047198, 3.141593, 5.235988]"])
        self.assertEqual(output('print(trig.solve("sin(x) = cos(x)", [0, 10]))'), ["[0.785398, 3.926991, 7.068583]"])
        self.assertEqual(output('print(trig.solve("x**2 - 5x + 6 = 0"), trig.solve(eqtn sin(x) = 0.5))'),
                         ["[2, 3] [0.523599, 2.617994]"])                                   # algebra; an eqtn
        self.assertEqual(output('a = 4\nprint(trig.solve("sin(x) = 2/a"))'), ["[0.523599, 2.617994]"])
        maths = run('inline @{trig.solve("2sin(x) = 1")}\ninline x = @{trig.solve("cos(x) = -1")[0]}')["output"]
        self.assertEqual([o["text"] for o in maths], ["x = π/6, 5π/6", "x = π"])           # kept as fractions of π

    def test_calc_solve(self):
        self.assertEqual(output('print(calc.solve("exp(x) = 5"), calc.solve("log(x) = 2"), calc.solve("x = cos(x)"))'),
                         ["[1.609438] [7.389056] [0.739085]"])
        self.assertEqual(output('print(calc.solve("exp(x) = x + 2"), calc.solve("1/x = 0"), calc.solve("sqrt(x) + x = 6"))'),
                         ["[-1.841406, 1.146193] [] [4]"])
        self.assertEqual(output('print(calc.solve("tan(x) = 1", "x", [0, 7]), calc.solve("sin(x) = 0.5"))'),
                         ["[0.785398, 3.926991] [0.523599, 2.617994]"])

    def test_differential_equations(self):
        self.assertEqual(output("y = calc.solve(\"y' = y\", 0, 1)\nprint(y(1), y(-1), y(0), type(y))"),
                         ["2.718282 0.367879 1 function"])
        self.assertEqual(output("s = calc.solve(\"y'' = -y\", 0, [0, 1])\nprint(s(pi / 2), round(s(1) - sin(1), 6))"),
                         ["1 0"])                                                    # it is sin
        self.assertEqual(output('f = calc.solve("dy/dx = x * y", 0, 1)\nprint(round(f(1) - exp(0.5), 6))'), ["0"])
        self.assertEqual(output("g = calc.solve(\"y' + 2y = 0\", 0, 3)\nprint(round(g(1) - 3 * exp(-2), 6))"), ["0"])
        self.assertEqual(output("h = calc.solve(\"y' = t\", 0, 0)\nprint(h(2))"), ["2"])          # t is the other letter
        self.assertIn("grows without limit", error_of("k = calc.solve(\"y' = y**2\", 0, 1)\nprint(k(2))")["message"])
        self.assertIn("needs y(0)", error_of("p = calc.solve(\"y' = y\", 0, [1, 2])")["message"])
        self.assertTrue(run("s = calc.solve(\"y'' = -y\", 0, [0, 1])\nplot(s, 0, 6)")["ok"])


class LetterTests(unittest.TestCase):
    def test_lcode(self):
        self.assertEqual(output('print(lcode("A"), lcode("a"), lcode("Z"), lcode(1), lcode(26), lcode(2.0))'), ["1 1 26 A Z B"])
        self.assertEqual(output('print([lcode(c) for c in "HELLO"])'), ["[8, 5, 12, 12, 15]"])
        for bad in ['"AB"', '""', '"1"', '0', '27', '1.5', 'true', '[1]']:
            self.assertIn("ValueError", error_of(f"lcode({bad})")["pretty"], bad)

    def test_rletter_and_ritem(self):
        self.assertEqual(output("seed(1)\nxs = [rletter() for i in range(500)]\nprint(len(set(xs)), min(xs), max(xs))"), ["26 A Z"])
        self.assertEqual(output('xs = ["a", "b", "c"]\nprint(ritem(xs) in xs, ritem("xyz") in "xyz", ritem({5}))'), ["true true 5"])
        self.assertIn("ValueError", error_of("ritem([])")["pretty"])
        self.assertIn("rletter() takes", error_of("rletter(3)")["pretty"])

    def test_many(self):
        self.assertEqual(output("print(len(set(rletter() * 26)), len(rletter() * 30))"), ["26 30"])
        self.assertEqual(output('xs = [1, 2, 3]\nprint(sort(ritem(xs) * 3), len(ritem(xs) * 7))'), ["[1, 2, 3] 7"])
        self.assertEqual(output('print(len((rletter()) * 3), type(rletter() * 2))'), ["3 list"])
        self.assertEqual(output("seed(4)\na = rletter() * 4\nseed(4)\nprint(a == rletter() * 4)"), ["true"])
        self.assertIn("ValueError", error_of("rletter() * -1")["pretty"])


class RandomTests(unittest.TestCase):
    def many(self, call, n=400):
        return output(f"seed(3)\nxs = [{call} for i in range({n})]\nprint(min(xs), max(xs), xs[0])")[0].split()

    def test_random(self):
        self.assertEqual(self.many("random()")[:2], ["0", "1"])                  # 0 or 1, both included
        self.assertEqual(self.many("random(1, 6)")[:2], ["1", "6"])
        low, high, one = self.many('random(0, 2, "float", 2)', 3000)
        self.assertEqual((low, high), ("0", "2"))
        self.assertLessEqual(len(one.split(".")[-1]), 2)
        low, high, _ = self.many('random(10, 23, "float")')
        self.assertTrue(10 <= float(low) and float(high) <= 23)
        self.assertEqual(self.many("random(second = 3)")[:2], ["0", "3"])        # named arguments
        self.assertEqual(self.many('random(value = "float", fdigits = 0, first = 5, second = 6)')[:2], ["5", "6"])

    def test_each_run_gets_new_numbers(self):
        outs = {output("print(rdignum(12), random(1, 1000000))")[0] for _ in range(5)}
        self.assertGreater(len(outs), 1)                                   # not the same every run
        self.assertEqual(len({output("seed(5)\nprint(rdignum(12))")[0] for _ in range(3)}), 1)   # seed(n) repeats
        first = Interpreter().run("print(rdignum(12))")
        again = Interpreter().run("print(rdignum(12))", None, first["seed"])  # a replay: the same numbers
        self.assertEqual(first["output"], again["output"])

    def test_rdignum(self):
        out = output('print(rdignum(10), rdignum(10, "float", 2), rdignum(1), rdignum(3, fdigits = 1, value = "float"))')[0]
        whole, two, one, named = out.split()
        self.assertEqual(len(whole), 10)
        self.assertEqual(len(two.split(".")[0]), 10)
        self.assertLessEqual(len(two.split(".")[-1]) if "." in two else 0, 2)   # 2 decimals; 4.50 shows as 4.5
        self.assertEqual(len(one), 1)
        self.assertEqual(len(named.split(".")[0]), 3)
        self.assertLessEqual(len(output('print(rdignum(4, "float"))')[0].split(".")[-1]), 6)

    def test_many_at_once(self):
        out = output('code_arr = rdignum(6, "int") * 100\n'
                     'print(len(code_arr), len(set(code_arr)), min(code_arr) >= 100000, max(code_arr) <= 999999)')
        self.assertEqual(out, ["100 100 true true"])                                  # no two the same
        self.assertEqual(output("print(sort(random(1, 6) * 6))"), ["[1, 2, 3, 4, 5, 6]"])   # every one, once
        self.assertEqual(output("print(len(random(1, 6) * 10))"), ["10"])            # more than 6: repeats
        self.assertEqual(output("print((random(1, 1)) * 10, random() * 0)"), ["10 []"])   # in brackets: times
        self.assertEqual(output('print(len(random(0, 1, "float", 2) * 3), len(random(second = 3) * 4))'), ["3 4"])
        self.assertIn("whole number, 0 or more", error_of("print(random(1, 6) * -1)")["message"])
        self.assertEqual(output("random = (a, b) ==> a + b\nprint(random(1, 2) * 10)"), ["30"])   # your own random

    def test_bad_arguments_are_value_errors(self):
        for code in ("random(10)", "random(5, 2)", 'random(1, 2, "word")', 'random(1, 2, "int", 2)',
                     'random(0, 1, "float", 7)', "random(0.5, 0.7)", "rdignum(0)", 'rdignum(2, "text")'):
            self.assertEqual(error_of(f"print({code})")["kind"], "ValueError", code)
        self.assertEqual(output('n = rdignum(0) *{{if ValueError print("bad digits")}}*'), ["bad digits"])
        self.assertIn("no parameter called 'x'", error_of("print(random(x = 1))")["message"])
        self.assertEqual(output("print(random(5, first = 5))"), ["5"])     # the plain 5 fills second


class InlineVarTests(unittest.TestCase):
    """x = inline_var, @{...}, n in terms(x), TermError, inline a, b, ± and typeset steps."""

    def out(self, src):
        result = run(src)
        self.assertTrue(result["ok"], result["error"] and result["error"]["pretty"])
        return [o["text"] for o in result["output"]]

    def test_symbols_build_formulas(self):
        src = "x = inline_var\nr = 3 * x\ny = x ** 2\nn = 3 * r + 4 * y\n"
        self.assertEqual(self.out(src + "print(r, type(r), n)"), ["3x symbol 3r + 4y"])
        self.assertEqual(self.out(src + "print(n in terms(x))"), ["4x² + 9x"])
        self.assertEqual(self.out(src + "inline @{r in terms(x)} + 1 = 0"), ["3x + 1 = 0"])
        self.assertEqual(self.out(src + "print(sqrt(x) + 1, (x + 1) ** 2 in terms(x), x - x in terms(x))"),
                         ["√x + 1 x² + 2x + 1 0"])
        self.assertEqual(self.out("t = inline_var(\"theta\")\nprint(2 * t / 3 in terms(t))"), ["2θ/3"])

    def test_plain_inline_works_out_numbers_only(self):
        for src, text in (("inline 2 + 3", "5"), ("inline 2**3", "8"), ("inline x + 2 + 3", "x + 5"),
                          ("inline x - 2 - 3", "x − 5"), ("inline x + 2 - 2", "x"), ("inline 6/4", "3/2"),
                          ("inline 2**-1", "1/2"), ("inline 0.1 + 0.2", "0.3"), ("inline x + 0.5 + 0.25", "x + 0.75"),
                          ("inline (2+3)*x", "5x"), ("inline x**(1+1)", "x²"), ("inline 2 + 3 = 5", "5 = 5"),
                          ("inline x + 2*x", "x + 2x"), ("inline 4*x/(6*x)", "2x/(3x)"),       # letters stay
                          ("inline 1/3 + 1/6 =", "1/3 + 1/6 = 0.5")):                         # bare =: as written
            self.assertEqual(self.out(src), [text], src)
        # the working of algebra.steps keeps its divisions
        self.assertIn("x = 8/2; x = 4", self.out('inline @{algebra.steps("2x = 8")}')[0])

    def test_numbers_in_a_product_go_in_front(self):
        for src, text in (("inline x*2", "2x"), ("inline 2 * 7 * x**4", "14x⁴"), ("inline x**4 * 7 * 2", "14x⁴"),
                          ("inline 3 * x * 2", "6x"), ("inline a*b*2", "2ab"), ("inline -2*x*3", "−6x"),
                          ("inline 0.5*x*2", "x"), ("inline 2*(7*x**4)", "14x⁴"), ("inline (x + 1)*2", "2(x + 1)"),
                          ("inline 2*3", "6"), ("inline 2*x", "2x")):
            self.assertEqual(self.out(src), [text], src)
        self.assertEqual(self.out("x = inline_var\ny = 7 * x**4\nprint(x * 2, 2 * y, inline [@{2 * y}])"),
                         ["2x 2y 14x⁴"])
        for src, text in (("inline 4*x/2", "2x"), ("inline 6*x/4", "3x/2"), ("inline 2*x/2", "x"),
                          ("inline -4*x/2", "−2x"), ("inline 4*x/(2*y)", "2x/y"), ("inline 3*x/2/2", "3x/4"),
                          ("inline x/2", "x/2"), ("inline 3*x/2", "3x/2"), ("inline 4/2", "2")):
            self.assertEqual(self.out(src), [text], src)
        self.assertEqual(self.out("x = inline_var\nprint(4*x/2, -6*x/4, 10*x**2/5)"), ["2x −3x/2 2x²"])
        # numbers of two or more digits in the working stay whole (14x, not 1 × 4x)
        self.assertEqual(self.out('inline @{algebra.steps("14x = 28")}'),
                         ["Solve 14x = 28; Everything on one side: 14x − 28 = 0; 14x = 28; x = 28/14; x = 2"])

    def test_square_brackets_simplify(self):
        for src, text in (("inline x + 2*x + 3", "x + 2x + 3"), ("inline [x + 2*x + 3]", "3x + 3"),
                          ("inline 4*x/(6*x)", "2x/(3x)"), ("inline [4*x/(6*x)]", "2/3"),
                          ("inline [(x**2 - 1)/(x - 1)]", "x + 1"), ("inline [(x + 1)**2]", "x² + 2x + 1"),
                          ("inline [x/2 + x/3]", "5x/6"), ("inline [6*x**2*y/(4*x*y**3)]", "3x/(2y²)"),
                          ("inline [(x+y)**2 - (x-y)**2]", "4xy"), ("inline [x + sin(x) + 2*x]", "3x + sin(x)"),
                          ("inline [sin(x + 2*x)]", "sin(3x)"), ("inline [2*x + x = 6*2]", "3x = 12"),
                          ("inline [x - x]", "0"), ("inline [eq]", "[eq]"), ("inline [1, 2]", "[1, 2]"),
                          # shared brackets cancel, in any number of letters
                          ("inline [(x + y)*a/((x + y)*b)]", "a/b"), ("inline [(x**2 - y**2)/(x + y)]", "x − y"),
                          ("inline [(a*x + a*y)/(b*x + b*y)]", "a/b"), ("inline [(x + y)**3/(x + y)**2]", "x + y"),
                          ("inline [(x**3 - y**3)/(x**2 + x*y + y**2)]", "x − y"), ("inline [(y - x)/(x - y)]", "−1"),
                          ("inline [(x + y)/(x - y)]", "(x + y)/(x − y)"), ("inline [(x + y)/(y - x)]", "−(x + y)/(x − y)")):
            self.assertEqual(self.out(src), [text], src)
        src = "x = inline_var\nr = 3*x + 3\n"
        self.assertEqual(self.out(src + "inline @{x + 3*r + 3}"), ["x + 3r + 3"])          # r stays r
        self.assertEqual(self.out(src + "inline [@{x + 3*r + 3}]"), ["10x + 12"])
        self.assertEqual(self.out('eq = "x + 2x = 4 + 2"\ninline [@{eq}]'), ["3x = 6"])
        self.assertEqual(self.out("c = inline_const\nx = inline_var\nprint(inline [@{c*x + 2*c*x}])"), ["3cx"])

    def test_a_solution_box(self):
        def parts(src):
            r = run(src)
            self.assertTrue(r["ok"], r["error"])
            return [(p["text"], p.get("boxed", False)) for p in r["output"][-1]["parts"]]
        self.assertEqual(parts("inline sol x = 2"), [("x = 2", True)])
        self.assertEqual(parts('x = 3\ninline "so", sol x = @{x}'), [("so", False), ("x = 3", True)])
        self.assertEqual(parts("inline sol [2 * x + x = 6 * 2]"), [("3x = 12", True)])
        self.assertEqual(parts("eq = eqtn 2 * x = 4\ninline sol _ @{eq}"), [("2x = 4", True)])
        self.assertEqual(parts('print("Answer:", inline sol sqrt(16) =)'), [("Answer:", False), ("√16 = 4", True)])
        self.assertEqual(parts("sol = 4\ninline sol + 1"), [("sol + 1", False)])      # a variable called sol
        from bdai.dsl.__main__ import render
        self.assertEqual(render(run("inline sol x = 2")["output"][0]).splitlines(),
                         ["╭───────╮", "│ x = 2 │", "╰───────╯"])

    def test_solution_box_on_the_last_step(self):
        part = run('inline sol @{algebra.steps("2 * x + 2 = 4")}')["output"][0]["parts"][0]
        self.assertEqual((part.get("boxed"), part["sol_line"], len(part["lines"])), (None, 4, 5))
        self.assertEqual(run('inline @{algebra.steps("x + 2 = 4")}')["output"][0]["parts"][0]["sol_line"], 2)   # sol or not
        self.assertEqual(output('print(algebra.steps("x + 2 = 4"))')[0].splitlines()[-1], "x = 2")      # print: no box
        self.assertEqual(output('print(trig.solve("tan(t) = 1"))'), ["[0.785398, 3.926991]"])
        from bdai.dsl.__main__ import render
        shown = render(run('inline sol @{algebra.steps("x + 2 = 4")}')["output"][0]).splitlines()
        self.assertEqual(shown, ["Solve x + 2 = 4", "Everything on one side: x − 2 = 0",
                                 "╭───────╮", "│ x = 2 │", "╰───────╯"])

    def test_solution_box_on_algebra_answers(self):
        shown = lambda src: [(p["text"], p.get("boxed", False)) for p in run(src)["output"][-1]["parts"]]
        self.assertEqual(shown('inline sol @{algebra.solve("x ** 2 = 4")}'), [("x = −2, 2", True)])
        self.assertEqual(shown('inline sol @{algebra.solve("x ** 2 = -4")}'), [("x = −2i, 2i", True)])
        self.assertEqual(shown('inline sol @{algebra.solve(["x + y = 3", "x - y = 1"])}'), [("x = 2, y = 1", True)])
        self.assertEqual(shown('inline @{algebra.solve(eqtn x + y = 3 = 2 * x - y)}'), [("x = 2, y = 1", True)])   # boxed in inline, even without sol
        self.assertEqual(shown('inline sol @{algebra.solve("x + 1 = x")}'), [("no solution", True)])
        self.assertEqual(shown('inline sol @{algebra.solve("2x + 3y = 6", "x")}'), [("x = −3y/2 + 3", True)])
        self.assertEqual(shown('c = inline_const\ninline sol @{algebra.solve("3x + c = 6")}'), [("x = −c/3 + 2", True)])
        self.assertEqual(shown("inline @{2 - 3i}\ninline -x / 2"), [("−x/2", False)])
        self.assertEqual(output('print(algebra.solve("x ** 2 = 4"), algebra.solve(["x + y = 3", "x - y = 1"]))'),
                         ["[-2, 2] {x: 2, y: 1}"])                               # print is as before

    def test_solution_box_on_solver_answers(self):
        def shown(src):
            r = run(src)
            self.assertTrue(r["ok"], r["error"])
            return [(p["text"], p.get("boxed", False)) for p in r["output"][-1]["parts"]]
        self.assertEqual(shown('inline sol @{trig.solve("sin(x) = 0.5")}'), [("x = π/6, 5π/6", True)])
        self.assertEqual(shown('inline sol x = @{trig.solve("sin(x) = 0.5")}'), [("x = π/6, 5π/6", True)])
        self.assertEqual(shown('inline @{trig.solve("tan(t) = 1")}'), [("t = π/4, 5π/4", True)])
        self.assertEqual(shown('inline x = @{calc.solve("x ** 3 = 8")}')[0][1], True)
        self.assertEqual(shown('inline sol @{calc.solve("exp(x) = 5")}'), [("x = 1.609438", True)])
        self.assertEqual(shown('inline sol x = @{calc.solve("x ** 3 - 2 * x = 1")}'),
                         [("x = −1, −0.618034, 1.618034", True)])
        self.assertEqual(shown('inline sol @{calc.solve("x ** 2 = 4")}'), [("x = −2, 2", True)])   # algebra inside
        self.assertEqual(shown('inline sol @{trig.solve("sin(x) = 2")}'), [("no solution", True)])
        self.assertEqual(shown('inline "so", sol @{trig.solve("cos(x) = 0")}'), [("so", False), ("x = π/2, 3π/2", True)])
        ode = 'y = calc.solve("y\'\' = -y", 0, [0, 1])\n'
        self.assertEqual(shown(ode + "inline sol y(1) ="), [("y(1) = 0.841471", True)])
        self.assertIn("not a function", error_of(ode + "inline sol @{y}")["message"])
        self.assertEqual(output('r = trig.solve("sin(x) = 0.5")\nprint(r, type(r), len(r + [1]))'),
                         ["[0.523599, 2.617994] list 3"])                       # still a plain list
        self.assertEqual(output("n = [0]\ncount = () ==> {\n  n[0] += 1\n  return 5\n}\ninline x = @{count()}\nprint(n[0])"),
                         ["1"])                                                  # worked out once

    def test_three_ways_to_show_a_formula(self):
        src = ("x = inline_var\nc = inline_const\ny = x**2 + c\n"
               "eq = 3 * x ** 2 + 2 * y + 3 * y + 2 * x + c\n")
        self.assertEqual(self.out(src + 'print(inline c, "is a constant and", inline y = @{y})'),
                         ["c is a constant and y = x² + c"])
        self.assertEqual(self.out(src + "print(inline _ @{eq})\nprint(inline @{eq})\nprint(inline [@{eq}])"),
                         ["3x² + 2y + 3y + 2x + c",      # _: exactly as built
                          "3x² + 5y + 2x + c",           # like terms collected, y stays y, order kept
                          "8x² + 2x + 6c"])              # [ ]: y's formula put in, simplified
        src = "x = inline_var\ny = x\n"
        self.assertEqual(self.out(src + "inline @{x + 3*y + 2*y/2}\ninline [@{x + 3*y + 2*y/2}]"), ["x + 4y", "5x"])
        x = "x = inline_var\n"
        for code, text in (("inline @{3*(x + 1) + 2*(x + 1)}", "5(x + 1)"), ("inline @{4*x/(6*x)}", "2/3"),
                           ("inline @{1/x + 1/x}", "2/x"), ("inline @{x/(x + 1) + 1}", "x/(x + 1) + 1"),
                           ("inline [@{x/(x + 1) + 1}]", "(2x + 1)/(x + 1)"),
                           ("inline [@{2*(x+1)/(x+1)}]", "2"), ("inline _ x*2", "x × 2"), ("inline _ 2 + 3", "2 + 3"),
                           ("print(x*2 + x)", "3x")):
            self.assertEqual(self.out(x + code), [text], code)
        self.assertEqual(self.out('t = inline_var("theta")\nprint(2*t)'), ["2θ"])     # a symbol is not a stored formula

    def test_eqtn(self):
        src = ("x = inline_var\nc = inline_const\ny = x**2 + c\n"
               "eq = eqtn 3 * x ** 2 + 2 * y + 3 * y + 2 * x + c = 0\n")
        self.assertEqual(self.out(src + "print(inline @{eq})\nprint(inline [@{eq}])\nprint(inline _ @{eq})\n"
                                        "print(eq, type(eq), len(eq), eq[1])"),
                         ["3x² + 5y + 2x + c = 0", "8x² + 2x + 6c = 0", "3x² + 2y + 3y + 2x + c = 0",
                          "3x² + 5y + 2x + c = 0 eqtn 2 0"])
        self.assertEqual(self.out(src + "sol = algebra.solve(eq, \"x\")\nprint(sol)"),
                         ['["(-2 + sqrt(-192c + 4)) / 16", "(-2 - sqrt(-192c + 4)) / 16"]'])
        # letters with no value are symbols; as many = as you like
        self.assertEqual(self.out('eq = eqtn x + 1 + y = 0\nprint(eq, algebra.solve(eq, "x"))'),
                         ['x + 1 + y = 0 ["-y - 1"]'])
        self.assertEqual(self.out("eq = eqtn x + y = 3 = 2*x - y\nprint(eq, len(eq), algebra.solve(eq))"),
                         ["x + y = 3 = 2x − y 3 {x: 2, y: 1}"])
        self.assertEqual(self.out("print(algebra.solve(eqtn 1/x = 2), algebra.solve(eqtn 3*x + 4*x = 14))"),
                         ["[0.5] [2]"])
        self.assertEqual(self.out("eq = eqtn x + y = 3\nprint(algebra.solve([eq, \"x - y = 1\"]))"), ["{x: 2, y: 1}"])
        self.assertIn("2x - 8 = 0", self.out("print(algebra.steps(eqtn 2*x + 3 = 11))")[0])
        self.assertEqual(self.out("x = 5\nprint(eqtn x + 1 = 6)"), ["6 = 6"])       # x has a value here
        for code, message in (("eq = eqtn x + 1", "at least one '='"), ('eq = eqtn "a" = 1', "not a string"),
                              ("print((eqtn x = 1)[5])", "out of range"),
                              ("print(algebra.solve(eqtn sqrt(x) = 2))", "polynomials"),
                              ('print(algebra.solve(eqtn x + y = 3 = 2*x - y, "x"))', "leave out the variable")):
            self.assertIn(message, run(code)["error"]["message"], code)

    def test_held_numbers(self):
        self.assertEqual(self.out("r = @(2 * pi)\nprint(r, r + 1, type(r), @(2 * pi))\ninline @{r}\ninline @(2 * pi)\n"
                                  "inline @(3 * e) + @(2 * 2)\ninline @(2 * pi) ="),
                         ["6.283185 7.283185 number 6.283185", "2π", "2π", "3e + 2 × 2", "2π = 6.283185"])
        self.assertEqual(self.out("eq = eqtn x ** 2 = @(2 * pi)\nprint(eq)\ninline @{eq}\nprint(algebra.solve(eq))"),
                         ["x² = 6.283185", "x² = 2π", "[-2.506628, 2.506628]"])
        src = "x = inline_var\nf = @(2 * pi) * x\n"
        self.assertEqual(self.out(src + "print(f)\ninline @{f}\ninline [@{x ** 2 + f + 1}]\ninline [@{f / @(2 * pi)}]"),
                         ["6.283185x", "2πx", "x² + 2πx + 1", "x"])
        self.assertEqual(self.out("r = 3\nh = @(2 * r)\nprint(h)\ninline @{h}"), ["6", "2r"])
        self.assertIn("keeps a number", run('print(@("a"))')["error"]["message"])

    def test_pi_cancels(self):
        self.assertEqual(self.out("inline [pi/pi]\ninline [2*pi*x/(4*pi)]"), ["1", "x/2"])
        src = "x = inline_var\ny = inline_var\n"
        self.assertEqual(self.out(src + "print(pi*x, -pi*x, x/pi)"), ["πx −πx x/π"])     # π stays π
        self.assertEqual(self.out(src + "inline [@{(pi*x + pi*y)/(x + y)}]"), ["π"])
        self.assertEqual(self.out(src + "inline [@{(pi*x + pi*y)/(pi*x)}]"), ["(x + y)/x"])
        self.assertEqual(self.out(src + "inline [@{2.5*x/(1.25*x)}]"), ["2"])          # decimals cancel too

    def test_term_error(self):
        src = "x = inline_var\nz = inline_var\nn = x + z\n"
        self.assertEqual(self.out(src + 'm = n in terms(x) *{{if TermError print("not in x")}}*'), ["not in x"])
        result = run(src + "m = n in terms(x)")
        self.assertEqual(result["error"]["kind"], "TermError")
        self.assertIn("it also has z", result["error"]["message"])
        self.assertEqual(self.out(src + "print(n in terms(x, z))"), ["x + z"])

    def test_symbols_have_no_value(self):
        result = run("x = inline_var\nprint(x < 2)")
        self.assertEqual(result["error"]["kind"], "TypeError")
        self.assertIn("no value", result["error"]["message"])

    def test_splice(self):
        self.assertEqual(self.out("q = 3; inline q\ninline @{q}\ninline q = \\\\"), ["q", "3", "q = 3"])
        self.assertEqual(self.out('eq = "x + 2 = 4"\ninline @{eq}'), ["x + 2 = 4"])
        self.assertEqual(self.out('inline @{"3x**2 + 4x = 0"}'), ["3x² + 4x = 0"])
        self.assertEqual(self.out('inline @{"not maths!"}'), ["not maths!"])
        result = run("q = 3\nprint(@{q})")
        self.assertEqual(result["error"]["kind"], "SyntaxError")                  # @{...} is for inline only
        self.assertIn("@(2 * pi)", result["error"]["message"])

    def test_parts_and_arrows(self):
        self.assertEqual(self.out('inline "=>", x**2 + 200*x + 12*pi + 32i = 0'), ["⇒ x² + 200x + 12π + 32i = 0"])
        self.assertEqual(self.out('s = [2]\ninline "Solved solution: ", @{s[0]}'), ["Solved solution: 2"])

    def test_plus_minus(self):
        self.assertEqual(self.out("print(4 ± 2, ±3, 4 +/- 2)"), ["[6, 2] [3, -3] [6, 2]"])
        self.assertEqual(self.out("inline x = (-b ± sqrt(b ** 2 - 4 * a * c)) / (2 * a)"),
                         ["x = (−b ± √(b² − 4ac))/(2a)"])

    def test_steps(self):
        out = self.out('eq = "x + 2 = 4"\nsteps = algebra.steps(eq)\ninline @{steps}')
        self.assertEqual(out, ["Solve x + 2 = 4; Everything on one side: x − 2 = 0; x = 2"])
        quiet = run('inline @{algebra.steps("3x**2 + 4x - 3 = 0")}')
        self.assertEqual(len(quiet["output"]), 1)
        mathml = quiet["output"][0]["parts"][0]["mathml"]
        self.assertIn('<mtable class="steps">', mathml)
        self.assertIn("<mo>±</mo>", mathml)
        self.assertIn("A quadratic,", quiet["output"][0]["text"])
        self.assertTrue(self.out('print(algebra.steps("2x = 1"))')[0].endswith("x = 1/2 (about 0.5)"))
        # the user's own example: the working shows once, typeset
        out = self.out('eq = "x**2 + 3*x**2 + 2*x"\nsolved = algebra.solve(eq, "x")\ninline "Solve: ", @{eq}\n'
                       'inline "First solution:", @{solved[0]}\ninline "Second solution:", @{solved[1]}\n'
                       'inline @{algebra.steps(eq)}')
        self.assertEqual(out[:3], ["Solve: x² + 3x² + 2x", "First solution: −0.5", "Second solution: 0"])
        self.assertEqual(len(out), 4)
        self.assertTrue(out[3].endswith("x = −1/2 (about −0.5) or x = 0"))

    def test_maths_text_reading(self):
        from bdai.dsl.typeset import _text, math_box
        self.assertEqual(_text(math_box("(-4 ± sqrt(52)) / 2a")), "(−4 ± √52)/(2a)")
        self.assertEqual(_text(math_box("2x**2*y + 4ac = 1")), "2x²y + 4ac = 1")
        self.assertEqual(_text(math_box("x^2 +/- 1")), "x² ± 1")

    def test_lint(self):
        self.assertEqual(lint_check("q = 3\ninline x + @{q}"), [])
        self.assertEqual(len(lint_check("inline x + @{nope}")), 1)


class InlineConstTests(unittest.TestCase):
    """c = inline_const: a constant symbol; algebra solves in terms of it."""

    def out(self, src):
        result = run(src)
        self.assertTrue(result["ok"], result["error"] and result["error"]["pretty"])
        return [o["text"] for o in result["output"]]

    def solve(self, eq, setup="c = inline_const\n"):
        return self.out(setup + f'print(algebra.solve("{eq}"))')[0]

    def test_linear(self):
        self.assertEqual(self.solve("3x + c = 6"), '["-c/3 + 2"]')
        self.assertEqual(self.solve("c*x = 6"), '["6 / c"]')
        self.assertEqual(self.solve("(c + 1)x - 2c = 4"), '["(2c + 4) / (c + 1)"]')
        self.assertEqual(self.solve("k*x + c = 0", "c = inline_const\nk = inline_const\n"), '["-c / k"]')

    def test_formula_with_constants(self):
        setup = "u = inline_const\nv = inline_const\nt = inline_const\n"
        self.assertEqual(self.solve("v = u + a*t", setup), '["(-u + v) / t"]')

    def test_quadratic(self):
        self.assertEqual(self.solve("x**2 = c"), '["sqrt(c)", "-sqrt(c)"]')
        self.assertEqual(self.solve("x**2 + c*x - 6 = 0"),
                         '["(-c + sqrt(c**2 + 24)) / 2", "(-c - sqrt(c**2 + 24)) / 2"]')
        self.assertEqual(self.solve("c*x**2 + 2x + 1 = 0"),
                         '["(-2 + sqrt(-4c + 4)) / (2c)", "(-2 - sqrt(-4c + 4)) / (2c)"]')

    def test_steps_and_inline(self):
        out = self.out('c = inline_const\nprint(algebra.steps("c*x = 6"))')
        self.assertEqual(out[0].split("\n"), ["Solve c*x = 6", "Everything on one side: c*x - 6 = 0",
                                              "Treat c as constant and solve for x", "c*x = 6",
                                              "Divide by c, taking c ≠ 0", "x = 6 / c"])
        line = self.out('c = inline_const\ns = algebra.solve("3x + c = 6")\ninline x = @{s[0]}')[0]
        self.assertEqual(line, "x = −c/3 + 2")
        steps = self.out('c = inline_const\ninline @{algebra.steps("c*x = 6")}')[0]
        self.assertIn("taking c ≠ 0", steps)

    def test_mistakes(self):
        result = run('print(algebra.solve("3x + c = 6"))')          # c not declared: two unknowns
        self.assertIn("make the others constants", result["error"]["message"])
        result = run('c = inline_const\nprint(algebra.solve("c = 6"))')
        self.assertIn("nothing to solve for", result["error"]["message"])
        result = run('c = inline_const\nprint(algebra.solve("x**3 = c"))')
        self.assertIn("at most squared", result["error"]["message"])

    def test_in_terms_keeps_constants(self):
        src = "x = inline_var\nc = inline_const\ny = inline_var\n"
        self.assertEqual(self.out(src + "print(3 * x + c * x ** 2 in terms(x))"), ["cx² + 3x"])
        self.assertEqual(self.out(src + 'print(x + y in terms(x) *{{if TermError print("no")}}*)'), ["no", "null"])
        self.assertEqual(self.out(src + "print(type(c), c + 1)"), ["symbol c + 1"])

    def test_constant_in_a_function_scope(self):
        src = 'define f() {\n  k = inline_const\n  return algebra.solve("k * x = 1")\n}\nprint(f())'
        self.assertEqual(self.out(src), ['["1 / k"]'])


class InlineDerivativeBracketsTests(unittest.TestCase):
    def test_one_pair_of_brackets(self):
        out = run("inline derivative((x) ==> x ** 3 - 3 * x, 2) =\ninline derivative((x) ==> x ** 3, 2)")
        self.assertEqual([o["text"] for o in out["output"]], ["d/(dx)(x³ − 3x)|ₓ₌₂ = 9", "d/(dx)(x³)|ₓ₌₂"])


class ArrowBlockTests(unittest.TestCase):
    def texts(self, src):
        r = run(src)
        self.assertTrue(r["ok"], r["error"])
        return [o.get("text", o["type"]) for o in r["output"]]

    def test_block_body(self):
        self.assertEqual(self.texts("double = (x) ==> {\n  let y = x * 2\n  return y\n}\nprint(double(4))"), ["8"])
        self.assertEqual(self.texts("f = x ==> {\n  print(\"got\", x)\n}\nprint(f(1))"), ["got 1", "undefined"])   # no return: undefined
        self.assertEqual(self.texts("print(map([1, 2], (n) ==> {\n  let s = n * n\n  return s + 1\n}))"), ["[2, 5]"])
        animate = ('animate = tms ==> {\n  -- animate "..".char() after time(10), clr_scrn, loop() while times <= tms\n}\n'
                   'animate(2)')
        self.assertEqual(self.texts(animate), [".", "wait", ".", "wait", "clear"] * 2)

    def test_dicts_and_sets_stay(self):
        self.assertEqual(self.texts('m = (n) ==> {\n  name: n,\n  age: 3\n}\nprint(m("A"))'), ['{name: "A", age: 3}'])
        self.assertEqual(self.texts("s = (n) ==> {\n  1,\n  n\n}\nprint(s(5))"), ["{1, 5}"])
        self.assertEqual(self.texts("e = () ==> {\n}\nprint(e())"), ["{}"])
        self.assertEqual(self.texts("o = (x) ==> {a: x}\nprint(o(2))"), ["{a: 2}"])

    def test_mistake_in_block(self):
        r = run("bad = (x) ==> {\n  let y = = 3\n}")
        self.assertEqual(r["error"]["kind"], "SyntaxError")
        self.assertIn("expected a value", r["error"]["message"].lower())


class TupleTests(unittest.TestCase):
    def test_tuples(self):
        self.assertEqual(output("print((4,), (4), type((4,)), type((4)), (), (1, 2,), tuple([1, 2]), tuple())"),
                         ["(4,) 4 tuple number () (1, 2) (1, 2) ()"])
        self.assertEqual(output("t = (1, 2, 3)\nprint(t[0], t[-1], t[1:], len(t), 2 in t, t + (4,), t * 2)"),
                         ["1 3 (2, 3) 3 true (1, 2, 3, 4) (1, 2, 3, 1, 2, 3)"])
        self.assertEqual(output("t = (3, 1, 3)\nprint(t.count(3), t.index(1), (1, 2) < (1, 3), list(t))"),
                         ["2 1 true [3, 1, 3]"])
        self.assertIn("can't be changed", error_of("t = (1, 2)\nt[0] = 5")["message"])

    def test_unpacking(self):
        self.assertEqual(output("a, b = (1, 2)\na, b = b, a\nprint(a, b)"), ["2 1"])
        self.assertEqual(output('for k, v in {"x": 1}.items() { print(k, v) }'), ["x 1"])
        self.assertIn("needs 2 values", error_of("a, b = (1, 2, 3)")["message"])


class DefaultParamTests(unittest.TestCase):
    def test_defaults_and_named_arguments(self):
        src = "define add(a = 1, b = 1) {\n  return a + b\n}\nprint(add(), add(5), add(2, 3), add(b = 10), add(4, b = 6))"
        self.assertEqual(output(src), ["2 6 5 11 10"])
        self.assertEqual(output('define greet(name, greeting = "Hello") { return t"{greeting}, {name}!" }\n'
                                'print(greet("Ada"), greet(greeting = "Hey", name = "Bo"))'), ["Hello, Ada! Hey, Bo!"])
        self.assertEqual(output("f = (a, b = 2) ==> a * b\nprint(f(3), f(3, 3))"), ["6 9"])
        self.assertEqual(output("define box(w, h = w * 2) { return [w, h] }\nprint(box(3), box(3, 1))"), ["[3, 6] [3, 1]"])
        self.assertEqual(output("define f(n, items = []) {\n  items.send(n)\n  return items\n}\nprint(f(1), f(2))"),
                         ["[1] [2]"])                 # a new list at each call
        self.assertEqual(output('define f(a: int = 5) { return a }\nprint(f(), f(2))'), ["5 2"])
        self.assertIn("should be an int", error_of('define f(a: int = 5) { return a }\nf("x")')["message"])
        group = ("interface P {\n  @cstr(x = 0, y = 0) { self.x = x; self.y = y }\n"
                 '  @show() ==> t"({self.x}, {self.y})"\n}\nprint(P().show(), P(1).show(), P(y = 5).show())')
        self.assertEqual(output(group), ["(0, 0) (1, 0) (0, 5)"])

    def test_mistakes(self):
        self.assertIn("takes 1-2 arguments, got 0", error_of("define f(a, b = 1) { }\nf()")["message"])
        self.assertIn("got 3", error_of("define f(a, b = 1) { }\nf(1, 2, 3)")["message"])
        self.assertIn("no parameter called 'z'", error_of("define f(a) { }\nf(z = 1)")["message"])
        self.assertIn("got 2 (a given by name)", error_of("define f(a) { }\nf(1, a = 2)")["message"])
        self.assertIn("(missing: a)", error_of("define f(a, b = 1) { }\nf(b = 2)")["message"])
        self.assertEqual(output("define f(a = 1, b = 2) { print(a, b) }\nf(b = 1, 3)"), ["3 1"])   # plain after named
        self.assertIn("only go to dict", error_of("max(a = 1)")["message"])
        self.assertEqual(output("print(dict(a = 1, nq b = 2))"), ['{"a": 1, b: 2}'])


class GroupFieldTests(unittest.TestCase):
    def test_fields_with_or_without_let(self):
        src = "interface P {\n  x = 1\n  let y = 2\n  @total() { return self.x + self.y }\n}\nprint(P().total())"
        self.assertEqual(output(src), ["3"])
        self.assertEqual(output("interface Q --> n = 4; @twice() ==> self.n * 2\nprint(Q().twice())"), ["8"])


class TrailingCommaTests(unittest.TestCase):
    def test_optional(self):
        for src, out in (("print([1, 2,])", "[1, 2]"), ("print({1, 2,})", "{1, 2}"), ("print({a: 1,})", "{a: 1}"),
                         ("print((1, 2,))", "(1, 2)"), ("print(max(1, 2,))", "2"), ("print([\n  1,\n  2,\n])", "[1, 2]"),
                         ("f = (a, b,) ==> a + b\nprint(f(1, 2,))", "3")):
            with self.subTest(src=src):
                self.assertEqual(output(src), [out])

    def test_two_commas_are_an_error(self):
        for src in ("print([1,, 2])", "print([1, 2,,])", "print({a: 1,, b: 2})", "print((1,,))", "print(max(1,, 2))",
                    "print([,])", "f = (a,, b) ==> a"):
            with self.subTest(src=src):
                err = error_of(src)
                self.assertEqual(err["kind"], "SyntaxError")
                self.assertTrue("two commas" in err["message"].lower() or "comma needs" in err["message"].lower(),
                                err["message"])


class DictKeyTests(unittest.TestCase):
    EXAMPLE = """define any_function() { return "any" }
my_dict = {
  "a": 2,
  "b": 3,
  c: 3,
  my_function = define() { return "hi" }, # called by my_dict.my_function()
  my_any_function = () ==> "arrow", # called by my_dict.my_any_function()
  new_function = any_function,
  (1,): "a tuple", # trailing comma allowed
}
"""

    def test_the_users_example(self):
        out = output(self.EXAMPLE + 'print(my_dict["a"], my_dict.c, my_dict.my_function(), my_dict.my_any_function(), '
                                    'my_dict.new_function(), my_dict[(1,)])')
        self.assertEqual(out, ["2 3 hi arrow any a tuple"])

    def test_commas_are_needed(self):
        self.assertIn("Put a comma between dict entries", error_of("any_dict = {\n  a: 1\n  b: 2\n}")["message"])
        self.assertEqual(output("d = {\n  a: 1,\n  b: 2,\n}\nprint(d)"), ["{a: 1, b: 2}"])    # trailing comma: optional
        self.assertEqual(output("print([1, 2,], (1, 2,), {1, 2,}, {a: 1,})"), ["[1, 2] (1, 2) {1, 2} {a: 1}"])

    def test_this(self):
        src = ("shop = {\n  price: 20,\n  count: 3,\n  total: this.price * this.count,\n"
               "  show: () ==> print(\"Total:\", this.total),\n  inner: { a: 1, b: this.a + 1 },\n}\n")
        self.assertEqual(output(src + "shop.show()\nprint(shop.inner.b)\nshop.total = 0\nshop.show()"),
                         ["Total: 60", "2", "Total: 0"])
        self.assertIn("Outside a dict", error_of("print(this)")["message"])
        self.assertIn("not found", error_of("d = {a: this.b, b: 1}")["message"])       # b isn't there yet

    def test_two_kinds_of_key(self):
        self.assertEqual(output('d = {"c": 1, c: 2}\nprint(d, d["c"], d.c, d[nq c], len(d))'), ['{"c": 1, c: 2} 1 2 2 2'])
        self.assertIn("read it with a dot: d.c", error_of('d = {c: 1}\nprint(d["c"])')["message"])
        self.assertIn('d["c"]', error_of('d = {"c": 1}\nprint(d.c)')["message"])
        self.assertEqual(output('d = {c: 1}\nprint(nq c in d, "c" in d, type(keys(d)[0]))'), ["true false key"])
        self.assertEqual(output("d = {}\nd.x = 1\nd[\"y\"] = 2\nprint(d)"), ['{x: 1, "y": 2}'])

    def test_python_keys(self):
        self.assertEqual(output('d = {1: "one", (1, 2): "pair", null: "none", \'\'\'long\'\'\': 4}\n'
                                'print(d[1], d[(1, 2)], d[null], d["long"])'), ["one pair none 4"])
        self.assertEqual(output('print({1: "one", true: "yes"})'), ['{1: "yes"}'])     # 1 == true, as in Python
        self.assertEqual(output('k = "x"\nprint({(k): 1})'), ['{"x": 1}'])
        self.assertIn("can't be a dict key", error_of("d = {[1]: 2}")["message"])
        self.assertIn("can't be a dict key", error_of("d = {}\nd[[1]] = 2")["message"])

    def test_dict_constructor(self):
        self.assertEqual(output("print(dict(a = 1, b = 2), dict(nq a = 1, nq b = 2), dict([(\"k\", 1)]))"),
                         ['{"a": 1, "b": 2} {a: 1, b: 2} {"k": 1}'])
        self.assertIn("only go to dict", error_of("define f(x) { return x }\nf(nq a = 1)")["message"].replace("Only dict() takes", "only go to dict"))

    def test_builtins_still_read_options(self):
        self.assertEqual(output('print(algebra.solve(["x + y = 10", "x - y = 4"]).x)'), ["7"])
        out = run('plot(sin, 0, 3, {title: "Waves", points: 20})')
        self.assertEqual(out["output"][0]["spec"]["title"], "Waves")

    def test_json(self):
        out = output('j = JSON {"a": 1, "b": [true, null, 2.5]}\nd = j.parse()\n'
                     "print(j, type(j), d, d[\"a\"], {\'a\': 2, b: 3,}.dumps(), JSON(\"[1, 2]\").parse())")
        self.assertEqual(out, ['{"a": 1, "b": [true, null, 2.5]} json {"a": 1, "b": [true, null, 2.5]} 1 {"a": 2, "b": 3} [1, 2]'])
        self.assertIn("JSON keys go in quotes", error_of("j = JSON {a: 1}")["message"])
        self.assertIn("can't go in JSON", error_of("print({f: (x) ==> x}.dumps())")["message"])
        self.assertIn("Not valid JSON", error_of('JSON("{a: 1}")')["message"])
        self.assertEqual(output('print({a: (1, 2)}.dumps(2))')[0].split("\n")[0], "{")


class SolveDifferenceTests(unittest.TestCase):
    def test_algebra_points_to_solve_for_functions(self):
        err = error_of('algebra.solve("cos(x) = x")')["message"]
        self.assertIn("trig.solve('cos(x) = x')", err)
        self.assertIn("calc.solve", err)

    def test_higher_derivative_snaps_to_zero(self):
        self.assertEqual(output("f = (x) ==> x ** 3 - 6 * x ** 2 + 9 * x + 1\nprint(derivative(f, 2, 2), derivative(f, 3, 2))"),
                         ["0 6"])
