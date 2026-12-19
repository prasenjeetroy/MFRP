"""
bdai.web.wsgi -- Run our App under any WSGI server (PythonAnywhere, gunicorn...).

WSGI (PEP 3333) is Python's standard contract between web servers and web
apps.  The server calls ONE function for every request:

    def application(environ, start_response):
        # environ: a dict describing the request (method, path, headers...)
        start_response("200 OK", [("Content-Type", "text/plain")])
        return [b"Hello"]                       # an iterable of bytes

Flask and Django apps are exactly such a function.  Our framework has its
own HTTP server (see make_handler in framework.py), so this module is the
translator: environ -> Request, App.handle(), Response -> WSGI.
"""

from __future__ import annotations

from email.message import Message
from http import HTTPStatus
from urllib.parse import quote

from .framework import MAX_BODY_BYTES, App, Request, json_response


def _headers(environ) -> Message:
    """Rebuild the request headers. Message.get() is case-insensitive, like http.server's."""
    msg = Message()
    for key, value in environ.items():
        if key.startswith("HTTP_"):
            msg[key[5:].replace("_", "-").title()] = value
    for key, name in (("CONTENT_TYPE", "Content-Type"), ("CONTENT_LENGTH", "Content-Length")):
        if environ.get(key):
            msg[name] = environ[key]
    return msg


def _target(environ) -> str:
    """The raw request target ("/path?query").

    WSGI servers hand us PATH_INFO already %-decoded, and Request decodes the
    path itself, so we re-encode it to avoid decoding twice (which would turn
    "%252e" into "." and confuse the path-traversal check).
    """
    raw = environ.get("REQUEST_URI") or environ.get("RAW_URI")
    if raw:
        return raw
    path = environ.get("SCRIPT_NAME", "") + environ.get("PATH_INFO", "")
    target = quote(path.encode("latin-1"), safe="/:@!$&'()*+,;=-._~")
    if environ.get("QUERY_STRING"):
        target += "?" + environ["QUERY_STRING"]
    return target or "/"


def make_wsgi_app(app: App, trust_x_real_ip: bool = False):
    """Wrap `app` as a WSGI callable.

    trust_x_real_ip: behind a proxy (PythonAnywhere, nginx) every request
    comes from the proxy's address, so rate limits would lump all visitors
    together.  Such proxies put the visitor's address in X-Real-IP.  Only turn
    this on BEHIND such a proxy: without one, anybody can send a fake
    X-Real-IP header and dodge the per-IP rate limits.
    """
    def application(environ, start_response):
        headers = _headers(environ)
        client_ip = environ.get("REMOTE_ADDR", "")
        if trust_x_real_ip and environ.get("HTTP_X_REAL_IP"):
            client_ip = environ["HTTP_X_REAL_IP"].strip()
        try:
            length = int(environ.get("CONTENT_LENGTH") or 0)
        except ValueError:
            length = 0
        if length > MAX_BODY_BYTES:
            resp = json_response({"error": "Request body too large"}, 413)
        else:
            body = environ["wsgi.input"].read(length) if length > 0 else b""
            request = Request(environ.get("REQUEST_METHOD", "GET"), _target(environ),
                              headers, body, client_ip)
            resp = app.handle(request)

        out = [(k, v) for k, v in resp.headers.items()]
        out += [("Set-Cookie", cookie) for cookie in resp.cookies]
        out.append(("Content-Length", str(len(resp.body))))
        try:
            phrase = HTTPStatus(resp.status).phrase
        except ValueError:
            phrase = "Unknown"
        start_response(f"{resp.status} {phrase}", out)
        return [b""] if environ.get("REQUEST_METHOD") == "HEAD" else [resp.body]

    return application
