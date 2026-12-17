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
from . import (auth_api, data_api, dsl_api, ml_api, productivity_api,
               system_api)

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


@dataclass
class Context:
    """Shared services handed to every API module (simple dependency injection)."""

    db: Database
    sessions: SessionStore
    login_limiter: RateLimiter = field(default_factory=lambda: RateLimiter(5, 300))
    register_limiter: RateLimiter = field(default_factory=lambda: RateLimiter(10, 3600))
    lessons_dir: str = os.path.join(ROOT, "lessons")
    static_dir: str = os.path.join(ROOT, "static")
    secure_cookies: bool = False
    dsl_timeout: float = 5.0


def create_app(db_path: str = "data/bdai.sqlite3", log=print, secure_cookies: bool = False,
               quiet: bool = False) -> tuple[App, Context]:
    db = Database(db_path)
    ctx = Context(db=db, sessions=SessionStore(db), secure_cookies=secure_cookies)
    ctx.sessions.purge_expired()

    app = App("bdai-hub")
    # Middleware order = onion layers, outermost first.
    if not quiet:
        app.use(logging_middleware(log))
    app.use(security_headers_middleware)
    app.use(csrf_middleware)
    app.use(auth_middleware(ctx.sessions))

    for module in (auth_api, system_api, ml_api, dsl_api, data_api, productivity_api):
        module.register(app, ctx)

    app.static("/static", ctx.static_dir)
    app.spa(os.path.join(ctx.static_dir, "index.html"))
    return app, ctx
