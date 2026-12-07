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
tests/test_app.py       Automated tests for the backend and the API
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
