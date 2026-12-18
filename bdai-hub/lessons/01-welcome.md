# Welcome to the BDAI Hub

> A tour of what you are running: one Python process that serves a web app, a machine-learning library, a programming language and this Academy.

BDAI stands for **Big Data + AI**. The Hub is a complete, working system you can read from top to bottom. Nothing is hidden inside a framework: the HTTP server, the login system, every ML algorithm and the language interpreter are written in plain Python using only the standard library, so you can open any file and see exactly how it works.

You told me you already know Python, you want to learn **machine learning**, and you are studying **full-stack development**. This course is built around those three goals:

| Goal | Lessons | Apps to play with |
|---|---|---|
| Python functions, deeper | 2, 11 | DSL Studio |
| Full-stack web development | 3, 4, 5 | API Explorer, System Monitor, Profile |
| Machine learning | 6, 7, 8, 9, 10, 12 | ML Lab, Neural Playground, Cluster Lab, Data Explorer, Text AI |

## How to use the Academy

1. Read a lesson. Each takes 10–25 minutes.
2. Code blocks marked `bdai` have a **Run** button. It opens the snippet in DSL Studio so you can run and change it.
3. Many Python examples have a **▶ Run Python** button. It runs real Python 3 (with NumPy and scikit-learn) in your browser and shows what it prints. The examples of one lesson share their variables, like the cells of a notebook, so running one also runs the examples above it that it needs. The first run downloads Python (about 10 MB), so it takes a few seconds.
4. Open the app the lesson mentions and try things out. Changing a value and seeing what happens is the quickest way to learn.
5. Open the source file the lesson points to. Every file starts with a docstring that explains it.
6. Press **Mark as complete**. Your progress is saved in the database, on the `lesson_progress` table.

Try it now:

```bdai
print("Hello from the Academy!")
let skills = ["Python", "HTTP", "SQL", "JavaScript", "Machine Learning"]
for s in skills {
  print("Learning:", s)
}
```

## The big picture

```text
  Browser (static/)                          Python process (server.py)
 ┌──────────────────────────┐   HTTP/JSON   ┌──────────────────────────────────────┐
 │ index.html               │ ───────────▶ │ bdai/web/framework.py  routing        │
 │ css/  base, components,  │              │   middleware: logging → headers →     │
 │       apps               │ ◀─────────── │               csrf → auth             │
 │ js/core  router, api,    │   cookie:    │ bdai/api/*.py      endpoints          │
 │          charts, dom     │ bdai_session │ bdai/web/db.py     SQLite             │
 │ js/apps  one per app     │              │ bdai/ml/*          ML from scratch     │
 └──────────────────────────┘              │ bdai/dsl/*         language            │
                                           └──────────────────────────────────────┘
```

### The request lifecycle

When you click **Train** in ML Lab:

1. `static/js/apps/ml.js` calls `api.post("/api/ml/train", {...})` from `static/js/core/api.js`, which sends JSON with `fetch()`. The browser attaches your session cookie on its own.
2. `ThreadingHTTPServer` gives the connection its own thread, and `make_handler` in `bdai/web/framework.py` builds a `Request`.
3. `App.handle` finds the matching `Route` and runs the middleware in order. Logging starts a timer. The security-headers middleware wraps the response. The CSRF middleware checks the content type. The auth middleware turns the cookie into `req.user`.
4. The handler `train` in `bdai/api/ml_api.py` loads a dataset, splits it, trains the model and evaluates it.
5. The handler returns a `dict`. The framework turns it into JSON and the browser draws the charts.

## Project layout

```text
bdai-hub/
├── server.py                 # entry point: python3 server.py --demo
├── bdai/
│   ├── web/                  # the web framework (lessons 3 & 4)
│   │   ├── framework.py      #   routing, requests, responses, middleware
│   │   ├── security.py       #   passwords, sessions, rate limits, headers
│   │   └── db.py             #   SQLite + migrations
│   ├── api/                  # HTTP endpoints, one module per area
│   ├── ml/                   # machine learning from scratch (lessons 6-10)
│   │   ├── linalg.py         #   vectors & matrices with plain lists
│   │   ├── linear.py         #   linear & logistic regression
│   │   ├── tree.py           #   decision trees & random forests
│   │   ├── neural.py         #   multi-layer perceptrons + backprop
│   │   └── ...
│   └── dsl/                  # the BDAI Script language (lesson 11)
├── static/                   # the frontend (lesson 5)
├── lessons/                  # these Markdown files
└── tests/                    # unittest suites
```

## Exploring the API

Every endpoint is listed in the **API Explorer** app, which reads them from the running router through `/api/system/routes`. You can call any of them from there. Try `GET /api/system/health`: it is the only endpoint that works without logging in.

## Adding your own lesson

Lessons are plain Markdown files. Create `lessons/13-my-notes.md` that starts with a `# Title` line and a `> summary` line, then refresh the page. The new lesson shows up straight away, because `_lessons()` in `bdai/api/system_api.py` lists the folder on every request.

## Next

Lesson 2 goes deeper into Python **functions**: closures, decorators, `*args/**kwargs` and higher-order functions. The whole codebase uses them.
