"""
bdai.brain.model -- The Data Brain: load the trained models and use them.

    brain = get_brain()
    table = brain.understand(header, rows, "sales.csv")   # model 1
    reply = brain.ask(table, "revenue by region")          # model 2 + answer engine

Two small networks, one pipeline:

    CSV ─► column model ─► meanings ─┐
                                     ├─► answer engine ─► sentence, chart, table, code
    question ─► find names/values ─► question model ─► intent ─┘
"""

from __future__ import annotations

import gzip
import json
import os
import threading

from ..ml.base import Estimator
from . import columns as C
from . import questions as Q
from .net import sparse_predict_proba
from .table import Table

MODEL_PATH = os.path.join(os.path.dirname(__file__), "models", "brain.json.gz")


class ModelMissing(RuntimeError):
    pass


class DataBrain:
    def __init__(self, path: str = MODEL_PATH):
        if not os.path.exists(path):
            raise ModelMissing("The Data Brain has not been trained yet. Run: python3 -m bdai.brain.train")
        opener = gzip.open if path.endswith(".gz") else open
        with opener(path, "rt", encoding="utf-8") as f:
            data = json.load(f)
        cols = data["columns"]
        if cols["feature_version"] != C.FEATURE_VERSION:
            raise ModelMissing("The column model is out of date with the code. Run: python3 -m bdai.brain.train")
        self.col_vocab = {t: i for i, t in enumerate(cols["vocab"])}
        self.col_buckets = cols["n_buckets"]
        self.col_model = Estimator.from_dict(cols["model"])
        self.col_card = cols["card"]
        qs = data["questions"]
        self.q_vocab = {t: i for i, t in enumerate(qs["vocab"])}
        self.q_model = Estimator.from_dict(qs["model"])
        self.q_card = qs["card"]
        self.trained_at = data.get("trained_at")

    # -- model 1 ------------------------------------------------------------
    def column_probabilities(self, header: str, values: list[str]) -> list[tuple[str, float]]:
        vec = C.column_features(header, values, self.col_vocab, self.col_buckets)
        probs = sparse_predict_proba(self.col_model, {k: v for k, v in enumerate(vec) if v})
        return sorted(zip(self.col_model.classes_, probs), key=lambda p: -p[1])

    def understand(self, header: list[str], rows: list[list[str]], name: str = "data.csv",
                   overrides: dict | None = None) -> Table:
        """Give every column a meaning.  `overrides` ({column: type}) are the
        person's corrections, which always win over the model."""
        table = Table(header, rows, name)
        overrides = overrides or {}
        for col in table.columns:
            ranked = self.column_probabilities(col.name, col.raw)
            allowed = _allowed_types(col.present())
            pick = next(((t, p) for t, p in ranked if t in allowed), ranked[0])
            col.type, col.confidence = pick
            col.alternatives = [{"type": t, "label": C.TYPES[t]["label"], "p": round(p, 3)}
                                for t, p in ranked[:3]]
            col.overruled = pick[0] != ranked[0][0]
            col.set_by_user = False
            if overrides.get(col.name) in C.TYPES:
                col.type, col.confidence, col.set_by_user = overrides[col.name], 1.0, True
        return table.finish()

    # -- model 2 ------------------------------------------------------------
    def intent_probabilities(self, delex: list[str]) -> list[tuple[str, float]]:
        x = Q.question_features(delex, self.q_vocab)
        probs = sparse_predict_proba(self.q_model, x)
        return sorted(zip(self.q_model.classes_, probs), key=lambda p: -p[1])

    def ask(self, table: Table, question: str, force_intent: str | None = None) -> dict:
        """Understand the question, then compute the answer.  `force_intent`
        lets the person correct the model ("I meant the total")."""
        from .answer import answer
        parsed = Q.find_mentions(question, table)
        ranked = self.intent_probabilities(parsed.delex)
        intent, confidence = ranked[0]
        if force_intent:
            intent = force_intent
            confidence = dict(ranked).get(force_intent, 0.0)
        reply = answer(table, parsed, intent)
        reply["understanding"] = {
            "intent": intent, "intent_label": Q.INTENTS[intent], "confidence": round(confidence, 4),
            "alternatives": [{"intent": i, "label": Q.INTENTS[i], "p": round(p, 4)} for i, p in ranked[:3]],
            "delexicalised": " ".join(parsed.delex),
            "mentions": [_mention_json(m) for m in parsed.mentions],
            "unsure": confidence < 0.5 and not force_intent,
            "forced": bool(force_intent),
        }
        return reply

    def cards(self) -> dict:
        return {"columns": self.col_card, "questions": self.q_card, "trained_at": self.trained_at,
                "types": [{"type": t, **v} for t, v in C.TYPES.items()],
                "intents": [{"intent": k, "label": v} for k, v in Q.INTENTS.items()]}


def _mention_json(m) -> dict:
    out = {"kind": m.kind, "text": None}
    if m.column is not None:
        out["column"] = m.column.name
        out["type"] = m.column.type
    if m.value is not None:
        out["value"] = m.value
    return out


def _allowed_types(present: list[str]) -> set:
    """Rule out meanings the values make impossible (constrained decoding)."""
    allowed = set(C.TYPE_NAMES)
    if not present:
        return allowed
    sample = present[:300]
    n = len(sample)
    nums = [C.parse_number(v) for v in sample]
    share = sum(1 for v in nums if v is not None) / n
    if share < 0.8:
        allowed -= C.NUMERIC_TYPES | {"year"}
    if share >= 0.95:
        allowed -= {"name", "place", "text", "email", "url"}
    numbers = [v for v in nums if v is not None]
    if numbers and not all(float(v).is_integer() and 1000 <= v <= 2200 for v in numbers):
        allowed.discard("year")
    if numbers and not all(float(v).is_integer() and 0 <= v <= 130 for v in numbers):
        allowed.discard("age")
    if not C.detect_date_format(sample):
        allowed.discard("date")
    if sum(1 for v in sample if "@" in v) < 0.5 * n:
        allowed.discard("email")
    return allowed


_brain = None
_lock = threading.Lock()


def get_brain() -> DataBrain:
    """Load once, reuse everywhere (the models are read-only, so threads can share them)."""
    global _brain
    if _brain is None:
        with _lock:
            if _brain is None:
                _brain = DataBrain()
    return _brain
