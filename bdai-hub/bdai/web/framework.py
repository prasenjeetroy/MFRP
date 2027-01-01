"""
bdai.web.framework -- A micro web framework in ~350 lines of standard library.

Flask, FastAPI and Django all do the same few jobs.  Building them yourself
is the fastest way to understand them:

  1. ROUTING      map "GET /api/notes/42" to the Python function that
                  handles it, extracting `42` as a parameter
  2. REQUEST      parse the raw HTTP request: method, path, query string,
                  headers, cookies, JSON body
  3. RESPONSE     build status line + headers + body bytes
  4. MIDDLEWARE   code that wraps EVERY request (logging, auth, security
                  headers) -- an onion of functions around your handler
  5. STATIC FILES serve HTML/CSS/JS from disk, safely
  6. ERRORS       turn exceptions into proper HTTP error responses

Usage looks just like Flask:

    app = App()

    @app.get("/api/hello/<name>")
    def hello(req, name):
        return {"message": f"Hello {name}"}     # dict -> JSON automatically

    serve(app, port=8000)
"""

from __future__ import annotations

import hashlib
import json
import mimetypes
import os
import re
import time
import traceback
from email.utils import formatdate
from http import HTTPStatus
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable
from urllib.parse import parse_qs, unquote, urlsplit

MAX_BODY_BYTES = 4 * 1024 * 1024     # refuse request bodies over 4 MB


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------

class HTTPError(Exception):
    """Raise anywhere in a handler to send an error response.

        raise HTTPError(404, "Note not found")
    """

    def __init__(self, status: int, message: str = "", details: Any = None):
        super().__init__(message)
        self.status = status
        self.message = message or HTTPStatus(status).phrase
        self.details = details


# ---------------------------------------------------------------------------
# Request
# ---------------------------------------------------------------------------

class Request:
    """Everything the client sent, parsed into convenient attributes."""

    def __init__(self, method: str, target: str, headers, body: bytes, client_ip: str):
        parts = urlsplit(target)
        self.method = method.upper()
        self.path = unquote(parts.path) or "/"
        self.query = {k: v[-1] for k, v in parse_qs(parts.query).items()}
        self.headers = headers
        self.body = body
        self.client_ip = client_ip
        self.params: dict[str, Any] = {}     # filled in by the router
        self.user = None                     # filled in by auth middleware
        self.state: dict[str, Any] = {}      # scratch space for middleware
        self._json = None
        cookie = SimpleCookie()
        try:
            cookie.load(headers.get("Cookie", ""))
        except Exception:
            pass
        self.cookies = {k: m.value for k, m in cookie.items()}

    @property
    def content_type(self) -> str:
        return (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()

    def json(self) -> Any:
        """Parse the body as JSON (cached).  Bad JSON -> 400 Bad Request."""
        if self._json is None:
            if not self.body:
                self._json = {}
            else:
                try:
                    self._json = json.loads(self.body.decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                    raise HTTPError(400, f"Invalid JSON body: {exc}") from None
        return self._json

    def json_object(self) -> dict:
        data = self.json()
        if not isinstance(data, dict):
            raise HTTPError(400, "Request body must be a JSON object")
        return data


# ---------------------------------------------------------------------------
# Response
# ---------------------------------------------------------------------------

class Response:
    def __init__(self, body: bytes | str = b"", status: int = 200,
                 content_type: str = "text/plain; charset=utf-8", headers: dict | None = None):
        self.body = body.encode("utf-8") if isinstance(body, str) else body
        self.status = status
        self.headers: dict[str, str] = {"Content-Type": content_type}
        if headers:
            self.headers.update(headers)
        self.cookies: list[str] = []

    def set_cookie(self, name: str, value: str, max_age: int | None = None,
                   http_only: bool = True, same_site: str = "Lax", secure: bool = False,
                   path: str = "/"):
        """HttpOnly  -> JavaScript cannot read it (protects against XSS theft)
        SameSite  -> browser won't send it on cross-site requests (CSRF defence)
        Secure    -> only sent over HTTPS (enable in production)"""
        parts = [f"{name}={value}", f"Path={path}", f"SameSite={same_site}"]
        if max_age is not None:
            parts.append(f"Max-Age={max_age}")
        if http_only:
            parts.append("HttpOnly")
        if secure:
            parts.append("Secure")
        self.cookies.append("; ".join(parts))
        return self

    def delete_cookie(self, name: str, path: str = "/"):
        return self.set_cookie(name, "", max_age=0, path=path)


def json_response(data: Any, status: int = 200) -> Response:
    body = json.dumps(data, default=_json_default, separators=(",", ":"))
    return Response(body, status, "application/json; charset=utf-8")


def _json_default(obj):
    if hasattr(obj, "to_dict"):
        return obj.to_dict()
    if isinstance(obj, (set, tuple)):
        return list(obj)
    if isinstance(obj, float) and obj != obj:
        return None
    return str(obj)


def redirect(location: str, status: int = 302) -> Response:
    return Response(b"", status, headers={"Location": location})


# ---------------------------------------------------------------------------
# Routing
# ---------------------------------------------------------------------------

_CONVERTERS = {
    "str": (r"[^/]+", str),
    "int": (r"-?\d+", int),
    "slug": (r"[a-z0-9][a-z0-9_-]*", str),
    "path": (r".+", str),
}


class Route:
    """Compiles '/api/notes/<int:id>' into the regex ^/api/notes/(?P<id>-?\\d+)$"""

    def __init__(self, method: str, pattern: str, handler: Callable, meta: dict):
        self.method = method
        self.pattern = pattern
        self.handler = handler
        self.meta = meta
        self.converters: dict[str, Callable] = {}
        regex = "^"
        for part in re.split(r"(<[^>]+>)", pattern):
            if part.startswith("<") and part.endswith(">"):
                kind, _, name = part[1:-1].rpartition(":")
                kind = kind or "str"
                if kind not in _CONVERTERS:
                    raise ValueError(f"Unknown converter {kind!r} in {pattern!r}")
                rx, conv = _CONVERTERS[kind]
                regex += f"(?P<{name}>{rx})"
                self.converters[name] = conv
            else:
                regex += re.escape(part)
        self.regex = re.compile(regex + "$")

    def match(self, path: str):
        m = self.regex.match(path)
        if not m:
            return None
        try:
            return {k: self.converters[k](v) for k, v in m.groupdict().items()}
        except ValueError:
            return None


Handler = Callable[..., Any]
Middleware = Callable[[Request, Callable[[Request], Response]], Response]


class App:
    def __init__(self, name: str = "app"):
        self.name = name
        self.routes: list[Route] = []
        self.middleware: list[Middleware] = []
        self.static_mounts: list[tuple[str, str]] = []
        self.spa_index: str | None = None
        self.stats = {"requests": 0, "errors": 0, "started": time.time(),
                      "by_status": {}, "by_route": {}}

    # -- registration (decorators) --------------------------------------------
    def route(self, pattern: str, methods=("GET",), **meta):
        """Decorator: register `handler` for the given path pattern & methods.

        Extra keyword arguments (e.g. auth=True, summary="...") are stored as
        metadata; middleware and the API explorer read them.
        """
        def decorator(handler: Handler) -> Handler:
            for method in methods:
                self.routes.append(Route(method.upper(), pattern, handler, meta))
            return handler
        return decorator

    def get(self, pattern, **meta):
        return self.route(pattern, ("GET",), **meta)

    def post(self, pattern, **meta):
        return self.route(pattern, ("POST",), **meta)

    def put(self, pattern, **meta):
        return self.route(pattern, ("PUT",), **meta)

    def delete(self, pattern, **meta):
        return self.route(pattern, ("DELETE",), **meta)

    def use(self, middleware: Middleware):
        """Add middleware.  The FIRST added is the OUTERMOST layer."""
        self.middleware.append(middleware)
        return middleware

    def static(self, url_prefix: str, directory: str):
        self.static_mounts.append((url_prefix.rstrip("/") + "/", os.path.abspath(directory)))

    def spa(self, index_file: str):
        """Single-page-app fallback: unknown non-API GETs return index.html."""
        self.spa_index = os.path.abspath(index_file)

    # -- dispatch -------------------------------------------------------------
    def find_route(self, method: str, path: str):
        allowed = []
        for route in self.routes:
            params = route.match(path)
            if params is None:
                continue
            if route.method == method or (method == "HEAD" and route.method == "GET"):
                return route, params
            allowed.append(route.method)
        if allowed:
            raise HTTPError(405, f"Method {method} not allowed. Use: {', '.join(sorted(set(allowed)))}")
        return None, None

    def handle(self, request: Request) -> Response:
        """Run the middleware onion, then the matched handler."""
        def endpoint(req: Request) -> Response:
            if "route_error" in req.state:
                raise req.state["route_error"]
            route = req.state.get("route")
            if route is None:
                static = self._serve_static(req)
                if static is not None:
                    return static
                raise HTTPError(404, f"No route for {req.method} {req.path}")
            result = route.handler(req, **req.params)
            return self._to_response(result)

        # Build the onion: mw1(mw2(mw3(endpoint))).  Every layer is wrapped by
        # `_safe`, so an exception anywhere becomes a Response that the outer
        # layers (logging, security headers) still get to see.
        chain = self._safe(endpoint)
        for mw in reversed(self.middleware):
            chain = self._safe(_wrap(mw, chain))

        try:
            route, params = self.find_route(request.method, request.path)
            request.state["route"] = route
            request.params = params or {}
        except HTTPError as exc:
            request.state["route_error"] = exc
        response = chain(request)
        self._record(request, response)
        return response

    def _safe(self, fn):
        def guarded(req: Request) -> Response:
            try:
                return fn(req)
            except HTTPError as exc:
                body = {"error": exc.message, "status": exc.status}
                if exc.details is not None:
                    body["details"] = exc.details
                return json_response(body, exc.status)
            except Exception:                          # a bug in OUR code
                traceback.print_exc()
                self.stats["errors"] += 1
                return json_response({"error": "Internal server error", "status": 500}, 500)
        return guarded

    def _record(self, request, response):
        s = self.stats
        s["requests"] += 1
        s["by_status"][response.status] = s["by_status"].get(response.status, 0) + 1
        route = request.state.get("route")
        if route is not None:
            key = f"{route.method} {route.pattern}"
            s["by_route"][key] = s["by_route"].get(key, 0) + 1

    @staticmethod
    def _to_response(result) -> Response:
        if isinstance(result, Response):
            return result
        if result is None:
            return Response(b"", 204)
        if isinstance(result, tuple):              # (data, status)
            data, status = result
            return json_response(data, status)
        if isinstance(result, (dict, list)):
            return json_response(result)
        if isinstance(result, str):
            return Response(result, 200, "text/html; charset=utf-8")
        raise TypeError(f"Handler returned unsupported type {type(result).__name__}")

    # -- static files -----------------------------------------------------------
    def _serve_static(self, req: Request) -> Response | None:
        if req.method not in ("GET", "HEAD"):
            return None
        for prefix, directory in self.static_mounts:
            if req.path.startswith(prefix):
                rel = req.path[len(prefix):]
                return self._file_response(req, directory, rel)
        if self.spa_index and not req.path.startswith("/api/"):
            return self._file_response(req, os.path.dirname(self.spa_index),
                                       os.path.basename(self.spa_index), cache=False)
        return None

    @staticmethod
    def _file_response(req: Request, directory: str, rel: str, cache: bool = True) -> Response:
        # SECURITY: resolve the real path and make sure it is still INSIDE the
        # directory.  Without this, "/static/../../etc/passwd" would leak files
        # (a "path traversal" attack).
        full = os.path.realpath(os.path.join(directory, rel))
        if not (full == directory or full.startswith(directory + os.sep)):
            raise HTTPError(403, "Forbidden")
        if not os.path.isfile(full):
            raise HTTPError(404, "File not found")
        stat = os.stat(full)
        etag = '"' + hashlib.md5(f"{stat.st_mtime_ns}-{stat.st_size}".encode()).hexdigest() + '"'
        headers = {"ETag": etag, "Last-Modified": formatdate(stat.st_mtime, usegmt=True),
                   "Cache-Control": "no-cache"}
        if req.headers.get("If-None-Match") == etag:
            return Response(b"", 304, headers=headers)     # browser cache is fresh
        ctype = mimetypes.guess_type(full)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype in ("application/javascript", "application/json"):
            ctype += "; charset=utf-8"
        with open(full, "rb") as f:
            body = f.read()
        return Response(body, 200, ctype, headers)


def _wrap(mw: Middleware, nxt):
    return lambda req: mw(req, nxt)


mimetypes.add_type("application/javascript", ".js")
mimetypes.add_type("text/css", ".css")
mimetypes.add_type("text/markdown", ".md")
mimetypes.add_type("image/svg+xml", ".svg")


# ---------------------------------------------------------------------------
# The HTTP server glue (standard library http.server)
# ---------------------------------------------------------------------------

def make_handler(app: App):
    class Handler(BaseHTTPRequestHandler):
        server_version = "BDAI-Hub/1.0"
        protocol_version = "HTTP/1.1"

        def _dispatch(self):
            length = int(self.headers.get("Content-Length") or 0)
            if length > MAX_BODY_BYTES:
                self._send(json_response({"error": "Request body too large"}, 413))
                self.close_connection = True
                return
            body = self.rfile.read(length) if length else b""
            req = Request(self.command, self.path, self.headers, body, self.client_address[0])
            self._send(app.handle(req), head=self.command == "HEAD")

        def _send(self, resp: Response, head: bool = False):
            self.send_response(resp.status)
            for key, value in resp.headers.items():
                self.send_header(key, value)
            for cookie in resp.cookies:
                self.send_header("Set-Cookie", cookie)
            self.send_header("Content-Length", str(len(resp.body)))
            self.end_headers()
            if not head and resp.body:
                self.wfile.write(resp.body)

        do_GET = do_POST = do_PUT = do_DELETE = do_PATCH = do_HEAD = _dispatch

        def log_message(self, fmt, *args):
            pass   # logging is done by middleware instead

    return Handler


def serve(app: App, host: str = "127.0.0.1", port: int = 8000, ready=None):
    httpd = ThreadingHTTPServer((host, port), make_handler(app))
    httpd.daemon_threads = True
    if ready:
        ready(httpd)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down. Bye!")
    finally:
        httpd.server_close()
    return httpd
