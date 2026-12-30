"""
tests/test_server.py -- End-to-end tests over real HTTP.

A real ThreadingHTTPServer is started on a free port with an in-memory
database, and the tests talk to it with urllib, exactly as a browser would
(including cookies).  This catches bugs that unit tests miss: middleware
order, headers, status codes, JSON encoding.
"""

import json
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.cookiejar import CookieJar

from bdai.api import create_app
from bdai.web.framework import serve
from bdai.web.security import RateLimiter, hash_password, password_problems, verify_password


class Client:
    """A tiny browser: keeps cookies, sends JSON, returns (status, headers, body)."""

    def __init__(self, base):
        self.base = base
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(CookieJar()))

    def request(self, method, path, body=None, headers=None, raw=None):
        h = {"X-Requested-With": "fetch", **(headers or {})}
        data = raw
        if body is not None:
            data = json.dumps(body).encode()
            h.setdefault("Content-Type", "application/json")
        req = urllib.request.Request(self.base + path, data=data, method=method, headers=h)
        try:
            with self.opener.open(req, timeout=30) as resp:
                status, hdrs, payload = resp.status, resp.headers, resp.read()
        except urllib.error.HTTPError as exc:
            status, hdrs, payload = exc.code, exc.headers, exc.read()
        ctype = hdrs.get("Content-Type", "")
        parsed = json.loads(payload) if "json" in ctype and payload else payload.decode("utf-8", "replace")
        return status, hdrs, parsed

    def get(self, path, **kw):
        return self.request("GET", path, **kw)

    def post(self, path, body=None, **kw):
        return self.request("POST", path, body if body is not None else {}, **kw)

    def put(self, path, body, **kw):
        return self.request("PUT", path, body, **kw)

    def delete(self, path, **kw):
        return self.request("DELETE", path, **kw)


class ServerTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app, cls.ctx = create_app(":memory:", quiet=True)
        ready = threading.Event()
        holder = {}

        def on_ready(httpd):
            holder["httpd"] = httpd
            ready.set()

        threading.Thread(target=serve, args=(cls.app, "127.0.0.1", 0, on_ready), daemon=True).start()
        ready.wait(10)
        cls.httpd = holder["httpd"]
        cls.base = f"http://127.0.0.1:{cls.httpd.server_address[1]}"
        # One shared admin account (the first account becomes admin).
        cls.admin = Client(cls.base)
        status, _, body = cls.admin.post("/api/auth/register",
                                         {"username": "ada", "password": "lovelace1815"})
        assert status == 201 and body["user"]["role"] == "admin", body

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()

    def new_user(self, name):
        c = Client(self.base)
        status, _, body = c.post("/api/auth/register", {"username": name, "password": "secret1234"})
        self.assertEqual(status, 201, body)
        self.assertEqual(body["user"]["role"], "user")
        return c


class AuthTests(ServerTestCase):
    def test_health_is_public(self):
        status, _, body = Client(self.base).get("/api/system/health")
        self.assertEqual((status, body["status"]), (200, "ok"))

    def test_protected_routes_need_login(self):
        anon = Client(self.base)
        for path in ("/api/notes", "/api/dashboard", "/api/ml/models"):
            with self.subTest(path=path):
                self.assertEqual(anon.get(path)[0], 401)

    def test_me(self):
        self.assertEqual(Client(self.base).get("/api/auth/me")[2]["user"], None)
        self.assertEqual(self.admin.get("/api/auth/me")[2]["user"]["username"], "ada")

    def test_register_validation(self):
        c = Client(self.base)
        self.assertEqual(c.post("/api/auth/register", {"username": "x", "password": "secret1234"})[0], 400)
        self.assertEqual(c.post("/api/auth/register", {"username": "weakling", "password": "short"})[0], 400)
        self.assertEqual(c.post("/api/auth/register", {"username": "ada", "password": "another123"})[0], 409)

    def test_session_cookie_flags(self):
        c = Client(self.base)
        _, headers, _ = c.post("/api/auth/register", {"username": "cookie_monster", "password": "secret1234"})
        cookie = headers.get("Set-Cookie")
        self.assertIn("bdai_session=", cookie)
        self.assertIn("HttpOnly", cookie)
        self.assertIn("SameSite=Lax", cookie)

    def test_login_logout_cycle(self):
        self.new_user("grace")
        c = Client(self.base)
        self.assertEqual(c.post("/api/auth/login", {"username": "grace", "password": "wrong-pass1"})[0], 401)
        self.assertEqual(c.post("/api/auth/login", {"username": "grace", "password": "secret1234"})[0], 200)
        self.assertEqual(c.get("/api/notes")[0], 200)
        self.assertEqual(c.post("/api/auth/logout")[0], 200)
        self.assertEqual(c.get("/api/notes")[0], 401)

    def test_unknown_user_gets_same_error(self):
        c = Client(self.base)
        _, _, a = c.post("/api/auth/login", {"username": "nobody_here", "password": "whatever123"})
        _, _, b = c.post("/api/auth/login", {"username": "ada", "password": "whatever123"})
        self.assertEqual(a["error"], b["error"])

    def test_login_rate_limit(self):
        self.new_user("target")
        c = Client(self.base)
        codes = [c.post("/api/auth/login", {"username": "target", "password": f"guess{i}abc"})[0]
                 for i in range(6)]
        self.assertEqual(codes, [401] * 5 + [429])
        # even the right password is refused while locked out
        self.assertEqual(c.post("/api/auth/login", {"username": "target", "password": "secret1234"})[0], 429)

    def test_admin_only(self):
        user = self.new_user("not_admin")
        self.assertEqual(user.get("/api/admin/users")[0], 403)
        self.assertEqual(self.admin.get("/api/admin/users")[0], 200)


class FounderTests(ServerTestCase):
    """ada (the first account) is the founder.  Any admin can make admins; only
    the founder can demote admins or delete accounts; each change needs a password."""

    def uid(self, name):
        users = self.admin.get("/api/admin/users")[2]["users"]
        return next(u["id"] for u in users if u["username"] == name)

    def test_founder_flag_and_users_cannot_list(self):
        plain = self.new_user("f_plain")
        self.assertEqual(plain.get("/api/admin/users")[0], 403)
        status, _, body = self.admin.get("/api/admin/users")
        self.assertTrue(body["you_are_founder"])
        self.assertEqual([u["username"] for u in body["users"] if u["founder"]], ["ada"])

    def test_promote_needs_the_right_password(self):
        self.new_user("f_bob")
        bob = self.uid("f_bob")
        status, _, body = self.admin.put(f"/api/admin/users/{bob}/role", {"role": "admin", "password": "wrong-pass1"})
        self.assertEqual((status, body["error"]), (403, "Wrong password"))
        self.assertEqual(self.admin.put(f"/api/admin/users/{bob}/role", {"role": "admin"})[0], 403)
        self.assertEqual(self.admin.put(f"/api/admin/users/{bob}/role",
                                        {"role": "admin", "password": "lovelace1815"})[0], 200)

    def test_only_the_founder_demotes_and_deletes(self):
        cid = self.new_user("f_cid")
        self.new_user("f_dee")
        cid_id, dee_id, ada_id = self.uid("f_cid"), self.uid("f_dee"), self.uid("ada")
        self.admin.put(f"/api/admin/users/{cid_id}/role", {"role": "admin", "password": "lovelace1815"})
        # cid is an admin now: can make admins...
        self.assertEqual(cid.put(f"/api/admin/users/{dee_id}/role", {"role": "admin", "password": "secret1234"})[0], 200)
        self.assertFalse(cid.get("/api/admin/users")[2]["you_are_founder"])
        # ...but can't demote anyone (not even themselves), touch the founder, or delete
        for target in (dee_id, cid_id, ada_id):
            status, _, body = cid.put(f"/api/admin/users/{target}/role", {"role": "user", "password": "secret1234"})
            self.assertEqual(status, 403, body)
        self.assertEqual(cid.post(f"/api/admin/users/{dee_id}/delete", {"password": "secret1234"})[0], 403)
        # the founder can't demote or delete themselves
        status, _, body = self.admin.put(f"/api/admin/users/{ada_id}/role", {"role": "user", "password": "lovelace1815"})
        self.assertEqual((status, body["error"]), (403, "The founder stays an admin"))
        self.assertEqual(self.admin.post(f"/api/admin/users/{ada_id}/delete", {"password": "lovelace1815"})[0], 403)
        # the founder demotes, promotes again and deletes (with the password)
        self.assertEqual(self.admin.put(f"/api/admin/users/{dee_id}/role", {"role": "user", "password": "lovelace1815"})[0], 200)
        self.assertEqual(self.admin.put(f"/api/admin/users/{dee_id}/role", {"role": "admin", "password": "lovelace1815"})[0], 200)
        self.assertEqual(self.admin.post(f"/api/admin/users/{dee_id}/delete", {"password": "wrong-pass1"})[0], 403)
        self.assertEqual(self.admin.post(f"/api/admin/users/{dee_id}/delete", {"password": "lovelace1815"})[0], 200)
        self.assertNotIn("f_dee", [u["username"] for u in self.admin.get("/api/admin/users")[2]["users"]])
        self.assertEqual(Client(self.base).post("/api/auth/login", {"username": "f_dee", "password": "secret1234"})[0], 401)

    def test_wrong_passwords_are_limited(self):
        eve = self.new_user("f_eve")
        self.new_user("f_fay")
        eve_id, fay_id = self.uid("f_eve"), self.uid("f_fay")
        self.admin.put(f"/api/admin/users/{eve_id}/role", {"role": "admin", "password": "lovelace1815"})
        codes = [eve.put(f"/api/admin/users/{fay_id}/role", {"role": "admin", "password": f"guess{i}abc"})[0]
                 for i in range(6)]
        self.assertEqual(codes, [403] * 5 + [429])


class DeleteOwnAccountTests(ServerTestCase):
    def test_anyone_but_the_founder_can_delete_their_own_account(self):
        gus = self.new_user("d_gus")
        self.assertEqual(gus.post("/api/auth/delete-account", {"password": "wrong-pass1"})[0], 403)
        self.assertEqual(gus.post("/api/auth/delete-account", {"access_key": "no-key-on-this-server"})[0], 400)
        self.assertEqual(gus.post("/api/auth/delete-account", {"password": "secret1234"})[0], 200)
        self.assertEqual(gus.get("/api/notes")[0], 401)            # logged out
        self.assertEqual(Client(self.base).post("/api/auth/login", {"username": "d_gus", "password": "secret1234"})[0], 401)
        status, _, body = self.admin.post("/api/auth/delete-account", {"password": "lovelace1815"})
        self.assertEqual((status, body["error"]), (403, "The founder's account can't be deleted"))
        self.assertTrue(self.admin.get("/api/auth/me")[2]["user"]["founder"])


class SecurityTests(ServerTestCase):
    def test_security_headers(self):
        _, headers, _ = self.admin.get("/api/dashboard")
        self.assertEqual(headers["X-Frame-Options"], "DENY")
        self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
        self.assertIn("script-src 'self'", headers["Content-Security-Policy"])
        self.assertEqual(headers["Cache-Control"], "no-store")

    def test_python_worker_gets_its_own_policy(self):
        # The Academy's "Run Python" worker may load Pyodide from the CDN...
        status, headers, _ = Client(self.base).get("/static/js/python-worker.js")
        self.assertEqual(status, 200)
        csp = headers["Content-Security-Policy"]
        self.assertIn("script-src 'self' https://cdn.jsdelivr.net 'wasm-unsafe-eval'", csp)
        self.assertIn("default-src 'none'", csp)
        # ...but the pages keep the strict policy.
        _, headers, _ = Client(self.base).get("/")
        self.assertNotIn("jsdelivr", headers["Content-Security-Policy"])
        self.assertIn("script-src 'self';", headers["Content-Security-Policy"])

    def test_pages_are_cross_origin_isolated_for_python_input(self):
        # input() in the Academy's Python waits on memory shared with the worker,
        # which browsers allow only on cross-origin isolated pages.
        for path in ("/", "/static/js/python-worker.js"):
            _, headers, _ = Client(self.base).get(path)
            self.assertEqual(headers["Cross-Origin-Opener-Policy"], "same-origin", path)
            self.assertEqual(headers["Cross-Origin-Embedder-Policy"], "require-corp", path)

    def test_errors_still_get_security_headers(self):
        _, headers, _ = Client(self.base).get("/api/notes")      # 401 from auth middleware
        self.assertEqual(headers["X-Frame-Options"], "DENY")

    def test_csrf_form_post_rejected(self):
        status, _, _ = self.admin.request("POST", "/api/notes", raw=b"title=hi",
                                          headers={"Content-Type": "application/x-www-form-urlencoded"})
        self.assertEqual(status, 415)

    def test_bodyless_write_needs_header(self):
        req = urllib.request.Request(self.base + "/api/auth/logout", method="POST")
        with self.assertRaises(urllib.error.HTTPError) as cm:
            urllib.request.urlopen(req, timeout=10)
        self.assertEqual(cm.exception.code, 403)

    def test_path_traversal(self):
        c = Client(self.base)
        for path in ("/static/../server.py", "/static/%2e%2e/server.py", "/static/..%2fserver.py",
                     "/static/css/../../bdai/web/security.py"):
            with self.subTest(path=path):
                self.assertIn(c.get(path)[0], (403, 404))
                self.assertNotIn("PBKDF2", str(c.get(path)[2]))

    def test_static_and_spa(self):
        c = Client(self.base)
        status, headers, body = c.get("/static/js/main.js")
        self.assertEqual(status, 200)
        self.assertIn("javascript", headers["Content-Type"])
        status, _, body = c.get("/some/client/route")
        self.assertEqual(status, 200)
        self.assertIn("<!DOCTYPE html>", body)

    def test_method_not_allowed_and_not_found(self):
        self.assertEqual(self.admin.delete("/api/dashboard")[0], 405)
        self.assertEqual(self.admin.get("/api/nope")[0], 404)

    def test_bad_json(self):
        status, _, body = self.admin.request("POST", "/api/notes", raw=b"{not json",
                                             headers={"Content-Type": "application/json"})
        self.assertEqual(status, 400)


class IsolationTests(ServerTestCase):
    def test_users_cannot_touch_each_others_notes(self):
        alice, bob = self.new_user("alice"), self.new_user("bob")
        status, _, body = alice.post("/api/notes", {"title": "secret plan", "body": "42"})
        self.assertEqual(status, 201)
        note_id = body["note"]["id"]
        self.assertEqual(bob.put(f"/api/notes/{note_id}", {"title": "hacked"})[0], 404)
        self.assertEqual(bob.delete(f"/api/notes/{note_id}")[0], 404)
        self.assertEqual(bob.get("/api/notes")[2]["notes"], [])
        self.assertEqual(alice.get("/api/notes")[2]["notes"][0]["title"], "secret plan")


class PlaygroundTests(ServerTestCase):
    def test_snippets_save_overwrite_list_and_delete(self):
        me = self.new_user("player")
        files = {"index.html": "<h1>Hi</h1>", "style.css": "h1 { color: red }", "script.js": "console.log(1)"}
        status, _, body = me.post("/api/play/snippets", {"lang": "web", "name": " Page ", "files": files})
        self.assertEqual(status, 200, body)
        self.assertEqual((body["snippet"]["name"], body["snippet"]["files"]), ("Page", files))
        # the same name and kind replaces it; another kind is a different snippet
        me.post("/api/play/snippets", {"lang": "web", "name": "Page", "files": {**files, "script.js": "// v2"}})
        me.post("/api/play/snippets", {"lang": "python", "name": "Page", "files": {"main.py": "print(1)"}})
        web = me.get("/api/play/snippets?lang=web")[2]["snippets"]
        self.assertEqual([(s["name"], s["files"]["script.js"]) for s in web], [("Page", "// v2")])
        self.assertEqual(len(me.get("/api/play/snippets")[2]["snippets"]), 2)
        # missing files are stored empty
        _, _, body = me.post("/api/play/snippets", {"lang": "web", "name": "Bare", "files": {"index.html": "x"}})
        self.assertEqual(body["snippet"]["files"], {"index.html": "x", "style.css": "", "script.js": ""})
        snippet_id = web[0]["id"]
        self.assertIn(me.delete(f"/api/play/snippets/{snippet_id}")[0], (200, 204))
        self.assertEqual(me.delete(f"/api/play/snippets/{snippet_id}")[0], 404)

    def test_snippets_are_checked_and_private(self):
        alice, bob = self.new_user("play_alice"), self.new_user("play_bob")
        for bad in ({"lang": "ruby", "name": "x", "files": {"main.rb": ""}},
                    {"lang": "python", "name": "", "files": {"main.py": ""}},
                    {"lang": "python", "name": "x", "files": {"evil.sh": "rm -rf /"}},
                    {"lang": "python", "name": "x", "files": {"main.py": 5}},
                    {"lang": "python", "name": "x", "files": {"main.py": "#" * 200_001}},
                    {"lang": "js", "name": "x", "files": []}):
            self.assertEqual(alice.post("/api/play/snippets", bad)[0], 400, bad)
        self.assertEqual(alice.get("/api/play/snippets?lang=ruby")[0], 400)
        _, _, body = alice.post("/api/play/snippets", {"lang": "js", "name": "mine", "files": {"main.js": "1"}})
        self.assertEqual(bob.get("/api/play/snippets")[2]["snippets"], [])
        self.assertEqual(bob.delete(f"/api/play/snippets/{body['snippet']['id']}")[0], 404)
        self.assertEqual(Client(self.base).get("/api/play/snippets")[0], 401)

    def test_sandboxed_code_gets_its_own_policies(self):
        # JavaScript runs in a worker that may not use the network (it has the
        # Hub's origin, so it could otherwise call the API with your login)...
        status, headers, _ = Client(self.base).get("/static/js/js-worker.js")
        self.assertEqual(status, 200)
        self.assertIn("'unsafe-eval'", headers["Content-Security-Policy"])
        self.assertIn("connect-src 'none'", headers["Content-Security-Policy"])
        # ...and your web page runs in a frame only the Hub may embed.
        status, headers, body = Client(self.base).get("/static/play-frame.html")
        self.assertEqual(status, 200)
        self.assertIn("'unsafe-inline'", headers["Content-Security-Policy"])
        self.assertIn("frame-ancestors 'self'", headers["Content-Security-Policy"])
        self.assertEqual(headers["X-Frame-Options"], "SAMEORIGIN")
        self.assertEqual(headers["Cross-Origin-Embedder-Policy"], "require-corp")
        # every other page keeps the strict policy
        _, headers, _ = Client(self.base).get("/static/js/main.js")
        self.assertIn("frame-ancestors 'none'", headers["Content-Security-Policy"])
        self.assertEqual(headers["X-Frame-Options"], "DENY")


class FeatureTests(ServerTestCase):
    def test_notes_crud(self):
        _, _, body = self.admin.post("/api/notes", {"title": "Gradient descent", "body": "w -= lr * g", "tags": "ml"})
        nid = body["note"]["id"]
        self.assertEqual(self.admin.put(f"/api/notes/{nid}", {"pinned": True})[0], 200)
        found = self.admin.get("/api/notes?q=gradient")[2]["notes"]
        self.assertTrue(any(n["id"] == nid and n["pinned"] for n in found))
        self.assertIn(self.admin.delete(f"/api/notes/{nid}")[0], (200, 204))

    def test_tasks(self):
        _, _, body = self.admin.post("/api/tasks", {"title": "Learn backprop", "priority": 3})
        tid = body["task"]["id"]
        self.assertEqual(self.admin.put(f"/api/tasks/{tid}", {"status": "done"})[0], 200)
        statuses = {t["id"]: t["status"] for t in self.admin.get("/api/tasks")[2]["tasks"]}
        self.assertEqual(statuses[tid], "done")
        self.assertEqual(self.admin.put(f"/api/tasks/{tid}", {"status": "exploded"})[0], 400)

    def test_train_save_predict(self):
        status, _, result = self.admin.post("/api/ml/train", {
            "algorithm": "tree", "dataset": "iris", "params": {"max_depth": 3},
            "save": True, "name": "test tree"})
        self.assertEqual(status, 200, result)
        self.assertGreater(result["metrics"]["accuracy"], 0.85)
        mid = result["model_id"]
        _, _, pred = self.admin.post(f"/api/ml/models/{mid}/predict", {"rows": [
            {"sepal_length": 5.1, "sepal_width": 3.5, "petal_length": 1.4, "petal_width": 0.2}]})
        self.assertEqual(pred["labels"], ["setosa"])
        self.assertEqual(self.admin.post(f"/api/ml/models/{mid}/predict", {"rows": [[1, 2]]})[0], 400)
        other = self.new_user("model_thief")
        self.assertEqual(other.post(f"/api/ml/models/{mid}/predict", {"rows": [[1, 2, 3, 4]]})[0], 404)

    def test_regression_training(self):
        _, _, result = self.admin.post("/api/ml/train", {"algorithm": "linear", "dataset": "housing"})
        self.assertGreater(result["metrics"]["r2"], 0.9)

    def test_unknown_algorithm(self):
        self.assertEqual(self.admin.post("/api/ml/train", {"algorithm": "magic"})[0], 400)

    def test_dsl_course(self):
        status, _, r = self.admin.get("/api/dsl/course")
        self.assertEqual(status, 200)
        self.assertEqual(r["lessons"][0]["title"], "First steps")
        self.assertIn("```bdai", r["lessons"][0]["markdown"])

    def test_dsl_run(self):
        _, _, r = self.admin.post("/api/dsl/run", {"source": 'print("hi", 6 * 7)'})
        self.assertTrue(r["ok"])
        self.assertEqual(r["output"][0]["text"], "hi 42")
        _, _, r = self.admin.post("/api/dsl/run", {"source": "while true { }"})
        self.assertFalse(r["ok"])

    def test_dsl_run_replays_with_the_same_seed(self):
        src = "print(rdignum(12))"
        _, _, first = self.admin.post("/api/dsl/run", {"source": src})
        _, _, again = self.admin.post("/api/dsl/run", {"source": src, "seed": first["seed"]})
        self.assertEqual(first["output"], again["output"])
        status, _, _ = self.admin.post("/api/dsl/run", {"source": src, "seed": "soon"})
        self.assertEqual(status, 400)

    def test_dsl_run_sends_waits_and_clears_for_playback(self):
        _, _, r = self.admin.post("/api/dsl/run", {"source": 'print("a")\n-- after time(5000) clr_scrn\nprint("b")'})
        self.assertTrue(r["ok"])
        self.assertEqual([o["type"] for o in r["output"]], ["text", "wait", "clear", "text"])
        self.assertEqual(r["output"][1]["ms"], 5000)

    def test_dsl_run_uses_the_input_box_answers(self):
        src = 'age = ? "Age: " input_type = int\nprint(t"Next year: {age + 1}")'
        _, _, r = self.admin.post("/api/dsl/run", {"source": src, "stdin": "12"})
        self.assertTrue(r["ok"], r["error"])
        self.assertEqual([o["text"] for o in r["output"]], ["Age: 12", "Next year: 13"])
        status, _, _ = self.admin.post("/api/dsl/run", {"source": src, "stdin": 5})
        self.assertEqual(status, 400)

    def test_dsl_run_asks_in_the_console(self):
        src = 'age = ? "Age: " input_type = int\nprint(t"Next year: {age + 1}")'
        _, _, r = self.admin.post("/api/dsl/run", {"source": src, "answers": []})
        self.assertEqual((r["ok"], r["input"], r["output"]), (True, {"prompt": "Age: "}, []))
        _, _, r = self.admin.post("/api/dsl/run", {"source": src, "answers": ["12"]})
        self.assertIsNone(r["input"])
        self.assertEqual([o["text"] for o in r["output"]], ["Age: 12", "Next year: 13"])
        for bad in ("12", [12], ["x" * 3000], ["1"] * 600):
            status, _, _ = self.admin.post("/api/dsl/run", {"source": src, "answers": bad})
            self.assertEqual(status, 400, bad)

    def test_dsl_check_finds_mistakes_without_running(self):
        _, _, r = self.admin.post("/api/dsl/check", {"source": 'pritn("hi")\nprint(1'})
        self.assertEqual(r["problems"][0]["severity"], "error")      # a syntax error stops the parse
        self.assertEqual(r["problems"][0]["kind"], "SyntaxError")
        _, _, r = self.admin.post("/api/dsl/check", {"source": 'pritn("hi")'})
        self.assertEqual([(p["line"], p["col"], p["length"]) for p in r["problems"]], [(1, 1, 5)])
        self.assertIn("Did you mean 'print'", r["problems"][0]["message"])
        _, _, r = self.admin.post("/api/dsl/check", {"source": "while true { }"})   # never runs
        self.assertEqual(r["problems"], [])
        status, _, _ = self.admin.post("/api/dsl/check", {"source": 5})
        self.assertEqual(status, 400)

    def test_dsl_import_uses_only_your_own_saved_scripts(self):
        alice, bob = self.new_user("imp_alice"), self.new_user("imp_bob")
        status, _, _ = alice.post("/api/dsl/scripts", {"name": "My Tools",
                                                       "source": "define sq(n) { return n * n }"})
        self.assertIn(status, (200, 201))
        _, _, r = alice.post("/api/dsl/run", {"source": "import my_tools\nprint(my_tools.sq(7))"})
        self.assertTrue(r["ok"], r["error"])
        self.assertEqual([o["text"] for o in r["output"]], ["49"])
        _, _, r = alice.post("/api/dsl/run", {"source": 'from "My Tools" import sq\nprint(sq(3))'})
        self.assertEqual([o["text"] for o in r["output"]], ["9"])
        _, _, r = bob.post("/api/dsl/run", {"source": "import my_tools"})       # not Bob's script
        self.assertFalse(r["ok"])
        self.assertEqual(r["error"]["kind"], "ImportError")
        _, _, r = alice.post("/api/dsl/check", {"source": "from my_tools import *\nprint(sq(2))\nimport nope"})
        self.assertEqual([p["message"] for p in r["problems"]], ['There is no saved script called "nope"'])

    def test_dsl_store_keeps_values_between_runs(self):
        user = self.new_user("store_user")
        src = "store { a = 0 }\nstore -> { b = 0 }\na += 1\nb += 1\nprint(a, b)"
        _, _, r = user.post("/api/dsl/run", {"source": src, "answers": []})
        self.assertEqual(([o["text"] for o in r["output"]], r["store"]), (["1 1"], {"page": {"a": 1}, "forever": ["b"]}))
        _, _, r = user.post("/api/dsl/run", {"source": src, "answers": [], "store": r["store"]["page"]})
        self.assertEqual(r["output"][0]["text"], "2 2")
        _, _, r = user.post("/api/dsl/run", {"source": src, "answers": []})     # a refreshed page: a is new
        self.assertEqual(r["output"][0]["text"], "1 3")
        _, _, r = self.new_user("store_other").post("/api/dsl/run", {"source": src, "answers": []})
        self.assertEqual(r["output"][0]["text"], "1 1")                         # b is each user's own
        _, _, r = user.post("/api/dsl/run", {"source": "reset()", "answers": []})
        _, _, r = user.post("/api/dsl/run", {"source": src, "answers": []})
        self.assertEqual(r["output"][0]["text"], "1 1")
        self.assertEqual(user.post("/api/dsl/run", {"source": "1", "store": [1]})[0], 400)

    def test_dsl_scripts_can_be_renamed(self):
        alice, bob = self.new_user("ren_alice"), self.new_user("ren_bob")
        _, _, r = alice.post("/api/dsl/scripts", {"name": "alpha", "source": "print(1)"})
        sid = r["script"]["id"]
        alice.post("/api/dsl/scripts", {"name": "taken", "source": "print(2)"})
        status, _, r = alice.put(f"/api/dsl/scripts/{sid}", {"name": "beta"})
        self.assertEqual((status, r["script"]["name"], r["script"]["source"]), (200, "beta", "print(1)"))
        self.assertEqual(alice.put(f"/api/dsl/scripts/{sid}", {"name": "taken"})[0], 409)   # a name in use
        self.assertEqual(alice.put(f"/api/dsl/scripts/{sid}", {"name": " "})[0], 400)
        self.assertEqual(bob.put(f"/api/dsl/scripts/{sid}", {"name": "mine"})[0], 404)      # not Bob's
        _, _, r = alice.get("/api/dsl/scripts")
        self.assertEqual(sorted(sc["name"] for sc in r["scripts"]), ["beta", "taken"])

    def test_text_sentiment(self):
        _, _, r = self.admin.post("/api/ml/text", {"text": "This is wonderful and fast"})
        self.assertEqual(r["label"], "positive")
        self.assertTrue(r["evidence"])

    def test_lessons(self):
        _, _, body = self.admin.get("/api/lessons")
        slugs = [l["slug"] for l in body["lessons"]]
        self.assertGreaterEqual(len(slugs), 12)
        self.assertIn("01-welcome", slugs)
        status, _, md = self.admin.get("/api/lessons/01-welcome")
        self.assertEqual(status, 200)
        self.assertEqual(self.admin.post("/api/lessons/01-welcome/complete")[0], 200)
        done = {l["slug"]: l["completed_at"] for l in self.admin.get("/api/lessons")[2]["lessons"]}
        self.assertIsNotNone(done["01-welcome"])
        self.assertEqual(self.admin.get("/api/lessons/..%2fserver")[0], 404)

    def test_runnable_python_examples_are_valid_python(self):
        # Blocks fenced as ```python run get a "Run Python" button in the Academy.
        import re
        from pathlib import Path
        lessons = Path(__file__).resolve().parent.parent / "lessons"
        count = 0
        for path in sorted(lessons.glob("*.md")):
            for code in re.findall(r"^```python run\n(.*?)^```", path.read_text(encoding="utf-8"), re.S | re.M):
                compile(code, f"{path.name} example", "exec")
                count += 1
        self.assertGreaterEqual(count, 10)

    def test_route_listing(self):
        _, _, body = self.admin.get("/api/system/routes")
        self.assertGreater(len(body["routes"]), 40)


class LockedServerTests(unittest.TestCase):
    """The Hub with an owner account, access keys and/or closed sign-ups."""

    USER_KEY = "test-user-key-0123456789"
    ADMIN_KEY = "test-admin-key-9876543210"

    def start(self, **settings):
        app, ctx = create_app(":memory:", quiet=True, **settings)
        ready, holder = threading.Event(), {}
        threading.Thread(target=serve, daemon=True,
                         args=(app, "127.0.0.1", 0, lambda h: (holder.update(h=h), ready.set()))).start()
        ready.wait(10)
        self.addCleanup(holder["h"].shutdown)
        return f"http://127.0.0.1:{holder['h'].server_address[1]}", ctx

    def test_owner_account_is_admin_and_needs_admin_key(self):
        base, _ = self.start(owner=("boss", "owner-pass-123"), access_key=self.USER_KEY,
                             admin_key=self.ADMIN_KEY)
        c = Client(base)
        login = lambda key: c.post("/api/auth/login", {"username": "boss", "password": "owner-pass-123",
                                                       "access_key": key})
        self.assertEqual(login(None)[0], 401)
        self.assertEqual(login(self.USER_KEY)[0], 401)       # the user key is not enough for admins
        status, _, body = login(self.ADMIN_KEY)
        self.assertEqual(status, 200)
        self.assertEqual(body["user"]["role"], "admin")

    def test_the_owner_is_the_founder(self):
        base, _ = self.start(owner=("boss", "owner-pass-123"))
        boss = Client(base)
        boss.post("/api/auth/login", {"username": "boss", "password": "owner-pass-123"})
        Client(base).post("/api/auth/register", {"username": "early", "password": "early-pass-1"})
        body = boss.get("/api/admin/users")[2]
        self.assertTrue(body["you_are_founder"])
        self.assertEqual([u["username"] for u in body["users"] if u["founder"]], ["boss"])

    def test_the_access_key_stands_in_for_a_forgotten_password(self):
        base, _ = self.start(owner=("boss", "owner-pass-123"), access_key=self.USER_KEY, admin_key=self.ADMIN_KEY)
        boss = Client(base)
        boss.post("/api/auth/login", {"username": "boss", "password": "owner-pass-123", "access_key": self.ADMIN_KEY})
        pal = Client(base)
        pal.post("/api/auth/register", {"username": "pal", "password": "pal-pass-123", "access_key": self.USER_KEY})
        pal_id = next(u["id"] for u in boss.get("/api/admin/users")[2]["users"] if u["username"] == "pal")
        # an admin confirms with the admin key (the user key is not enough)
        self.assertEqual(boss.put(f"/api/admin/users/{pal_id}/role", {"role": "admin", "access_key": self.USER_KEY})[0], 403)
        self.assertEqual(boss.put(f"/api/admin/users/{pal_id}/role", {"role": "admin", "access_key": self.ADMIN_KEY})[0], 200)
        self.assertEqual(boss.put(f"/api/admin/users/{pal_id}/role", {"role": "user", "access_key": self.ADMIN_KEY})[0], 200)
        # a user deletes their own account with the access key
        self.assertEqual(pal.post("/api/auth/delete-account", {"access_key": self.USER_KEY})[0], 200)
        config = Client(base).get("/api/auth/config")[2]
        self.assertEqual(config["confirm_with_key"], {"user": True, "admin": True})

    def test_users_need_the_access_key(self):
        base, _ = self.start(owner=("boss", "owner-pass-123"), access_key=self.USER_KEY)
        c = Client(base)
        reg = {"username": "friend", "password": "friend-pass-1"}
        status, _, body = c.post("/api/auth/register", reg)
        self.assertEqual((status, body["details"]["field"]), (403, "access_key"))
        self.assertEqual(c.post("/api/auth/register", {**reg, "access_key": "wrong-key-12345"})[0], 403)
        status, _, body = c.post("/api/auth/register", {**reg, "access_key": self.USER_KEY})
        self.assertEqual((status, body["user"]["role"]), (201, "user"))   # owner exists, so not admin
        c.post("/api/auth/logout")
        bad = c.post("/api/auth/login", {**reg, "access_key": "nope-nope-nope"})
        self.assertEqual(bad[2]["error"], "Invalid username, password or access key")
        self.assertEqual(c.post("/api/auth/login", {**reg, "access_key": self.USER_KEY})[0], 200)

    def test_admin_key_alone_does_not_bother_normal_users(self):
        base, _ = self.start(admin_key=self.ADMIN_KEY)
        c = Client(base)
        self.assertEqual(c.post("/api/auth/register", {"username": "first", "password": "first-pass-1"})[0], 201)
        c.post("/api/auth/logout")
        # "first" became admin (empty server) so it now needs the admin key...
        self.assertEqual(c.post("/api/auth/login", {"username": "first", "password": "first-pass-1"})[0], 401)
        # ...while a second, normal account logs in with no key at all.
        c2 = Client(base)
        c2.post("/api/auth/register", {"username": "second", "password": "second-pass-1"})
        c2.post("/api/auth/logout")
        self.assertEqual(c2.post("/api/auth/login", {"username": "second", "password": "second-pass-1"})[0], 200)

    def test_registration_closed(self):
        base, _ = self.start(owner=("boss", "owner-pass-123"), allow_registration=False)
        c = Client(base)
        self.assertEqual(c.post("/api/auth/register", {"username": "x_user", "password": "secret1234"})[0], 403)
        status, _, cfg = c.get("/api/auth/config")
        self.assertEqual(status, 200)
        self.assertFalse(cfg["registration_open"])
        self.assertFalse(cfg["first_account_admin"])

    def test_config_never_reveals_keys(self):
        base, _ = self.start(access_key=self.USER_KEY, admin_key=self.ADMIN_KEY)
        _, _, cfg = Client(base).get("/api/auth/config")
        self.assertTrue(cfg["user_key_required"] and cfg["admin_key_required"])
        self.assertNotIn(self.USER_KEY, json.dumps(cfg))
        self.assertNotIn(self.ADMIN_KEY, json.dumps(cfg))

    def test_owner_password_follows_settings(self):
        from bdai.api.auth_api import ensure_owner
        _, ctx = self.start(owner=("boss", "first-pass-123"))
        ensure_owner(ctx.db, "boss", "second-pass-456")        # what a restart with a new setting does
        row = ctx.db.one("SELECT password_hash, role FROM users WHERE username = 'boss'")
        self.assertTrue(verify_password("second-pass-456", row["password_hash"]))
        self.assertEqual(row["role"], "admin")
        with self.assertRaises(ValueError):
            ensure_owner(ctx.db, "boss", "weak")


class SecurityUnitTests(unittest.TestCase):
    def test_hash_and_verify(self):
        h = hash_password("correct horse 1", iterations=1000)
        self.assertTrue(h.startswith("pbkdf2_sha256$1000$"))
        self.assertTrue(verify_password("correct horse 1", h))
        self.assertFalse(verify_password("correct horse 2", h))
        self.assertFalse(verify_password("x", "garbage"))

    def test_salts_differ(self):
        self.assertNotEqual(hash_password("same1234", 1000), hash_password("same1234", 1000))

    def test_password_rules(self):
        self.assertTrue(password_problems("short1"))
        self.assertTrue(password_problems("onlyletters"))
        self.assertEqual(password_problems("good enough 42"), [])

    def test_rate_limiter_window(self):
        rl = RateLimiter(limit=2, window=0.2)
        rl.hit("k"); rl.hit("k")
        self.assertGreater(rl.blocked("k"), 0)
        time.sleep(0.25)
        self.assertEqual(rl.blocked("k"), 0)


if __name__ == "__main__":
    unittest.main()
