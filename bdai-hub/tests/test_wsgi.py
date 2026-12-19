"""
tests/test_wsgi.py -- The WSGI adapter (used by PythonAnywhere).

Runs the Hub under the standard library's own WSGI server (wsgiref) and
reuses the cookie-keeping Client from test_server.py.
"""

import io
import json
import threading
import unittest
from wsgiref.simple_server import WSGIRequestHandler, make_server
from wsgiref.util import setup_testing_defaults

from bdai.api import create_app
from bdai.web.wsgi import make_wsgi_app
from tests.test_server import Client


class QuietHandler(WSGIRequestHandler):
    def log_message(self, *args):
        pass


class WSGITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app, cls.ctx = create_app(":memory:", quiet=True, owner=("boss", "owner-pass-123"),
                                  access_key="wsgi-test-user-key")
        application = make_wsgi_app(cls.app)
        cls.application = staticmethod(application)        # keep it a plain function on the class
        cls.httpd = make_server("127.0.0.1", 0, application, handler_class=QuietHandler)
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.httpd.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()

    def test_login_and_use_the_api(self):
        c = Client(self.base)
        self.assertEqual(c.get("/api/system/health")[0], 200)
        self.assertEqual(c.get("/api/notes")[0], 401)
        status, headers, body = c.post("/api/auth/login", {"username": "boss", "password": "owner-pass-123",
                                                           "access_key": "wsgi-test-user-key"})
        self.assertEqual((status, body["user"]["role"]), (200, "admin"))
        self.assertIn("HttpOnly", headers["Set-Cookie"])
        self.assertEqual(c.post("/api/notes", {"title": "from wsgi"})[0], 201)
        self.assertEqual(c.get("/api/notes")[2]["notes"][0]["title"], "from wsgi")

    def test_static_spa_and_headers(self):
        c = Client(self.base)
        status, headers, _ = c.get("/static/js/main.js")
        self.assertEqual(status, 200)
        self.assertEqual(headers["X-Frame-Options"], "DENY")
        self.assertIn("<!DOCTYPE html>", c.get("/learn/anything")[2])

    def test_path_traversal_including_double_encoding(self):
        c = Client(self.base)
        for path in ("/static/../server.py", "/static/%2e%2e/server.py", "/static/%252e%252e/server.py"):
            with self.subTest(path=path):
                status, _, body = c.get(path)
                self.assertIn(status, (403, 404))
                self.assertNotIn("argparse", str(body))

    def call(self, **environ):
        env = {"REQUEST_METHOD": "GET", "PATH_INFO": "/api/system/health"}
        env.update(environ)
        setup_testing_defaults(env)
        seen = {}
        body = b"".join(self.application(env, lambda status, headers: seen.update(status=status,
                                                                                   headers=headers)))
        return seen["status"], dict(seen["headers"]), body

    def test_head_has_no_body(self):
        status, headers, body = self.call(REQUEST_METHOD="HEAD")
        self.assertEqual((status, body), ("200 OK", b""))
        self.assertNotEqual(headers["Content-Length"], "0")

    def test_huge_body_refused(self):
        status, _, _ = self.call(REQUEST_METHOD="POST", PATH_INFO="/api/notes",
                                 CONTENT_LENGTH=str(50 * 1024 * 1024), **{"wsgi.input": io.BytesIO(b"")})
        self.assertTrue(status.startswith("413 "), status)   # the wording differs between Python versions

    def test_raw_request_uri_is_preferred(self):
        status, _, _ = self.call(PATH_INFO="/ignored", REQUEST_URI="/api/system/health?x=1")
        self.assertEqual(status, "200 OK")

    def test_x_real_ip_only_when_trusted(self):
        def failed_login_ip(application):
            data = json.dumps({"username": "boss", "password": "wrong-pass-1", "access_key": "x"}).encode()
            env = {"REQUEST_METHOD": "POST", "PATH_INFO": "/api/auth/login", "CONTENT_TYPE": "application/json",
                   "CONTENT_LENGTH": str(len(data)), "REMOTE_ADDR": "10.0.0.1",
                   "HTTP_X_REAL_IP": "203.0.113.9", "wsgi.input": io.BytesIO(data)}
            setup_testing_defaults(env)
            application(env, lambda *a: None)
            row = self.ctx.db.one("SELECT detail FROM activity WHERE detail LIKE 'Failed login%' "
                                  "ORDER BY id DESC LIMIT 1")
            return row["detail"].rsplit(" ", 1)[-1]

        self.assertEqual(failed_login_ip(self.application), "10.0.0.1")
        self.assertEqual(failed_login_ip(make_wsgi_app(self.app, trust_x_real_ip=True)), "203.0.113.9")

if __name__ == "__main__":
    unittest.main()
