"""User accounts, login sessions, roles and the activity log.

How it keeps accounts safe:
- Passwords are never stored. We store a scrypt hash with a random salt.
- A login creates a random session token. The browser keeps it in an
  HttpOnly cookie; the database keeps only a SHA-256 of it, so a copied
  database file cannot be used to sign in.
- Too many wrong passwords lock that username (and that IP address) for a while.
- Every session also has a CSRF token that the page must send back on
  changes, so other websites cannot make changes in your name.
"""

import base64
import hashlib
import hmac
import re
import secrets
import sqlite3
import threading
import time

from .db import PRIVATE_TABLES, NotFound, ValidationError  # noqa: F401 (re-exported)

ROLES = ("viewer", "editor", "admin")
ROLE_RANK = {role: rank for rank, role in enumerate(ROLES)}
ROLE_HELP = {
    "viewer": "Can see everything and use the tools, but cannot change stored data",
    "editor": "Can also add, edit and delete employees and articles",
    "admin": "Can also manage user accounts and see the full activity log",
}

SESSION_IDLE_SECONDS = 12 * 3600      # signed out after 12 hours without activity
SESSION_MAX_SECONDS = 7 * 24 * 3600   # and after 7 days at most
MAX_FAILURES = 5                      # wrong passwords allowed...
FAILURE_WINDOW_SECONDS = 15 * 60      # ...within 15 minutes, before a lockout

USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")
MIN_PASSWORD = 10
MAX_PASSWORD = 128
COMMON_PASSWORDS = {
    "password", "password1", "password123", "1234567890", "12345678910", "qwertyuiop",
    "iloveyou12", "letmein123", "welcome123", "admin12345", "administrator", "passw0rd123",
}

SCRYPT_N, SCRYPT_R, SCRYPT_P = 2 ** 14, 8, 1

AUTH_SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT NOT NULL UNIQUE COLLATE NOCASE,
    display_name  TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    role          TEXT NOT NULL CHECK (role IN ('viewer', 'editor', 'admin')),
    active        INTEGER NOT NULL DEFAULT 1,
    created_at    TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    last_login    TEXT
);

CREATE TABLE IF NOT EXISTS sessions (
    token_hash  TEXT PRIMARY KEY,
    user_id     INTEGER NOT NULL,
    csrf_token  TEXT NOT NULL,
    created_at  INTEGER NOT NULL,
    last_seen   INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS sessions_user ON sessions (user_id);

CREATE TABLE IF NOT EXISTS activity (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER,
    username    TEXT NOT NULL,
    action      TEXT NOT NULL,
    details     TEXT NOT NULL DEFAULT '',
    created_at  TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""


class AuthError(Exception):
    """Not signed in, or wrong username/password (HTTP 401)."""


class Forbidden(Exception):
    """Signed in, but not allowed to do this (HTTP 403)."""


class TooManyAttempts(Exception):
    """Too many wrong passwords recently (HTTP 429)."""


# ------------------------------------------------------------------ passwords

def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    key = hashlib.scrypt(password.encode("utf-8"), salt=salt,
                         n=SCRYPT_N, r=SCRYPT_R, p=SCRYPT_P, dklen=32)
    return f"scrypt${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${_b64(salt)}${_b64(key)}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algorithm, n, r, p, salt, key = stored.split("$")
        if algorithm != "scrypt":
            return False
        expected = base64.b64decode(key)
        actual = hashlib.scrypt(password.encode("utf-8"), salt=base64.b64decode(salt),
                                n=int(n), r=int(r), p=int(p), dklen=len(expected))
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(actual, expected)


# Checked when the username does not exist, so a wrong username takes as long
# as a wrong password and the response time does not reveal which usernames exist.
_DUMMY_HASH = hash_password(secrets.token_urlsafe(16))


def check_password_rules(password, username=""):
    if not isinstance(password, str) or len(password) < MIN_PASSWORD:
        raise ValidationError(f"Password must be at least {MIN_PASSWORD} characters")
    if len(password) > MAX_PASSWORD:
        raise ValidationError(f"Password must be at most {MAX_PASSWORD} characters")
    lowered = password.lower()
    if lowered in COMMON_PASSWORDS or len(set(password)) < 4:
        raise ValidationError("That password is too easy to guess")
    if username and username.lower() in lowered:
        raise ValidationError("Password must not contain the username")


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


# ------------------------------------------------------------------ throttling

class LoginThrottle:
    """Remembers recent failed logins per username and per IP address (in memory)."""

    def __init__(self):
        self._failures = {}
        self._lock = threading.Lock()

    def _recent(self, key, now):
        times = [t for t in self._failures.get(key, []) if now - t < FAILURE_WINDOW_SECONDS]
        self._failures[key] = times
        return times

    def check(self, username, ip):
        now = time.time()
        with self._lock:
            for key in (("user", username.lower()), ("ip", ip)):
                times = self._recent(key, now)
                # The IP limit is higher, so one person can't lock out a shared office.
                limit = MAX_FAILURES if key[0] == "user" else MAX_FAILURES * 4
                if len(times) >= limit:
                    wait = int(FAILURE_WINDOW_SECONDS - (now - times[0])) + 1
                    raise TooManyAttempts(
                        f"Too many failed sign-ins. Try again in {max(1, wait // 60)} minute(s).")

    def fail(self, username, ip):
        now = time.time()
        with self._lock:
            for key in (("user", username.lower()), ("ip", ip)):
                self._recent(key, now).append(now)

    def succeed(self, username):
        with self._lock:
            self._failures.pop(("user", username.lower()), None)


# ------------------------------------------------------------------ the store

def public_user(row) -> dict:
    return {"id": row["id"], "username": row["username"], "display_name": row["display_name"],
            "role": row["role"], "active": bool(row["active"]),
            "created_at": row["created_at"], "last_login": row["last_login"]}


class Auth:
    def __init__(self, db):
        self.db = db
        self.throttle = LoginThrottle()
        self._setup_lock = threading.Lock()
        with db.connect() as conn:
            conn.executescript(AUTH_SCHEMA)

    # ---------------------------------------------------------------- users

    def user_count(self) -> int:
        with self.db.connect() as conn:
            return conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]

    def needs_setup(self) -> bool:
        return self.user_count() == 0

    def _clean_user(self, data, require_password=True):
        username = str(data.get("username", "")).strip()
        if not USERNAME_RE.match(username):
            raise ValidationError(
                "Username must be 3-32 characters: letters, numbers, dot, dash or underscore")
        display_name = str(data.get("display_name", "") or username).strip()[:60]
        role = data.get("role", "viewer")
        if role not in ROLES:
            raise ValidationError(f"Role must be one of: {', '.join(ROLES)}")
        password = data.get("password")
        if require_password or password:
            check_password_rules(password, username)
        return username, display_name, role, password

    def create_user(self, data) -> dict:
        username, display_name, role, password = self._clean_user(data)
        try:
            with self.db.connect() as conn:
                cur = conn.execute(
                    "INSERT INTO users (username, display_name, password_hash, role)"
                    " VALUES (?, ?, ?, ?)", (username, display_name, hash_password(password), role))
                new_id = cur.lastrowid
        except sqlite3.IntegrityError:
            raise ValidationError("That username is already taken") from None
        return self.get_user(new_id)

    def setup_first_admin(self, data) -> dict:
        """Create the very first account, as an admin. Only works on an empty app."""
        with self._setup_lock:
            if not self.needs_setup():
                raise Forbidden("Setup is already done. Sign in instead.")
            return self.create_user({**data, "role": "admin"})

    def get_user(self, user_id) -> dict:
        with self.db.connect() as conn:
            row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        if row is None:
            raise NotFound(f"User {user_id} not found")
        return public_user(row)

    def list_users(self) -> list:
        with self.db.connect() as conn:
            rows = conn.execute("SELECT * FROM users ORDER BY username").fetchall()
        return [public_user(r) for r in rows]

    def _active_admins(self, conn) -> int:
        return conn.execute(
            "SELECT COUNT(*) FROM users WHERE role = 'admin' AND active = 1").fetchone()[0]

    def update_user(self, user_id, data, actor) -> dict:
        target = self.get_user(user_id)
        role = data.get("role", target["role"])
        active = bool(data.get("active", target["active"]))
        display_name = str(data.get("display_name", target["display_name"]) or "").strip()[:60]
        if role not in ROLES:
            raise ValidationError(f"Role must be one of: {', '.join(ROLES)}")
        if not display_name:
            raise ValidationError("Display name is required")
        if user_id == actor["id"] and (role != target["role"] or not active):
            raise ValidationError("You can't change your own role or deactivate yourself")
        password = data.get("password")
        if password:
            check_password_rules(password, target["username"])

        with self.db.connect() as conn:
            loses_admin = target["role"] == "admin" and target["active"] and (
                role != "admin" or not active)
            if loses_admin and self._active_admins(conn) <= 1:
                raise ValidationError("There must always be at least one active admin")
            conn.execute("UPDATE users SET role = ?, active = ?, display_name = ? WHERE id = ?",
                         (role, int(active), display_name, user_id))
            if password:
                conn.execute("UPDATE users SET password_hash = ? WHERE id = ?",
                             (hash_password(password), user_id))
            if password or not active or role != target["role"]:
                # Sign them out everywhere, so the change takes effect immediately.
                conn.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
        return self.get_user(user_id)

    def delete_user(self, user_id, actor):
        target = self.get_user(user_id)
        if user_id == actor["id"]:
            raise ValidationError("You can't delete your own account")
        with self.db.connect() as conn:
            if target["role"] == "admin" and target["active"] and self._active_admins(conn) <= 1:
                raise ValidationError("There must always be at least one active admin")
            conn.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
            conn.execute("DELETE FROM bdai_scripts WHERE user_id = ?", (user_id,))
            conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
        return target

    def change_password(self, user, current_password, new_password, keep_token):
        with self.db.connect() as conn:
            row = conn.execute("SELECT password_hash FROM users WHERE id = ?",
                               (user["id"],)).fetchone()
        if not row or not verify_password(str(current_password or ""), row["password_hash"]):
            raise ValidationError("Your current password is not correct")
        check_password_rules(new_password, user["username"])
        if new_password == current_password:
            raise ValidationError("The new password must be different")
        with self.db.connect() as conn:
            conn.execute("UPDATE users SET password_hash = ? WHERE id = ?",
                         (hash_password(new_password), user["id"]))
        self.logout_others(user, keep_token)

    # ---------------------------------------------------------------- sessions

    def login(self, username, password, ip):
        username = str(username or "").strip()
        password = str(password or "")
        if not username or not password:
            raise AuthError("Enter your username and password")
        self.throttle.check(username, ip)
        with self.db.connect() as conn:
            row = conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
        ok = verify_password(password, row["password_hash"] if row else _DUMMY_HASH)
        if not row or not ok or not row["active"]:
            self.throttle.fail(username, ip)
            self.log(None, username[:32], "Failed sign-in", f"from {ip}")
            raise AuthError("Wrong username or password")
        self.throttle.succeed(username)
        token = secrets.token_urlsafe(32)
        csrf = secrets.token_urlsafe(32)
        now = int(time.time())
        with self.db.connect() as conn:
            conn.execute("INSERT INTO sessions VALUES (?, ?, ?, ?, ?)",
                         (_token_hash(token), row["id"], csrf, now, now))
            conn.execute("UPDATE users SET last_login = CURRENT_TIMESTAMP WHERE id = ?", (row["id"],))
            # Tidy up sessions that have expired, for everyone.
            conn.execute("DELETE FROM sessions WHERE last_seen < ? OR created_at < ?",
                         (now - SESSION_IDLE_SECONDS, now - SESSION_MAX_SECONDS))
        user = self.get_user(row["id"])
        self.log(user, None, "Signed in", f"from {ip}")
        return token, csrf, user

    def session(self, token):
        """Return (user, csrf_token) for a valid session token, else None."""
        if not token:
            return None
        now = int(time.time())
        key = _token_hash(token)
        with self.db.connect() as conn:
            row = conn.execute(
                "SELECT s.created_at AS started, s.last_seen, s.csrf_token, u.*"
                " FROM sessions s JOIN users u ON u.id = s.user_id WHERE s.token_hash = ?",
                (key,)).fetchone()
            if row is None:
                return None
            expired = (now - row["last_seen"] > SESSION_IDLE_SECONDS
                       or now - row["started"] > SESSION_MAX_SECONDS)
            if expired or not row["active"]:
                conn.execute("DELETE FROM sessions WHERE token_hash = ?", (key,))
                return None
            if now - row["last_seen"] > 60:  # don't write on every single request
                conn.execute("UPDATE sessions SET last_seen = ? WHERE token_hash = ?", (now, key))
        return public_user(row), row["csrf_token"]

    def logout(self, token):
        with self.db.connect() as conn:
            conn.execute("DELETE FROM sessions WHERE token_hash = ?", (_token_hash(token or ""),))

    def logout_others(self, user, keep_token) -> int:
        with self.db.connect() as conn:
            cur = conn.execute("DELETE FROM sessions WHERE user_id = ? AND token_hash != ?",
                               (user["id"], _token_hash(keep_token or "")))
        return cur.rowcount

    def session_count(self, user) -> int:
        with self.db.connect() as conn:
            return conn.execute("SELECT COUNT(*) FROM sessions WHERE user_id = ?",
                                (user["id"],)).fetchone()[0]

    # ---------------------------------------------------------------- activity log

    def log(self, user, username, action, details=""):
        """Record who did what. Pass a user dict, or None plus a username."""
        with self.db.connect() as conn:
            conn.execute("INSERT INTO activity (user_id, username, action, details) VALUES (?, ?, ?, ?)",
                         (user["id"] if user else None,
                          user["username"] if user else (username or "unknown"),
                          action, str(details)[:300]))

    def activity(self, limit=50, user_id=None, include_security=True) -> list:
        limit = max(1, min(int(limit), 500))
        where, params = [], []
        if user_id is not None:
            where.append("user_id = ?")
            params.append(user_id)
        if not include_security:
            where.append("action NOT IN ('Signed in', 'Signed out', 'Failed sign-in')")
        sql = "SELECT * FROM activity"
        if where:
            sql += " WHERE " + " AND ".join(where)
        with self.db.connect() as conn:
            rows = conn.execute(sql + " ORDER BY id DESC LIMIT ?", params + [limit]).fetchall()
        return [dict(r) for r in rows]
