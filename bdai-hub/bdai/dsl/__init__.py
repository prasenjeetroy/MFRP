"""
bdai.dsl -- BDAI Script, a small Domain-Specific Language for data & AI.

A DSL is a language designed for ONE domain (SQL for databases, CSS for
styling, regex for text patterns).  BDAI Script is designed for writing
data-science pipelines in a few readable lines:

    let parts = dataset("iris") |> shuffle(7) |> split(0.8)
    let model = train("tree", parts[0], {max_depth: 3})
    print("accuracy:", pct(evaluate(model, parts[1]).accuracy))
    explain(model)

How it works -- the classic 3-stage pipeline used by Python itself:

    source text --lexer--> tokens --parser--> AST --interpreter--> result
    (lexer.py)             (parser.py, ast.py)    (interpreter.py)

Built-in functions live in builtins.py (general) and ml_builtins.py (data/AI).
"""

from .errors import DSLError, DSLLimitError, DSLRuntimeError, DSLSyntaxError
from .interpreter import Interpreter, import_key, importer_for, run
from .lexer import tokenize
from .parser import parse

__all__ = ["Interpreter", "run", "import_key", "importer_for", "parse", "tokenize", "DSLError", "DSLSyntaxError",
           "DSLRuntimeError", "DSLLimitError", "EXAMPLES"]


FUNCTIONS = '''# Functions, one-line if, and catching errors.

define greet(param1, param2) {     # define makes a function
  return t"{param1}, {param2}"
}
print(greet("Hello", "UFGHSJ-JHDJDJJ"))

# Short functions: (params) ==> one expression
square = n ==> n * n
operate = (a, b, op) ==> a + b if op == "+" else a - b if op == "-" else a * b if op == "*" else a / b
*{{if ZeroDivisionError print("Cannot divide by zero")}}* if op == "/" else a ** b
*{{if Error(a == 0 and b < 0) print("Invalid operation")}}* if op == "^" else null
print(square(9), operate(2, 3, "+"), operate(2, 3, "^"), operate(7, 2, "/"))
operate(1, 0, "/")                 # prints the message, gives None
operate(0, -1, "^")                # 0 to a negative power: Invalid operation

# Catch an error: expression *{{if ErrorType handler}}*
num1 = ? "Enter a number: " input_type = float
num2 = ? "Enter another number: " input_type = float
print(num1 / num2) *{{if ZeroDivisionError print("Can't divide by zero")}}*
scores = [90, 75]
print(scores[5]) *{{if IndexError print(t"No such score ({err})")}}*

# Custom errors: Error(text) is "caught" when that text would be printed
a = "Hello"
b = ", Hi"
print(t"{a}{b}") *{{if Error("Hello, Hi") print("Matched the text, so it wasn't printed")}}*
age = -3
print(t"Age {age}") *{{if Error(age < 0) print("An age can't be negative")}}*
'''

PYTHON_STYLE = '''# Variables, t-strings, input, lists, sets, dicts and matrices.
# ? asks in the console: type your answer there and press Enter.
# Checks on a question look at the answer, and ask again until it passes.
const SCHOOL = "BDAI Academy"           # const: can never be changed
age = ? "Your age: " input_type = int *{{if ValueError print("Enter a whole number")
                                        elif Error(age < 1) print("An age is 1 or more")}}*
name = ? "Your name: "
print(t"{name} is {age}, and {age + 1} next year at {SCHOOL}.")

scores = [72, 95, 88]
scores.send(64)                         # add at the end
.insert(0, 100)                         # same list: 100 at index 0
---
print(t"scores {scores}, best {max(scores)}, top two {sort(scores, null, true)[:2]}")
print(t"average {mean(scores):.1f}")

passed = set([s for s in scores if s >= 70])   # unique values, no order
print("passed:", passed, "  70 in it?", 70 in passed)
a = {1, 2, 3}
b = {3, 4}
print(a + b, a ! b, a - b, {1, 2} <= a)

person = {name: name, age: age}
person.update({city: "Delhi"})
for key in person.keys() {
  print(t"{key:>5}: {person[key]}")
}

grid(2 * 3) = row1: [1, 2, 3] row2: [4, 5, 6]
print(grid)
print("shape", grid.shape, "  transposed:")
print(grid.T)
print("grid @ grid.T =")
print(grid @ grid.T)
'''

NUMBERS = """\
# Three number systems, each a + b·unit with a different unit:
#   4i  complex      i * i = -1
#   4j  hyperbolic   j * j = +1
#   4@e dual         @e * @e = 0   (@e is epsilon)
z = 3 + 4i
print(t"z = {z}, z * z = {z * z}, |z| = {abs(z)}, conj = {conj(z)}")
print(t"i * i = {1i * 1i}, j * j = {1j * 1j}, @e * @e = {1@e * 1@e}")
print(t"e^(i pi) = {round(exp(1i * pi), 10)}")       # Euler: -1

# sqrt(a * b) = sqrt(a) * sqrt(b) holds unless BOTH a and b are negative.
# (a and b) < 0 means both are below 0.
err_name BothNegative(a, b) {
  *{{if Error((a and b) < 0) print(t"sqrt({a} * {b}) != sqrt({a}) * sqrt({b}): both are negative")}}*
}
define sqrt_rule(a, b) {
  left = sqrt(a * b)
  right = sqrt(a) * sqrt(b)
  if not BothNegative(a, b) {
    print(t"sqrt({a} * {b}) = {left} = sqrt({a}) * sqrt({b}) = {right}")
  } else {
    print(t"  ...left side {left}, right side {right}")
  }
}
sqrt_rule(4, 9)
sqrt_rule(-4, 9)
sqrt_rule(-1, -1)

# Dual numbers carry a derivative: f(x + 1@e) = f(x) + f'(x)@e
f = (x) ==> 3 * x ** 2 + 2 * x
print(t"f(2 + 1@e) = {f(2 + 1@e)}, so f'(2) = {derivative(f, 2)}")
plot({f: f, slope: (x) ==> derivative(f, x)}, -3, 3, {title: "f and its slope"})
"""

WEB_PAGE = """\
# html() shows a page you write, in the output. Its JavaScript runs, so it can
# be interactive. It runs in a locked-down frame: it can't see your account.
votes = {Cats: 3, Dogs: 5}
rows = ""
for name, count in votes.items() {
  rows += t"<li><button onclick='vote(this)'>{name}</button> <b>{count}</b></li>"
}
script = "<script>function vote(b) { const n = b.nextElementSibling; n.textContent = +n.textContent + 1 }</script>"
html("<h3 style='font-family: sans-serif'>Vote!</h3><ul>" + rows + "</ul>" + script)
print("Click the buttons above")
"""

CALCULUS = """\
# Calculus, piecewise functions and 3D lines.

# A piecewise function: the first piece whose condition is true
f = (x) ==> piecewise {
  x < 0: -x
  x < 2: x ** 2
  else: 4
}
print("f(-3), f(1.5), f(5):", f(-3), f(1.5), f(5))

# Slopes (exact, with dual numbers) and the second derivative
print("slope of x³ at 2:", derivative((x) ==> x ** 3, 2))
print("2nd derivative of x³ at 2:", derivative((x) ==> x ** 3, 2, 2))
print("slope of f at 1:", derivative(f, 1))

# Areas, with an infinite end
print("area under x² from 0 to 3:", integral((x) ==> x ** 2, 0, 3))
print("area under e^-x² everywhere:", integral((x) ==> exp(-x * x), -inf, inf), "= sqrt(pi):", sqrt(pi))

# Limits, where f itself has no value
print("sin(x) / x as x -> 0:", limit((x) ==> sin(x) / x, 0))
print("(1 + 1/x)^x as x -> inf:", limit((x) ==> (1 + 1 / x) ** x, inf))
print("1/x from the right of 0:", limit((x) ==> 1 / x, 0, "right"))

# Where is x³ - x - 2 zero?
r = solve((x) ==> x ** 3 - x - 2, 1)
print("x³ - x - 2 = 0 at x =", r)
print("Σ k² for k = 1..10:", sigma((k) ==> k ** 2, 1, 10))
print("primes up to 30:", primes(30), " 360 =", factors(360))

plot({f: f, slope: (x) ==> derivative(f, x)}, -3, 4, {title: "A piecewise f and its slope"})

# A 3D line: a helix, and a knot
plot3d({
  helix: (t) ==> [cos(t), sin(t), t / 6],
  knot: (t) ==> [sin(t) + 2 * sin(2 * t), cos(t) - 2 * cos(2 * t), -sin(3 * t)]
}, 0, 2 * pi, {title: "Lines in 3D"})

# A vector field: an arrow at each point, here swirling round the z axis
plot3d((x, y, z) ==> [-y, x, 0.3], -2, 2, {points: 5, title: "A whirl"})
"""

ALGEBRA = """\
# The algebra module: write equations as text, the way you would on paper.

print(algebra.solve("3x = 2"))                   # [0.666667]
print(algebra.solve("x**2 - 5x + 6 = 0"))        # [2, 3]
print(algebra.solve("3x**2 + 4x + 3 = 0"))       # two complex solutions

# Show the working (algebra.steps gives it as text), then use the answers
print(algebra.steps("3x**2 + 4x - 3 = 0"))
roots = algebra.solve("3x**2 + 4x - 3 = 0")
print("The positive one:", [r for r in roots if r > 0])

# Two equations, two unknowns
print(algebra.solve(["x + y = 10", "x - y = 4"]))

# Make a variable the subject
print("x =", algebra.solve("2x + 3y = 6", "x")[0])

print(algebra.expand("(x + 2)(x - 3)"))
print(algebra.factor("2x**3 - 8x"))

# Chained comparisons, as in Python
for x in algebra.solve("x**3 - 6x**2 + 11x - 6 = 0") {
  print(x, "is between 1 and 3:", 1 <= x <= 3)
}
"""

EXAMPLES = {
    "hello": {
        "title": "1. Hello, BDAI",
        "source": '''# Variables, functions and loops
let name = "Data Scientist"
print("Hello,", name + "!")

define square(x) {
  return x * x
}

for i in range(1, 6) {
  print(i, "squared is", square(i))
}

# Lambdas + the pipe operator: x |> f(y) means f(x, y)
let evens = range(10) |> filter((n) ==> n % 2 == 0) |> map((n) ==> n * 10)
print("evens x10:", evens)
''',
    },
    "functions": {
        "title": "2. Functions & closures",
        "source": '''# Functions are values: pass them around, return them
define make_counter() {
  let count = 0
  return define() {
    count += 1
    return count
  }
}

let next = make_counter()
next()
next()
print("counter is at", next())

# Recursion
define fib(n) {
  if n < 2 { return n }
  return fib(n - 1) + fib(n - 2)
}
print("fib(15) =", fib(15))

# Higher-order functions
let total = reduce([1, 2, 3, 4, 5], (acc, x) ==> acc + x, 0)
print("sum via reduce:", total)
let words = ["banana", "kiwi", "apple"]
print("sorted by length:", sort(words, (w) ==> len(w)))
''',
    },
    "iris": {
        "title": "3. Classify Iris flowers",
        "source": '''let iris = dataset("iris")
print(iris)
head(iris, 5)
describe(iris)

let parts = iris |> shuffle(7) |> split(0.75)
let train_set = parts[0]
let test_set = parts[1]

let model = train("tree", train_set, {max_depth: 3})
let m = evaluate(model, test_set)
print("accuracy:", pct(m.accuracy), " f1:", round(m.f1, 3))
confusion(model, test_set)
explain(model)

# Predict a brand-new flower
let flower = {sepal_length: 6.1, sepal_width: 2.8, petal_length: 4.7, petal_width: 1.2}
print("new flower is a", predict(model, flower))
''',
    },
    "compare": {
        "title": "4. Compare algorithms",
        "source": '''# Which algorithm is best on the "moons" dataset?
let data = dataset("moons", {n_samples: 240, noise: 0.25})
let scores = {}
for algo in ["logistic", "knn", "naive_bayes", "tree", "forest"] {
  let cv = cross_validate(algo, data, 5)
  scores[algo] = round(cv.mean, 3)
  print(format("{}: {} +/- {}", algo, pct(cv.mean), pct(cv.std)))
}
chart("bar", scores, {title: "5-fold CV accuracy on moons"})
chart("scatter", data)
''',
    },
    "regression": {
        "title": "5. Predict house prices",
        "source": '''let homes = dataset("housing") |> shuffle(1) |> split(0.8)
let model = train("linear", homes[0], {scale: true})
let r = evaluate(model, homes[1])
print("R^2:", round(r.r2, 3), " RMSE: $" + str(round(r.rmse, 1)) + "k")
explain(model)

let house = {size_m2: 120, rooms: 4, age_years: 10, distance_km: 5}
print("predicted price: $" + str(round(predict(model, house))) + "k")

# Gradient descent: watch the loss fall
let gd = train("linear", homes[0], {method: "gd", learning_rate: 0.05, epochs: 150, scale: true})
chart("line", gd.loss_history, {title: "Gradient descent: MSE per epoch"})
''',
    },
    "tuning": {
        "title": "6. Hyper-parameter tuning",
        "source": '''let data = dataset("iris")
let best = tune("knn", data, {k: [1, 3, 5, 9, 15], weights: ["uniform", "distance"]}, 5)
print("best params:", best.best_params, "score:", pct(best.best_score))
''',
    },
    "unsupervised": {
        "title": "7. Clustering & PCA",
        "source": '''# Pretend we don't know the species: can k-means find them?
let iris = dataset("iris")
let flat = pca(iris, 2)
let km = kmeans(iris, 3)
print("inertia:", round(km.inertia, 2), " silhouette:", round(km.silhouette, 3))
chart("scatter", flat, {title: "True species (PCA view)"})
chart("scatter", flat, {title: "k-means clusters", color: km.labels})

# Elbow method: inertia vs k
let curve = map(range(1, 8), (k) ==> kmeans(iris, k).inertia)
chart("line", curve, {title: "Elbow curve (k = 1..7)"})
''',
    },
    "neural": {
        "title": "8. Neural network vs spiral",
        "source": '''let parts = dataset("spiral", {n_samples: 210}) |> shuffle(3) |> split(0.8)
let linear = train("logistic", parts[0])
let net = train("mlp", parts[0], {hidden_layers: [24, 24], epochs: 120, learning_rate: 0.05})
print("logistic regression:", pct(evaluate(linear, parts[1]).accuracy))
print("neural network:     ", pct(evaluate(net, parts[1]).accuracy))
chart("line", net.loss_history, {title: "MLP training loss"})
''',
    },
    "text": {
        "title": "9. Text AI",
        "source": '''let reviews = [
  "The tutorial was clear and the examples were awesome",
  "Slow server and broken login, very frustrating",
  "I love how simple this framework is"
]
for r in reviews {
  let s = sentiment(r)
  print(format("[{} {}] {}", s.label, pct(s.confidence, 0), r))
}
print(tokenize("The quick brown fox jumps over the lazy dog"))
''',
    },
    "timers": {
        "title": "10. Timers & clr_scrn",
        "source": '''# Timed screens. "-- delay" waits; "-- after" waits, then does one thing.
let started = clock()
let n = 3
while n > 0 {
  clr_scrn
  print("Launching in", n, "...")
  -- delay time(1000)
  n -= 1
}
clr_scrn
print("Lift-off!")

-- after time(2000) clr_scrn
# Clears the screen after 2000 ms (2 seconds), then carries on
print("The screen was cleared.")

-- after time(1000) {
  print("A { block } can follow 'after' too.")
  print("clock() counts the waits:", round(clock() - started) >= 6000)
}

# animate: steps on the same line; loop() while ... repeats (times = round number)
# .wait() holds the script until it is over
print("Thinking")
thinking = animate "." after time(1000/3), "." after time(1000/3), "." after time (1000/3), clr_scrn, loop() while times <= 5
thinking.wait()
counting = animate t"{times} " after time(200), loop() while times <= 5
counting.wait()
print("")
# clr_scrn as the very last step: clear once, after the whole animation
loading = animate "Loading" after time(300), "." after time(300), "." after time(300), loop() while times <= 2, clr_scrn
loading.wait()
print("Done!")

# -- animate plays while the script goes on: both lines take turns on the clock
-- animate {
  "tick " after time(500)
  @loop() while times <= 4
}
-- delay time(250)
print("(the script carries on)")
''',
    },
    "groups": {
        "title": "11. Groups & modules",
        "source": '''# group: like a class.  module: code kept together under one name.
group Account {
  let owner = "nobody"
  let balance = 0
  define __constructor__(owner, balance) {
    self.owner = owner
    self.balance = balance
  }
  define deposit(amount) {
    self.balance += amount
    return self
  }
  define describe() {
    return format("{} has {}", self.owner, self.balance)
  }
}

let account = Account("Ada", 100)
account.deposit(50).deposit(25)
print(account.describe())
print(account, type(account))

module stats : start
  let version = "1.0"
  define spread(xs) {
    return max(xs) - min(xs)
  }
end
stats.run()               # a module's code runs only when you call run()

print("spread:", stats.spread([3, 9, 4]), "version", stats.version)
use stats
print([[1, 5], [2, 8]] |> map(spread))
''',
    },
    "python": {
        "title": "12. Python-style data & input",
        "stdin": "12\nBhavyam",
        "source": PYTHON_STYLE,
    },
    "errors": {
        "title": "13. Functions & errors",
        "stdin": "10\n0",
        "source": FUNCTIONS,
    },
    "numbers": {
        "title": "14. Complex, hyperbolic & dual numbers",
        "source": NUMBERS,
    },
    "webpage": {
        "title": "15. An interactive web page",
        "source": WEB_PAGE,
    },
    "calculus": {
        "title": "16. Calculus, piecewise & 3D graphs",
        "source": CALCULUS,
    },
    "algebra": {
        "title": "17. Algebra: solving equations",
        "source": ALGEBRA,
    },
}
