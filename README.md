# MFRP
MyFirstRealSFDCProject

## MFRP Web Lab

A full-stack web application that brings five projects together in one place:

| Section | What it does | Built with |
|---|---|---|
| **Dashboard** | Overview of employees, projects and the latest articles | Python API + JavaScript |
| **BDAI Mathopea** | Function plotter (roots, min/max, area), number explorer, harmonic numbers, primes, Fibonacci | Python |
| **Experimentium** | Simulations: coin flips, dice totals, Monte Carlo π, random walks, with charts | Python + JavaScript |
| **DatabellSoftwareLabs** | Employee database (add, edit, delete, search, sort, stats, CSV export), read-only SQL console, dataset analyser (statistics, correlation, best-fit line) | SQL (SQLite) + Python |
| **TechKnowledge** | Knowledge base: write, tag, search and edit articles | SQL |
| **TechEnhance** | Developer tools: text stats, case converter, JSON formatter, Base64, hashes, password generator | Python |

It has a light and a dark theme and works on phones too.

### Run it

You only need Python 3.10 or newer. Nothing else has to be installed: the app uses
only Python's standard library, including SQLite for the SQL database.

```bash
python3 app.py
```

Then open **http://127.0.0.1:8000** in your browser.

The database is created in `data/app.db` on first run, filled with sample employees and
articles. Delete that file to start fresh. Options:

```bash
python3 app.py --port 9000 --db /path/to/other.db
```

### Run the tests

```bash
python3 -m unittest discover -s tests -v
```

### How it fits together

```
app.py                  Web server: serves the frontend and the JSON API under /api/
backend/
  db.py                 SQL tables, employee + article storage, safe read-only SQL console
  mathopea.py           Math tools and a safe formula evaluator for the plotter
  experimentium.py      Random experiments
  datalab.py            CSV statistics, correlation and linear regression
  techenhance.py        Text, JSON, Base64, hashing and password tools
static/
  index.html            Page structure (HTML)
  style.css             Styling, including dark mode (CSS)
  js/app.js             Page logic: calls the API with fetch() (JavaScript)
  js/charts.js          Canvas charts with hover tooltips and data tables
tests/test_app.py       Automated tests for the backend and the API
harmonic_numbers.py     Harmonic number calculator (also usable on the command line)
```

The browser loads the HTML, CSS and JavaScript. When you click something, JavaScript
sends a request such as `GET /api/employees?search=dev` to Python, Python reads the SQL
database or does the calculation, and sends back JSON that JavaScript shows on the page.

### Safety notes

- The server listens only on your own computer (`127.0.0.1`) by default. It has no login,
  so don't expose it to a network (`--host 0.0.0.0`) without adding authentication first.
- The SQL console opens the database read-only, allows only `SELECT`, and stops
  queries that run too long.
- Formulas in the function plotter are checked piece by piece; they can only use numbers,
  `x`, arithmetic and the listed math functions, never run other Python code.

### Harmonic numbers on the command line

```bash
python3 harmonic_numbers.py 10           # H(10) as an exact fraction
python3 harmonic_numbers.py 10 --float   # as a decimal
python3 harmonic_numbers.py 5 --all      # H(1) through H(5)
```
