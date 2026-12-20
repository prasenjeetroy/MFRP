#!/usr/bin/env python3
"""
BDAI Hub server -- start here!

    python3 server.py                 # http://127.0.0.1:8000
    python3 server.py --port 9000
    python3 server.py --demo          # also creates user demo / demo12345
    python3 server.py --host 0.0.0.0  # reachable from other devices on your network

No pip install needed: everything uses Python's standard library (3.10+).
"""

from __future__ import annotations

import argparse
import os
import signal
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from bdai import __version__  # noqa: E402
from bdai.api import create_app  # noqa: E402
from bdai.web import serve  # noqa: E402
from bdai.web.backup import BackupError, GitHubBackup, backup_settings  # noqa: E402
from bdai.web.security import hash_password  # noqa: E402

BANNER = r"""
  ____  ____    _    ___   _   _       _
 | __ )|  _ \  / \  |_ _| | | | |_   _| |__
 |  _ \| | | |/ _ \  | |  | |_| | | | | '_ \
 | |_) | |_| / ___ \ | |  |  _  | |_| | |_) |
 |____/|____/_/   \_\___| |_| |_|\__,_|_.__/   v{version}
   Big Data + AI  |  BDAI Script DSL  |  14 apps
"""


def parse_args(argv=None):
    p = argparse.ArgumentParser(description="Run the BDAI Hub learning server.")
    p.add_argument("--host", default=os.environ.get("BDAI_HOST", "127.0.0.1"))
    # Cloud hosts such as Render tell the app which port to use in $PORT.
    p.add_argument("--port", type=int,
                   default=int(os.environ.get("BDAI_PORT") or os.environ.get("PORT") or 8000))
    p.add_argument("--db", default=os.environ.get("BDAI_DB", os.path.join(HERE, "data", "bdai.sqlite3")))
    p.add_argument("--demo", action="store_true", help="create a demo account (demo / demo12345)")
    p.add_argument("--quiet", action="store_true", help="don't log every request")
    p.add_argument("--secure-cookies", action="store_true",
                   default=os.environ.get("BDAI_SECURE_COOKIES") == "1",
                   help="mark cookies Secure (use when serving over HTTPS)")
    return p.parse_args(argv)


def ensure_demo_user(db):
    if db.one("SELECT id FROM users WHERE username = 'demo'"):
        return
    now = time.time()
    role = "admin" if db.scalar("SELECT COUNT(*) FROM users") == 0 else "user"
    uid = db.execute("INSERT INTO users (username, display_name, password_hash, role, created_at) "
                     "VALUES (?, ?, ?, ?, ?)",
                     ("demo", "Demo Learner", hash_password("demo12345"), role, now))
    db.execute("INSERT INTO notes (user_id, title, body, pinned, tags, created_at, updated_at) "
               "VALUES (?, ?, ?, 1, 'welcome', ?, ?)",
               (uid, "Welcome to BDAI Hub",
                "# Start here\n\n1. Open **Academy** and read lesson 1.\n"
                "2. Train your first model in **ML Lab**.\n"
                "3. Write a pipeline in **DSL Studio**.\n", now, now))
    for title, prio in [("Read lesson 1: Architecture tour", 1),
                        ("Train a decision tree on Iris", 2),
                        ("Beat 95% accuracy on the spiral dataset", 3)]:
        db.execute("INSERT INTO tasks (user_id, title, status, priority, created_at, updated_at) "
                   "VALUES (?, ?, 'todo', ?, ?, ?)", (uid, title, prio, now, now))
    print("  Demo account created:  demo / demo12345")


def access_settings(env=os.environ) -> dict:
    """Read the optional lock settings from environment variables.

    They are environment variables (not command-line flags) because they are
    secrets: hosts like Render keep environment values hidden, while the
    start command is visible to anyone who can see the service settings.
    """
    user = env.get("BDAI_ADMIN_USER", "").strip()
    password = env.get("BDAI_ADMIN_PASSWORD", "")
    if bool(user) != bool(password):
        raise SystemExit("Set both BDAI_ADMIN_USER and BDAI_ADMIN_PASSWORD, or neither.")
    keys = {name: env.get(name, "").strip() or None for name in ("BDAI_ACCESS_KEY", "BDAI_ADMIN_KEY")}
    for name, value in keys.items():
        if value and len(value) < 12:
            print(f"  WARNING: {name} is only {len(value)} characters; long keys are much harder to guess.")
    return {
        "owner": (user, password) if user else None,
        "allow_registration": env.get("BDAI_ALLOW_REGISTRATION", "1").strip().lower() not in ("0", "false", "no", "off"),
        "access_key": keys["BDAI_ACCESS_KEY"],
        "admin_key": keys["BDAI_ADMIN_KEY"],
    }


def _stop_on_sigterm(signum, frame):
    # Cloud hosts stop apps with SIGTERM.  Turning it into KeyboardInterrupt
    # lets serve() shut down cleanly, so the last backup still runs.
    raise KeyboardInterrupt


def main(argv=None):
    args = parse_args(argv)
    settings = access_settings()
    backup_cfg = backup_settings()
    print(BANNER.format(version=__version__))
    backup, backup_note = None, "off"
    if backup_cfg:
        # Restore BEFORE the database is opened, so the app starts with the saved data.
        backup = GitHubBackup(backup_cfg["repo"], backup_cfg["token"], backup_cfg["path"])
        try:
            backup_note = f"{backup_cfg['repo']} -- {backup.restore(args.db)}"
        except BackupError as exc:
            # Stop rather than start empty: an empty database would overwrite the good backup.
            raise SystemExit(f"  ERROR: backup: {exc}") from None
    try:
        app, ctx = create_app(args.db, secure_cookies=args.secure_cookies, quiet=args.quiet,
                              demo_enabled=args.demo, **settings)
    except ValueError as exc:                 # e.g. a weak BDAI_ADMIN_PASSWORD
        raise SystemExit(f"  ERROR: {exc}") from None
    if args.demo:
        ensure_demo_user(ctx.db)
    if backup:
        backup.start(ctx.db)
    url = (os.environ.get("RENDER_EXTERNAL_URL")        # Render's public address, if any
           or f"http://{'localhost' if args.host in ('127.0.0.1', '0.0.0.0') else args.host}:{args.port}")

    def ready(httpd):
        print(f"  Database : {args.db}")
        print(f"  Routes   : {len(app.routes)} API endpoints")
        # Describe the lock settings WITHOUT printing any secret value.
        if settings["owner"]:
            print(f"  Owner    : {settings['owner'][0]} (admin, from BDAI_ADMIN_USER)")
        signups = ("closed" if not ctx.allow_registration
                   else "need the access key" if ctx.access_key else "open")
        print(f"  Sign-ups : {signups}")
        login = [who for who, k in (("users", ctx.access_key), ("admins", ctx.admin_key)) if k]
        print(f"  Login key: {'required for ' + ' and '.join(login) if login else 'not required'}")
        print(f"  Backup   : {backup_note}")
        print(f"  Open     : {url}")
        print("  Stop     : Ctrl+C\n")

    signal.signal(signal.SIGTERM, _stop_on_sigterm)
    try:
        serve(app, args.host, args.port, ready)
    finally:
        if backup:
            backup.stop()             # one last upload before the host stops us


if __name__ == "__main__":
    main()
