"""
tests/test_brain.py -- The Data Brain: parsing, both models, the answer engine, the API.

The answer tests recompute every number by hand from the sample tables, so
a wrong filter or group-by is caught even when the sentence reads well.
"""

import random
import unittest

from bdai.brain import columns as C
from bdai.brain import questions as Q
from bdai.brain import samples
from bdai.brain import train as T
from bdai.brain.model import get_brain
from bdai.brain.net import sparse_predict_proba, train_sparse_mlp
from tests.test_server import ServerTestCase


def employees():
    header, rows = samples.build("employees")
    return get_brain().understand(header, rows, "employees.csv"), header, rows


class ParsingTests(unittest.TestCase):
    def test_parse_number(self):
        cases = {"$1,234.50": 1234.5, "45%": 45.0, "(12)": -12.0, "€99": 99.0, "1e3": 1000.0,
                 "-$5": -5.0, "abc": None, "": None, "12 USD": 12.0, "1,2": None}
        for raw, want in cases.items():
            with self.subTest(raw=raw):
                self.assertEqual(C.parse_number(raw), want)

    def test_date_format_is_chosen_per_column(self):
        self.assertEqual(C.detect_date_format(["03/04/2024", "25/12/2023", "01/01/2024"]), "%d/%m/%Y")
        self.assertEqual(C.detect_date_format(["12/25/2023", "03/04/2024"]), "%m/%d/%Y")
        self.assertEqual(C.detect_date_format(["2024-01-05", "2023-11-30"]), "%Y-%m-%d")
        self.assertIsNone(C.detect_date_format(["12", "40", "7"]))

    def test_header_tokens(self):
        self.assertEqual(C.header_tokens("annualSalary_USD"), ["annual", "salary", "usd"])
        self.assertEqual(C.header_tokens("Categories"), ["category"])
        self.assertEqual(C.header_tokens("status"), ["status"])

    def test_template_expansion(self):
        rng = random.Random(1)
        seen = {Q.expand("(a|b) [c]", rng) for _ in range(40)}
        self.assertEqual(seen, {"a", "b", "a c", "b c"})

    def test_question_normalisation(self):
        self.assertEqual(Q.tokenize("Orders over $50k?"), ["orders", "over", "50000"])
        self.assertEqual(Q.tokenize("revenue above 1,250"), ["revenue", "above", "1250"])


class SparseTrainerTests(unittest.TestCase):
    def test_sparse_training_matches_dense_prediction(self):
        rng = random.Random(0)
        X = [{0: 1.0, 3: 0.5} if rng.random() < 0.5 else {1: 1.0, 2: 0.3} for _ in range(80)]
        y = ["a" if 0 in x else "b" for x in X]
        model = train_sparse_mlp(X, y, 4, hidden=(6,), epochs=20, seed=0)
        dense = [[x.get(k, 0.0) for k in range(4)] for x in X]
        # the same weights in the library's MLPClassifier give the same probabilities
        for x, d in zip(X[:10], dense[:10]):
            for p, q in zip(sparse_predict_proba(model, x), model.predict_proba([d])[0]):
                self.assertAlmostEqual(p, q, places=9)
        self.assertEqual(model.score(dense, y), 1.0)
        self.assertLess(model.loss_history_[-1], model.loss_history_[0])


class ShippedModelTests(unittest.TestCase):
    """The trained weights in bdai/brain/models must still match the code."""

    @classmethod
    def setUpClass(cls):
        cls.brain = get_brain()

    def test_column_model_on_handwritten_columns(self):
        hand = samples.HANDWRITTEN_COLUMNS
        right = sum(self.brain.column_probabilities(h, v)[0][0] == t for h, v, t in hand)
        self.assertGreaterEqual(right / len(hand), 0.75)

    def test_column_meanings_of_the_sample_tables(self):
        total = right = 0
        for name in samples.SAMPLES:
            header, rows = samples.build(name)
            table = self.brain.understand(header, rows, name)
            for col in table.columns:
                total += 1
                right += col.type == samples.EXPECTED_TYPES[name][col.name]
        self.assertGreaterEqual(right / total, 0.85)

    def test_question_model_on_both_handwritten_sets(self):
        for items in (T.EVAL_QUESTIONS, T.FINAL_QUESTIONS):
            acc, _, _ = T.evaluate_question_set(self.brain.q_model, self.brain.q_vocab, items)
            self.assertGreaterEqual(acc, 0.85)

    def test_cards_report_the_shipped_scores(self):
        cards = self.brain.cards()
        self.assertIn("final_handwritten", cards["questions"]["accuracy"])
        self.assertEqual(cards["columns"]["architecture"][-1], len(C.TYPES))
        self.assertEqual(cards["questions"]["architecture"][-1], len(Q.INTENTS))

    def test_values_overrule_an_impossible_guess(self):
        table = self.brain.understand(["price"], [["Laptop"], ["Phone"], ["Tablet"]], "x.csv")
        self.assertNotIn(table.columns[0].type, C.NUMERIC_TYPES)

    def test_person_can_correct_a_column(self):
        header, rows = samples.build("employees")
        table = self.brain.understand(header, rows, "e.csv", {"age": "category"})
        self.assertEqual(table.find("age").type, "category")
        self.assertTrue(table.find("age").set_by_user)


class MentionTests(unittest.TestCase):
    def test_columns_values_and_numbers_become_placeholders(self):
        table, _, _ = employees()
        p = Q.find_mentions("Average salry of people in Sales hired after 2020", table)
        self.assertEqual(p.delex, ["average", "numcol", "of", "entity", "in", "value", "hired", "after", "yearnum"])
        self.assertEqual([m.kind for m in p.mentions], ["column", "entity", "value", "number"])

    def test_meaning_words_find_columns(self):
        table, _, _ = employees()
        p = Q.find_mentions("who earns the most?", table)
        found = {(m.kind, m.column.name) for m in p.mentions if m.column}
        self.assertEqual(found, {("who", "full_name"), ("implicit", "salary")})


class AnswerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.table, cls.header, cls.rows = employees()
        cls.brain = get_brain()
        h = cls.header
        cls.col = {name: h.index(name) for name in h}

    def ask(self, q):
        return self.brain.ask(self.table, q)

    def values(self, name, rows=None):
        j = self.col[name]
        return [float(r[j]) for r in (rows or self.rows) if r[j] != ""]

    def test_average_by_group_matches_by_hand(self):
        r = self.ask("average salary by department")
        self.assertEqual(r["understanding"]["intent"], "average")
        means = {}
        for row in self.rows:
            means.setdefault(row[self.col["department"]], []).append(float(row[self.col["salary"]]))
        best = max(means, key=lambda k: sum(means[k]) / len(means[k]))
        self.assertTrue(r["answer"].startswith(best))
        self.assertEqual(len(r["table"]["rows"]), len(means))
        self.assertIn(".groupby('department')['salary'].mean()", r["code"])

    def test_count_with_a_value_filter(self):
        r = self.ask("How many people work in Engineering?")
        n = sum(1 for row in self.rows if row[self.col["department"]] == "Engineering")
        self.assertEqual(r["value"], str(n))
        self.assertEqual(r["filters"], ["department = Engineering"])

    def test_numeric_and_year_filters(self):
        r = self.ask("how many employees earn more than 100000")
        self.assertEqual(r["matched_rows"], sum(1 for v in self.values("salary") if v > 100000))
        r = self.ask("how many employees were hired in 2022")
        self.assertEqual(r["matched_rows"], sum(1 for row in self.rows if row[self.col["hire_date"]].startswith("2022")))

    def test_yes_no_column_means_the_yes_rows(self):
        r = self.ask("how many employees are remote")
        self.assertEqual(r["matched_rows"], sum(1 for row in self.rows if row[self.col["remote"]] == "Yes"))

    def test_who_earns_the_most(self):
        r = self.ask("who earns the most?")
        top = max(self.rows, key=lambda row: float(row[self.col["salary"]]))
        self.assertTrue(r["answer"].startswith(top[self.col["full_name"]]))

    def test_rank_uses_the_requested_n(self):
        r = self.ask("top 3 employees by age")
        self.assertEqual(len(r["table"]["rows"]), 3)
        self.assertEqual(r["chart"]["type"], "bar")

    def test_outliers_find_the_planted_salary(self):
        r = self.ask("any weird salaries?")
        self.assertIn("412,000", r["answer"])

    def test_missing_values_are_counted(self):
        r = self.ask("Is any data missing?")
        self.assertEqual(r["value"], "3")

    def test_trend_counts_rows_when_no_number_is_named(self):
        r = self.ask("hires per year")
        self.assertEqual(r["understanding"]["intent"], "trend")
        self.assertEqual(r["chart"]["type"], "line")
        self.assertEqual(sum(r["chart"]["series"][next(iter(r["chart"]["series"]))]), len(self.rows))

    def test_drivers_trains_a_model(self):
        r = self.ask("What drives salary?")
        self.assertEqual(r["understanding"]["intent"], "drivers")
        self.assertEqual(r["model"]["metric"], "R²")
        self.assertGreater(r["model"]["score"], 0.3)
        self.assertEqual(r["table"]["rows"][0][0], "department")

    def test_forcing_another_reading(self):
        r = self.brain.ask(self.table, "salary by department", force_intent="total")
        self.assertEqual(r["understanding"]["intent"], "total")
        self.assertTrue(r["understanding"]["forced"])


class BrainApiTests(ServerTestCase):
    def test_understand_and_ask(self):
        _, _, sample = self.admin.get("/api/brain/sample/sales")
        status, _, info = self.admin.post("/api/brain/understand", {"csv": sample["csv"], "name": "sales.csv"})
        self.assertEqual(status, 200, info)
        self.assertEqual(info["entity"], "order")
        self.assertEqual({c["name"]: c["type"] for c in info["columns"]}["revenue"], "money")
        self.assertTrue(info["suggestions"])
        status, _, r = self.admin.post("/api/brain/ask", {"csv": sample["csv"], "name": "sales.csv",
                                                          "question": "revenue by region"})
        self.assertEqual(status, 200, r)
        self.assertEqual(r["understanding"]["intent"], "total")
        self.assertEqual(r["chart"]["type"], "bar")

    def test_bad_requests(self):
        csv = samples.as_csv("students")
        self.assertEqual(self.admin.post("/api/brain/ask", {"csv": csv, "question": ""})[0], 400)
        self.assertEqual(self.admin.post("/api/brain/ask", {"csv": csv, "question": "x" * 400})[0], 400)
        self.assertEqual(self.admin.post("/api/brain/ask", {"csv": csv, "question": "hi", "intent": "nope"})[0], 400)
        self.assertEqual(self.admin.get("/api/brain/sample/nope")[0], 404)

    def test_model_card_and_login_required(self):
        status, _, cards = self.admin.get("/api/brain/model")
        self.assertEqual(status, 200)
        self.assertGreater(cards["questions"]["training_examples"], 1000)
        from tests.test_server import Client
        self.assertEqual(Client(self.base).get("/api/brain/model")[0], 401)


if __name__ == "__main__":
    unittest.main()
