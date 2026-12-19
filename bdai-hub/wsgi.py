"""
wsgi.py -- Entry point for WSGI hosts such as PythonAnywhere.

The host imports this file and calls `application` for every request (see
bdai/web/wsgi.py for how that works).  Settings come from environment
variables, exactly as with server.py:

    BDAI_ADMIN_USER, BDAI_ADMIN_PASSWORD   owner admin account (recreated on start)
    BDAI_ALLOW_REGISTRATION=0              close sign-ups
    BDAI_ACCESS_KEY / BDAI_ADMIN_KEY       keys needed to log in
    BDAI_SECURE_COOKIES=1                  HTTPS-only cookies (use with Force HTTPS)
    BDAI_TRUST_X_REAL_IP=1                 behind PythonAnywhere's proxy only
    BDAI_DB                                database file (default: data/bdai.sqlite3 here)

On PythonAnywhere you set them in YOUR WSGI configuration file (Web tab),
which is private to your account -- never commit real values to this repo.
"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from bdai.api import create_app  # noqa: E402
from bdai.web.wsgi import make_wsgi_app  # noqa: E402
from server import access_settings  # noqa: E402


def build():
    try:
        settings = access_settings()
        app, _ = create_app(os.environ.get("BDAI_DB") or os.path.join(HERE, "data", "bdai.sqlite3"),
                            quiet=True, secure_cookies=os.environ.get("BDAI_SECURE_COOKIES") == "1",
                            **settings)
    except (SystemExit, ValueError) as exc:
        # Shown in the host's error log, e.g. "BDAI_ADMIN_PASSWORD needs ..."
        raise RuntimeError(f"BDAI Hub settings problem: {exc}") from None
    return make_wsgi_app(app, trust_x_real_ip=os.environ.get("BDAI_TRUST_X_REAL_IP") == "1")


application = build()
