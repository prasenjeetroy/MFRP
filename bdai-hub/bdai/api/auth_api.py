"""
bdai.api.auth_api -- Register, log in, log out, change password.

Read bdai/web/security.py first: it explains WHY each step is done.
This file is the HTTP glue around those building blocks.
"""

from __future__ import annotations

import time

from ..web import HTTPError, json_response
from ..web.security import (SESSION_COOKIE, SESSION_TTL, hash_password,
                            password_problems, validate_username, verify_password)

# A real hash of a random password: verifying against it when the username
# does not exist makes "unknown user" take as long as "wrong password", so
# attackers can't discover valid usernames by timing the response.
_DUMMY_HASH = hash_password("dummy-password-for-timing", iterations=240_000)


def public_user(row: dict) -> dict:
    return {"id": row["id"], "username": row["username"], "display_name": row["display_name"],
            "role": row["role"], "created_at": row["created_at"],
            "last_login": row.get("last_login")}


def register(app, ctx):
    db, sessions = ctx.db, ctx.sessions

    def start_session(req, user_row, status=200):
        token = sessions.create(user_row["id"], req.headers.get("User-Agent", ""), req.client_ip)
        resp = json_response({"user": public_user(user_row)}, status)
        resp.set_cookie(SESSION_COOKIE, token, max_age=SESSION_TTL, secure=ctx.secure_cookies)
        return resp

    @app.post("/api/auth/register", summary="Create an account (the first account becomes admin)")
    def register_user(req):
        if wait := ctx.register_limiter.blocked(req.client_ip):
            raise HTTPError(429, f"Too many sign-ups from your network. Try again in {wait:.0f}s")
        data = req.json_object()
        username = str(data.get("username", "")).strip()
        password = str(data.get("password", ""))
        display = str(data.get("display_name") or username).strip()[:60] or username
        if err := validate_username(username):
            raise HTTPError(400, err, {"field": "username"})
        if problems := password_problems(password):
            raise HTTPError(400, "Password needs " + ", ".join(problems), {"field": "password"})
        if db.one("SELECT id FROM users WHERE username = ?", (username,)):
            raise HTTPError(409, "That username is taken", {"field": "username"})
        ctx.register_limiter.hit(req.client_ip)
        role = "admin" if db.scalar("SELECT COUNT(*) FROM users") == 0 else "user"
        now = time.time()
        user_id = db.execute(
            "INSERT INTO users (username, display_name, password_hash, role, created_at, last_login)"
            " VALUES (?, ?, ?, ?, ?, ?)", (username, display, hash_password(password), role, now, now))
        db.log(user_id, "auth", "Account created" + (" (admin)" if role == "admin" else ""))
        user = db.one("SELECT * FROM users WHERE id = ?", (user_id,))
        return start_session(req, user, 201)

    @app.post("/api/auth/login", summary="Log in with username + password; sets a session cookie")
    def login(req):
        data = req.json_object()
        username = str(data.get("username", "")).strip()
        password = str(data.get("password", ""))
        key = f"{req.client_ip}:{username.lower()}"
        if wait := ctx.login_limiter.blocked(key):
            raise HTTPError(429, f"Too many failed attempts. Try again in {wait:.0f} seconds.")
        user = db.one("SELECT * FROM users WHERE username = ?", (username,))
        ok = verify_password(password, user["password_hash"] if user else _DUMMY_HASH)
        if not (user and ok):
            ctx.login_limiter.hit(key)
            if user:
                db.log(user["id"], "security", f"Failed login from {req.client_ip}")
            raise HTTPError(401, "Invalid username or password")   # never say which one!
        ctx.login_limiter.reset(key)
        db.execute("UPDATE users SET last_login = ? WHERE id = ?", (time.time(), user["id"]))
        db.log(user["id"], "auth", f"Logged in from {req.client_ip}")
        return start_session(req, user)

    @app.post("/api/auth/logout", summary="End the current session")
    def logout(req):
        token = req.cookies.get(SESSION_COOKIE)
        if token:
            sessions.destroy(token)
        resp = json_response({"ok": True})
        resp.delete_cookie(SESSION_COOKIE)
        return resp

    @app.get("/api/auth/me", summary="Who am I? Returns the logged-in user or null")
    def me(req):
        return {"user": public_user(req.user) if req.user else None}

    @app.put("/api/auth/profile", auth=True, summary="Update your display name")
    def update_profile(req):
        display = str(req.json_object().get("display_name", "")).strip()[:60]
        if not display:
            raise HTTPError(400, "Display name cannot be empty")
        db.execute("UPDATE users SET display_name = ? WHERE id = ?", (display, req.user["id"]))
        return {"user": public_user(db.one("SELECT * FROM users WHERE id = ?", (req.user["id"],)))}

    @app.post("/api/auth/password", auth=True,
              summary="Change password (signs out your other sessions)")
    def change_password(req):
        data = req.json_object()
        row = db.one("SELECT password_hash FROM users WHERE id = ?", (req.user["id"],))
        if not verify_password(str(data.get("current", "")), row["password_hash"]):
            raise HTTPError(400, "Current password is incorrect", {"field": "current"})
        new = str(data.get("new", ""))
        if problems := password_problems(new):
            raise HTTPError(400, "New password needs " + ", ".join(problems), {"field": "new"})
        db.execute("UPDATE users SET password_hash = ? WHERE id = ?",
                   (hash_password(new), req.user["id"]))
        sessions.destroy_all_for(req.user["id"], except_token=req.state.get("session_token"))
        db.log(req.user["id"], "security", "Password changed")
        return {"ok": True}

    @app.get("/api/auth/sessions", auth=True, summary="List your active sessions (devices)")
    def list_sessions(req):
        from ..web.security import _token_hash
        current = _token_hash(req.state["session_token"])
        rows = db.query("SELECT token_hash, created_at, expires_at, user_agent, ip FROM sessions "
                        "WHERE user_id = ? ORDER BY created_at DESC", (req.user["id"],))
        return {"sessions": [{"id": r["token_hash"][:12], "created_at": r["created_at"],
                              "expires_at": r["expires_at"], "user_agent": r["user_agent"],
                              "ip": r["ip"], "current": r["token_hash"] == current}
                             for r in rows]}

    @app.post("/api/auth/logout-all", auth=True, summary="Sign out every other device")
    def logout_all(req):
        sessions.destroy_all_for(req.user["id"], except_token=req.state.get("session_token"))
        db.log(req.user["id"], "security", "Signed out all other sessions")
        return {"ok": True}
