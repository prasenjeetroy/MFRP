# BDAI Hub

**Big Data + AI learning server.** A self-contained, hi-tech web platform you can read from top to bottom: a Python HTTP framework, a login system, a machine-learning library, a programming language (BDAI Script), a Data Brain that answers plain-English questions about your tables, a Code Playground for Python, web pages and JavaScript, and 14 apps, all written from scratch on the Python standard library and vanilla HTML/CSS/JS. It comes with a 13-lesson Academy that teaches you how every part works.

No `pip install`, no `npm install`, no build step.

## Quick start

```bash
cd bdai-hub
python3 server.py --demo
```

Open <http://127.0.0.1:8000> and log in as **demo / demo12345**, or register your own account. The first account ever registered becomes the admin.

Requires Python 3.10+. Useful flags:

| Flag | Meaning |
|---|---|
| `--port 9000` | listen on another port (default 8000) |
| `--host 0.0.0.0` | reachable from other devices on your network |
| `--db path.sqlite3` | database file (default `data/bdai.sqlite3`) |
| `--demo` | create the demo account with a sample note and tasks |
| `--quiet` | don't log every request |
| `--secure-cookies` | mark cookies `Secure` (use when running behind HTTPS) |

## Run it in the cloud (no download)

### PythonAnywhere (free, keeps your data)

PythonAnywhere's free plan keeps files permanently, so the SQLite database (accounts, notes, tasks, progress, saved models) survives. The app talks to it through WSGI (`wsgi.py`, `bdai/web/wsgi.py`).

1. Create a free **Beginner** account at pythonanywhere.com.
2. **Consoles → Bash**, then run:
   `git clone -b claude/vibrant-feynman-h2hcmo https://github.com/prasenjeetroy/MFRP.git`
3. **Web → Add a new web app → Next → Manual configuration** (not Flask or Django) **→** the newest Python 3 offered (3.10+) **→ Next**.
4. On the **Web** tab, open the **WSGI configuration file** link (`/var/www/<username>_pythonanywhere_com_wsgi.py`), delete everything in it, paste the template below, fill in your values and **Save**. This file is private to your account; never put the real values in this repository.
5. On the **Web** tab, under **Security**, switch **Force HTTPS** on.
6. Press the green **Reload** button and open `https://<username>.pythonanywhere.com`.

```python
import os
import sys

os.environ["BDAI_ADMIN_USER"] = "your_username"
os.environ["BDAI_ADMIN_PASSWORD"] = "a long password with digits 2026"
os.environ["BDAI_ACCESS_KEY"] = "key that normal users type to log in"
os.environ["BDAI_ADMIN_KEY"] = "key that admin accounts type to log in"
os.environ["BDAI_ALLOW_REGISTRATION"] = "1"   # "0" = nobody else can sign up
os.environ["BDAI_SECURE_COOKIES"] = "1"       # needs Force HTTPS
os.environ["BDAI_TRUST_X_REAL_IP"] = "1"      # PythonAnywhere's proxy sends the visitor's IP

sys.path.insert(0, "/home/YOUR_PYTHONANYWHERE_USERNAME/MFRP/bdai-hub")
from wsgi import application  # noqa: E402,F401
```

Delete the `BDAI_ACCESS_KEY` / `BDAI_ADMIN_KEY` lines if you don't want keys. If a value contains a `"`, wrap it in single quotes instead.

- **Something wrong?** The **Error log** link on the Web tab shows the reason (for example a weak `BDAI_ADMIN_PASSWORD`).
- **Updating:** in a Bash console run `cd ~/MFRP && git pull`, then press **Reload**. Your data stays.
- **Keeping it on:** free web apps must be extended every 3 months with the **Run until 3 months from today** button on the Web tab.

### Render (free; add the GitHub backup to keep your data)

Free web service:

| Setting | Value |
|---|---|
| Branch | the branch that contains `bdai-hub/` |
| Root Directory | `bdai-hub` |
| Language / Runtime | Python 3 |
| Build Command | `echo "no dependencies"` |
| Start Command | `python3 -u server.py --host 0.0.0.0 --secure-cookies` |
| Health Check Path | `/api/system/health` |

Render tells the server which port to use through the `PORT` variable, and the server reads it. The site is public, so lock it with the environment variables below. Don't use `--demo` on a public site. On the free plan the service sleeps when idle, and its disk is wiped whenever it restarts (including waking from sleep). Turn on the GitHub backup below to keep your data.

### Keeping Render's data: backup to a private GitHub repo

With two environment variables set, the server saves its database to a **private** GitHub repository a few seconds after each change, and once more when Render stops it. When Render starts it again, it loads the last backup before opening the database. Every save is a commit, so GitHub also keeps the old versions.

1. On GitHub, create a new repository, for example `bdai-data`. Choose **Private**, tick **Add a README file**, then click **Create repository**.
2. Make a token: GitHub → your picture → **Settings** → **Developer settings** → **Personal access tokens** → **Fine-grained tokens** → **Generate new token**.
   - **Repository access:** *Only select repositories* → `bdai-data`.
   - **Permissions → Repository permissions → Contents:** *Read and write*.
   - Generate it and copy it. GitHub shows it only once.
3. On Render, open your service → **Environment**, add these two variables, then save and deploy:

| Variable | Value |
|---|---|
| `BDAI_BACKUP_REPO` | `yourname/bdai-data` |
| `BDAI_BACKUP_TOKEN` | the token |

The log then shows `Backup   : yourname/bdai-data -- no backup yet, starting fresh` and, after the first change, `Backup: saved to GitHub`. After later restarts it shows `restored bdai.sqlite3.gz`.

Things to know:

- The server refuses to back up to a **public** repo, because the backup holds accounts (hashed passwords), notes and tasks.
- If the backup can't be loaded when the server starts (wrong token, expired token, repo renamed), the server **stops with an error** instead of starting empty, so it never overwrites a good backup with an empty database. The error is in the Render log. When a token expires, make a new one and replace `BDAI_BACKUP_TOKEN`.
- A change made in the last few seconds before a sudden crash can be lost; normal sleeps and restarts upload first.
- Optional: `BDAI_BACKUP_FILE` changes the file name inside the repo (default `bdai.sqlite3.gz`).

### Locking the Hub (environment variables)

All optional; with none set, anyone can register and the first account becomes admin.

| Variable | Effect |
|---|---|
| `BDAI_ADMIN_USER`, `BDAI_ADMIN_PASSWORD` | The owner's admin account, created (or repaired) on every start |
| `BDAI_ALLOW_REGISTRATION` | `0` closes sign-ups completely |
| `BDAI_ACCESS_KEY` | Normal users must enter this key to register and to log in |
| `BDAI_ADMIN_KEY` | Admin accounts must enter this key to log in |

**Admins and the founder.** The founder is the `BDAI_ADMIN_USER` account (or, without it, the first account made). On the Profile page any admin can make a user an admin; only the founder can demote an admin or delete someone else's account. Nobody can demote or delete the founder, and an admin can't demote themselves. Anyone else can delete their own account. Normal users never see other accounts. Each of these changes asks for your password again; if you forgot it, the access key your account logs in with (`BDAI_ADMIN_KEY` for admins, else `BDAI_ACCESS_KEY`) works instead, and wrong tries are rate-limited.

Keep the values out of the code and the start command: the repository is public, but Render hides environment variable values. The startup log says which locks are on without printing any value. Use long keys (12+ characters).

**GitHub Codespaces:** create a codespace on the branch, then run `cd bdai-hub` and `python3 server.py --demo`, and open the forwarded port 8000.

## The 14 apps

| App | What you learn |
|---|---|
| **ML Lab** | Train 10 algorithms on 8 datasets. See decision boundaries, confusion matrices, loss curves, feature importances and tree rules; save models and predict |
| **Neural Playground** | Build a network layer by layer and watch the boundary form epoch by epoch |
| **Cluster Lab** | k-means with the elbow curve, silhouette score and convergence |
| **DSL Studio** | Learn BDAI Script with the built-in 14-lesson **BDAI Course** (read beside the editor, ▶ Try it on every sample). Write BDAI Script with syntax highlighting, auto-closing brackets and auto-indent; see tokens and the syntax tree; save scripts. Output plays back in real time, with `-- delay` waits and `clr_scrn`. `?` asks in the console: type the answer there and press Enter, as in a terminal |
| **Code Playground** | Write and run **Python**, a **web page** (HTML + CSS + JS, with a live preview) or plain **JavaScript**, all in your browser. `input()` and `prompt()` ask in the console. Examples to start from; save your code to your account. See [Code Playground](#code-playground) |
| **Data Explorer** | Upload a CSV for an automatic profile, histograms, a correlation heatmap and insights; train on your own data |
| **Data Brain** | Load any CSV and ask questions in plain English ("average salary by department", "who earns the most?", "what drives revenue?"). Two neural networks work out what each column means and what you're asking; ordinary code computes the exact answer, with a chart, a table and the matching pandas code. See [Data Brain](#data-brain) |
| **Text AI** | Naive Bayes sentiment with per-word evidence, per-sentence analysis and term frequencies |
| **Academy** | 13 lessons with progress tracking. BDAI Script examples open in DSL Studio; Python examples run in your browser with a ▶ Run Python button, and `input()` asks in the output |
| **Notes** | Markdown notes with search, tags and pins |
| **Tasks** | Kanban board with drag and drop and optimistic updates |
| **API Explorer** | Every endpoint listed from the live router; send requests and see raw JSON |
| **System Monitor** | Live requests, status codes, busiest routes, memory, CPU and database rows |
| **Profile** | Display name, password change, active sessions, sign out everywhere |

Press **Ctrl/⌘ + K** anywhere to open the command palette.

**Themes:** pick one under **Theme** in the user menu (your name, top right). The blue landscape behind the page is the same in all of them (`static/js/core/theme.js`, colours in `static/css/base.css`).

| Theme | Look |
|---|---|
| **Automatic** (default) | Signature, and New Year during the season |
| **Signature** | The blue Hub look |
| **Midnight** | Deeper, darker panels and calm indigo accents |
| **Bright** | Light cards, menus and top bar; code editors and consoles stay dark |
| **New Year** | Gold and pink, with fireworks over the landscape |

**New Year season:** from 26 December to 19 January (it turns itself off on 20 January), Automatic shows the New Year theme and the top bar wishes a happy new year (`static/js/core/holiday.js`). Click that chip to turn the theme off or back on for the season; turning it off goes back to the theme you had before. With "reduce motion" set, the fireworks are a still picture.

## The Academy (learning path)

| # | Lesson | Topics |
|---|---|---|
| 1 | Welcome | architecture tour, request lifecycle |
| 2 | Python functions | closures, decorators, `*args/**kwargs`, generators, introspection |
| 3 | HTTP and a web framework | routing, middleware, static files, SQLite |
| 4 | Login and security | PBKDF2, sessions, cookies, rate limits, CSRF, XSS, IDOR |
| 5 | Frontend | ES modules, DOM building, fetch, routing, canvas, CSS grid |
| 6 | ML foundations | train/test, overfitting, metrics, cross-validation |
| 7 | Linear models | gradient descent by hand, logistic regression, softmax |
| 8 | Trees, kNN, Bayes | Gini, random forests, choosing an algorithm |
| 9 | Neural networks | backpropagation, initialisation, momentum, PyTorch mapping |
| 10 | Unsupervised | k-means++, silhouette, PCA by power iteration |
| 11 | Building a language | lexer, recursive-descent parser, interpreter, sandbox |
| 12 | Text AI and roadmap | TF-IDF, EDA, NumPy → pandas → scikit-learn → PyTorch |

Lessons are Markdown files in `lessons/`. Add `14-anything.md` and it appears in the Academy.

### Running the Python examples

Fence a Python example as ```` ```python run ```` and the Academy gives it a **▶ Run Python** button. The code runs in the learner's browser, never on the server, because running code that anyone sends would let them take over the machine. It uses [Pyodide](https://pyodide.org), real Python 3 compiled to WebAssembly, with NumPy, pandas and scikit-learn. Python downloads from the jsDelivr CDN on the first run (about 10 MB), and the browser caches it after that.

`input()` works like a terminal: the prompt appears in the output with a caret, and Python really waits until you type an answer and press Enter. The worker sleeps on memory it shares with the page (`SharedArrayBuffer` and `Atomics.wait`), which browsers allow only on *cross-origin isolated* pages, so every response carries `Cross-Origin-Opener-Policy: same-origin` and `Cross-Origin-Embedder-Policy: require-corp`. A proxy in front of the Hub must pass these headers through.

- The examples of one lesson share their variables, like the cells of a notebook. Running an example first runs the ones above it that have not run yet.
- Python runs in a Web Worker (`static/js/python-worker.js`), so a slow example never freezes the page. **Stop** ends the worker, and the next run starts Python again.
- Only the worker file is allowed to load the CDN and WebAssembly (`WORKER_CSP` in `bdai/web/security.py`). Every page keeps the strict policy.
- Mark only examples that run on their own. Excerpts of the Hub's code (methods using `self`, routes using `app`) stay plain ```` ```python ````. PyTorch, FastAPI and `hashlib.pbkdf2_hmac` are not available in Pyodide, so those examples stay plain too.

## Code Playground

Three tabs, each with an editor (syntax colours, auto-indent, auto-closing brackets, Tab to indent, Ctrl+Enter to run), examples and a console. Nothing runs on the server.

| Tab | Where the code runs |
|---|---|
| 🐍 **Python** | Real Python 3 (Pyodide) in a Web Worker, the same as the Academy's examples. NumPy and pandas load when you import them. `input()` asks in the console and Python waits for your answer |
| 🌐 **HTML + CSS + JS** | Three files, `index.html`, `style.css` and `script.js`. The preview updates as you type (turn **Live** off to update only on Run), and `console.log` from your page appears under it. Errors show the line in `script.js` |
| ⚡ **JavaScript** | A Web Worker, so an endless loop can't freeze the page: **Stop** ends it. `console.log`, `console.table`, `console.time` and friends print to the console; top-level `await` works; `prompt()` and `input()` ask in the console |

What you type is kept in this browser as a draft. **Save** stores it in your account (the `snippets` table, `/api/play/snippets`), so **My code** shows it on any device you log in on.

How the code is kept away from your account:

- **Web pages** run in `static/play-frame.html` inside an `<iframe sandbox>` without `allow-same-origin`. The page gets an *opaque origin*: it can't read the Hub's cookies, storage or pages, and its requests to the API carry no login. Its own policy lets it run inline scripts and load from anywhere. Because the Hub is cross-origin isolated (see [Running the Python examples](#running-the-python-examples)), images and scripts from other sites load only if they send a `Cross-Origin-Resource-Policy` or CORS header. Most CDNs (jsDelivr, unpkg, cdnjs) do.
- **JavaScript** runs in `static/js/js-worker.js`, whose policy allows `eval` (that is how your code runs) but no network requests at all: a worker has the Hub's origin, so it could otherwise call the API as you.
- **Python** runs in `static/js/python-worker.js`, which may only fetch from the Pyodide CDN.
- **Pages from code** (`display(HTML(...))` in Python, `html(...)` in BDAI Script) go into the same sandboxed `play-frame.html` as the web page tab (`static/js/core/htmlframe.js`), and the frame grows to fit the page.

**Graphs and pages from Python** (here and in the Academy's examples):

- `import matplotlib.pyplot as plt` ... `plt.show()` puts the figure in the console as a picture. Figures you don't `show()` appear when the run ends, as in a notebook. This uses a small backend (`bdai_mpl_backend`, written into Python's file system by the worker) that draws with Agg and sends a PNG.
- `display(HTML("<b>hi</b>"))` shows a web page, and its scripts run. `display(df)` shows a pandas table. `display` and `HTML` need no import; `from IPython.display import HTML, display` works too (a small stand-in, so the real IPython, a dozen packages, isn't downloaded).

A web page with an endless loop can still freeze the tab, as in any browser playground; the JavaScript tab is the safe place for those.

## Data Brain

Data Brain (`bdai/brain/`) reads a table and answers questions about it. Two small neural networks do the understanding:

| Model | Job | Size | Trained on |
|---|---|---|---|
| Column model | What each column means: money, date, person name, place, yes/no, ID, percentage, score… (17 meanings) | 358 → 48 → 17, ~18,000 weights | 4,080 generated columns |
| Question model | What a question asks: average, total, count per group, trend, ranking, correlation, outliers, "what drives X"… (17 intents) | 2,847 → 64 → 17, ~183,000 weights | 6,800 generated questions |

Before the question model reads a question, every column name, value and number is swapped for a placeholder ("average salary per department in Berlin" → "average NUMCOL per CATCOL in VALUE"). That is why it works on tables it has never seen. The answer is then computed by ordinary code (`answer.py`), never guessed by a model. Each answer shows how the question was understood, and the person can correct it: pick another reading of the question, or change a column's meaning.

The trained weights ship in `bdai/brain/models/brain.json.gz` (about 400 KB), so the server starts instantly. To retrain (about 4 minutes, pure Python):

```bash
python3 -m bdai.brain.train
```

Scores (from the model cards in the app; **Final unseen** is 48 questions written after training finished and never used to tune the model):

| | Generated test | Hand-written | Final unseen | Naive Bayes baseline |
|---|---|---|---|---|
| Column model | 98% | 87% | – | 76% |
| Question model | 99% | 95% | 92% | 93% |

What it can't do: it understands one question at a time (no follow-ups like "and in Berlin?"), it only knows English, and the question model knows the 17 intents above and nothing else. Anything outside them gets mapped to the closest one; when it is less than 50% sure, the app says so and offers the other readings. The training data is generated, so very unusual wordings or column formats can fool it. Lesson 13 explains how it all works.

## BDAI Script

```bdai
let parts = dataset("iris") |> shuffle(7) |> split(0.75)
let model = train("tree", parts[0], {max_depth: 3})
print("accuracy:", pct(evaluate(model, parts[1]).accuracy))
explain(model)
```

Run it in DSL Studio, or from the terminal:

```bash
python3 -m bdai.dsl examples/04-house-prices.bdai   # run a file
python3 -m bdai.dsl -e 'print(2 ** 10)'             # one-liner
python3 -m bdai.dsl                                 # interactive REPL
python3 -m bdai.dsl --tokens examples/01-hello.bdai # lexer output
python3 -m bdai.dsl --ast examples/01-hello.bdai    # syntax tree
python3 -m bdai.dsl --fast examples/06-groups-and-modules.bdai  # skip the waits
```

### The BDAI Course

DSL Studio has a course built in: press **BDAI Course** at the top of the studio and a reading column opens beside the editor. Its 14 lessons give an overview of the whole language, from first steps through values, maths, collections, decisions, loops, functions, errors, input and animation, interfaces and modules, special numbers, graphs, calculus and algebra, to data, machine learning and the web, about 2.9 hours in all. Press **▶ Try it** under any code sample and it goes into the editor and runs, without leaving the lesson. **Complete & next** marks a lesson done; your progress and the open lesson are kept in the browser, and the contents page has a **Continue** button.

The lessons are Markdown files in `bdai/dsl/course/` (`NN-slug.md`, with a short `title`/`summary`/`minutes` header), served by `GET /api/dsl/course`. The tests run every code sample in every lesson, so a change to the language that breaks a lesson fails the build. A sample fenced as ```` ```bdai error ```` must stop with an error (it shows one on purpose), ```` ```bdai answers=Asha|12 ```` gives the answers to its `?` questions, and ```` ```bdai norun ```` is only shown (it needs a saved script or the web), though it must still parse.

### Timers, interfaces and modules

```bdai
print("Get ready")
-- after time(5000) clr_scrn
# Clears the screen after 5000 milliseconds (5 seconds), then does the next work
-- delay time(2000)
# Waits 2000 milliseconds (2 seconds), then runs the lines after it
-- animate "." after time(1000/3), "." after time(1000/3), "." after time (1000/3), clr_scrn, loop() while times <= 10
# Displays . then waits 1/3 of a second, . then 1/3 s, . then 1/3 s, clears, and starts again: 10 times
# (it plays while the rest of the script goes on)

interface Point {                      # like a class; methods use @
  x = 0
  @cstr(x) {
    self.x = x
  }
  @show() { print("x =", self.x) }
}
Point(3).show()

module tools : start
  define twice(n) { return n * 2 }
end
tools.run()                        # a module runs only when you call run()
print(tools.twice(4))              # name.member
use tools                          # or bring every member in
print(twice(5))
from tools --> twice               # or only some: twice(5), without tools.
```

| Statement | What it does |
|---|---|
| `-- delay time(ms)` | Waits `ms` milliseconds, then carries on (at most 10 minutes; 1 hour in total per run) |
| `-- after time(ms) ...` | Waits, then does one statement or a `{ block }`. A shortcut for `-- delay time(ms), ...` |
| `-- step, step, ..., loop() while cond` | **A chain of steps plays while the script goes on.** `-- after time(10) print("Hi"), after time(2000) clr_scrn, after time(2000), print("Hello"), loop() while times <= 10`. A step is `delay time(ms)` or `after time(ms)` (a wait), `after time(ms) step` (wait, then do it), `clr_scrn`, a statement (`print(...)`, `x += 1`, `for ... { }`), or something to show on the same line (`"text" after time(ms)`). The script and every animation take turns on one clock, in time order, so a print at 1.5 s in the script comes between an animation's prints at 1 s and 2 s. When the script ends, the run waits for the animations still playing. One `-- delay` or `-- after` with nothing more holds the script, as before |
| `clr_scrn` | Clears the output screen; the brackets are optional |
| `-- animate step, step, ..., loop() while cond` | **Plays a chain whose shown steps go on the same line** (it replaces `-- blink`, which is gone): `"text" after time(ms)` shows the text and then waits, a step without `after` doesn't wait, `clr_scrn` clears the screen, and `delay time(ms)` waits without showing anything (after a `clr_scrn`, the screen stays blank that long: `-- animate "...".char() after time(1000/3), clr_scrn, delay time(1000/3), loop() while times <= 10`). `loop() while cond` (last) runs all the steps again while `cond` is true; `times` is the round number (1, 2, 3, ...), so `while times <= 10` gives 10 rounds. Without `loop()` the steps run once. A `clr_scrn` after `loop() while ...` clears the screen once, when the whole animation is over |
| `-- animate {` *new line* `print("Hi"), delay time(2000)` *new line* `@loop() while times <= 5` *new line* `}` | **An animate block**: one chain a line, played in turn (so long animations don't need long lines). `animate ...` inside it plays there. `@loop() while ...` (or `loop() while ...` alone) on the last line plays the whole block again, with its own `times` |
| `a = animate { ... }`, `a.run()`, `a.wait()` | **An animation is a value**: kept, it doesn't play until `a.run()`. `a.wait()` holds the script until it is over (starting it first if it isn't playing). A bare `animate { ... }` line plays, and so does calling a function that gives one: `dot_load = tms ==> animate { ... }; dot_load(10)` |
| `-- animate "...".char() after time(1000/3)` | **A list step shows its items one at a time**, each followed by the wait. `text.char()` gives the list of characters. `time([1000, 3532, 2422])` gives each item its own wait (one wait per item) |
| `f = (x) ==> -- animate x after time(300)` | A short function can have a timing statement (`-- animate`, `-- delay`, `-- after`) as its body |
| `f = (x) ==> {` *new line* `...` *new line* `}` | **A block after `==>`**: a `{` followed by a new line starts a body of statements, as in `define`, and `return` gives the value. A `{` holding `name: value` pairs, an empty `{}`, or a set written over several lines is still a dict or set, so `(n) ==> {name: n}` keeps working |
| `interface Name { ... }` | Fields (`name = value`, or `let name = value`), methods written `@name(params) { ... }` or `@name(params) ==> expr` (inside an interface, `@` and not `define`: `define show()` there is a `SyntaxError` that shows the `@` form), and the constructor `__cstr__`, written `@cstr(...)` (or `@constructor(...)`), runs on `Name(...)`; `self` is the object. **An interface without a `__cstr__` gets a default one** that fills the fields in order or by name: with fields `x = 0` and `y = 0`, `Point(3, 4)` sets both, `Point(y = 4)` only `y`, and `Point()` keeps the defaults. The old name `group` is a `SyntaxError` that shows the `interface` spelling |
| `interface Admin(User) { ... }` | **Extends** `User`: `Admin` has `User`'s fields (first) and methods, plus its own, which win. `super.greet()` in `Admin`'s methods runs `User`'s version, and `super.cstr(...)` its constructor. An `Admin` counts as a `User` (`isinstance(a, "User")`, a `u: User` parameter). One parent each, and it can have its own |
| `interface Name --> @cstr(n) ==> self.n = n; @hi() ==> print("hi")` | **An interface on one line.** Members are separated by `;`: `@method(...) ==> ...` and `let field = value`. Inside a method, `\|` adds another statement, so `@cstr(x, y) ==> self.x = x \| self.y = y` sets both (a value then needs `return`, as for `==>`) |
| `err_name BothNegative(a, b) { *{{if Error((a and b) < 0) print("...")}}* }` | **A stored check**, written once and used anywhere. `BothNegative(x, y)` runs its checks: the first that fires runs its handler and the call gives `true`; otherwise `false`. In a handler, `*{{if BothNegative(a, b)}}*` works like an `Error(...)` check (on a question it asks again); add `-> terminate` to stop instead. Any function that gives true/false can be used the same way |
| `module name : start ... end` | Keeps code together under `name`. **Writing it doesn't run it:** `name.run()` runs its code, and then what it defines is there as `name.member`; `use name` copies it all in. Before `run()`, `name.member` and `use name` are errors that say so. `run()` gives back the module (`tools.run().twice(4)`) and calling it again starts afresh; a module can't define its own `run` |
| `from tools --> a, b` | **Brings some of a module's members in** (after `tools.run()`), so they are used as `a()` and `b` without `tools.`. Unlike `use`, only those come in, and the name `tools` is hidden afterwards: `tools.c()` is an error that says to add `self`. `from tools --> a, b, self` keeps `tools` too, so the rest are still `tools.c()`. A name the module doesn't have is an `ImportError` |

Scripts run on the server, which never sleeps: a wait is recorded in the output, and DSL Studio plays the output back with the real pauses (Stop ends it early). `clock()` counts the waits. In the terminal, waits really pause and `clr_scrn` clears the terminal. `interface`, `module`, `use`, `start`, `end`, `after`, `delay`, `animate`, `loop`, `time`, `try`, `except`, `finally` and `err_name` are only special in these positions, so they still work as variable names.

### Variables, data structures and input (Python-style)

```bdai
# Normal variable
variable = "my variable"
# Constant variable (non-editable)
const var = 3

# Template strings: like Python's f"", written t""
print(t"{variable} and {var * 2}, two decimals: {3.14159:.2f}")

my_list = [1, 2, 3, 4, 5, true, false, 6.5, "Hello", "Hi", "BDAIScript", 97, "Coding is fun!!!"]
my_list.send("Ho-ho-ho!")   # adds "Ho-ho-ho!" at the end
my_list.delete("Hi")        # removes the first "Hi"
.insert(3, 25)              # a line starting with "." works on the same list: 25 goes to index 3
---                         # ends that: the next "." line can't continue it
print(my_list[3], my_list[-1], my_list[1:4])

my_set = {1, 2, 3, 4, 5, 6}
print(my_set + {7}, my_set ! {2, 9}, my_set - {1}, {1, 2} <= my_set, {1, 2} < {1, 2})

person = {name: "Bhavyam", age: 12}       # a dict, like Python's
print(person.keys(), person.get("city", "unknown"))

my_matrix(3 * 3) = row1: [1, 2, 3] row2: [4, 5, 6] row3: [7, 8, 9]
print(my_matrix @ my_matrix.T)
print([x * x for x in range(5) if x % 2 == 0])
```

```bdai
my_input = ? "Enter a number: " input_type = int
print(t"You entered {my_input}")
```

| Write | What it does |
|---|---|
| `x = value` | Changes `x`, or makes it if it doesn't exist yet (like Python). A variable made inside an `if`/`for`/`while` block is still there after it. `let x = value` still makes one that lives only in its block |
| `const NAME = value` | A variable that can never be given a new value: `NAME = 1`, `NAME += 1` and `let NAME` are errors |
| `"say \"hi\""` | A backslash escapes the next character, as in Python: `print("\"")` prints `"`. Also `\'`, `\\` (one backslash), `\n` (new line) and `\t` (tab), in `t""` strings too |
| `price.2f` | **Shows a number with 2 decimals** (`.0f` to `.6f`): `3.1.2f` is 3.10, `(2 / 3).3f` is 0.667. `.0f` shows it like a whole number, but it is still a decimal number (`2.5.0f` shows 3, and `2.5.0f + 0.5` is 3). Halves round up. Kept in a variable or a list, it stays shown that way; working something out with it gives an ordinary number. In `inline`, `x.2f` shows as x, and a worked-out value (`inline x.2f =`, `@{x.2f}`) has the 2 decimals |
| `t"text {expr}"` | A template string. `{x:.2f}`, `{x:>8}` and the other Python format specs work; `{{` and `}}` are plain braces, and so are `\{` and `\}` (in any string). In DSL Studio, a `{` typed inside a `t""` string closes itself (not after a `\`) |
| `undefined`, `NaN`, `10%e100` | **More values:** `undefined` is a value that was never given (`type(undefined)` is `undefined`; it is not `null`, whose type is `null_type`). `NaN` is not-a-number (a number type, never equal to itself). `%e` after a number is a power of 10: `10%e100` is 10 × 10¹⁰⁰, `1.5%e-7` is 0.00000015 (`10 % e` is still modulo). `undefined`, `NaN` and `null` are all falsy. |
| `@(2 * pi)` | **A number kept as written:** it works out and prints as its value (`print(@(2 * pi))` is 6.283185) but `inline` shows it as written (2π, `@(2 * 2)` is 2 × 2). In a formula or `eqtn` it stays as written too. `@{...}` is still only for inline. |
| `random(1, 6)` | **Random numbers:** `random(first = 0, second = 1, value = "int", fdigits)`, both ends included: `random()` is 0 or 1, `random(10, 23, "float")` has up to 6 decimals, `random(0, 2, "float", 2)` has 2. `rdignum(10)` is a ten-digit number; `rdignum(10, "float", 2)` adds 2 decimals. Named arguments work (`random(second = 100)`); bad arguments are a `ValueError`. `rletter()` is a random capital letter and `ritem(list)` a random item. `random(1, 6) * 10`, `rdignum(6) * 100`, `rletter() * 5` or `ritem(xs) * 3` (written straight after the call) is a list of that many, all different when possible; `(random(1, 6)) * 10` in brackets multiplies. `seed(n)` repeats them. |
| `lcode("A")` | **Letter codes:** `lcode("A")` and `lcode("a")` are `1`, `lcode("Z")` is `26`; `lcode(1)` is `"A"`. Anything else is a `ValueError`. |
| `n"pi"` | The name of a number: `num(n"pi")` is 3.14159..., `num(n"e")` is 2.71828... Also `n"tau"`, `n"phi"`, `n"inf"`, `n"nan"`. `num("pi")` is an error, because `"pi"` is just text. `n{c}` is the number name held in the variable `c` (e.g. a parameter): `define f(c) { return num(n{c}) }` then `f("e")` |
| `/# ... #/` | A long comment: everything from `/#` to `#/` is skipped, over as many lines as it takes or within one line, and the code after `#/` runs as usual (`x = 1 /# note #/ + 2` is 3). The old `@# ... #@` and `&# ... #&` are SyntaxErrors that say so. `#` comments to the end of the line |
| `'''...'''`, `"""..."""` | **A long string**, as in Python: it can run over several lines and hold `'` and `"` freely. `t'''...'''` is a long template string |
| `(a and b) < 0` | **A bracketed `and`/`or` group spreads over a comparison: `and` means both, `or` means either one.** `(a and b) < 0` is `a < 0 and b < 0`; `(a or b) < 0` is `a < 0 or b < 0`; `x in (l1 or l2)` is `x in l1 or x in l2`. This differs from Python, which would compare the value of `a and b`; to compare that value, store it first: `v = a or b`. Without brackets nothing changes: `a and b < 0` is `a and (b < 0)` |
| `3 == "3"`, `3 === "3"` | **`==` is loose and `===` strict, with JavaScript's rules:** `==` turns a string or bool into a number before comparing with a number (`3 == "3"`, `"" == 0`, `true == 1` and `"0" == false` are true; `"abc" == 0` is false), `null == undefined` is true and each equals nothing else, and `NaN` equals nothing. `===` also needs the same kind of value (`3 === "3"` and `"" === 0` are false, `3 === 3.0` is true). `!=` and `!==` are their opposites. Lists, dicts and sets compare their contents. In `inline`, `===` shows as ≡ |
| `0 <= x <= 10` | **Chained comparisons**, as in Python: `0 <= x <= 10` is `0 <= x and x <= 10`, and `a < b < c < d` works the same way. The middle value is worked out once, and the chain stops at the first link that is false. All of `<`, `>`, `<=`, `>=`, `==`, `!=` and `in` can be chained. A bracketed `and`/`or` group in a chain still spreads: `(a and b) < 0 < c` |
| `loopbl(3) { ... }`, `loopbl(n) ==> a \| b` | **A block a number of times:** a whole number, 0 or more. One line: `==>`, with statements separated by `\|`. Inside it, `blcntr` counts which time it is (1, 2, 3, ...; the inner loop's count in nested loops). `break` and `continue` work in it |
| `for key, value in d.items() { }` | A loop can unpack each item into several names (`for i, x in enumerate(l)`), and so can a list comprehension: `[k for k, v in d.items() if v > 5]` |
| `try { } except ValueError as e { } except { } finally { }` | Runs the block; if it fails, the first `except` whose type matches runs, with `err` (and the `as` name) holding the message. A plain `except` catches everything and comes last; `finally` always runs. `*{{ }}*` is the one-line form |
| `r = requests.get(url, {params: {q: "cats"}})` | **Web requests, as in Python's requests.** `requests.get`, `post`, `put`, `patch`, `delete` and `head`; `import requests` works too. The options are a dict: `params`, `headers`, `json` (sent as JSON), `data` (a form, or text), `timeout` (seconds). The answer has `r.status_code`, `r.ok`, `r.text`, `r.json()`, `r.headers`, `r.url` and `r.raise_for_status()`. Failures are `ConnectionError`, `TimeoutError` and (from `raise_for_status`) `HTTPError`. See [Web requests from scripts](#web-requests-from-scripts) |
| `plot((x) ==> x ** 2, -3, 3)` | **The graph of a function**, with x from the first number to the second (-10 to 10 if you leave them out). Any function works: `plot(sin, 0, 2 * pi)`, `define sq(x) { ... }` then `plot(sq)`. Several at once, in colour with a legend: `plot({sin: sin, cos: cos}, 0, 2 * pi)` or `plot([f, g])`. Where f(x) has no real value (`sqrt` of a negative, `log(0)`, `1 / 0`, an error) the line has a gap; at a jump such as `tan` at π/2 or `1 / x` at 0 the line is broken rather than drawn straight up, and spikes are cut off so the rest stays readable. Options: `{title, points (default 200, up to 2000), x_label, y_label}`. Hover to read values. The terminal runner prints a sparkline |
| `plot3d((x, y) ==> sin(x) * cos(y), -3, 3)` | **A 3D graph**: the surface z = f(x, y), with x and y from the first number to the second (-5 to 5 if you leave them out; `{y_from: 0, y_to: 1}` gives y its own range). **Drag it to turn it**, hover to read x, y and z. Colour shows height (dark blue low, light high), with a colour bar as the key. Where f has no real value there is a hole, and spikes are cut off. `plot3d([[x, y, z], ...])` draws points in 3D instead (up to 5,000). Options: `{title, points (grid size, default 40, 5 to 80), y_from, y_to, x_label, y_label, z_label}`. A function of **one** value t that gives `[x, y, z]` draws a **3D line** instead; see the next row. In Python, matplotlib draws 3D too: `ax = plt.figure().add_subplot(projection="3d")` then `ax.plot_surface(...)` and `plt.show()` |
| `plot3d((t) ==> [cos(t), sin(t), t / 5], 0, 6 * pi)` | **A 3D line** (a parametric curve): f takes t and gives the point `[x, y, z]`; t goes from the first number to the second (0 to 2π if you leave them out). This one is a helix. One line is coloured by height; several, `plot3d({helix: f, knot: g}, 0, 2 * pi)` or `plot3d([f, g])`, each get a colour and a legend. Where f has no real point the line has a gap. `plot3d(points, {line: true})` joins a list of `[x, y, z]` points into a line. Drag to turn it; hover shows t, x, y and z. Options: `{title, points (default 300, 2 to 5000), x_label, y_label, z_label}` |
| `plot3d((x, y, z) ==> [-y, x, 0], -2, 2)` | **A 3D vector field**: a function of **three** values that gives a vector `[u, v, w]` draws an arrow at each point of a 3D grid, pointing the way the vector does. Arrows are centred on their points, coloured by size (with a colour bar), and scaled so the longest is about as long as the space between grid points. x, y and z all go from the first number to the second (-5 to 5 if you leave them out); `y_from`, `y_to`, `z_from` and `z_to` give y and z their own ranges. `{points: n}` sets how many arrows go along each side (2 to 12, default 7, so 343 arrows). `{normalize: true}` draws every arrow the same length, which helps when sizes differ a lot (the colour still shows the size). Where F has no value there is no arrow. Drag to turn it; hover an arrow to read its point, the vector and its size. Examples: `[-x, -y, -z]` (everything flows to the middle), `gradient`-style fields like `[y * z, x * z, x * y]` |
| `piecewise { x < 0: -x, x < 2: x ** 2, else: 4 }` | **A piecewise expression**: the value of the first piece whose condition is true; only that piece is worked out. Put one piece on each line, or separate them with `,` or `;`. `else:` is the rest, and comes last; without one, a value that no piece fits is a ValueError (a gap in a plot). It is an expression, so it fits in a short function: `f = (x) ==> piecewise { x < 0: 0, else: x }`, and works with `plot`, `derivative` and `integral` |
| `derivative(f, x, n?)` | **The slope** of f at x: `derivative((x) ==> x ** 2, 3)` is 6. The first derivative is **exact**, worked out with dual numbers, through every maths function, `abs` and `piecewise` (comparisons look at the real part). `n` (up to 4) asks for a higher derivative: `derivative((x) ==> x ** 3, 1, 2)` is 6; these, and functions that dual numbers can't go through (such as `floor`, `gamma`), are worked out from nearby values, to about 8 digits |
| `gradient(f, [x, y, ...])` | Every partial derivative of a function of several values: `gradient((x, y) ==> x * x * y, [3, 2])` is `[12, 9]`, the direction in which f grows fastest |
| `integral(f, a, b)` | **The area** under f from a to b: `integral((x) ==> x ** 2, 0, 3)` is 9, `integral(sin, 0, pi)` is 2. Either end can be `inf` or `-inf`: `integral((x) ==> exp(-x * x), -inf, inf)` is `sqrt(pi)`. It uses tanh-sinh quadrature, which never needs f AT the ends, so `integral((x) ==> 1 / sqrt(x), 0, 1)` is 2. An infinite area (`1 / x` from 0 to 1) is a ValueError |
| `limit(f, a, side?)` | **What f(x) gets close to** as x gets close to a, even where f(a) has no value: `limit((x) ==> sin(x) / x, 0)` is 1. `side` is `"left"` or `"right"`: `limit((x) ==> 1 / x, 0, "right")` is `inf`. If the two sides differ, it says so and asks for one. `a` can be `inf`: `limit((x) ==> (1 + 1 / x) ** x, inf)` is `e`. Something that never settles, such as `sin(1 / x)` at 0, is a ValueError |
| `solve(f, guess)` / `solve(f, a, b)` | **An x where f(x) = 0.** From a guess it uses Newton's method: `solve((x) ==> x ** 2 - 2, 1)` is 1.414214. Given a and b where f(a) and f(b) have opposite signs, it always finds the root between them: `solve(cos, 0, 3)` is π/2. To solve f(x) = g(x), solve `(x) ==> f(x) - g(x)`. For polynomials, `poly_roots([1, 0, -4])` gives every root: `[-2, 2]` (complex ones too) |
| `sigma(f, from, to)` / `product(f, from, to)` | **Σ and Π** over every whole k from `from` to `to`: `sigma((k) ==> k ** 2, 1, 4)` is 30, `product((k) ==> k, 1, 5)` is 120 |
| `algebra.steps("3x**2 + 4x - 3 = 0")` | **The working:** `algebra.steps` gives back the working of `algebra.solve` as a string, one step a line, and prints nothing. `print(algebra.steps(eq))` shows it as text; `inline @{algebra.steps(eq)}` shows each step as maths (the quadratic formula stacked, √ with a bar). The answers come from `algebra.solve` |
| `eq = eqtn x + 1 + y = 0` | **Equations:** `eqtn` makes an equation value, with as many `=` as you like (`eqtn x + y = 3 = 2 * x - y`). A letter with no value is a maths symbol in it; stored formulas are used (`y = x ** 2 + c` makes `eqtn 2 * y = 0` a quadratic). `print(eq)` and `inline @{eq}` show it with like terms collected, `inline [@{eq}]` simplifies each side, `inline _ @{eq}` shows it as built. `eq[0]` is a side, `len(eq)` how many. `algebra.solve(eq, "x")` and `algebra.steps(eq)` take it; several `=` are solved together. |
| `trig.solve("2sin(x) = 1")` | **Trig and other equations:** `trig.solve` solves equations with sin, cos and tan (and algebra), every solution in one turn, 0 to 2π, or a range you give (`[0, 10]`); fractions of π print as numbers but show as π in `inline`, with the letter and no list brackets: `inline @{trig.solve("2sin(x) = 1")}` is x = π/6, 5π/6 (`no solution` for none), in a solution box (print shows the plain list). `calc.solve` also does exp, log, sqrt and the rest (every real solution from -100 to 100): `calc.solve("exp(x) = 5")` is `[1.609438]`. Text or an `eqtn`. Polynomials still go to `algebra.solve`, exactly. |
| `y = calc.solve("y' = y", 0, 1)` | **Differential equations:** give `calc.solve` the equation (`y'`, `y''`, `dy/dx` ...), where it starts and the values there, and it gives back the function: `y(1)` is 2.718282, `calc.solve("y'' = -y", 0, [0, 1])` is sin. It can be called and plotted. |
| `algebra.solve("3x = 2")` | **The algebra module: equations written as text**, the way you'd write them on paper. `3x`, `2(x + 1)` and `(x + 1)(x - 1)` multiply, `^` is a power like `**`, and a side without `=` means `= 0`. `algebra.solve` gives a list of every solution, each once: `algebra.solve("3x = 2")` is `[0.666667]`, `algebra.solve("x**2 - 5x + 6 = 0")` is `[2, 3]`, `algebra.solve("3x**2 + 4x + 3 = 0")` is two complex numbers, and `[]` means no solution. It works with exact fractions (`0.5` is 1/2), finds a polynomial's whole-number and fraction roots exactly, and solves what is left numerically. **Several linear equations at once** give a dict: `algebra.solve(["x + y = 3", "x - y = 1"])` is `{x: 2, y: 1}`. **Making a variable the subject:** `algebra.solve("2x + 3y = 6", "x")` is `["-3y/2 + 3"]`. `algebra.steps(equation)` gives the **working** as a string, without printing it (everything on one side, the quadratic formula and its discriminant, `x = 2/3`): print it, or typeset it with `inline @{algebra.steps(equation)}`. `algebra.expand("(x + 1)**2")` is `"x**2 + 2x + 1"`; `algebra.factor("x**2 - 5x + 6")` is `"(x - 2)(x - 3)"`. It solves polynomial equations: `1 / x = 2` asks you to multiply by x first, and for `sin(x) = 0.5` use `solve((x) ==> sin(x) - 0.5, 1)`. No `import` is needed, though `import algebra` works; `help(algebra)` lists its functions |
| `inf` | Infinity, for `integral` and `limit` ends: `-inf` is minus infinity |
| More maths | `asin`, `acos`, `atan`, `atan2(y, x)`, `sinh`, `cosh`, `tanh`, `asinh`, `acosh`, `atanh`, `sec`, `csc`, `cot` (radians; `degrees(pi)` is 180, `radians(180)` is π), `log(x, base)` (`log(8, 2)` is 3), `log2`, `log10`, `erf`, `gamma` (`gamma(5)` is 24), `hypot(3, 4)` (5), `sign`, `clamp(x, low, high)`. The trig, hyperbolic and log functions take complex, hyperbolic and dual numbers too. Whole numbers: `factorial`, `gcd`, `lcm`, `comb(n, k)`, `perm(n, k)`, `is_prime`, `primes(n)`, `factors(n)` (`factors(60)` is `[2, 2, 3, 5]`), `divisors(n)`. Lists: `linspace(0, 1, 5)`, `variance`, `mode` (alongside `mean`, `std`, `sum`, `min`, `max`) |
| `inline sqrt(a) / 2` | **Maths notation:** `inline` writes an expression as real maths in the console, in a maths font (STIX Two Math, bundled in `static/fonts/` under the SIL Open Font License): `sqrt` is a radical sign with a bar, `/` a stacked fraction, `**` a raised power, `root(x, 3)` ∛x, `abs` \|x\|, `exp(x)` eˣ, `log(x, 2)` log₂, `floor` ⌊x⌋, `factorial(n)` n!, `comb(n, k)` a binomial, `pi` π, `alpha`/`theta`/`Delta`… Greek letters, `x_1` x₁, `integral`/`sigma`/`limit`/`derivative` with their signs and limits, a piecewise with a brace, a list of lists a matrix (and a matrix made with `m(2 * 2) = ...` shows its numbers after a bare `=`; `m.T` is mᵀ, `m.inverse()` m⁻¹, `det` of a written-out matrix \|a b; c d\|). Integrals take their variable from the function (`(t) ==> ...` gives dt; a named function such as `sin` gives sin(x) dx), and an integral inside an integral is a double integral: ∫∫ xy dx dy. The expression is only written, not run, so `x` needs no value. `inline a ** 2 + b ** 2 = c ** 2` writes an equation; a bare `=` at the end works it out like a calculator: `inline sqrt(2) * pi =` shows √2 π = 4.442883. You may end a bare `=` with `\\` to show that nothing more comes (`inline sqrt(2) * pi = \\`); it is optional, and leaving it out is not an error. It goes inside `print` too: `print("Area:", inline pi * r ** 2 =, "cm²")`. Browsers draw it as MathML; the terminal and `str()` get Unicode text (√2·π = 4.442883) |
| `hello = self_str` | **The name, as a string:** `hello = self_str` makes `hello` the string `"hello"` (also with `let`, `const` and `self_str()`). It works wherever a value is stored under a name: `self.title = self_str` is `"title"`, a field `title = self_str` in an interface too, `{colour: self_str}` is `{colour: "colour"}` and `d["size"] = self_str` is `"size"` |
| `x = inline_var` | **Maths symbols for inline:** `x = inline_var` makes `x` a symbol with no value, so arithmetic and maths functions on it build a formula: `r = 3 * x` is 3x, `y = x ** 2`, `n = 3 * r + 4 * y` is 9x + 4x², `sqrt(x)` is √x. The numbers in a product are multiplied and put in front: `x * 2` shows as 2x and `2 * 7 * x ** 4` as 14x⁴, and whole numbers above and below a division line cancel: `4 * x / 2` is 2x, `6 * x / 4` is 3x/2. `n in terms(x)` multiplies a polynomial out and collects like terms (4x² + 9x); if anything but `x` is left in it, that is a `TermError`, which a check can catch: `n in terms(x) *{{if TermError print("not in x")}}*`. `terms(x, y)` allows several. `inline_var("theta")` names one without assigning it. A symbol can't be compared (`x < 2` is a TypeError): it has no value |
| `c = inline_const` | **Constants in algebra:** `c = inline_const` makes `c` a symbol that stands for a fixed number you don't know (not the same as `const`, which makes a variable that can't change). `algebra.solve` and `algebra.steps` treat such letters as constants, solve for the one unknown left and give the answer in terms of them: `algebra.solve("3x + c = 6")` is `["-c/3 + 2"]`, `algebra.solve("c*x = 6")` is `["6 / c"]` (the working says it takes c ≠ 0), `algebra.solve("x**2 + c*x - 6 = 0")` gives both roots with `sqrt(c**2 + 24)` in them. Linear and quadratic equations work. `n in terms(x)` lets constants stay (`3 * x + c * x ** 2 in terms(x)` is cx² + 3x). The answers are text, so `inline x = @{s[0]}` typesets them. `inline_const("k")` names one without assigning it |
| `inline @{q}` | **Values in an inline:** inside `inline`, a name is a letter (`q = 3; inline q` shows q) and `@{...}` puts in the value of BDAI code: `inline @{q}` shows 3, `inline @{r in terms(x)} + 1 = 0` shows 3x + 1 = 0. A string in `@{...}` is read as maths written on paper (`eq = "x + 2 = 4"; inline @{eq}`; `3x`, `4ac`, `^` and `2a` in `/ 2a` read as they would on paper), and the answers of `algebra.steps` show its working typeset, one step a line. `inline a, b, c` at the start of a line puts several parts side by side: a string part is words, `"=>"` an arrow ⇒ (`"->"` →, `"<=>"` ⇔): `inline "Solved solution: ", @{solved[0]}`, `inline "=>", x ** 2 = 4`. `@{...}` only goes inside an inline |
| `inline sol x = 4` | **A solution box:** the maths after `sol` is drawn in a box with rounded corners, like a boxed answer (in the terminal, with lines). The rest is an ordinary inline: `inline sol [@{eq}]`, `inline sol _ @{eq}`, `inline "so", sol x = @{answer}` and `print("Check:", inline sol sqrt(16) =)` work. `inline sol @{algebra.solve(...)}`, `inline sol @{trig.solve(...)}` and `inline sol @{calc.solve(...)}` box the answer as x = π/6, 5π/6 (a system as x = 2, y = 1) (a differential equation's answer is a function: `inline sol y(1) =`). With the working of `algebra.steps`, only its last line, the answer, is boxed. **These answers and that last line are boxed in `inline @{...}` even without `sol`** (`inline @{algebra.steps("2 * x + 2 = 4")}`, `inline @{trig.solve("2sin(x) = 1")}`); `print` shows them as plain text, with no box. `inline sol + 1` is still a variable called sol |
| `inline [x + 2 * x]` | **Simplified maths:** without brackets an inline is shown as written, except that + − × ÷ and powers of plain numbers are worked out: `2 + 3` is 5, `2 ** 3` is 8, `6 / 4` is 3/2, `x + 2 + 3` is x + 5, `x * 2` is 2x, `4 * x / 2` is 2x (`x + 2 * x` stays x + 2x; after a bare `=` the left side stays as written). A formula held in a variable, `inline @{eq}`, also has its like terms collected and common factors cancelled, but a formula stored in another variable stays its letter: with `y = x ** 2 + c`, `3 * x ** 2 + 2 * y + 3 * y` shows as 3x² + 5y. `inline [@{eq}]` puts y's formula in too (8x² + …), and `inline _ @{eq}` shows the formula exactly as it was built. In square brackets it is simplified as a whole: multiplied out, like terms collected, common factors cancelled: `[4 * x / (6 * x)]` is 2/3, `[(x ** 2 - 1) / (x - 1)]` is x + 1, `[(x + y) * a / ((x + y) * b)]` is a/b and `[(x ** 2 - y ** 2) / (x + y)]` is x − y (shared brackets cancel, in any number of letters; so do π and decimals: `[pi / pi]` is 1), `[a = b]` simplifies each side on its own and never moves terms across the `=` or solves anything. `[@{eq}]` simplifies a variable's value (a formula or a string like `"x + 2x = 6"`); `[eq]` with one plain name stays the list [eq]. sin(x), √x and the like are kept whole: `[x + sin(x) + 2 * x]` is 3x + sin(x) |
| `4 ± 2` | **Plus or minus:** `a ± b` (or `a +/- b`, for keyboards without ±) is both answers, `[a + b, a - b]`: `4 ± 2` is `[6, 2]`, `±3` is `[3, -3]`. In an inline it is the ± sign: `inline x = (-b ± sqrt(b ** 2 - 4 * a * c)) / (2 * a)` |
| `root(27, 3)` | **Any root:** `root(x, n)` is the n-th root of x. `root(27, 3)` is 3, `root(16, 4)` is 2, `root(100, 100)` is 1.047129, `root(x, 2)` is `sqrt(x)`. Whole answers come out whole (3, not 3.0000000000000004). An odd root of a negative number is negative (`root(-8, 3)` is -2); an even one is complex (`root(-4, 2)` is `2i`). `n` can be a fraction or negative (`root(9, 0.5)` is 81, `root(32, -5)` is 0.5), but not 0. Works on complex, hyperbolic and dual numbers too |
| `z = 3 + 4i` | **A complex number**: `i * i` is -1. The unit goes straight after a number (`4i`, `1i`), so `i` alone is still an ordinary name. `+ - * / **` work; `abs(z)` is its size (5), `conj(z)` is `3 - 4i`, `arg(z)` its angle, `z.real`/`z.imag` (or `re(z)`/`im(z)`) its parts, `complex(3, 4)` makes one. `sqrt(-4)` is `2i`; `exp`, `log`, `sin`, `cos`, `tan`, `tanh` take complex numbers too. Complex numbers have no order: `<` is a TypeError, compare `abs(z)` |
| `h = 3 + 4j` | **A hyperbolic (split-complex) number**: `j * j` is +1. `abs(h)` is `sqrt(|a² - b²|)`; `hyperbolic(3, 4)` makes one. Numbers with `a² = b²` (such as `1 + 1j`) have no inverse, so dividing by them is a ZeroDivisionError |
| `d = 3 + 1@e` | **A dual number**: `@e` is epsilon (ε), with `@e * @e` = 0 (write `@e` because few keyboards have ε; `4ε` works too). `f(x + 1@e)` gives `f(x) + f'(x)@e`, so dual numbers carry derivatives: `derivative((x) ==> x ** 3, 2)` is 12. `dual(3, 1)` makes one. `abs` of a dual number keeps the sign right for its slope, and `<`, `>`, `<=`, `>=` between dual numbers compare their real parts, so `if` and `piecewise` work inside a function you take the derivative of. `m @ e`, with spaces, is still the matrix product. The three kinds can't be mixed in one sum (they have different units) |
| `html("<button onclick='this.textContent++'>0</button>")` | **Shows a web page** in the output. Its `<script>`s and `onclick`s run, so it can be interactive, but in a locked-down frame (the Code Playground's preview frame, with no access to your account or the Hub). It grows to fit the page, up to 600 px; `html(page, 300)` sets the height. The terminal runner prints a note instead |
| `warn("Careful")` | Shows a warning in the console, in yellow, and carries on |
| `err("Cannot divide by zero")` | Raises an error: the script stops and the console shows the message in red. `try`/`except` and `*{{if Error ...}}*` can catch it. `err("msg", "ValueError")` gives it a type |
| `err(true, "this is an error...")` | Shows the message in red like `err`, but **does not stop**: the script carries on with the next line. `err(false, "...")` stops, the same as `err("...")`. A type can follow the message: `err(true, "Not a list", "ValueError")` |
| `[a, b, c]` | A list. `l[0]`, `l[-1]`, `l[1:3]`, `l[::-1]`, `x in l`, `len(l)`, `[expr for x in l if cond]` |
| `{a, b, c}` | A set: each value once, in the order first added. `+` union, `!` what both share, `-` difference, `<=` subset, `<` proper subset (and `>=`, `>`). `{}` is an empty dict; `set()` is an empty set |
| `{"a": 2, c: 3}` | **A dict, with Python's rules and two kinds of key.** Entries need commas between them, even on separate lines (one after the last is optional, as in every list, tuple and set). Inside it, `this` is the dict itself: `{price: 20, count: 3, total: this.price * this.count}`. A key in quotes (or a number, a tuple, `true`/`false`/`null`, a `'''long string'''`, any value that can't change) is read with brackets: `d["a"]`, `d[1]`, `d[(1, 2)]`. A **non-quoted key**, `c: 3` or `c = 3`, is read with a dot: `d.c`. They are different keys (`{"c": 1, c: 2}` has two), and using the wrong one is a `KeyError` that says which to use. `(k): 1` uses the value of `k` as the key; `nq c` is the non-quoted key as a value (`nq c in d`, `d[nq c]`). A function can be a value, called with a dot: `{f = define() { ... }, g = (x) ==> x * 2}` then `d.f()`, `d.g(3)`. Entries are separated by commas or new lines. A list can't be a key (it can change): use a tuple. Methods: `d.keys()`, `d.values()`, `d.items()` (tuples), `d.get(k, default)`, `d.pop(k)`, `d.update(other)`, `d.copy()`, `d.dumps()`. A non-quoted key of the same name hides a method |
| `d.indent(2)` | **Shows a dict one entry a line**, indented 2 spaces (any 0 to 10; 2 if left out). It stays the same kind of value, a dict (or JSON for `j.indent(2)`), so `d.indent(2).a` still works; nested dicts and lists are laid out too. A dict's values can be anything, functions and interfaces included: `{scale: 10, method: define(n) { return n * this.scale }, "cls": interface Point { x = 0 }}`, then `d.method(3)` calls the function (shown as `<function method(n)>`) and `d["cls"]()` makes a Point |
| `dict(a = 1)`, `dict(nq a = 1)` | `dict(a = 1, b = 2)` is `{"a": 1, "b": 2}` (quoted keys); `dict(nq a = 1)` is `{a: 1}`. `dict([("k", 1)])` makes a dict from pairs |
| `(1, 2)`, `(4,)`, `()` | **A tuple**: like a list, but it can't change, so it can be a dict key or a set item. One item needs the comma: `(4,)` is a tuple, `(4)` is just 4. `t[0]`, `t[1:]`, `len(t)`, `x in t`, `+`, `*`, `t.count(x)`, `t.index(x)`; `tuple([1, 2])` makes one. `a, b = (1, 2)` unpacks it, and `a, b = b, a` swaps |
| `JSON {"a": 1}` | **JSON**, written as JSON (keys in quotes; `true`, `false`, `null`). `j.parse()` gives back a dict (with quoted keys) or list; `d.dumps()` turns a dict into JSON (`{'a': 2, b: 3}.dumps()` is `{"a": 2, "b": 3}`; `dumps(2)` indents); `JSON("[1, 2]")` checks text is JSON |
| `[1, 2,]` | **Trailing commas are optional** in lists, dicts, sets, tuples and calls. Two commas in a row is a `SyntaxError` |
| `m(R * C) = row1: [...] row2: [...]` | A matrix of R rows and C columns; the rows can go on separate lines. `m[i][j]`, `m.shape`, `m.T`, `m + m`, `m * 2`, `m @ m` (matrix product), `m @ [1, 2]`, `m.det()`, `m.inverse()`, `m.trace()`, `m.row(i)`, `m.col(j)`, `m.flatten()`. Also `matrix(rows)`, `identity(n)`, `zeros(r, c)` |
| `? "prompt" input_type = int` | Asks for a value. `input_type` can be `str` (the default), `int`, `float`, `number` or `num` (any number, whole or not) or `bool` (yes/no). This is the only way to ask: there is no `input()` |
| `.method(...)` at the start of a line | Carries on from the line above. `send`, `delete`, `insert`, `sort`, `reverse`, `extend` and `clear` give back the same list (sets: `send`, `delete`), so the next line works on it. A method of an interface's object that gives nothing back hands on the object, so `stud1.create_id()` then `.create_idnum()` then `.display_info()` on the next lines all work on `stud1` (`x = stud1.create_id()` on its own is still null). `---` on its own line ends the chain |

**List methods:** `send(x)`, `delete(x)`, `insert(index, x)`, `pop(index?)`, `index(x)`, `count(x)`, `sort(key_fn?, descending?)`, `reverse()`, `extend(other)`, `join(between?, every?)`, `copy()`, `clear()`. `["A", "B", "C"].join("-")` is `"A-B-C"`, `.join()` puts nothing between, and `.join("-", 5)` puts `-` after every 5 items (`"ABCDE-FG"`). As in Python, `insert` takes the index first, then the value.
**Text methods:** `char` (or `chars`: the list of characters), `upper`, `lower`, `title`, `capitalize`, `swapcase`, `strip`, `lstrip`, `rstrip`, `split`, `join`, `replace`, `startswith`, `endswith`, `find`, `count`, `zfill`, `center`, `ljust`, `rjust`, `isdigit`, `isalpha`, `isalnum`, `isspace`, `islower`, `isupper`.
**Set methods:** `send(x)`, `delete(x)`, `discard(x)`, `union`, `intersection`, `difference`, `issubset`, `issuperset`, `copy`, `clear`. A set has no order, so it has no `insert` and no `[index]`.
**Python-style built-ins:** `int`, `float`, `str`, `bool`, `list`, `set`, `dict`, `tuple`, `JSON`, `matrix`, `identity`, `zeros`, `any`, `all`, `chr`, `ord`, `divmod`, `bin`, `oct`, `hex`, `isinstance`, plus the older `len`, `range`, `sum`, `min`, `max`, `abs`, `round`, `zip`, `enumerate`, `map`, `filter`. `help()` lists them all, and `help(x.method)` explains one.

**One spelling for each thing.** Where Python and BDAI Script had two names for the same thing, only BDAI Script's is left: `true`, `false`, `null` (not `True`, `False`, `None`), `sort` and `reverse` (not `sorted`, `reversed`; both take a list, set, text or dict), `? "prompt"` (not `input()`), `elif` (not `else if`), and the methods `send` and `delete` (not `append`, `add`, `remove`). Writing the other name gives an error that says what to write instead.

In DSL Studio, `?` asks in the console, like a terminal: type the answer after the prompt and press Enter. (The script runs on the server, so it is run again with every answer so far; the lines already on screen stay.) In a terminal (`python3 -m bdai.dsl`), it asks for real. The editor closes brackets and quotes for you, and Enter keeps the indentation (one level more after `{`, `(`, `[` or `start`). As you type, the editor checks your script without running it: a **red wavy line** marks a syntax error (and the error from your last Run), and a **yellow wavy line** marks a name that is never made anywhere in the script, usually a typo (`pritn` → "Did you mean 'print'?") once you use it (a name alone on its line isn't flagged, since it's usually `name = ...` half typed). The line you are typing on is left alone until you move to another line (Enter, a click, the arrow keys) or press Run, so a half-typed line doesn't light up. The list under the editor says what's wrong; click a row to jump there. The browser's own spelling and grammar checks (Microsoft Editor in Edge, Chrome, Grammarly) are turned off in the code editor.

### Functions, one-line if and catching errors

```bdai
# Defining functions
define function(param1, param2) {
    return t"{param1}, {param2}"
}
function("Hello", "UFGHSJ-JHDJDJJ")

# Short anonymous functions: (params) ==> expression
operate = (a, b, op) ==> a + b if op == "+" else a - b if op == "-" else a * b if op == "*" else a / b
*{{if ZeroDivisionError print("Cannot divide by zero")}}* if op == "/" else a ** b
*{{if Error(a == 0 and b < 0) print("Invalid operation")}}* if op == "^" else null

# Error handling
num1 = ? "Enter a number: " input_type = float
num2 = ? "Enter another number: " input_type = float
print(num1 / num2) *{{if ZeroDivisionError print("Can't divide by zero")}}*

# Custom errors
a = "Hello"
b = ", Hi"
print(t"{a}, {b}") *{{if Error("Hello, , Hi") print("Double commas")}}*
```

| Write | What it does |
|---|---|
| `define name(a, b) { ... }` | Makes a function (inside an `interface`, methods are written `@name(...)` instead). `define(a, b) { ... }` without a name is a function value with several lines; for one expression use `(a, b) ==> ...`. (The old `fn` keyword is gone: writing it gives an error that says to use `define`.) |
| `(a, b) ==> expr`, `n ==> expr`, `() ==> expr` | A short function that gives back `expr` (`=>` also works after the brackets). It can also do something (`data ==> data.id = 7`), and `return` is optional (`() ==> return 5`). **Several statements are separated by `\|`**, which only separates them, like a new line: `x ==> print("Hi") \| return x + 1`; nothing is given back by itself then, so a value needs `return` (`print("Hi") \| x + 1` is an error that says so), and `return` stops the function. `;` still ends the whole statement |
| `a \|\| b if c else d` | **A group:** `\|\|` joins things into one, run in order, so a one-line `if` covers them all: `print("Hello") \|\| print("Hi") if s else print("String is empty")` prints both or neither (with `\|`, `print("Hello")` would always run). The group's value is its last one's |
| `store { data = [1, 2] }` | **Values kept between runs:** the first `name = ...` of each name in the block sets its starting value on the first run only; later runs bring back what it held at the end of the last run (the rest of the block runs every time). `store { }` lasts until the page is refreshed (in the terminal REPL, until you quit); `store -> { }` is kept for good (on the server for your account; in the terminal in `.bdai_store.json` next to the script). It keeps numbers, text, true/false, null, lists, tuples, sets, dicts and interface objects |
| `once Intro { ... }`, `once Intro -> { ... }`, `once Hi ==> a \| b` | **Code that runs only once:** on the first run (until the page is refreshed), or with `->` only ever once. One line: `==>`, with statements separated by `\|`. The name is a stored variable, `true` once it has run: `remove Intro` (or `Intro = false`) lets it run again |
| `stored()`, `stored("forever")` | **What is stored:** a dict of each stored name and where it is kept, `{data: "page", visits: "forever"}` (`"page"`: until the page is refreshed). With `"page"` or `"forever"`, just the names kept there, as a list |
| `remove`, `remove a, b`, `reset()` | Forget everything stored (or just those names, or let those `once` blocks run again); the code after it still runs |
| `returned f(2)` | **What a call gives back, without showing anything:** what the function prints, `inline` maths and screen clears are left out and its waits skipped (other changes it makes still happen). A function with no `return` gives back `undefined` |
| `x if condition else y` | A one-line if, as in Python. Chain them: `a if c1 else b if c2 else c` |
| `expr *{{if ZeroDivisionError handler}}*` | Runs `expr`; if it fails with that error, runs `handler` instead, and the handler's value is the result. An error handler is always written inside `*{{ }}*`, straight after the part it guards, so it can sit on one branch of a one-line if. More clauses: `*{{if IndexError h1 elif KeyError h2}}*` (`elif` and a second `if` mean the same: the first clause that matches runs). A line that starts with `*{{` carries on the line above |
| `*{{if Error handler}}*` | `Error` catches any error |
| `expr *{ZeroDivisionError --> a, ValueError --> b}*` | **The short form of `*{{ }}*`:** `Error --> handler` parts, separated by commas or on lines of their own (everything `*{{ }}*` takes works: `Error(cond) --> ...`, `ValueError and x > 0 --> ...`, `--> terminate`, `... -> terminate`). Several can follow: `*{...}*, *{...}*` |
| `or*{ ... }*`, `and*{ ... }*` | `or*{ }*` (the same as `*{ }*`) handles the first error only. `and*{ }*` tries each part on its own (each argument of a call, each side of an operator, each list item), so every error gets its handler: `print(1/"a", 1/x) and*{...}*` handles the `TypeError` and the `ZeroDivisionError`; if a part fails, the whole doesn't run |
| `define f(n { if FunctionReturnError 0 }) --> int { }` | **What a function gives back:** `--> int` (any parameter type, or `null`/`undefined`) after the brackets; another kind is a `FunctionReturnError`. The `{ }` check at the end of the brackets (old `if` form or `FunctionReturnError --> value`) gives back its value instead. Methods too: `@area() --> number { }` |
| `*{{if Error(condition) handler}}*` | If the condition is true, the handler runs **instead of** the expression, e.g. `a ** b *{{if Error(a == 0 and b < 0) print("Invalid operation")}}*` |
| `*{{if Error(value) handler}}*` | If the expression gives that value, or a `print(...)` in it would show exactly that text, the handler runs instead (and nothing is printed) |
| `name = ? "Name: " *{{if Error(len(name) < 2) print("Too short")}}*` | **On a question, the checks look at the answer.** After you type it, each `Error(...)` runs with the variable holding your answer; if one fires (or the answer gives an error you named, such as `ValueError` for `input_type = int`), its handler runs and the question is asked again, until the answer passes. Works with `?` after `=`, `let` and `const` |
| `... *{{if Error(age < 0) print("No") -> terminate}}*` | **`-> terminate`** at the end of a handler stops the whole script after the handler runs, instead of carrying on (or, on a question, asking again). Without a handler, `*{{if Error(x) -> terminate}}*` just stops. Each clause chooses: `*{{if ValueError print("Enter a number") if Error(age < 0) print("No") -> terminate}}*` asks again for a typo but stops on a negative age. The console shows "stopped by -> terminate", not an error |
| `err` | Inside a handler: the error's message, e.g. `print(t"Oops: {err}")`. `err("...")` still raises an error there |
| `define add(a = 1, b = 1) { }` | **Default values**: `add()` is `add(1, 1)`. A call can name arguments in any order: `add(b = 5)`, `Point(y = 2)`. Any parameter can have a default, in any order. With fewer values than parameters, the ones **without** a default are filled first: with `define fntn(a, b = 2, c)`, `fntn(3, 2)` is a = 3, c = 2 (b keeps 2), and `fntn(1, 5, 9)` fills all three in order. Named values take their parameters and plain ones fill the rest, so a plain value can come after a named one: `fntn(2, b = 3, 5)`. A default is worked out at each call and can use earlier parameters (`define box(w, h = w * 2)`) |
| `define f(items: list) { }` | **A parameter can have a type**: `list`, `str`, `int`, `float`/`number`, `bool`, `dict`, `tuple`, `set`, `matrix`, `function`, `any`, or an interface's name. The wrong type is a `ValueError`. Add checks as on a question: `define f(n: int *{{if ValueError print("A whole number, please") elif Error(n < 0) print("Not negative")}}*) { }`: when one fires its handler runs and the function's body doesn't (`-> terminate` stops the script) |
| `*{{if ValueError and param != "Hi" ...}}*` | **`and condition`**: the error only counts when the condition is true. On a parameter or a question, a value it is false for is let through: `define f(param: list *{{if ValueError and param != "Hi" print("Should be a list")}}*) { }` takes every list, and `"Hi"` too. On an ordinary expression there's no value to let through, so the error stays |

**Error types:** `ConnectionError`, `TimeoutError`, `HTTPError` (web requests), `ZeroDivisionError` (`/` or `%` by zero, `0 ** -1`), `IndexError` (index out of range), `KeyError` (missing dict key), `NameError` (unknown variable), `AttributeError` (unknown method or field), `ValueError` (e.g. `int("abc")`, `(-8) ** 0.5`), `TypeError` (e.g. `"a" - 1`), `EOFError` (no answer left for `?`), `TermError` (`n in terms(x)` when n has another symbol in it), `AssertionError`, `ImportError` (no saved script by that name), and `Error` for all of them. An error that isn't caught shows its type, e.g. `ZeroDivisionError: line 3, col 12: Division by zero`. The sandbox's limits (too many steps, too deep, too much output) can't be caught.

### Web requests from scripts

```bdai
r = requests.get("https://api.github.com/zen")
print(r.status_code, r.text)
p = requests.post("https://httpbin.org/post", {json: {name: "Asha"}, headers: {"X-Token": "abc"}})
print(p.json()["json"]["name"])   # JSON keys are quoted
```

Scripts run on the server, so a request comes from the server, not from your browser. To keep the server and the network it sits in safe (no SSRF), a script may only reach **public internet addresses**: `localhost`, private networks (10.x, 192.168.x, ...), link-local addresses such as the cloud metadata address 169.254.169.254, and the like are refused. The host name is looked up once and the connection goes to the address that was checked, every redirect is checked again, and only `http://` and `https://` work. Each run can make at most 20 requests, of at most 10 seconds each and 20 seconds in all, and a response can be at most 1 MB. Time spent waiting for the network doesn't count towards the script's time limit. Set `BDAI_DSL_WEB=0` to turn web requests off. In the terminal (`python -m bdai.dsl`), which runs on your own computer, local addresses work too. In DSL Studio a script that asks for input runs again from the start after each answer, so its requests are made again too.

### Importing functions from your saved scripts

Save a script in DSL Studio (**Save**, then it appears under **My scripts**), and any other script of yours can use what it defines. In **My scripts**, **Add** saves the editor's code as a new script, **New file** starts an empty one (clearing the editor and the console), and each script has **Edit** (open it), **Rename** and **Delete**. **Copy** above the editor copies the code, and **Copy output** copies what the console shows:

```bdai
# saved as "maths"
define sq(n) { return n * n }
cube = n ==> n * sq(n)
```

```bdai
import maths                 # the whole script as a module
print(maths.sq(4), maths.cube(2))

from maths import sq, cube   # just these names
from maths import *          # everything it defines (names starting with _ stay private)
import maths as m            # under another name: m.sq(3)
import "My maths" as mm      # a saved name with spaces, in quotes, needs "as"
```

| Write | What it does |
|---|---|
| `import name` | Runs your saved script `name` once and keeps what it made under `name`, like a `module` |
| `import name as other` | The same, under the name `other` |
| `import "Saved name" as other` | For a saved name that isn't a single word |
| `from name import a, b` | Brings `a` and `b` in directly |
| `from name import *` | Brings in everything the script made |

The name is matched loosely: case, spaces, dashes and underscores don't matter, so `import my_maths` finds a script saved as "My Maths". A script is run only once per Run, however often it is imported; its `print`s show up the first time. An imported script starts with only the built-ins, so it can't see the variables of the script that imports it, and two scripts can't import each other. You can only import your own saved scripts. If something fails inside an imported script, the error points at your `import` line or the call that led there and says where it happened, e.g. `Division by zero (in "maths", line 6)`. As you type, the checker warns about an import that doesn't match a saved script. In the terminal (`python3 -m bdai.dsl`), `import maths` loads `maths.bdai` from the script's folder. `import`, `from` and `as` are only special at the start of an import line, so they still work as variable names.

## Project layout

```text
bdai-hub/
├── server.py              entry point
├── bdai/
│   ├── web/               framework.py (routing, middleware), security.py, db.py,
│   │                      wsgi.py, backup.py (GitHub backup)
│   ├── api/               HTTP endpoints: auth, ml, dsl, data, brain, play, notes/tasks, system
│   ├── ml/                linalg, linear, neighbors, naive_bayes, tree, neural,
│   │                      unsupervised, preprocessing, metrics, model_selection, text
│   ├── brain/             Data Brain: column + question models, answer engine,
│   │                      training-data generators, train.py, models/brain.json.gz
│   └── dsl/               lexer, parser, ast, interpreter, builtins, datatypes (sets,
│                          matrices, methods), ml_builtins
├── static/                index.html, css/, js/core/, js/apps/ (one module per app),
│                          js/python-worker.js, js/js-worker.js, play-frame.html
├── lessons/               the Academy (Markdown)
├── examples/              .bdai scripts
└── tests/                 unittest suites (ML, DSL, HTTP end-to-end)
```

## Tests

```bash
python3 -m unittest discover -s tests -v
```

There are 485 tests. They check the ML algorithms (including scikit-learn-matching PCA ratios and serialisation round trips), the lexer, parser, interpreter (including the as-you-type checker, timers, animate, interfaces, modules, const, t-strings, input, sets, matrices, methods, short functions, error handling, try/except, typed parameters, one-line groups, err_name, web requests (against a local test server, and the refusal of private addresses), complex, hyperbolic and dual numbers, root(), inline maths notation, plot(), plot3d() surfaces, points, 3D lines and vector fields, piecewise, chained comparisons, calculus (derivative, gradient, integral, limit, solve, sigma, product), the algebra module, the other maths functions, random letters and items and letter codes, html() and import, and every code sample in the BDAI Course), the Python worker's display() and matplotlib backend (run in CPython with matplotlib, when it is installed) and sandbox limits, and the server over real HTTP: login, rate limiting, CSRF, security headers (including the Python worker's own policy), path traversal, per-user data isolation, the founder and admin rules (password or access-key confirmation, self-deletion), model training and prediction, and the GitHub backup (against LocalGitHub, a local test version of GitHub's API). The Data Brain tests check the shipped model against the hand-written column, question and final unseen sets, and check its answers against numbers recomputed by hand.

## Security notes

This is a learning project, but it follows real practices: salted PBKDF2-SHA256 password hashing (240k iterations), hashed session tokens in HttpOnly SameSite cookies, login and registration rate limits, JSON-only API writes (CSRF), a strict Content-Security-Policy, parameterised SQL, per-user authorisation checks, and a sandboxed DSL with step, time, depth and output limits. Lesson 4 explains each one.

Before exposing it to the internet, run it behind an HTTPS reverse proxy with `--secure-cookies`. Rate limits are kept in memory, so they reset on restart.
