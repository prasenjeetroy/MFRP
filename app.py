"""MFRP Web App: Python backend + SQL storage + HTML/CSS/JS frontend.

Run it with:
    python3 app.py
then open http://127.0.0.1:8000 in your browser. The first visit asks you
to create an admin account.

Only Python's standard library is used, so there is nothing to install.
(The optional "Ask your data" page uses the ``anthropic`` package.)
The server does two jobs:
  1. Serves the frontend files in ``static/`` (HTML, CSS, JavaScript).
  2. Answers JSON requests under ``/api/``, which the JavaScript calls.
     Every API route says who may use it: anyone (only sign-in routes),
     any signed-in user, editors, or admins.
"""

import argparse
import hmac
import json
import platform
import re
import traceback
from datetime import datetime
from functools import partial
from http.cookies import CookieError, SimpleCookie
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from backend import PROJECTS, datalab, experimentium, mathopea, people, techenhance
from backend.ask import SETUP_HELP, Asker, AskError, AskUnavailable, RateLimited
from backend.auth import (ROLE_HELP, ROLE_RANK, ROLES, SESSION_MAX_SECONDS, Auth,
                          AuthError, Forbidden, TooManyAttempts)
from backend.db import ARTICLE_CATEGORIES, Database, NotFound, ValidationError

STATIC_DIR = Path(__file__).resolve().parent / "static"
MAX_BODY_BYTES = 1_000_000
SESSION_COOKIE = "mfrp_session"

# Errors from the backend modules that mean "the input was wrong" (HTTP 400).
BAD_INPUT = (ValidationError, mathopea.MathError, experimentium.ExperimentError,
             datalab.DataError, techenhance.ToolError)

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "same-origin",
    "Content-Security-Policy": (
        "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; "
        "base-uri 'none'; form-action 'self'"),
}

# DSL Studio's playgrounds run code the user writes, so those pages get their
# own, separate rules instead of the app's.
PYODIDE_HOST = "https://cdn.jsdelivr.net"
PAGE_HEADERS = {
    # The web and JavaScript playgrounds run inside this page. The CSP sandbox
    # gives it an opaque origin: code there can't read the app's cookies or
    # call its API, even when someone opens the page on its own.
    "/sandbox.html": {
        "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": "no-referrer",
        "Content-Security-Policy": (
            "sandbox allow-scripts allow-modals; default-src 'none'; "
            "script-src 'unsafe-inline' 'unsafe-eval' https: blob:; "
            "style-src 'unsafe-inline' https:; img-src data: blob: https:; "
            "font-src data: https:; media-src data: blob: https:; connect-src https:; "
            "worker-src blob:; frame-ancestors 'self'; base-uri 'none'; form-action 'none'"),
    },
    # The Python playground's worker loads Python (Pyodide, WebAssembly) from
    # the CDN. It may not contact this server, so Python code can't use the API.
    "/js/python-worker.js": {
        "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": (
            f"default-src 'none'; script-src 'self' {PYODIDE_HOST} 'wasm-unsafe-eval'; "
            f"connect-src {PYODIDE_HOST}"),
    },
}


# --------------------------------------------------------------------- routing
#
# Each API function is registered with @route("METHOD", "/api/path/<id>", role=...).
#   <id> matches a whole number; <name:word> matches a word such as "dice".
#   role: None = anyone (sign-in pages only), "viewer" = any signed-in user,
#         "editor" = editors and admins, "admin" = admins only.
# The function receives a Request and returns a dict, sent back as JSON.

ROUTES = []


class Request:
    def __init__(self, server, query, body, params, user, csrf, token, ip):
        self.db = server.db
        self.auth = server.auth
        self.server = server
        self.query = query      # ?a=1&b=2  ->  {"a": "1", "b": "2"}
        self.body = body        # JSON body of POST/PUT requests (a dict)
        self.params = params    # values captured from the URL, e.g. {"id": 3}
        self.user = user        # the signed-in user (a dict), or None
        self.csrf = csrf
        self.token = token
        self.ip = ip
        self.cookies = []       # Set-Cookie headers to send back

    def arg(self, name, default=""):
        return self.query.get(name, default)

    def int_arg(self, name, default):
        try:
            return int(self.query.get(name, default))
        except (TypeError, ValueError):
            raise ValidationError(f"'{name}' must be a whole number") from None

    def log(self, action, details=""):
        self.auth.log(self.user, None, action, details)

    def set_session(self, token):
        secure = "; Secure" if self.server.secure_cookies else ""
        self.cookies.append(f"{SESSION_COOKIE}={token}; Path=/; HttpOnly; SameSite=Strict;"
                            f" Max-Age={SESSION_MAX_SECONDS}{secure}")

    def clear_session(self):
        self.cookies.append(f"{SESSION_COOKIE}=; Path=/; HttpOnly; SameSite=Strict; Max-Age=0")


class FileResponse:
    """Returned by routes that send a file (such as CSV) instead of JSON."""

    def __init__(self, text, content_type, filename):
        self.text, self.content_type, self.filename = text, content_type, filename


def route(method, pattern, role="viewer"):
    def placeholder(match):
        name, kind = match.group(1), match.group(2)
        return rf"(?P<{name}>[a-z_]+)" if kind == "word" else rf"(?P<{name}>\d+)"

    regex = re.compile("^" + re.sub(r"<(\w+)(?::(\w+))?>", placeholder, pattern) + "$")

    def register(fn):
        ROUTES.append((method, regex, role, fn))
        return fn
    return register


# --------------------------------------------------------------------- API: sign-in

def auth_state(req, user, csrf):
    return {"setup_required": req.auth.needs_setup(), "user": user, "csrf": csrf,
            "roles": [{"role": r, "help": ROLE_HELP[r]} for r in ROLES]}


@route("GET", "/api/auth/status", role=None)
def auth_status(req):
    return auth_state(req, req.user, req.csrf)


@route("POST", "/api/auth/setup", role=None)
def auth_setup(req):
    user = req.auth.setup_first_admin(req.body)
    req.auth.log(user, None, "Created the first admin account")
    token, csrf, user = req.auth.login(user["username"], req.body.get("password"), req.ip)
    req.set_session(token)
    return auth_state(req, user, csrf)


@route("POST", "/api/auth/login", role=None)
def auth_login(req):
    token, csrf, user = req.auth.login(req.body.get("username"), req.body.get("password"), req.ip)
    if req.token:
        req.auth.logout(req.token)  # replace any older session in this browser
    req.set_session(token)
    return auth_state(req, user, csrf)


@route("POST", "/api/auth/logout")
def auth_logout(req):
    req.auth.logout(req.token)
    req.log("Signed out")
    req.clear_session()
    return {"signed_out": True}


@route("POST", "/api/auth/password")
def auth_password(req):
    req.auth.change_password(req.user, req.body.get("current_password"),
                             req.body.get("new_password"), req.token)
    req.log("Changed their password")
    return {"changed": True}


@route("POST", "/api/auth/logout-others")
def auth_logout_others(req):
    count = req.auth.logout_others(req.user, req.token)
    req.log("Signed out other devices", f"{count} session(s)")
    return {"signed_out": count}


@route("GET", "/api/account")
def account(req):
    return {"user": req.user, "sessions": req.auth.session_count(req.user),
            "activity": req.auth.activity(20, user_id=req.user["id"])}


# --------------------------------------------------------------------- API: admin

@route("GET", "/api/users", role="admin")
def list_users(req):
    return {"users": req.auth.list_users()}


@route("POST", "/api/users", role="admin")
def create_user(req):
    user = req.auth.create_user(req.body)
    req.log("Added user", f"{user['username']} ({user['role']})")
    return user


@route("PUT", "/api/users/<id>", role="admin")
def update_user(req):
    before = req.auth.get_user(req.params["id"])
    user = req.auth.update_user(req.params["id"], req.body, req.user)
    changes = [f"role {before['role']} → {user['role']}" if before["role"] != user["role"] else "",
               ("activated" if user["active"] else "deactivated")
               if before["active"] != user["active"] else "",
               "password reset" if req.body.get("password") else "",
               "renamed" if before["display_name"] != user["display_name"] else ""]
    req.log("Updated user", f"{user['username']}: " + (", ".join(c for c in changes if c) or "no changes"))
    return user


@route("DELETE", "/api/users/<id>", role="admin")
def delete_user(req):
    user = req.auth.delete_user(req.params["id"], req.user)
    req.log("Deleted user", user["username"])
    return {"deleted": req.params["id"]}


@route("GET", "/api/activity")
def activity(req):
    # Admins see sign-ins and failed sign-ins too; others see changes to data.
    is_admin = req.user["role"] == "admin"
    return {"items": req.auth.activity(req.int_arg("limit", 30), include_security=is_admin)}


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
        "activity": req.auth.activity(8, include_security=False),
        "server": {"python": platform.python_version(),
                   "time": datetime.now().isoformat(timespec="seconds")},
    }


# --------------------------------------------------------------------- API: Mathopea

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

def person(e):
    return f"{e['first_name']} {e['last_name']}"


@route("GET", "/api/employees")
def list_employees(req):
    return req.db.list_employees(
        search=req.arg("search"), department=req.arg("department"),
        project=req.arg("project"), sort=req.arg("sort", "id"),
        order=req.arg("order", "asc"), limit=req.int_arg("limit", 50),
        offset=req.int_arg("offset", 0))


@route("POST", "/api/employees", role="editor")
def create_employee(req):
    employee = req.db.create_employee(req.body)
    req.log("Added employee", person(employee))
    return employee


@route("GET", "/api/employees/stats")
def employee_stats(req):
    return req.db.employee_stats()


@route("GET", "/api/employees/export")
def export_employees(req):
    return FileResponse(req.db.employees_csv(), "text/csv; charset=utf-8", "employees.csv")


@route("GET", "/api/employees/<id>")
def get_employee(req):
    return req.db.get_employee(req.params["id"])


@route("PUT", "/api/employees/<id>", role="editor")
def update_employee(req):
    employee = req.db.update_employee(req.params["id"], req.body)
    req.log("Edited employee", person(employee))
    return employee


@route("DELETE", "/api/employees/<id>", role="editor")
def delete_employee(req):
    employee = req.db.get_employee(req.params["id"])
    req.db.delete_employee(req.params["id"])
    req.log("Deleted employee", person(employee))
    return {"deleted": req.params["id"]}


@route("GET", "/api/employees/names")
def employee_names(req):
    return req.db.employee_names()


# --------------------------------------------------------------------- API: people analytics

@route("GET", "/api/people/org")
def org_chart(req):
    return people.org_chart(req.db.all_employees())


@route("GET", "/api/people/bands")
def salary_bands(req):
    return people.salary_bands(req.db.all_employees(), req.arg("group_by", "department"))


@route("GET", "/api/people/trends")
def hiring_trends(req):
    return people.hiring_trends(req.db.all_employees())


@route("POST", "/api/people/plan")
def headcount_plan(req):
    return people.plan_headcount(req.db.all_employees(), req.body)


# --------------------------------------------------------------------- API: ask your data

@route("GET", "/api/ask/status")
def ask_status(req):
    return req.server.asker.status()


@route("POST", "/api/ask")
def ask(req):
    question = str(req.body.get("question", ""))
    answer = req.server.asker.ask(question, user_id=req.user["id"])
    req.log("Asked Claude", question[:200])
    return answer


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


@route("POST", "/api/articles", role="editor")
def create_article(req):
    article = req.db.create_article(req.body)
    req.log("Published article", article["title"])
    return article


@route("GET", "/api/articles/<id>")
def get_article(req):
    return req.db.get_article(req.params["id"])


@route("PUT", "/api/articles/<id>", role="editor")
def update_article(req):
    article = req.db.update_article(req.params["id"], req.body)
    req.log("Edited article", article["title"])
    return article


@route("DELETE", "/api/articles/<id>", role="editor")
def delete_article(req):
    article = req.db.get_article(req.params["id"])
    req.db.delete_article(req.params["id"])
    req.log("Deleted article", article["title"])
    return {"deleted": req.params["id"]}


# --------------------------------------------------------------------- API: DSL Studio

# Each person's saved BDAI Script programs ("My scripts"). BDAI Script runs in
# the browser, and `import name` loads one of these. Only the owner sees them.

@route("GET", "/api/bdai/scripts")
def list_bdai_scripts(req):
    return {"items": req.db.list_scripts(req.user["id"])}


@route("POST", "/api/bdai/scripts")
def save_bdai_script(req):
    return req.db.save_script(req.user["id"], req.body)


@route("DELETE", "/api/bdai/scripts/<id>")
def delete_bdai_script(req):
    script = req.db.delete_script(req.user["id"], req.params["id"])
    return {"deleted": script["id"]}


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

    server_version = "MFRP/2.0"
    sys_version = ""  # don't advertise the Python version in headers

    def log_message(self, format, *args):
        if not getattr(self.server, "quiet", False):
            super().log_message(format, *args)

    def end_headers(self):
        headers = PAGE_HEADERS.get(urlparse(self.path).path, SECURITY_HEADERS)
        for name, value in headers.items():
            self.send_header(name, value)
        super().end_headers()

    def do_GET(self):
        self.dispatch("GET")

    def do_POST(self):
        self.dispatch("POST")

    def do_PUT(self):
        self.dispatch("PUT")

    def do_DELETE(self):
        self.dispatch("DELETE")

    def session_token(self):
        try:
            cookie = SimpleCookie(self.headers.get("Cookie", ""))
        except CookieError:
            return None
        morsel = cookie.get(SESSION_COOKIE)
        return morsel.value if morsel and morsel.value else None

    def dispatch(self, method):
        url = urlparse(self.path)
        if not url.path.startswith("/api/"):
            if method == "GET":
                return super().do_GET()  # index.html, style.css, app.js, ...
            return self.send_json({"error": "Not found"}, 404)

        path_matched = False
        for route_method, regex, role, handler in ROUTES:
            match = regex.match(url.path)
            if not match:
                continue
            path_matched = True
            if route_method != method:
                continue
            params = {k: int(v) if v.isdigit() else v for k, v in match.groupdict().items()}
            return self.run_route(method, url, handler, role, params)

        if path_matched:
            return self.send_json({"error": f"{method} is not allowed here"}, 405)
        return self.send_json({"error": "Unknown API route"}, 404)

    def run_route(self, method, url, handler, role, params):
        token = self.session_token()
        session = self.server.auth.session(token)
        user, csrf = session if session else (None, None)
        req = None
        try:
            # 1. Who is asking, and may they do this?
            if role is not None:
                if user is None:
                    raise AuthError("Please sign in")
                if ROLE_RANK[user["role"]] < ROLE_RANK[role]:
                    raise Forbidden(f"This needs the {role} role. Ask an admin for access.")
                # 2. Changes must carry this session's CSRF token, which other
                #    websites cannot read, so they can't make changes in your name.
                if method in ("POST", "PUT", "DELETE"):
                    sent = self.headers.get("X-CSRF-Token", "")
                    if not hmac.compare_digest(sent.encode(), csrf.encode()):
                        raise Forbidden("Security check failed. Reload the page and try again.")
            # 3. Read the input and run the route.
            query = {k: v[0] for k, v in parse_qs(url.query).items()}
            body = self.read_json() if method in ("POST", "PUT") else {}
            req = Request(self.server, query, body, params, user, csrf, token,
                          self.client_address[0])
            result = handler(req)
        except BAD_INPUT as exc:
            return self.send_json({"error": str(exc)}, 400)
        except AuthError as exc:
            return self.send_json({"error": str(exc), "auth": "required"}, 401)
        except Forbidden as exc:
            return self.send_json({"error": str(exc)}, 403)
        except NotFound as exc:
            return self.send_json({"error": str(exc.args[0])}, 404)
        except UnsupportedMedia as exc:
            return self.send_json({"error": str(exc)}, 415)
        except (TooManyAttempts, RateLimited) as exc:
            return self.send_json({"error": str(exc)}, 429)
        except AskUnavailable as exc:
            return self.send_json({"error": f"{exc} {SETUP_HELP}", "setup": True}, 503)
        except AskError as exc:
            return self.send_json({"error": str(exc)}, 502)
        except Exception:  # keep the server running, and log the details
            self.log_error("Error in %s %s", method, url.path)
            traceback.print_exc()
            return self.send_json({"error": "Something went wrong on the server"}, 500)
        if isinstance(result, FileResponse):
            return self.send_file(result)
        status = 201 if method == "POST" and isinstance(result, dict) and "id" in result else 200
        return self.send_json(result, status, req.cookies)

    def read_json(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_BODY_BYTES:
            raise ValidationError("Request is too large")
        if length and self.headers.get_content_type() != "application/json":
            # Plain HTML forms on other sites can't send JSON, which is
            # another wall against cross-site requests.
            raise UnsupportedMedia("Requests must be sent as JSON")
        raw = self.rfile.read(length) if length else b"{}"
        try:
            body = json.loads(raw or b"{}")
        except json.JSONDecodeError:
            raise ValidationError("Request body must be valid JSON") from None
        if not isinstance(body, dict):
            raise ValidationError("Request body must be a JSON object")
        return body

    def send_json(self, data, status=200, cookies=()):
        body = json.dumps(data).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for cookie in cookies:
            self.send_header("Set-Cookie", cookie)
        self.end_headers()
        self.wfile.write(body)

    def send_file(self, response):
        body = response.text.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", response.content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Disposition", f'attachment; filename="{response.filename}"')
        self.end_headers()
        self.wfile.write(body)


class UnsupportedMedia(Exception):
    """The request body is not JSON (HTTP 415)."""


def create_server(host="127.0.0.1", port=8000, db_path=None, quiet=False, secure_cookies=False,
                  claude_client_factory=None):
    handler = partial(AppHandler, directory=str(STATIC_DIR))
    server = ThreadingHTTPServer((host, port), handler)
    server.db = Database(db_path) if db_path else Database()
    server.auth = Auth(server.db)
    # Tests pass a stand-in Claude client; normally the anthropic SDK is used.
    server.asker = (Asker(server.db, claude_client_factory) if claude_client_factory
                    else Asker(server.db))
    server.quiet = quiet                    # True turns off the per-request log lines
    server.secure_cookies = secure_cookies  # True when served over HTTPS
    return server


def main():
    parser = argparse.ArgumentParser(description="Run the MFRP web app.")
    parser.add_argument("--host", default="127.0.0.1",
                        help="Address to listen on (default: only this computer)")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--db", help="Path to the SQLite database file")
    parser.add_argument("--secure-cookies", action="store_true",
                        help="Mark the sign-in cookie Secure (use when served over HTTPS)")
    args = parser.parse_args()

    server = create_server(args.host, args.port, args.db, secure_cookies=args.secure_cookies)
    print(f"MFRP is running at http://{args.host}:{args.port}  (press Ctrl+C to stop)")
    print(f"Database file: {server.db.path}")
    if server.auth.needs_setup():
        print("No accounts yet: open the address above to create the first admin account.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
