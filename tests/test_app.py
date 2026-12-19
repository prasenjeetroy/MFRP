"""Tests for the backend modules and the HTTP API.

Run with:  python3 -m unittest discover -s tests -v
"""

import json
import shutil
import sqlite3
import subprocess
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from types import SimpleNamespace

import app
from backend import ask, auth, datalab, experimentium, mathopea, people, techenhance
from backend.db import Database, NotFound, ValidationError

NEW_EMPLOYEE = {
    "first_name": "Test", "last_name": "Person", "email": "test.person@example.com",
    "department": "QA", "role": "Tester", "salary": 50000, "hire_date": "2024-05-01",
    "project": "TechEnhance",
}


class MathopeaTests(unittest.TestCase):
    def test_explore_number(self):
        r = mathopea.explore_number(28)
        self.assertEqual(r["prime_factors"], [2, 2, 7])
        self.assertTrue(r["is_perfect"])
        self.assertEqual(r["roman"], "XXVIII")
        self.assertTrue(mathopea.explore_number(97)["is_prime"])

    def test_primes_and_fibonacci(self):
        self.assertEqual(mathopea.primes_up_to(20), [2, 3, 5, 7, 11, 13, 17, 19])
        self.assertEqual(mathopea.fibonacci(7), ["0", "1", "1", "2", "3", "5", "8"])

    def test_harmonic(self):
        r = mathopea.harmonic(4)
        self.assertEqual((r["numerator"], r["denominator"]), ("25", "12"))

    def test_plot_finds_roots_and_area(self):
        r = mathopea.analyse_function("x^2 - 4", -5, 5, 1001)
        self.assertEqual(len(r["roots"]), 2)
        self.assertAlmostEqual(r["roots"][0], -2, places=6)
        self.assertAlmostEqual(r["roots"][1], 2, places=6)
        self.assertAlmostEqual(r["area"], 2 * 125 / 3 - 40, places=2)

    def test_plot_handles_undefined_points(self):
        r = mathopea.analyse_function("1/x", -1, 1, 11)  # x = 0 is sampled
        self.assertIsNone(r["ys"][5])
        self.assertEqual(r["undefined_points"], 1)
        self.assertEqual(r["roots"], [])  # the jump at 0 is not a root

    def test_expression_rejects_code(self):
        for bad in ["__import__('os')", "x.real", "open('f')", "[1, 2]", "lambda: 1", "x if x else 1"]:
            with self.subTest(bad=bad), self.assertRaises(mathopea.MathError):
                mathopea.compile_expression(bad)

    def test_huge_power_does_not_hang(self):
        f = mathopea.compile_expression("9^9^9^9")
        self.assertIsNone(f(1))


class ExperimentTests(unittest.TestCase):
    def test_seed_makes_results_repeatable(self):
        a = experimentium.coin_flips(500, seed=42)
        b = experimentium.coin_flips(500, seed=42)
        self.assertEqual(a["heads"], b["heads"])

    def test_dice_expected_probabilities_sum_to_one(self):
        r = experimentium.dice(100, 3, seed=1)
        self.assertAlmostEqual(sum(b["expected"] for b in r["bars"]), 1.0)
        self.assertEqual(sum(b["count"] for b in r["bars"]), 100)

    def test_pi_estimate_is_reasonable(self):
        r = experimentium.monte_carlo_pi(20000, seed=7)
        self.assertAlmostEqual(r["estimate"], 3.14159, delta=0.1)
        self.assertLessEqual(len(r["series"]), experimentium.MAX_POINTS)

    def test_limits(self):
        with self.assertRaises(experimentium.ExperimentError):
            experimentium.coin_flips(10**9)
        with self.assertRaises(experimentium.ExperimentError):
            experimentium.random_walk(100, walkers=9)


class DataLabTests(unittest.TestCase):
    def test_analyse_sample(self):
        r = datalab.analyse(datalab.SAMPLES["study_hours"]["csv"], "hours", "score")
        self.assertEqual(r["rows"], 12)
        self.assertEqual(r["numeric_columns"], ["hours", "score", "sleep_hours"])
        self.assertGreater(r["regression"]["r"], 0.95)
        student = r["columns"][0]
        self.assertEqual(student["type"], "text")

    def test_bad_csv(self):
        with self.assertRaises(datalab.DataError):
            datalab.analyse("only_a_header")


class TechEnhanceTests(unittest.TestCase):
    def test_tools(self):
        self.assertEqual(techenhance.run_tool("case", "Hello big World", "snake")["output"], "hello_big_world")
        self.assertEqual(techenhance.run_tool("case", "hello big world", "camel")["output"], "helloBigWorld")
        encoded = techenhance.run_tool("base64_encode", "héllo")["output"]
        self.assertEqual(techenhance.run_tool("base64_decode", encoded)["output"], "héllo")
        self.assertEqual(techenhance.run_tool("json_minify", '{ "a": [1, 2] }')["output"], '{"a":[1,2]}')
        with self.assertRaises(techenhance.ToolError):
            techenhance.run_tool("json_pretty", "{broken")

    def test_passwords(self):
        r = techenhance.generate_password(20, symbols=False, count=3)
        self.assertEqual(len(r["passwords"]), 3)
        self.assertTrue(all(len(p) == 20 and p.isalnum() for p in r["passwords"]))


class DatabaseTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.tmp.name) / "test.db")

    def tearDown(self):
        self.tmp.cleanup()

    def test_sample_data_is_seeded(self):
        self.assertGreater(self.db.list_employees()["total"], 0)
        self.assertGreater(self.db.count_articles(), 0)

    def test_employee_crud(self):
        created = self.db.create_employee(NEW_EMPLOYEE)
        self.assertEqual(created["email"], "test.person@example.com")
        updated = self.db.update_employee(created["id"], {**NEW_EMPLOYEE, "salary": 60000})
        self.assertEqual(updated["salary"], 60000)
        self.db.delete_employee(created["id"])
        with self.assertRaises(NotFound):
            self.db.get_employee(created["id"])

    def test_employee_validation(self):
        with self.assertRaises(ValidationError):
            self.db.create_employee({**NEW_EMPLOYEE, "email": "not-an-email"})
        with self.assertRaises(ValidationError):
            self.db.create_employee({**NEW_EMPLOYEE, "salary": -5})
        self.db.create_employee(NEW_EMPLOYEE)
        with self.assertRaises(ValidationError):  # duplicate email
            self.db.create_employee(NEW_EMPLOYEE)

    def test_search_and_sort(self):
        r = self.db.list_employees(search="sharma")
        self.assertEqual(r["total"], 1)
        rows = self.db.list_employees(sort="salary", order="desc")["items"]
        self.assertEqual(rows[0]["salary"], max(row["salary"] for row in rows))
        # A made-up sort column falls back to id instead of reaching the SQL.
        self.db.list_employees(sort="salary; DROP TABLE employees")

    def test_sql_console_is_read_only(self):
        r = self.db.run_readonly_query("SELECT COUNT(*) AS n FROM employees")
        self.assertEqual(r["columns"], ["n"])
        for sql in ["DELETE FROM employees", "DROP TABLE employees",
                    "UPDATE employees SET salary = 0", "INSERT INTO articles (title) VALUES ('x')",
                    "PRAGMA table_info(employees)", "ATTACH DATABASE 'x.db' AS x",
                    "SELECT 1; DELETE FROM employees"]:
            with self.subTest(sql=sql), self.assertRaises(ValidationError):
                self.db.run_readonly_query(sql)
        self.assertGreater(self.db.list_employees()["total"], 0)

    def test_sql_console_stops_runaway_queries(self):
        with self.assertRaises(ValidationError):
            self.db.run_readonly_query(
                "WITH RECURSIVE c(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM c) SELECT MAX(x) FROM c")


class Client:
    """A tiny browser stand-in: remembers its session cookie and CSRF token."""

    def __init__(self, base):
        self.base = base
        self.cookie = None
        self.csrf = None

    def call(self, path, method="GET", body=None, csrf=True, content_type="application/json"):
        data = json.dumps(body).encode() if body is not None else None
        headers = {"Content-Type": content_type}
        if self.cookie:
            headers["Cookie"] = self.cookie
        if csrf and self.csrf:
            headers["X-CSRF-Token"] = self.csrf
        req = urllib.request.Request(self.base + path, data=data, method=method, headers=headers)
        try:
            res = urllib.request.urlopen(req)
        except urllib.error.HTTPError as err:
            res = err
        with res:
            raw = res.read()
            self.last_headers = res.headers
            cookie = res.headers.get("Set-Cookie")
            if cookie:
                value = cookie.split(";")[0]
                self.cookie = None if value.endswith("=") else value
            is_json = res.headers.get_content_type() == "application/json"
            payload = json.loads(raw) if is_json else raw.decode()
            if is_json and isinstance(payload, dict) and payload.get("csrf"):
                self.csrf = payload["csrf"]
            return res.status, payload

    def login(self, username, password):
        return self.call("/api/auth/login", "POST", {"username": username, "password": password})


ADMIN = {"username": "admin", "display_name": "Ada Admin", "password": "correct horse battery"}


class ServerTestCase(unittest.TestCase):
    """Starts the real server on a free port with a fresh database and an admin account."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.server = app.create_server("127.0.0.1", 0, Path(cls.tmp.name) / "api.db", quiet=True,
                                       claude_client_factory=getattr(cls, "claude_factory", None))
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.admin = Client(cls.base)
        status, state = cls.admin.call("/api/auth/setup", "POST", ADMIN)
        assert status == 200 and state["user"]["role"] == "admin", state

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.tmp.cleanup()

    def new_user(self, username, role):
        password = "blue river stone 42"
        status, _ = self.admin.call("/api/users", "POST",
                                    {"username": username, "role": role, "password": password})
        self.assertEqual(status, 201)
        client = Client(self.base)
        self.assertEqual(client.login(username, password)[0], 200)
        return client, password


class ApiTests(ServerTestCase):
    def call(self, *args, **kwargs):
        return self.admin.call(*args, **kwargs)

    def test_frontend_is_served_with_security_headers(self):
        status, html = Client(self.base).call("/")
        self.assertEqual(status, 200)
        self.assertIn("MFRP Web Lab", html)
        headers = self.admin.last_headers
        self.assertIn("default-src 'self'", headers["Content-Security-Policy"])
        self.assertEqual(headers["X-Frame-Options"], "DENY")

    def test_playground_sandbox_has_its_own_locked_down_headers(self):
        client = Client(self.base)
        status, html = client.call("/sandbox.html")
        self.assertEqual(status, 200)
        self.assertIn("postMessage", html)
        csp = client.last_headers["Content-Security-Policy"]
        # The sandbox directive gives the page an opaque origin even if opened directly,
        # so playground code can never reach the app's cookies or API.
        self.assertIn("sandbox allow-scripts allow-modals;", csp)
        self.assertNotIn("allow-same-origin", csp)
        self.assertIn("frame-ancestors 'self'", csp)
        self.assertIsNone(client.last_headers["X-Frame-Options"])  # it must load in the studio's iframe

    def test_python_worker_may_only_reach_the_pyodide_cdn(self):
        client = Client(self.base)
        status, _ = client.call("/js/python-worker.js")
        self.assertEqual(status, 200)
        csp = client.last_headers["Content-Security-Policy"]
        self.assertIn("connect-src https://cdn.jsdelivr.net", csp)
        self.assertIn("'wasm-unsafe-eval'", csp)
        self.assertNotIn("connect-src 'self'", csp)  # no way to call the app's API from Python

    def test_other_files_keep_the_strict_policy(self):
        client = Client(self.base)
        for path in ("/js/app.js", "/js/bdai-script.js", "/sandbox.html/../index.html"):
            with self.subTest(path=path):
                client.call(path)
                self.assertIn("default-src 'self'", client.last_headers["Content-Security-Policy"])
                self.assertNotIn("sandbox", client.last_headers["Content-Security-Policy"])

    def test_overview(self):
        status, data = self.call("/api/overview")
        self.assertEqual(status, 200)
        self.assertEqual(len(data["projects"]), 5)

    def test_employee_lifecycle_is_logged(self):
        status, created = self.call("/api/employees", "POST", NEW_EMPLOYEE)
        self.assertEqual(status, 201)
        status, fetched = self.call(f"/api/employees/{created['id']}")
        self.assertEqual(fetched["last_name"], "Person")
        status, _ = self.call(f"/api/employees/{created['id']}", "PUT", {**NEW_EMPLOYEE, "role": "Lead"})
        self.assertEqual(status, 200)
        status, _ = self.call(f"/api/employees/{created['id']}", "DELETE")
        self.assertEqual(status, 200)
        status, _ = self.call(f"/api/employees/{created['id']}")
        self.assertEqual(status, 404)
        actions = [a["action"] for a in self.call("/api/activity?limit=10")[1]["items"]]
        for action in ("Added employee", "Edited employee", "Deleted employee"):
            self.assertIn(action, actions)

    def test_errors(self):
        self.assertEqual(self.call("/api/employees", "POST", {"first_name": ""})[0], 400)
        self.assertEqual(self.call("/api/nothing-here")[0], 404)
        self.assertEqual(self.call("/api/overview", "DELETE")[0], 405)
        self.assertEqual(self.call("/api/experiments/unknown", "POST", {})[0], 404)
        self.assertEqual(self.call("/api/math/number?n=abc")[0], 400)

    def test_csv_export(self):
        status, text = self.call("/api/employees/export")
        self.assertEqual(status, 200)
        self.assertTrue(text.startswith("id,first_name"))

    def test_project_endpoints(self):
        self.assertEqual(self.call("/api/math/plot", "POST", {"expr": "sin(x)"})[0], 200)
        self.assertEqual(self.call("/api/experiments/dice", "POST", {"trials": 100})[0], 200)
        self.assertEqual(self.call("/api/sql", "POST", {"sql": "SELECT 1"})[1]["rows"], [[1]])
        status, data = self.call("/api/datasets/employees")
        self.assertEqual(self.call("/api/datasets/analyse", "POST", {"csv": data["csv"]})[0], 200)
        self.assertEqual(self.call("/api/tools/text", "POST", {"action": "hash", "text": "a"})[0], 200)
        self.assertEqual(self.call("/api/articles")[0], 200)

    def test_sql_console_hides_accounts(self):
        status, data = self.call("/api/sql", "POST", {"sql": "SELECT password_hash FROM users"})
        self.assertEqual(status, 400)
        tables = [t["table"] for t in self.call("/api/sql/tables")[1]["tables"]]
        self.assertNotIn("users", tables)
        self.assertNotIn("sessions", tables)
        self.assertNotIn("bdai_scripts", tables)
        self.assertEqual(self.call("/api/sql", "POST", {"sql": "SELECT source FROM bdai_scripts"})[0], 400)

    def test_saved_bdai_scripts_are_private(self):
        alice, _ = self.new_user("alice_scripts", "viewer")
        bob, _ = self.new_user("bob_scripts", "viewer")
        status, saved = alice.call("/api/bdai/scripts", "POST",
                                   {"name": "  My   maths ", "source": "define sq(n) { return n * n }"})
        self.assertEqual(status, 201)
        self.assertEqual(saved["name"], "My maths")                 # spaces tidied
        status, again = alice.call("/api/bdai/scripts", "POST", {"name": "My maths", "source": "x = 1"})
        self.assertEqual((again["id"], again["source"]), (saved["id"], "x = 1"))   # same name: replaced
        self.assertEqual([s["name"] for s in alice.call("/api/bdai/scripts")[1]["items"]], ["My maths"])
        self.assertEqual(bob.call("/api/bdai/scripts")[1]["items"], [])          # Bob can't see it
        self.assertEqual(bob.call(f"/api/bdai/scripts/{saved['id']}", "DELETE")[0], 404)
        self.assertEqual(alice.call("/api/bdai/scripts", "POST", {"name": " ", "source": ""})[0], 400)
        self.assertEqual(alice.call("/api/bdai/scripts", "POST", {"name": "x" * 61, "source": ""})[0], 400)
        self.assertEqual(alice.call("/api/bdai/scripts", "POST", {"name": "n", "source": 5})[0], 400)
        self.assertEqual(alice.call("/api/bdai/scripts", "POST", {"name": "n", "source": "s"}, csrf=False)[0], 403)
        self.assertEqual(alice.call(f"/api/bdai/scripts/{saved['id']}", "DELETE")[0], 200)
        self.assertEqual(alice.call("/api/bdai/scripts")[1]["items"], [])


class AuthApiTests(ServerTestCase):
    def test_everything_needs_sign_in(self):
        anon = Client(self.base)
        status, state = anon.call("/api/auth/status")
        self.assertEqual((status, state["user"], state["setup_required"]), (200, None, False))
        for path in ["/api/overview", "/api/employees", "/api/employees/export", "/api/articles",
                     "/api/activity", "/api/users"]:
            with self.subTest(path=path):
                self.assertEqual(anon.call(path)[0], 401)
        self.assertEqual(anon.call("/api/sql", "POST", {"sql": "SELECT 1"})[0], 401)

    def test_setup_only_works_once(self):
        status, _ = Client(self.base).call("/api/auth/setup", "POST",
                                           {"username": "intruder", "password": "another long password"})
        self.assertEqual(status, 403)

    def test_wrong_password_and_lockout(self):
        client = Client(self.base)
        _, password = self.new_user("locky", "viewer")
        for _ in range(5):
            self.assertEqual(client.login("locky", "wrong password!!")[0], 401)
        # Locked now, even with the right password.
        self.assertEqual(client.login("locky", password)[0], 429)
        # Unknown usernames get the same answer as wrong passwords.
        self.assertEqual(client.call("/api/auth/login", "POST",
                                     {"username": "nobody", "password": "whatever123"})[1]["error"],
                         "Wrong username or password")

    def test_changes_need_the_csrf_token(self):
        status, _ = self.admin.call("/api/employees", "POST", NEW_EMPLOYEE, csrf=False)
        self.assertEqual(status, 403)

    def test_requests_must_be_json(self):
        status, _ = Client(self.base).call("/api/auth/login", "POST", {"username": "a"},
                                           content_type="text/plain")
        self.assertEqual(status, 415)

    def test_roles(self):
        viewer, _ = self.new_user("vera", "viewer")
        editor, _ = self.new_user("eddie", "editor")
        # Viewers can read and use tools, but not change data.
        self.assertEqual(viewer.call("/api/employees")[0], 200)
        self.assertEqual(viewer.call("/api/tools/text", "POST", {"action": "stats", "text": "hi"})[0], 200)
        self.assertEqual(viewer.call("/api/employees", "POST", NEW_EMPLOYEE)[0], 403)
        self.assertEqual(viewer.call("/api/articles/1", "DELETE")[0], 403)
        # Editors can change data, but not manage users.
        status, emp = editor.call("/api/employees", "POST", {**NEW_EMPLOYEE, "email": "ed@example.com"})
        self.assertEqual(status, 201)
        self.assertEqual(editor.call("/api/users")[0], 403)
        self.assertEqual(editor.call("/api/users", "POST",
                                     {"username": "sneaky", "role": "admin", "password": "long password 123"})[0], 403)
        # Non-admins don't see sign-in events in the activity feed.
        actions = {a["action"] for a in viewer.call("/api/activity?limit=100")[1]["items"]}
        self.assertNotIn("Signed in", actions)
        self.assertIn("Added employee", actions)

    def test_role_change_signs_user_out(self):
        promo, _ = self.new_user("promo", "viewer")
        uid = next(u["id"] for u in self.admin.call("/api/users")[1]["users"] if u["username"] == "promo")
        self.assertEqual(self.admin.call(f"/api/users/{uid}", "PUT", {"role": "editor"})[0], 200)
        self.assertEqual(promo.call("/api/overview")[0], 401)

    def test_deactivated_user_cannot_sign_in(self):
        gone, password = self.new_user("gone", "viewer")
        uid = next(u["id"] for u in self.admin.call("/api/users")[1]["users"] if u["username"] == "gone")
        self.assertEqual(self.admin.call(f"/api/users/{uid}", "PUT", {"active": False})[0], 200)
        self.assertEqual(gone.call("/api/overview")[0], 401)
        self.assertEqual(Client(self.base).login("gone", password)[0], 401)

    def test_admin_cannot_lock_themselves_out(self):
        me = self.admin.call("/api/auth/status")[1]["user"]
        self.assertEqual(self.admin.call(f"/api/users/{me['id']}", "PUT", {"role": "viewer"})[0], 400)
        self.assertEqual(self.admin.call(f"/api/users/{me['id']}", "PUT", {"active": False})[0], 400)
        self.assertEqual(self.admin.call(f"/api/users/{me['id']}", "DELETE")[0], 400)

    def test_password_change_signs_out_other_sessions(self):
        laptop, password = self.new_user("pat", "viewer")
        phone = Client(self.base)
        phone.login("pat", password)
        status, _ = laptop.call("/api/auth/password", "POST",
                                {"current_password": "wrong", "new_password": "brand new password 9"})
        self.assertEqual(status, 400)
        status, _ = laptop.call("/api/auth/password", "POST",
                                {"current_password": password, "new_password": "brand new password 9"})
        self.assertEqual(status, 200)
        self.assertEqual(laptop.call("/api/overview")[0], 200)  # this session stays
        self.assertEqual(phone.call("/api/overview")[0], 401)   # the other one ended
        self.assertEqual(Client(self.base).login("pat", "brand new password 9")[0], 200)

    def test_logout(self):
        client, _ = self.new_user("leaver", "viewer")
        self.assertEqual(client.call("/api/auth/logout", "POST", {})[0], 200)
        self.assertIsNone(client.cookie)
        self.assertEqual(client.call("/api/overview")[0], 401)

    def test_database_stores_no_passwords_or_tokens(self):
        token = self.admin.cookie.split("=", 1)[1]
        raw = (Path(self.tmp.name) / "api.db").read_bytes()
        self.assertNotIn(ADMIN["password"].encode(), raw)
        self.assertNotIn(token.encode(), raw)


class AuthUnitTests(unittest.TestCase):
    def test_hash_and_verify(self):
        stored = auth.hash_password("a fine password")
        self.assertTrue(stored.startswith("scrypt$"))
        self.assertTrue(auth.verify_password("a fine password", stored))
        self.assertFalse(auth.verify_password("a fine passworD", stored))
        self.assertNotEqual(stored, auth.hash_password("a fine password"))  # random salt
        self.assertFalse(auth.verify_password("x", "garbage"))

    def test_password_rules(self):
        for bad in ["short", "password123", "aaaaaaaaaaaa", "alice-is-great-99"]:
            with self.subTest(bad=bad), self.assertRaises(ValidationError):
                auth.check_password_rules(bad, "alice")
        auth.check_password_rules("tea at four o'clock", "alice")


if __name__ == "__main__":
    unittest.main()


# ---------------------------------------------------------------------- people analytics

def by_email(db, email):
    return next(e for e in db.all_employees() if e["email"] == email)


class PeopleTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.tmp.name) / "people.db")

    def tearDown(self):
        self.tmp.cleanup()

    def test_sample_org_chart(self):
        org = people.org_chart(self.db.all_employees())
        self.assertEqual(len(org["tree"]), 1)
        top = org["tree"][0]
        self.assertEqual(top["name"], "Aditya Kulkarni")
        self.assertEqual(top["team_size"], 13)
        self.assertEqual(top["direct_reports"], 4)
        self.assertEqual(org["summary"], {"people": 14, "managers": 5, "avg_span": 2.6,
                                          "max_span": 5, "levels": 3})
        payroll = sum(e["salary"] for e in self.db.all_employees())
        self.assertEqual(top["team_payroll"] + top["salary"], payroll)

    def test_manager_name_is_listed(self):
        aarav = self.db.get_employee(by_email(self.db, "aarav.sharma@example.com")["id"])
        self.assertEqual(aarav["manager_name"], "Vikram Singh")

    def test_manager_rules(self):
        top = by_email(self.db, "aditya.kulkarni@example.com")
        aarav = by_email(self.db, "aarav.sharma@example.com")
        with self.assertRaisesRegex(ValidationError, "own manager"):
            self.db.update_employee(top["id"], {**top, "manager_id": top["id"]})
        with self.assertRaisesRegex(ValidationError, "loop"):
            self.db.update_employee(top["id"], {**top, "manager_id": aarav["id"]})
        with self.assertRaisesRegex(ValidationError, "does not exist"):
            self.db.create_employee({**NEW_EMPLOYEE, "manager_id": 9999})
        with self.assertRaises(ValidationError):
            self.db.create_employee({**NEW_EMPLOYEE, "manager_id": "boss"})
        new = self.db.create_employee({**NEW_EMPLOYEE, "manager_id": str(aarav["id"])})
        self.assertEqual(new["manager_id"], aarav["id"])
        self.assertEqual(new["manager_name"], "Aarav Sharma")

    def test_deleting_a_manager_moves_reports_up(self):
        vikram = by_email(self.db, "vikram.singh@example.com")
        self.db.delete_employee(vikram["id"])
        aarav = by_email(self.db, "aarav.sharma@example.com")
        self.assertEqual(aarav["manager_id"], vikram["manager_id"])
        self.assertEqual(len(people.org_chart(self.db.all_employees())["tree"]), 1)

    def test_old_database_gets_manager_column(self):
        path = Path(self.tmp.name) / "old.db"
        conn = sqlite3.connect(path)
        conn.executescript("""
            CREATE TABLE employees (id INTEGER PRIMARY KEY AUTOINCREMENT, first_name TEXT NOT NULL,
              last_name TEXT NOT NULL, email TEXT NOT NULL UNIQUE, department TEXT NOT NULL,
              role TEXT NOT NULL, salary REAL NOT NULL, hire_date TEXT NOT NULL,
              project TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
            INSERT INTO employees (first_name, last_name, email, department, role, salary, hire_date, project)
              VALUES ('Aditya', 'Kulkarni', 'aditya.kulkarni@example.com', 'Ops', 'PM', 1, '2020-01-01',
                      'BDAI Mathopea'),
                     ('Sara', 'Khan', 'sara.khan@example.com', 'Content', 'KM', 1, '2020-01-01', ''),
                     ('Own', 'Person', 'own@example.com', 'Content', 'KM', 1, '2020-01-01', '');
        """)
        conn.close()
        db = Database(path)
        self.assertEqual(by_email(db, "sara.khan@example.com")["manager_id"],
                         by_email(db, "aditya.kulkarni@example.com")["id"])
        self.assertIsNone(by_email(db, "own@example.com")["manager_id"])
        self.assertEqual(db.list_employees()["total"], 3)  # no sample rows added
        # The studio is now called Mathopea; BDAI is the parent company.
        self.assertEqual(by_email(db, "aditya.kulkarni@example.com")["project"], "Mathopea")

    def test_loops_in_data_still_show_everyone(self):
        rows = [{"id": 1, "first_name": "A", "last_name": "A", "role": "r", "department": "d",
                 "salary": 1, "manager_id": 2},
                {"id": 2, "first_name": "B", "last_name": "B", "role": "r", "department": "d",
                 "salary": 1, "manager_id": 1}]
        org = people.org_chart(rows)
        names = [n["name"] for n in org["tree"]] + [r["name"] for n in org["tree"] for r in n["reports"]]
        self.assertEqual(sorted(names), ["A A", "B B"])

    def test_salary_bands(self):
        bands = people.salary_bands(self.db.all_employees())
        engineering = next(b for b in bands["bands"] if b["group"] == "Engineering")
        self.assertEqual((engineering["min"], engineering["median"], engineering["max"]),
                         (57000, 72000, 98000))
        self.assertEqual((engineering["q1"], engineering["q3"]), (68000, 84000))
        flagged = {f["name"]: f["flag"] for f in bands["flagged"]}
        self.assertEqual(flagged["Vikram Singh"], "above")
        self.assertEqual(flagged["Tara Joshi"], "below")
        by_role = people.salary_bands(self.db.all_employees(), "role")
        self.assertEqual(by_role["flagged"], [])  # groups of one are never flagged
        with self.assertRaises(ValidationError):
            people.salary_bands([], "salary; DROP")

    def test_hiring_trends(self):
        t = people.hiring_trends(self.db.all_employees(), today=people.date(2026, 1, 1))
        self.assertEqual(t["years"][0], 2016)
        self.assertEqual(t["years"][-1], 2026)
        self.assertEqual(t["by_year"][-1]["headcount"], 14)
        self.assertEqual(sum(y["hires"] for y in t["by_year"]), 14)
        self.assertEqual(t["by_year"][0]["by_department"]["Operations"], 1)
        self.assertEqual(people.hiring_trends([])["by_year"], [])

    def test_plan_raise_hires_departures_and_budget(self):
        staff = self.db.all_employees()
        payroll = sum(e["salary"] for e in staff)
        r = people.plan_headcount(staff, {"raise_pct": 10})
        self.assertAlmostEqual(r["totals"]["new_payroll"], payroll * 1.1, places=2)
        self.assertIsNone(r["budget"])

        r = people.plan_headcount(staff, {
            "raise_pct": 0, "budget": payroll + 100000,
            "hires": {"Engineering": {"count": 2}, "Design": {"count": 1, "salary": 60000}},
            "departures": {"Content": 1}})
        eng = next(d for d in r["departments"] if d["department"] == "Engineering")
        self.assertEqual(eng["hire_salary"], 72000)           # the department median
        self.assertEqual(eng["new_headcount"], 7)
        content = next(d for d in r["departments"] if d["department"] == "Content")
        self.assertEqual(content["new_payroll"], 58500)       # one average salary leaves
        self.assertEqual(r["totals"]["new_headcount"], 16)
        self.assertEqual(r["totals"]["new_payroll"], payroll + 144000 + 60000 - 58500)
        self.assertFalse(r["budget"]["within"])
        self.assertEqual(r["budget"]["cuts_needed"], 1)

        r = people.plan_headcount(staff, {"budget": payroll + 150000})
        self.assertTrue(r["budget"]["within"])
        self.assertEqual(r["budget"]["hires_that_fit"], int(150000 // (payroll / 14)))

    def test_plan_rejects_bad_input(self):
        staff = self.db.all_employees()
        for scenario in [{"raise_pct": "lots"}, {"raise_pct": 500}, {"budget": -1},
                         {"hires": {"Design": {"count": 1}}},          # new dept needs a salary
                         {"hires": {"Engineering": {"count": -2}}}, {"hires": ["x"]},
                         {"hires": {"": {"count": 1, "salary": 1}}}, "not an object"]:
            with self.subTest(scenario=scenario), self.assertRaises(ValidationError):
                people.plan_headcount(staff, scenario)


# ---------------------------------------------------------------------- ask your data

def tool_use(name, tool_input, block_id):
    return SimpleNamespace(type="tool_use", name=name, input=tool_input, id=block_id)


def reply(*blocks, stop_reason="tool_use", model=ask.MODEL, stop_details=None):
    return SimpleNamespace(content=list(blocks), stop_reason=stop_reason, model=model,
                           stop_details=stop_details)


def answer(text, sql, chart_type="none", x="", y=""):
    return tool_use("show_answer", {"answer": text, "sql": sql,
                                    "chart": {"type": chart_type, "x": x, "y": y}}, "final")


class FakeClaude:
    """Stands in for anthropic.Anthropic(): plays back scripted replies."""

    def __init__(self, replies=()):
        self.replies = list(replies)
        self.requests = []
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self.create))

    def create(self, **kwargs):
        self.requests.append({**kwargs, "messages": list(kwargs["messages"])})
        if not self.replies:
            raise AssertionError("Claude was called more times than scripted")
        return self.replies.pop(0)


class AskTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.tmp.name) / "ask.db")
        self.claude = FakeClaude()
        self.asker = ask.Asker(self.db, lambda: self.claude)

    def tearDown(self):
        self.tmp.cleanup()

    def test_question_is_answered_from_the_database(self):
        sql = ("SELECT department, ROUND(AVG(salary)) AS avg_salary FROM employees"
               " GROUP BY department ORDER BY avg_salary DESC")
        self.claude.replies = [
            reply(SimpleNamespace(type="text", text="Let me look."),
                  tool_use("run_sql", {"sql": sql}, "t1")),
            reply(answer("Operations pays most.", sql, "bar", "department", "avg_salary")),
        ]
        r = self.asker.ask("Which department pays most?", user_id=1)
        self.assertEqual(r["answer"], "Operations pays most.")
        self.assertEqual(r["result"]["rows"][0], ["Operations", 85000.0])
        self.assertEqual(r["chart"], {"type": "bar", "x": "department", "y": "avg_salary"})
        self.assertEqual(r["steps"], [{"sql": sql, "rows": 5, "error": ""}])

        first, second = self.claude.requests
        self.assertEqual(first["model"], "claude-opus-5-5")
        self.assertEqual(first["fallbacks"], "default")
        self.assertIn("server-side-fallback-2026-07-01", first["betas"])
        self.assertTrue(all(t["strict"] for t in first["tools"]))
        self.assertIn("employees(", first["system"])
        self.assertNotIn("users(", first["system"])         # private tables are not described
        result_turn = second["messages"][-1]["content"][0]
        self.assertEqual(result_turn["tool_use_id"], "t1")
        self.assertFalse(result_turn["is_error"])
        self.assertIn("Operations", result_turn["content"])

    def test_sql_errors_and_private_tables_go_back_to_claude(self):
        self.claude.replies = [
            reply(tool_use("run_sql", {"sql": "SELECT password_hash FROM users"}, "t1"),
                  tool_use("run_sql", {"sql": "DELETE FROM employees"}, "t2")),
            reply(answer("I can't see that.", "")),
        ]
        r = self.asker.ask("Show passwords", user_id=1)
        results = self.claude.requests[1]["messages"][-1]["content"]
        self.assertEqual([x["is_error"] for x in results], [True, True])
        self.assertIsNone(r["result"])
        self.assertTrue(all(step["error"] for step in r["steps"]))
        self.assertEqual(self.db.list_employees()["total"], 14)

    def test_bad_chart_columns_are_dropped(self):
        sql = "SELECT first_name, role FROM employees"
        self.claude.replies = [reply(answer("Names.", sql, "bar", "first_name", "role"))]
        self.assertIsNone(self.asker.ask("Names?", user_id=1)["chart"])
        self.claude.replies = [reply(answer("Names.", sql, "bar", "nope", "role"))]
        self.assertIsNone(self.asker.ask("Names?", user_id=1)["chart"])

    def test_plain_text_reply_and_refusal(self):
        self.claude.replies = [reply(SimpleNamespace(type="text", text="Hello."), stop_reason="end_turn")]
        self.assertEqual(self.asker.ask("Hi", user_id=1)["answer"], "Hello.")
        self.claude.replies = [reply(stop_reason="refusal",
                                     stop_details=SimpleNamespace(category="cyber", explanation="Nope."))]
        with self.assertRaisesRegex(ask.AskError, "declined"):
            self.asker.ask("Something odd", user_id=1)

    def test_too_many_steps(self):
        self.claude.replies = [reply(tool_use("run_sql", {"sql": "SELECT 1"}, f"t{i}"))
                               for i in range(ask.MAX_STEPS)]
        with self.assertRaisesRegex(ask.AskError, "too many steps"):
            self.asker.ask("Loop forever", user_id=1)

    def test_input_checks_and_rate_limit(self):
        with self.assertRaises(ValidationError):
            self.asker.ask("   ", user_id=1)
        with self.assertRaises(ValidationError):
            self.asker.ask("x" * 501, user_id=1)
        self.claude.replies = [reply(answer("ok", "")) for _ in range(ask.ASKS_PER_HOUR)]
        for _ in range(ask.ASKS_PER_HOUR):
            self.asker.ask("q", user_id=7)
        with self.assertRaises(ask.RateLimited):
            self.asker.ask("q", user_id=7)

    def test_unavailable_without_sdk_or_credentials(self):
        def missing():
            raise ask.AskUnavailable("not installed")
        asker = ask.Asker(self.db, missing)
        self.assertFalse(asker.status()["available"])
        with self.assertRaises(ask.AskUnavailable):
            asker.ask("q", user_id=1)
        self.assertTrue(self.asker.status()["available"])


class PeopleAndAskApiTests(ServerTestCase):
    claude = FakeClaude()
    claude_factory = staticmethod(lambda: PeopleAndAskApiTests.claude)

    def test_people_endpoints(self):
        for path in ["/api/people/org", "/api/people/bands?group_by=project",
                     "/api/people/trends", "/api/employees/names"]:
            with self.subTest(path=path):
                self.assertEqual(self.admin.call(path)[0], 200)
        self.assertEqual(self.admin.call("/api/people/bands?group_by=x")[0], 400)
        status, plan = self.admin.call("/api/people/plan", "POST", {"raise_pct": 5, "budget": 2000000})
        self.assertEqual(status, 200)
        self.assertTrue(plan["budget"]["within"])
        self.assertEqual(self.admin.call("/api/people/plan", "POST", {"raise_pct": "x"})[0], 400)

    def test_manager_loop_is_rejected_by_api(self):
        status, staff = self.admin.call("/api/employees?limit=100")
        top = next(e for e in staff["items"] if e["manager_id"] is None)
        report = next(e for e in staff["items"] if e["manager_id"] == top["id"])
        status, data = self.admin.call(f"/api/employees/{top['id']}", "PUT",
                                       {**top, "manager_id": report["id"]})
        self.assertEqual(status, 400)
        self.assertIn("loop", data["error"])

    def test_viewer_can_ask_and_it_is_logged(self):
        viewer, _ = self.new_user("asker", "viewer")
        self.assertTrue(viewer.call("/api/ask/status")[1]["available"])
        self.claude.replies = [reply(answer("There are 14.", "SELECT COUNT(*) AS n FROM employees"))]
        status, data = viewer.call("/api/ask", "POST", {"question": "How many employees?"})
        self.assertEqual(status, 200)
        self.assertEqual(data["result"]["rows"], [[14]])
        status, log = self.admin.call("/api/activity")
        self.assertTrue(any(item["action"] == "Asked Claude" for item in log["items"]))
        self.claude.replies = [reply(stop_reason="refusal")]
        self.assertEqual(viewer.call("/api/ask", "POST", {"question": "x"})[0], 502)
        self.assertEqual(Client(self.base).call("/api/ask", "POST", {"question": "x"})[0], 401)


class AskUnavailableApiTests(ServerTestCase):
    def test_ask_explains_setup_when_sdk_is_missing(self):
        try:
            import anthropic  # noqa: F401
            self.skipTest("the anthropic package is installed here")
        except ImportError:
            pass
        status, data = self.admin.call("/api/ask/status")
        self.assertFalse(data["available"])
        self.assertIn("not installed", data["reason"])
        self.assertIn("pip install anthropic", data["help"])
        status, data = self.admin.call("/api/ask", "POST", {"question": "How many?"})
        self.assertEqual(status, 503)
        self.assertTrue(data["setup"])
        self.assertIn("ant auth login", data["error"])


@unittest.skipUnless(shutil.which("node"), "Node.js is not installed")
class BdaiScriptTests(unittest.TestCase):
    """Runs the BDAI Script interpreter's own tests (tests/bdai_script.test.mjs) under Node."""

    def test_interpreter(self):
        root = Path(__file__).resolve().parent.parent
        result = subprocess.run(["node", "--test", "tests/bdai_script.test.mjs"], cwd=root,
                                capture_output=True, text=True, timeout=120)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
