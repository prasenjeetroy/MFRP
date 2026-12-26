"""
bdai.web.security -- Passwords, sessions, rate limiting and auth middleware.

THE LOGIN SYSTEM, step by step
==============================

1. REGISTER: we never store the password itself.  We store a HASH made
   with PBKDF2-HMAC-SHA256: a deliberately SLOW function (hundreds of
   thousands of iterations) plus a random SALT per user.
     * slow    -> an attacker who steals the database needs years to guess
     * salt    -> two users with the same password get different hashes,
                  so precomputed "rainbow tables" are useless

2. LOGIN: hash the submitted password with the stored salt and compare in
   CONSTANT TIME (hmac.compare_digest), so timing can't leak how many
   characters matched.

3. SESSION: on success we create a random token (secrets.token_urlsafe),
   send it to the browser in an HttpOnly cookie, and store only the
   SHA-256 of the token in the database.  If the DB leaks, the tokens in
   it can't be used to log in.

4. EVERY REQUEST: middleware reads the cookie, hashes it, looks up the
   session, and attaches the user to `request.user`.

5. RATE LIMITING: too many failed logins from one IP/username -> temporary
   lockout.  This stops brute-force password guessing.

6. CSRF: state-changing requests must be JSON (Content-Type:
   application/json).  Browsers will not send that cross-site without a
   CORS preflight that we never approve, and SameSite=Lax cookies add a
   second layer.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import re
import secrets
import threading
import time
from collections import defaultdict, deque

from .framework import HTTPError, Request, Response

SESSION_COOKIE = "bdai_session"
SESSION_TTL = 7 * 24 * 3600                   # one week
PBKDF2_ITERATIONS = 240_000

USERNAME_RE = re.compile(r"^[A-Za-z0-9_]{3,32}$")


# ---------------------------------------------------------------------------
# Password hashing
# ---------------------------------------------------------------------------

def hash_password(password: str, iterations: int = PBKDF2_ITERATIONS) -> str:
    """Return 'pbkdf2_sha256$<iterations>$<salt>$<hash>' (all base64)."""
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    b64 = lambda b: base64.b64encode(b).decode("ascii")  # noqa: E731
    return f"pbkdf2_sha256${iterations}${b64(salt)}${b64(digest)}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algorithm, iterations, salt_b64, hash_b64 = stored.split("$")
        if algorithm != "pbkdf2_sha256":
            return False
        salt = base64.b64decode(salt_b64)
        expected = base64.b64decode(hash_b64)
        digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, int(iterations))
        return hmac.compare_digest(digest, expected)
    except (ValueError, TypeError):
        return False


def keys_match(given, expected: str) -> bool:
    """Compare an access key in constant time (see verify_password for why)."""
    if not isinstance(given, str):
        return False
    return hmac.compare_digest(given.strip().encode("utf-8"), expected.encode("utf-8"))


def password_problems(password: str) -> list[str]:
    """Human-readable reasons a password is too weak (empty list = OK)."""
    problems = []
    if len(password) < 8:
        problems.append("at least 8 characters")
    if len(password) > 128:
        problems.append("at most 128 characters")
    if not re.search(r"[A-Za-z]", password):
        problems.append("at least one letter")
    if not re.search(r"\d", password):
        problems.append("at least one digit")
    if password.lower() in {"password1", "12345678a", "qwerty123", "letmein1"}:
        problems.append("not a well-known password")
    return problems


def validate_username(username: str) -> str | None:
    if not USERNAME_RE.match(username or ""):
        return "Username must be 3-32 characters: letters, digits or underscore"
    return None


# ---------------------------------------------------------------------------
# Sessions
# ---------------------------------------------------------------------------

def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


class SessionStore:
    def __init__(self, db):
        self.db = db

    def create(self, user_id: int, user_agent: str = "", ip: str = "") -> str:
        token = secrets.token_urlsafe(32)          # 256 bits of randomness
        now = time.time()
        self.db.execute(
            "INSERT INTO sessions (token_hash, user_id, created_at, expires_at, user_agent, ip) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (_token_hash(token), user_id, now, now + SESSION_TTL, user_agent[:200], ip))
        return token

    def user_for(self, token: str) -> dict | None:
        if not token or len(token) > 100:
            return None
        row = self.db.one(
            "SELECT u.id, u.username, u.display_name, u.role, u.created_at, u.last_login, "
            "s.expires_at FROM sessions s JOIN users u ON u.id = s.user_id "
            "WHERE s.token_hash = ?", (_token_hash(token),))
        if row is None:
            return None
        if row["expires_at"] < time.time():
            self.destroy(token)
            return None
        row.pop("expires_at")
        return row

    def destroy(self, token: str):
        self.db.execute("DELETE FROM sessions WHERE token_hash = ?", (_token_hash(token),))

    def destroy_all_for(self, user_id: int, except_token: str | None = None):
        if except_token:
            self.db.execute("DELETE FROM sessions WHERE user_id = ? AND token_hash != ?",
                            (user_id, _token_hash(except_token)))
        else:
            self.db.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))

    def purge_expired(self) -> int:
        return self.db.execute("DELETE FROM sessions WHERE expires_at < ?", (time.time(),))


# ---------------------------------------------------------------------------
# Rate limiting (sliding window, in memory)
# ---------------------------------------------------------------------------

class RateLimiter:
    """Allow at most `limit` events per `window` seconds for each key."""

    def __init__(self, limit: int, window: float):
        self.limit = limit
        self.window = window
        self.events: dict[str, deque] = defaultdict(deque)
        self.lock = threading.Lock()

    def _trim(self, q: deque, now: float):
        while q and q[0] <= now - self.window:
            q.popleft()

    def blocked(self, key: str) -> float:
        """0 if allowed, otherwise seconds until the next attempt is allowed."""
        now = time.time()
        with self.lock:
            q = self.events[key]
            self._trim(q, now)
            if len(q) >= self.limit:
                return round(q[0] + self.window - now, 1)
            return 0.0

    def hit(self, key: str):
        with self.lock:
            self.events[key].append(time.time())

    def reset(self, key: str):
        with self.lock:
            self.events.pop(key, None)


# ---------------------------------------------------------------------------
# Middleware
# ---------------------------------------------------------------------------

def auth_middleware(sessions: SessionStore):
    """Attach request.user and enforce the route's `auth`/`admin` metadata."""
    def middleware(req: Request, nxt):
        token = req.cookies.get(SESSION_COOKIE)
        req.user = sessions.user_for(token) if token else None
        req.state["session_token"] = token if req.user else None
        route = req.state.get("route")
        if route is not None:
            if route.meta.get("auth") and req.user is None:
                raise HTTPError(401, "Please log in first")
            if route.meta.get("admin") and (req.user is None or req.user["role"] != "admin"):
                raise HTTPError(403, "Admins only")
        return nxt(req)
    return middleware


def csrf_middleware(req: Request, nxt):
    """Reject non-JSON state-changing requests (see module docstring, step 6)."""
    if req.method in ("POST", "PUT", "PATCH", "DELETE") and req.path.startswith("/api/"):
        if req.body and req.content_type != "application/json":
            raise HTTPError(415, "API requests must use Content-Type: application/json")
        if not req.body and req.headers.get("X-Requested-With") != "fetch":
            raise HTTPError(403, "Missing X-Requested-With header")
    return nxt(req)


# The Academy's "Run" buttons run Python in the learner's browser, in a Web
# Worker that loads Pyodide (Python compiled to WebAssembly) from jsDelivr.
# Only that one worker file gets a policy allowing the CDN and WebAssembly;
# every page keeps the strict default below.  A worker obeys the policy sent
# with its own script, so this does not loosen the pages that start it.
PYTHON_WORKER_PATH = "/static/js/python-worker.js"
PYODIDE_CDN = "https://cdn.jsdelivr.net"
WORKER_CSP = (f"default-src 'none'; script-src 'self' {PYODIDE_CDN} 'wasm-unsafe-eval'; "
              f"connect-src {PYODIDE_CDN}")

# Code Playground.  JavaScript runs in its own worker, which needs eval but
# may not fetch anything: it runs with the page's origin, so it must not be
# able to call the API with your login.
JS_WORKER_PATH = "/static/js/js-worker.js"
JS_WORKER_CSP = "default-src 'none'; script-src 'self' 'unsafe-eval'; connect-src 'none'"
# A web page you write runs in play-frame.html, inside an <iframe sandbox>
# WITHOUT allow-same-origin: its origin is opaque, so it can't read the Hub's
# cookies, storage or pages, and its requests to the API carry no login.
# Inside that box it may run inline scripts and load from anywhere.
PLAY_FRAME_PATH = "/static/play-frame.html"
PLAY_FRAME_CSP = ("default-src * data: blob: 'unsafe-inline' 'unsafe-eval'; "
                  "frame-ancestors 'self'; base-uri 'none'")


def security_headers_middleware(req: Request, nxt) -> Response:
    """Defence-in-depth headers every modern site should send."""
    resp = nxt(req)
    h = resp.headers
    if req.path == PYTHON_WORKER_PATH:
        h.setdefault("Content-Security-Policy", WORKER_CSP)
    elif req.path == JS_WORKER_PATH:
        h.setdefault("Content-Security-Policy", JS_WORKER_CSP)
    elif req.path == PLAY_FRAME_PATH:
        h.setdefault("Content-Security-Policy", PLAY_FRAME_CSP)
        h.setdefault("X-Frame-Options", "SAMEORIGIN")         # only the Hub may frame it
    h.setdefault("X-Content-Type-Options", "nosniff")         # don't guess MIME types
    h.setdefault("X-Frame-Options", "DENY")                   # no clickjacking via iframes
    h.setdefault("Referrer-Policy", "same-origin")
    # Cross-origin isolation: lets the page share memory with the Python
    # worker, so input() can stop and wait for an answer (python-worker.js).
    # Every page loads only our own files, and the worker loads Pyodide with
    # CORS, so nothing else is affected.
    h.setdefault("Cross-Origin-Opener-Policy", "same-origin")
    h.setdefault("Cross-Origin-Embedder-Policy", "require-corp")
    h.setdefault("Content-Security-Policy",                    # only run OUR scripts
                 "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
                 "img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; "
                 "base-uri 'self'; form-action 'self'")
    if req.path.startswith("/api/"):
        h.setdefault("Cache-Control", "no-store")
    return resp


def logging_middleware(log=print):
    """Print one line per request: time, method, path, status, duration."""
    def middleware(req: Request, nxt):
        start = time.perf_counter()
        resp = nxt(req)
        ms = (time.perf_counter() - start) * 1000
        if not req.path.startswith("/static/") or resp.status >= 400:
            who = req.user["username"] if req.user else "-"
            log(f"{time.strftime('%H:%M:%S')}  {req.method:6} {req.path:38} "
                f"{resp.status}  {ms:7.1f}ms  {who}")
        return resp
    return middleware
