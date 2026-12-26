"""
bdai.api -- Wires the database, security and every feature into one App.

`create_app()` is an "application factory" (a Flask best practice): instead
of a global app object, a function builds a fresh, fully configured app.
Tests call it with an in-memory database; the real server calls it with a
file on disk.  Same code, different configuration.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field

from ..web import App
from ..web.db import Database
from ..web.security import (RateLimiter, SessionStore, auth_middleware,
                            csrf_middleware, logging_middleware,
                            security_headers_middleware)
from . import (auth_api, brain_api, data_api, dsl_api, ml_api, play_api,
               productivity_api, system_api)

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


@dataclass
class Context:
    """Shared services handed to every API module (simple dependency injection)."""

    db: Database
    sessions: SessionStore
    login_limiter: RateLimiter = field(default_factory=lambda: RateLimiter(5, 300))
    register_limiter: RateLimiter = field(default_factory=lambda: RateLimiter(10, 3600))
    # Wrong passwords when confirming an admin action (make admin, demote, delete).
    confirm_limiter: RateLimiter = field(default_factory=lambda: RateLimiter(5, 300))
    owner_username: str | None = None  # BDAI_ADMIN_USER: the founder, if set
    lessons_dir: str = os.path.join(ROOT, "lessons")
    static_dir: str = os.path.join(ROOT, "static")
    secure_cookies: bool = False
    dsl_timeout: float = 5.0
    # requests.get(...) in BDAI Script: BDAI_DSL_WEB=0 turns web requests off.
    dsl_web: bool = field(default_factory=lambda: os.environ.get("BDAI_DSL_WEB", "1") != "0")
    # Access control (all optional; see "Locking the Hub" in README.md).
    allow_registration: bool = True
    access_key: str | None = None      # normal users need it to register and log in
    admin_key: str | None = None       # admin accounts need it to log in
    demo_enabled: bool = False


def create_app(db_path: str = "data/bdai.sqlite3", log=print, secure_cookies: bool = False,
               quiet: bool = False, *, owner: tuple[str, str] | None = None,
               allow_registration: bool = True, access_key: str | None = None,
               admin_key: str | None = None, demo_enabled: bool = False) -> tuple[App, Context]:
    db = Database(db_path)
    ctx = Context(db=db, sessions=SessionStore(db), secure_cookies=secure_cookies,
                  allow_registration=allow_registration,
                  access_key=(access_key or "").strip() or None,
                  admin_key=(admin_key or "").strip() or None,
                  demo_enabled=demo_enabled)
    ctx.sessions.purge_expired()
    if owner:
        auth_api.ensure_owner(db, *owner)
        ctx.owner_username = owner[0]

    app = App("bdai-hub")
    # Middleware order = onion layers, outermost first.
    if not quiet:
        app.use(logging_middleware(log))
    app.use(security_headers_middleware)
    app.use(csrf_middleware)
    app.use(auth_middleware(ctx.sessions))

    for module in (auth_api, system_api, ml_api, dsl_api, data_api, brain_api, play_api,
                   productivity_api):
        module.register(app, ctx)

    app.static("/static", ctx.static_dir)
    app.spa(os.path.join(ctx.static_dir, "index.html"))
    return app, ctx
