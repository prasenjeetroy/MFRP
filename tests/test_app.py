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
from backend import datalab, experimentium, mathopea, techenhance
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


class ApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.server = app.create_server("127.0.0.1", 0, Path(cls.tmp.name) / "api.db", quiet=True)
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.tmp.cleanup()

    def call(self, path, method="GET", body=None):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.base + path, data=data, method=method,
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req) as res:
                raw = res.read()
                is_json = res.headers.get_content_type() == "application/json"
                return res.status, json.loads(raw) if is_json else raw.decode()
        except urllib.error.HTTPError as err:
            return err.code, json.loads(err.read())

    def test_frontend_is_served(self):
        status, html = self.call("/")
        self.assertEqual(status, 200)
        self.assertIn("MFRP Web Lab", html)

    def test_overview(self):
        status, data = self.call("/api/overview")
        self.assertEqual(status, 200)
        self.assertEqual(len(data["projects"]), 5)

    def test_employee_lifecycle(self):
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


if __name__ == "__main__":
    unittest.main()
