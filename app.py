"""MFRP Web App: Python backend + SQL storage + HTML/CSS/JS frontend.

Run it with:
    python3 app.py
then open http://127.0.0.1:8000 in your browser.

Only Python's standard library is used, so there is nothing to install.
The server does two jobs:
  1. Serves the frontend files in ``static/`` (HTML, CSS, JavaScript).
  2. Answers JSON requests under ``/api/``, which the JavaScript calls.
"""

import argparse
import json
import platform
import re
import traceback
from datetime import datetime
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from backend import PROJECTS, datalab, experimentium, mathopea, techenhance
from backend.db import ARTICLE_CATEGORIES, Database, NotFound, ValidationError

STATIC_DIR = Path(__file__).resolve().parent / "static"
MAX_BODY_BYTES = 1_000_000

# Errors from the backend modules that mean "the input was wrong" (HTTP 400).
BAD_INPUT = (ValidationError, mathopea.MathError, experimentium.ExperimentError,
             datalab.DataError, techenhance.ToolError)


# --------------------------------------------------------------------- routing
#
# Each API function is registered with @route("METHOD", "/api/path/<id>").
# <id> matches a whole number; <name:word> matches a word such as "dice".
# The function receives a Request and returns a dict, sent back as JSON.

ROUTES = []


class Request:
    def __init__(self, db, query, body, params):
        self.db = db
        self.query = query      # ?a=1&b=2  ->  {"a": "1", "b": "2"}
        self.body = body        # JSON body of POST/PUT requests (a dict)
        self.params = params    # values captured from the URL, e.g. {"id": 3}

    def arg(self, name, default=""):
        return self.query.get(name, default)

    def int_arg(self, name, default):
        try:
            return int(self.query.get(name, default))
        except (TypeError, ValueError):
            raise ValidationError(f"'{name}' must be a whole number") from None


class FileResponse:
    """Returned by routes that send a file (such as CSV) instead of JSON."""

    def __init__(self, text, content_type, filename):
        self.text, self.content_type, self.filename = text, content_type, filename


def route(method, pattern):
    def placeholder(match):
        name, kind = match.group(1), match.group(2)
        return rf"(?P<{name}>[a-z_]+)" if kind == "word" else rf"(?P<{name}>\d+)"

    regex = re.compile("^" + re.sub(r"<(\w+)(?::(\w+))?>", placeholder, pattern) + "$")

    def register(fn):
        ROUTES.append((method, regex, fn))
        return fn
    return register


# --------------------------------------------------------------------- API: dashboard

@route("GET", "/api/overview")
def overview(req):
    stats = req.db.employee_stats()
    return {
        "projects": PROJECTS,
        "employees": stats["summary"],
        "by_project": stats["by_project"],
        "articles": req.db.count_articles(),
        "recent_articles": req.db.list_articles()[:4],
        "server": {"python": platform.python_version(),
                   "time": datetime.now().isoformat(timespec="seconds")},
    }


# --------------------------------------------------------------------- API: BDAI Mathopea

@route("GET", "/api/math/number")
def math_number(req):
    return mathopea.explore_number(req.int_arg("n", 0))


@route("GET", "/api/math/primes")
def math_primes(req):
    primes = mathopea.primes_up_to(req.int_arg("limit", 100))
    return {"count": len(primes), "primes": primes[-1000:]}


@route("GET", "/api/math/fibonacci")
def math_fibonacci(req):
    return {"sequence": mathopea.fibonacci(req.int_arg("count", 20))}


@route("GET", "/api/math/harmonic")
def math_harmonic(req):
    return mathopea.harmonic(req.int_arg("n", 10))


@route("POST", "/api/math/plot")
def math_plot(req):
    b = req.body
    return mathopea.analyse_function(b.get("expr"), b.get("xmin", -10),
                                     b.get("xmax", 10), b.get("points", 400))


# --------------------------------------------------------------------- API: Experimentium

EXPERIMENTS = {
    "coins": lambda b: experimentium.coin_flips(
        b.get("trials", 1000), b.get("p_heads", 0.5), b.get("seed")),
    "dice": lambda b: experimentium.dice(
        b.get("trials", 1000), b.get("dice", 2), b.get("seed")),
    "pi": lambda b: experimentium.monte_carlo_pi(b.get("trials", 5000), b.get("seed")),
    "walk": lambda b: experimentium.random_walk(
        b.get("trials", 1000), b.get("walkers", 3), b.get("seed")),
}


@route("POST", "/api/experiments/<kind:word>")
def run_experiment(req):
    kind = req.params["kind"]
    if kind not in EXPERIMENTS:
        raise NotFound(f"Unknown experiment '{kind}'")
    return EXPERIMENTS[kind](req.body)


# --------------------------------------------------------------------- API: DatabellSoftwareLabs

@route("GET", "/api/employees")
def list_employees(req):
    return req.db.list_employees(
        search=req.arg("search"), department=req.arg("department"),
        project=req.arg("project"), sort=req.arg("sort", "id"),
        order=req.arg("order", "asc"), limit=req.int_arg("limit", 50),
        offset=req.int_arg("offset", 0))


@route("POST", "/api/employees")
def create_employee(req):
    return req.db.create_employee(req.body)


@route("GET", "/api/employees/stats")
def employee_stats(req):
    return req.db.employee_stats()


@route("GET", "/api/employees/export")
def export_employees(req):
    return FileResponse(req.db.employees_csv(), "text/csv; charset=utf-8", "employees.csv")


@route("GET", "/api/employees/<id>")
def get_employee(req):
    return req.db.get_employee(req.params["id"])


@route("PUT", "/api/employees/<id>")
def update_employee(req):
    return req.db.update_employee(req.params["id"], req.body)


@route("DELETE", "/api/employees/<id>")
def delete_employee(req):
    req.db.delete_employee(req.params["id"])
    return {"deleted": req.params["id"]}


@route("POST", "/api/sql")
def run_sql(req):
    return req.db.run_readonly_query(req.body.get("sql"))


@route("GET", "/api/sql/tables")
def sql_tables(req):
    return {"tables": req.db.table_info()}


@route("GET", "/api/datasets")
def list_datasets(req):
    return {"samples": [{"id": key, "title": s["title"]}
                        for key, s in datalab.SAMPLES.items()] +
                       [{"id": "employees", "title": "Employees (live from the SQL database)"}]}


@route("GET", "/api/datasets/<name:word>")
def get_dataset(req):
    name = req.params["name"]
    if name == "employees":
        return {"csv": req.db.employees_csv()}
    if name not in datalab.SAMPLES:
        raise NotFound(f"Unknown dataset '{name}'")
    return {"csv": datalab.SAMPLES[name]["csv"]}


@route("POST", "/api/datasets/analyse")
def analyse_dataset(req):
    b = req.body
    return datalab.analyse(b.get("csv", ""), b.get("x"), b.get("y"))


# --------------------------------------------------------------------- API: TechKnowledge

@route("GET", "/api/articles")
def list_articles(req):
    return {"categories": ARTICLE_CATEGORIES,
            "items": req.db.list_articles(req.arg("search"), req.arg("category"))}


@route("POST", "/api/articles")
def create_article(req):
    return req.db.create_article(req.body)


@route("GET", "/api/articles/<id>")
def get_article(req):
    return req.db.get_article(req.params["id"])


@route("PUT", "/api/articles/<id>")
def update_article(req):
    return req.db.update_article(req.params["id"], req.body)


@route("DELETE", "/api/articles/<id>")
def delete_article(req):
    req.db.delete_article(req.params["id"])
    return {"deleted": req.params["id"]}


# --------------------------------------------------------------------- API: TechEnhance

@route("POST", "/api/tools/text")
def text_tool(req):
    b = req.body
    return techenhance.run_tool(b.get("action", ""), b.get("text", ""), b.get("option", ""))


@route("POST", "/api/tools/password")
def password_tool(req):
    b = req.body
    return techenhance.generate_password(
        b.get("length", 16), bool(b.get("symbols", True)), b.get("count", 5))


# --------------------------------------------------------------------- HTTP server

class AppHandler(SimpleHTTPRequestHandler):
    """Serves the static frontend, and the /api/ routes above."""

    server_version = "MFRP/1.0"

    def log_message(self, format, *args):
        if not getattr(self.server, "quiet", False):
            super().log_message(format, *args)

    def do_GET(self):
        self.dispatch("GET")

    def do_POST(self):
        self.dispatch("POST")

    def do_PUT(self):
        self.dispatch("PUT")

    def do_DELETE(self):
        self.dispatch("DELETE")

    def dispatch(self, method):
        url = urlparse(self.path)
        if not url.path.startswith("/api/"):
            if method == "GET":
                return super().do_GET()  # index.html, style.css, app.js, ...
            return self.send_json({"error": "Not found"}, 404)

        path_matched = False
        for route_method, regex, handler in ROUTES:
            match = regex.match(url.path)
            if not match:
                continue
            path_matched = True
            if route_method != method:
                continue
            params = {k: int(v) if v.isdigit() else v for k, v in match.groupdict().items()}
            try:
                query = {k: v[0] for k, v in parse_qs(url.query).items()}
                body = self.read_json() if method in ("POST", "PUT") else {}
                result = handler(Request(self.server.db, query, body, params))
            except BAD_INPUT as exc:
                return self.send_json({"error": str(exc)}, 400)
            except NotFound as exc:
                return self.send_json({"error": str(exc.args[0])}, 404)
            except Exception:  # keep the server running, and log the details
                self.log_error("Error in %s %s", method, url.path)
                traceback.print_exc()
                return self.send_json({"error": "Something went wrong on the server"}, 500)
            if isinstance(result, FileResponse):
                return self.send_file(result)
            return self.send_json(result, 201 if method == "POST" and "id" in result else 200)

        if path_matched:
            return self.send_json({"error": f"{method} is not allowed here"}, 405)
        return self.send_json({"error": "Unknown API route"}, 404)

    def read_json(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_BODY_BYTES:
            raise ValidationError("Request is too large")
        raw = self.rfile.read(length) if length else b"{}"
        try:
            body = json.loads(raw or b"{}")
        except json.JSONDecodeError:
            raise ValidationError("Request body must be valid JSON") from None
        if not isinstance(body, dict):
            raise ValidationError("Request body must be a JSON object")
        return body

    def send_json(self, data, status=200):
        body = json.dumps(data).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def send_file(self, response):
        body = response.text.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", response.content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Content-Disposition", f'attachment; filename="{response.filename}"')
        self.end_headers()
        self.wfile.write(body)


def create_server(host="127.0.0.1", port=8000, db_path=None, quiet=False):
    handler = partial(AppHandler, directory=str(STATIC_DIR))
    server = ThreadingHTTPServer((host, port), handler)
    server.db = Database(db_path) if db_path else Database()
    server.quiet = quiet  # True turns off the per-request log lines
    return server


def main():
    parser = argparse.ArgumentParser(description="Run the MFRP web app.")
    parser.add_argument("--host", default="127.0.0.1",
                        help="Address to listen on (default: only this computer)")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--db", help="Path to the SQLite database file")
    args = parser.parse_args()

    server = create_server(args.host, args.port, args.db)
    print(f"MFRP is running at http://{args.host}:{args.port}  (press Ctrl+C to stop)")
    print(f"Database file: {server.db.path}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
