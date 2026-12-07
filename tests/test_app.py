"""Tests for the backend modules and the HTTP API.

Run with:  python3 -m unittest discover -s tests -v
"""

import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

import app
from backend import auth, datalab, experimentium, mathopea, techenhance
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
        cls.server = app.create_server("127.0.0.1", 0, Path(cls.tmp.name) / "api.db", quiet=True)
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
