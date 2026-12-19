# MFRP
MyFirstRealSFDCProject

## MFRP Web Lab

A full-stack web application for **BDAI**, the parent company, that brings its five
projects together in one place, including its studio **Mathopea**:

| Section | What it does | Built with |
|---|---|---|
| **Dashboard** | Overview of employees, projects and the latest articles | Python API + JavaScript |
| **Ask your data** | Ask a question in plain English; Claude writes SQL, runs it read-only, and answers with the numbers, a chart and the query it used | Claude API + SQL |
| **Mathopea** (a BDAI studio) | Function plotter (roots, min/max, area), number explorer, harmonic numbers, primes, Fibonacci | Python |
| **DSL Studio** (a BDAI studio) | BDAI Script, BDAI's own language, plus Python, HTML + CSS + JS and JavaScript playgrounds with line numbers, examples, error lines and a Stop button. Code is saved in your browser | JavaScript + Python (Pyodide) |
| **Experimentium** | Simulations: coin flips, dice totals, Monte Carlo π, random walks, with charts | Python + JavaScript |
| **DatabellSoftwareLabs** | Employee database (add, edit, delete, search, sort, stats, CSV export, who reports to whom), read-only SQL console, dataset analyser (statistics, correlation, best-fit line) | SQL (SQLite) + Python |
| **People analytics** | Org chart with team sizes and payroll, salary bands with people outside their band flagged, hiring trends and tenure, and a what-if planner for raises, hires, leavers and budget | Python + JavaScript |
| **TechKnowledge** | Knowledge base: write, tag, search and edit articles | SQL |
| **TechEnhance** | Developer tools: text stats, case converter, JSON formatter, Base64, hashes, password generator | Python |

Everyone signs in with their own account. Each account has a role:

| Role | Can do |
|---|---|
| **Viewer** | See everything and use all the tools, but not change stored data |
| **Editor** | Also add, edit and delete employees and articles |
| **Admin** | Also manage user accounts and see the full activity log, including sign-ins |

Every change is recorded in an activity log (who did what, and when), shown on the
dashboard and on the Admin page. It has a light and a dark theme and works on phones too.

### Run it

You only need Python 3.10 or newer. Nothing else has to be installed: the app uses
only Python's standard library, including SQLite for the SQL database.

```bash
python3 app.py
```

Then open **http://127.0.0.1:8000** in your browser. The first visit asks you to create
the admin account; after that, add other people on the **Admin** page.

The database is created in `data/app.db` on first run, filled with sample employees and
articles. Delete that file to start fresh (this also deletes all accounts). Options:

```bash
python3 app.py --port 9000 --db /path/to/other.db
```

### Turn on "Ask your data" (optional)

Everything else works with the standard library alone. The **Ask your data** page also
needs the Anthropic Python SDK and a Claude API sign-in:

```bash
pip install anthropic
```

```bash
ant auth login   # or set ANTHROPIC_API_KEY
```

Then restart `python3 app.py`. Until then, the page explains what's missing.

If you use Claude Code and it warns that its own `/login` is expiring or has ended, run
`/login` there before going on. Otherwise Claude Code can switch to this API sign-in
without asking, which sends that conversation to your Claude Console organization and
bills it there.

How it works: the question goes to Claude (`claude-opus-5-5`) with two tools. `run_sql`
runs a query through the same read-only path as the SQL console, and Claude can call it
several times to explore. `show_answer` ends with a short answer, the query that backs
it, and which columns to chart. The app runs that final query again itself, so the table
and chart always show real database values. The page lists every query Claude ran, and
can open the final one in the SQL console.

Things to know:

- **Data leaves your computer.** The question, the table layout, and the rows Claude
  reads (which can include names and salaries) are sent to Anthropic. The `users` and
  `sessions` tables can't be read.
- **Server-side fallback is on.** If Claude declines a request, the API retries it on
  Anthropic's recommended fallback model in the same call (`fallbacks: "default"`); the
  page shows which model answered.
- Each person can ask 20 questions an hour; every question goes in the activity log.
- Any signed-in role can ask, because the SQL console is open to every role too.

### DSL Studio

Four playgrounds, all running in your browser (nothing you write runs on the server):

- **BDAI Script**: BDAI's own small language (see below). The guide under the editor lists everything it can do.
- **Python**: real Python 3 (Pyodide). The first run downloads Python from
  `cdn.jsdelivr.net` (about 10 MB), so it needs internet once; after that the browser
  caches it. `input()` reads from the "Input for input()" box, one line per call. Common
  packages such as `numpy` load automatically when you import them.
- **HTML + CSS + JS**: three files and a live preview with its console.
- **JavaScript**: plain JavaScript with `console.log` and top-level `await`.

The Python, web and JavaScript playgrounds run in sandboxes that can't reach this app,
its cookies or your account. Stop ends a run straight away, even an endless loop.
Ctrl+Enter runs the code and Tab indents.

#### BDAI Script

```
# Comments start with #
let name = "Mathopea"
print("Hello,", name)

-- after time(5000) clr_scrn
# Clears the screen after 5000 milliseconds (5 seconds), then does the next work

-- delay time(20000)
# Waits 20000 milliseconds (20 seconds), then runs the lines after it

-- blink "." after time(1000/3), "." after time(1000/3), "." after time (1000/3), clr_scrn, loop() while times <= 10
# Displays . then waits 1/3 of a second, . then 1/3 s, . then 1/3 s, clears, and starts again: 10 times

group Point {
    let x = 0
    define __constructor__(x) {
        self.x = x
    }
    define show() { print("x =", self.x) }
}
let p = Point(3)
p.show()

module tools : start
    define double(n) { return n * 2 }
end
print(tools.double(4))   # use a module's members with name.member
use tools                # or bring them all in
print(double(5))
```

| Feature | How it works |
|---|---|
| `-- after time(ms) ...` | Waits `ms` milliseconds, then does one statement or a `{ block }`, then carries on |
| `-- delay time(ms)` | Waits `ms` milliseconds before the next line (at most 10 minutes; Stop ends it early) |
| `clr_scrn` | Clears the screen |
| `-- blink part, part, ..., loop() while cond` | Shows each part on the same line: `"text" after time(ms)` shows the text and then waits, a part without `after` doesn't wait, and `clr_scrn` clears the screen. `loop() while cond` (last) runs all the parts again while `cond` is true; `times` is the round number (1, 2, 3, ...), so `while times <= 10` gives 10 rounds. Without `loop()` the parts run once. A `clr_scrn` as the very last parameter, after `loop() while ...`, clears the screen once, when the whole animation is over: `-- blink "." after time(300), "." after time(300), loop() while times <= 5, clr_scrn` |
| `group Name { ... }` | Like a class: `let` fields, `define` functions, `__constructor__` runs on `Name(...)`, and `self` is the object |
| `module name : start ... end` | Runs its code once and keeps what it defines under `name` |
| Basics | `let`, `define`, `return`, `if / elif / else`, `while`, `for x in ...`, `break`, `continue`, lists, dicts, `and / or / not` |
| Built-ins | `print input len range str num int round abs sqrt floor ceil min max random type now keys` |

**Functions, one-line if, input and catching errors:**

```
# Defining functions
define function(param1, param2) {
    return t"{param1}, {param2}"
}
print(function("Hello", "UFGHSJ-JHDJDJJ"))

# Short anonymous functions
operate = (a, b, op) ==> a + b if op == "+" else a - b if op == "-" else a * b if op == "*" else a / b
*{{if ZeroDivisionError print("Cannot divide by zero")}}* if op == "/" else a ** b
*{{if Error(a == 0 and b < 0) print("Invalid operation")}}* if op == "^" else None

# Error handling
num1 = ? "Enter a number: " input_type = float
num2 = ? "Enter another number: " input_type = float
print(num1 / num2) *{{if ZeroDivisionError print("Can't divide by zero")}}*

# Custom errors
a = "Hello"
b = ", Hi"
print(t"{a}, {b}") *{{if Error("Hello, , Hi") print("Double commas")}}*
```

| Feature | How it works |
|---|---|
| `define name(a, b) { ... }` | Makes a function. Works inside a `group` too. `define(a, b) { ... }` without a name is a function value with several lines; for one expression use `(a, b) ==> ...`. (The old `fn` keyword is gone: writing it gives an error that says to use `define`.) |
| `(a, b) ==> expr`, `n ==> expr`, `() ==> expr` | A short function that gives back `expr` (`=>` also works after the brackets) |
| `x if condition else y` | A one-line if, as in Python. Chain them: `a if c1 else b if c2 else c` |
| `t"text {expr}"` | A template string, like Python's `f""`. Format specs such as `{x:.2f}`, `{x:>6}`, `{n:,}` work; `{{` and `}}` are plain braces |
| `"say \"hi\""` | A backslash escapes the next character, as in Python: `print("\"")` prints `"`. Also `\'`, `\\`, `\n` and `\t` |
| `? "prompt" input_type = int` | Asks a question; type the answer in the box on the screen and press Enter. `input_type` can be `str` (the default), `int`, `float`, `number` or `bool` (yes/no). `input("prompt")` works too |
| `list.insert(index, x)` | Puts `x` at that position, as in Python (the index comes first) |
| `None`, `True`, `False` | The same as `none`, `true`, `false` |
| `expr *{{if ZeroDivisionError handler}}*` | Runs `expr`; if it fails with that error, runs `handler` instead, and the handler's value is the result. An error handler always goes inside `*{{ }}*`, straight after what it guards. More clauses: `*{{if IndexError h1 if KeyError h2}}*`. A line that starts with `*{{` carries on the line above |
| `*{{if Error handler}}*` | `Error` catches any error. Inside a handler, `err` holds the message |
| `*{{if Error(condition) handler}}*` | If the condition is true, the handler runs **instead of** the expression |
| `*{{if Error(value) handler}}*` | If the expression gives that value, or a `print(...)` in it would show exactly that text, the handler runs instead (and nothing is printed) |

**My scripts and import:** **Save as…** saves the script in the editor to your account under a name; **My scripts** opens one again and **Delete** removes the open one. Only you can see your saved scripts (the SQL console can't read them either). Any of your scripts can then use what a saved script defines:

```
# saved as "My maths"
define sq(n) { return n * n }
cube = n ==> n * sq(n)
```

```
import my_maths                # the whole script: my_maths.sq(4)
import my_maths as m           # under another name: m.sq(4)
import "My maths" as mm        # a saved name with spaces, in quotes, needs "as"
from my_maths import sq, cube  # just these names
from my_maths import *         # everything (names starting with _ stay private)
```

Case, spaces, dashes and underscores in the name don't matter, so `import my_maths` finds "My maths". Each saved script runs once per Run, however often it is imported. It starts with only the built-ins, so it can't see the importing script's variables, and two scripts can't import each other. An error inside an imported script names the script and its line and marks your line that led there, e.g. `ZeroDivisionError on line 5: Division by zero (in "My maths", line 6)`. A name that isn't saved is an `ImportError`. `import`, `from` and `as` are only special at the start of an import line, so they still work as variable names.

**Error types:** `ZeroDivisionError` (`/` or `%` by zero, `0 ** -1`), `IndexError`, `KeyError`, `NameError`, `AttributeError`, `ValueError` (e.g. `num("abc")`, `(-8) ** 0.5`), `TypeError` (e.g. `"a" - 1`), `EOFError` (no answer to a question), `ImportError` (no saved script by that name), and `Error` for all of them. Mistakes in how the code is written are a `SyntaxError`. The limits (too many steps, too deep) can't be caught.

Errors name their type and the line they happened on, e.g. `ZeroDivisionError on line 3: Division by zero`, and mark the line in the editor.

### Manage accounts from the command line

If nobody can sign in (for example, the only admin forgot their password):

```bash
python3 manage.py list-users
```

```bash
python3 manage.py reset-password USERNAME
```

```bash
python3 manage.py create-user USERNAME --role admin
```

Passwords are typed in hidden, never as arguments, so they don't end up in your shell history.

### Run the tests

```bash
python3 -m unittest discover -s tests -v
```

This also runs the BDAI Script tests if Node.js is installed. To run only those:

```bash
node --test
```

### How it fits together

```
app.py                  Web server: serves the frontend and the JSON API under /api/,
                        and checks who is signed in and what their role allows
manage.py               Command-line account tools (list, create, reset password)
backend/
  auth.py               Accounts, password hashing, sessions, roles, activity log
  db.py                 SQL tables, employee + article storage, managers, read-only SQL console
  people.py             Org chart, salary bands, hiring trends, what-if planner
  ask.py                "Ask your data": Claude tool-use loop over read-only SQL
  mathopea.py           Math tools and a safe formula evaluator for the plotter
  experimentium.py      Random experiments
  datalab.py            CSV statistics, correlation and linear regression
  techenhance.py        Text, JSON, Base64, hashing and password tools
static/
  index.html            Page structure (HTML)
  style.css             Styling, including dark mode (CSS)
  js/app.js             Page logic: sign-in, pages, calls the API with fetch() (JavaScript)
  js/theme.js           Applies the saved light/dark theme before the page paints
  js/charts.js          Canvas charts with hover tooltips and data tables
  js/bdai-script.js     The BDAI Script language: tokenizer, parser and interpreter
  js/python-worker.js   Runs Python (Pyodide) in a background worker for the Python playground
  sandbox.html          Sandboxed page that runs web and JavaScript playground code
tests/test_app.py       Automated tests for the backend and the API
tests/bdai_script.test.mjs  Tests for the BDAI Script language (Node.js)
harmonic_numbers.py     Harmonic number calculator (also usable on the command line)
```

The browser loads the HTML, CSS and JavaScript. When you click something, JavaScript
sends a request such as `GET /api/employees?search=dev` to Python, Python reads the SQL
database or does the calculation, and sends back JSON that JavaScript shows on the page.

### Security

- **Passwords** are stored only as salted scrypt hashes, never as text. They must be at
  least 10 characters and not too easy to guess.
- **Sessions** use a random token in an `HttpOnly`, `SameSite=Strict` cookie. The database
  stores only a SHA-256 of the token. Sessions end after 12 hours of inactivity or 7 days.
  Changing a password, role or active status signs that person out everywhere.
- **Brute force:** 5 wrong passwords for a username within 15 minutes locks it for a while.
  A wrong username and a wrong password get the same answer.
- **Cross-site requests:** every change must carry the session's CSRF token and be sent
  as JSON, so another website can't act in your name.
- **Roles are enforced by the server** on every API route; the page only hides buttons
  you can't use. Admins can't demote, deactivate or delete themselves, and there is always
  at least one active admin.
- **Headers:** a strict Content-Security-Policy, `X-Frame-Options: DENY` and `nosniff`.
- **Playgrounds:** web and JavaScript code runs in `sandbox.html`, whose own CSP sandboxes
  it into an opaque origin, so it can't read the app's cookies or call its API, even if
  the page is opened directly. Python runs in a worker that may only download Pyodide
  from `cdn.jsdelivr.net`. BDAI Script runs in its own interpreter and can't reach
  JavaScript objects.
- The SQL console opens the database read-only, allows only `SELECT`, can't read the
  `users` or `sessions` tables, and stops queries that run too long. "Ask your data"
  goes through the same guarded path, so Claude can't change or see more than a viewer.
- A manager can't be the person themselves or someone who reports to them (no loops).
  Deleting a manager moves their reports up to the next manager.
- The server listens only on your own computer (`127.0.0.1`) by default. To let others
  reach it, put it behind HTTPS (for example a reverse proxy such as Caddy or nginx) and
  start it with `--host 0.0.0.0 --secure-cookies`. Without HTTPS, passwords would travel
  unencrypted over the network.
- Formulas in the function plotter are checked piece by piece; they can only use numbers,
  `x`, arithmetic and the listed math functions, never run other Python code.

### Harmonic numbers on the command line

```bash
python3 harmonic_numbers.py 10           # H(10) as an exact fraction
python3 harmonic_numbers.py 10 --float   # as a decimal
python3 harmonic_numbers.py 5 --all      # H(1) through H(5)
```
