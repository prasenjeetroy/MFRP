"""
bdai.brain.train -- Train both Data Brain models and write their weights.

    python3 -m bdai.brain.train            # about 3-6 minutes in pure Python
    python3 -m bdai.brain.train --quick    # a small, fast run for checking

Output: bdai/brain/models/brain.json.gz -- the vocabularies, the weights of
both networks and a MODEL CARD for each: how much data it saw, how it
scored, and on what.  Shipping trained weights (instead of training when
the server starts) is how real models are deployed: the server starts
instantly and every visitor gets the same, tested model.

Honest evaluation, three ways
-----------------------------
1. Held-out generated data.  20% of the generated examples are kept out
   of training.  High scores here only show the model learned the
   GENERATOR; they are an upper bound.
2. Hand-written examples.  Columns and questions written by a person,
   with wordings and formats the generator never produces
   (`samples.HANDWRITTEN_COLUMNS`, `EVAL_QUESTIONS` below).  This is the
   number that tells you how it does on real data.
3. A baseline.  The same features fed to Naive Bayes.  If the neural
   network can't beat it, the network isn't worth its cost.
"""

from __future__ import annotations

import argparse
import gzip
import json
import os
import random
import time
from collections import Counter

from ..ml import metrics
from ..ml.naive_bayes import MultinomialNB
from . import columns as C
from . import questions as Q
from . import samples
from .net import sparse_predict_proba, train_sparse_mlp
from .table import Table

MODEL_PATH = os.path.join(os.path.dirname(__file__), "models", "brain.json.gz")
N_BUCKETS = 48

# Questions written by hand, phrased differently from the templates.
# (sample, question, expected intent)
EVAL_QUESTIONS = [
    ("employees", "Give me the big picture of this file", "overview"),
    ("employees", "What's going on in this spreadsheet?", "overview"),
    ("sales", "I just uploaded this, what's in it?", "overview"),
    ("employees", "How many staff members do we have?", "count_rows"),
    ("employees", "How many people work in Engineering?", "count_rows"),
    ("sales", "How many orders were placed in total?", "count_rows"),
    ("sales", "Number of orders from the North region", "count_rows"),
    ("students", "How many students are in class 10A?", "count_rows"),
    ("employees", "How many employees earn more than 100000?", "count_rows"),
    ("employees", "headcount by department", "count_by"),
    ("sales", "Which product was ordered most often?", "count_by"),
    ("employees", "Which city has the most employees?", "count_by"),
    ("sales", "orders per payment method", "count_by"),
    ("students", "How many students in each class?", "count_by"),
    ("employees", "What's the mean salary?", "average"),
    ("employees", "Average pay in each department", "average"),
    ("students", "What's the average exam score for class 11B?", "average"),
    ("employees", "Which department pays the best on average?", "average"),
    ("employees", "How old is the average employee?", "average"),
    ("sales", "What's the typical number of units per order?", "average"),
    ("students", "Do students in 10A sleep more than others on average?", "average"),
    ("sales", "What was our total revenue?", "total"),
    ("sales", "Revenue by region", "total"),
    ("sales", "Which product brought in the most revenue?", "total"),
    ("sales", "How many units did we sell altogether?", "total"),
    ("employees", "What is the company's total payroll (sum of salaries)?", "total"),
    ("sales", "How much revenue came from Laptops?", "total"),
    ("employees", "Who is the best paid employee?", "highest"),
    ("employees", "Who earns the most?", "highest"),
    ("employees", "Who's the oldest person here?", "highest"),
    ("sales", "What was the biggest order by revenue?", "highest"),
    ("students", "Which student got the top exam score?", "highest"),
    ("employees", "What's the maximum salary in Sales?", "highest"),
    ("employees", "Who earns the least?", "lowest"),
    ("employees", "Who is the youngest?", "lowest"),
    ("students", "Which student studies the fewest hours?", "lowest"),
    ("sales", "What is the cheapest product?", "lowest"),
    ("employees", "What's the lowest salary in Support?", "lowest"),
    ("employees", "Show me the 5 highest paid employees", "rank"),
    ("students", "List the top 10 students by exam score", "rank"),
    ("sales", "Top 3 orders by revenue", "rank"),
    ("employees", "Sort employees by performance rating", "rank"),
    ("students", "Who are the bottom 5 students by attendance?", "rank"),
    ("employees", "What does the salary distribution look like?", "distribution"),
    ("students", "Plot a histogram of exam scores", "distribution"),
    ("employees", "How are ages spread out?", "distribution"),
    ("sales", "What range do unit prices fall in?", "distribution"),
    ("students", "Does studying more lead to a higher exam score?", "correlation"),
    ("students", "Is there a relationship between sleep hours and exam score?", "correlation"),
    ("employees", "Is age correlated with salary?", "correlation"),
    ("sales", "units vs revenue", "correlation"),
    ("employees", "Which numbers are connected to each other?", "correlation"),
    ("sales", "How did revenue develop month by month?", "trend"),
    ("sales", "Show sales over time", "trend"),
    ("sales", "Are our units sold growing?", "trend"),
    ("employees", "How many people were hired each year?", "trend"),
    ("sales", "revenue trend", "trend"),
    ("employees", "What departments exist?", "unique_values"),
    ("sales", "Which payment methods do customers use?", "unique_values"),
    ("students", "List all the classes", "unique_values"),
    ("employees", "What cities are our offices in?", "unique_values"),
    ("employees", "Is any data missing?", "missing"),
    ("sales", "Are there empty cells anywhere?", "missing"),
    ("employees", "Which columns are incomplete?", "missing"),
    ("students", "Check the data for blanks", "missing"),
    ("employees", "Any weird salaries?", "outliers"),
    ("sales", "Are there suspicious orders?", "outliers"),
    ("employees", "Find anomalies in the data", "outliers"),
    ("students", "Are any exam scores unusual?", "outliers"),
    ("employees", "What drives salary?", "drivers"),
    ("students", "What affects exam score the most?", "drivers"),
    ("students", "Can you predict whether a student passed?", "drivers"),
    ("sales", "What factors influence revenue?", "drivers"),
    ("employees", "Which factors matter most for performance rating?", "drivers"),
    ("employees", "Tell me about the salary column", "describe_column"),
    ("students", "Describe attendance", "describe_column"),
    ("sales", "What's in the discount column?", "describe_column"),
    ("employees", "Give me statistics for age", "describe_column"),
    ("employees", "Show me everyone in Marketing", "show_rows"),
    ("sales", "List orders from the West region", "show_rows"),
    ("employees", "Show employees with a salary above 120000", "show_rows"),
    ("students", "Which students are in 11A?", "show_rows"),
    ("sales", "Show me the first few rows", "show_rows"),
    ("employees", "who works in Finance", "show_rows"),
]


# A second hand-written set, written once the model was finished and never
# used to tune anything.  It's the most honest number on the model card.
FINAL_QUESTIONS = [
    ("sales", "so what is this data", "overview"),
    ("students", "summarise the students file for me", "overview"),
    ("employees", "how many folks are on the payroll", "count_rows"),
    ("sales", "how many orders were paid by card", "count_rows"),
    ("students", "count students who sleep less than 6 hours", "count_rows"),
    ("sales", "number of orders per region", "count_by"),
    ("employees", "which department is the biggest", "count_by"),
    ("students", "most popular favourite subject", "count_by"),
    ("employees", "typical age of people in Support", "average"),
    ("sales", "avg revenue per order in the East", "average"),
    ("students", "mean attendance for each class", "average"),
    ("employees", "which city pays the highest average salary", "average"),
    ("sales", "sum up the revenue for Phones", "total"),
    ("sales", "units sold by product", "total"),
    ("sales", "what's the overall revenue", "total"),
    ("employees", "who has completed the most projects", "highest"),
    ("students", "who got the best exam score", "highest"),
    ("sales", "largest discount given", "highest"),
    ("employees", "who has the lowest rating", "lowest"),
    ("students", "smallest number of sleep hours", "lowest"),
    ("sales", "what's the lowest unit price", "lowest"),
    ("employees", "10 oldest employees", "rank"),
    ("sales", "biggest 5 orders", "rank"),
    ("students", "rank the students by study hours", "rank"),
    ("students", "spread of attendance", "distribution"),
    ("sales", "how are revenues distributed", "distribution"),
    ("employees", "age histogram", "distribution"),
    ("sales", "does a bigger discount mean more units", "correlation"),
    ("students", "sleep hours versus exam score", "correlation"),
    ("employees", "are age and projects completed linked", "correlation"),
    ("sales", "revenue per month", "trend"),
    ("sales", "is revenue going up", "trend"),
    ("employees", "hires per year", "trend"),
    ("sales", "which regions are there", "unique_values"),
    ("students", "what subjects do students like", "unique_values"),
    ("employees", "list the departments", "unique_values"),
    ("employees", "any blanks in the data?", "missing"),
    ("students", "is the data complete", "missing"),
    ("employees", "anything strange in salary?", "outliers"),
    ("sales", "do any orders look odd", "outliers"),
    ("employees", "what decides someone's salary", "drivers"),
    ("students", "why do some students score higher", "drivers"),
    ("sales", "what predicts whether an order is returned", "drivers"),
    ("students", "describe exam score", "describe_column"),
    ("sales", "what does the units column contain", "describe_column"),
    ("employees", "show me everyone in Lisbon", "show_rows"),
    ("students", "list students in class 10B", "show_rows"),
    ("sales", "show orders with revenue over 5000", "show_rows"),
]


def load_sample_table(name: str) -> Table:
    header, rows = samples.build(name)
    t = Table(header, rows, f"{name}.csv")
    for col in t.columns:
        col.type = samples.EXPECTED_TYPES[name][col.name]
    return t.finish()


# ---------------------------------------------------------------------------
# Model 1: column meanings
# ---------------------------------------------------------------------------

def build_column_vocab(cols) -> dict:
    counts = Counter(t for header, _, _ in cols for t in set(C.header_tokens(header)))
    return {t: i for i, t in enumerate(sorted(t for t, c in counts.items() if c >= 2))}


def column_vectors(cols, vocab):
    return [{k: v for k, v in enumerate(C.column_features(h, vals, vocab, N_BUCKETS)) if v}
            for h, vals, _ in cols]


def _score(model, X, y):
    preds = [model.classes_[max(range(len(p)), key=p.__getitem__)]
             for p in (sparse_predict_proba(model, x) for x in X)]
    return metrics.accuracy_score(y, preds), preds


def _nb_baseline(Xtr, ytr, Xte, yte, n_features):
    dense = lambda X: [[x.get(k, 0.0) for k in range(n_features)] for x in X]  # noqa: E731
    nb = MultinomialNB(alpha=0.5).fit(dense(Xtr), ytr)
    return metrics.accuracy_score(yte, nb.predict(dense(Xte)))


def train_columns(n_per_type=300, epochs=40, hidden=(48,), seed=1, log=print):
    started = time.perf_counter()
    cols = C.generate_columns(n_per_type, seed=seed)
    split = int(len(cols) * 0.8)
    train, test = cols[:split], cols[split:]
    vocab = build_column_vocab(train)
    n_features = len(C.VALUE_FEATURES) + len(vocab) + N_BUCKETS
    Xtr, ytr = column_vectors(train, vocab), [t for *_, t in train]
    Xte, yte = column_vectors(test, vocab), [t for *_, t in test]
    log(f"Column model: {len(train)} training columns, {len(test)} test, {n_features} features")
    model = train_sparse_mlp(Xtr, ytr, n_features, hidden=hidden, epochs=epochs, learning_rate=0.05,
                             seed=seed, callback=lambda e, l: log(f"  epoch {e + 1:>3}  loss {l:.4f}")
                             if (e + 1) % 5 == 0 or e == 0 else None)
    _round(model)
    test_acc, _ = _score(model, Xte, yte)

    hand = samples.HANDWRITTEN_COLUMNS
    Xh = column_vectors(hand, vocab)
    yh = [t for *_, t in hand]
    hand_acc, hand_pred = _score(model, Xh, yh)
    sample_cols = []
    for name in samples.SAMPLES:
        header, rows = samples.build(name)
        for j, h in enumerate(header):
            sample_cols.append((h, [r[j] for r in rows], samples.EXPECTED_TYPES[name][h]))
    Xs = column_vectors(sample_cols, vocab)
    ys = [t for *_, t in sample_cols]
    sample_acc, sample_pred = _score(model, Xs, ys)
    baseline = _nb_baseline(Xtr, ytr, Xh, yh, n_features)
    mistakes = [{"header": h, "expected": t, "predicted": p} for (h, _, t), p in zip(hand + sample_cols, hand_pred + sample_pred) if t != p]
    card = {
        "task": "Classify a column into one of 17 meanings",
        "architecture": [n_features, *hidden, len(C.TYPE_NAMES)],
        "parameters": _n_params(model),
        "training_examples": len(train),
        "training_seconds": round(time.perf_counter() - started, 1),
        "epochs": epochs,
        "accuracy": {"generated_test": round(test_acc, 4), "handwritten": round(hand_acc, 4),
                     "sample_tables": round(sample_acc, 4)},
        "eval_sizes": {"generated_test": len(test), "handwritten": len(hand), "sample_tables": len(sample_cols)},
        "baseline_naive_bayes_handwritten": round(baseline, 4),
        "mistakes": mistakes,
        "loss_history": [round(v, 4) for v in model.loss_history_],
    }
    log(f"  generated test {test_acc:.1%} · hand-written {hand_acc:.1%} · samples {sample_acc:.1%} · "
        f"NB baseline {baseline:.1%}")
    for m in mistakes:
        log(f"  miss: {m['header']!r}: expected {m['expected']}, got {m['predicted']}")
    return {"feature_version": C.FEATURE_VERSION, "n_buckets": N_BUCKETS,
            "vocab": sorted(vocab, key=vocab.get), "model": model.to_dict(), "card": card}


# ---------------------------------------------------------------------------
# Model 2: question intents
# ---------------------------------------------------------------------------

def build_question_vocab(examples, min_count=2) -> dict:
    counts = Counter()
    for _, delex, _ in examples:
        grams = set(delex) | {f"{a} {b}" for a, b in zip(["<s>"] + delex, delex + ["</s>"])}
        counts.update(grams)
    terms = sorted(t for t, c in counts.items() if c >= min_count)
    return {t: i for i, t in enumerate(terms)}


def train_questions(n_per_intent=500, epochs=25, hidden=(64,), seed=2, log=print):
    started = time.perf_counter()
    data = Q.generate_questions(n_per_intent, seed=seed)
    split = int(len(data) * 0.8)
    train, test = data[:split], data[split:]
    vocab = build_question_vocab(train)
    n_features = len(vocab) + Q.N_HASH
    Xtr = [Q.question_features(d, vocab) for _, d, _ in train]
    ytr = [i for *_, i in train]
    Xte = [Q.question_features(d, vocab) for _, d, _ in test]
    yte = [i for *_, i in test]
    log(f"Question model: {len(train)} training questions, {len(test)} test, {n_features} features")
    model = train_sparse_mlp(Xtr, ytr, n_features, hidden=hidden, epochs=epochs, learning_rate=0.03,
                             seed=seed, callback=lambda e, l: log(f"  epoch {e + 1:>3}  loss {l:.4f}")
                             if (e + 1) % 5 == 0 or e == 0 else None)
    _round(model)
    test_acc, _ = _score(model, Xte, yte)
    hand_acc, mistakes, (Xh, yh, hand_pred) = evaluate_question_set(model, vocab, EVAL_QUESTIONS)
    final_acc, final_mistakes, _ = evaluate_question_set(model, vocab, FINAL_QUESTIONS)
    baseline = _nb_baseline(Xtr, ytr, Xh, yh, n_features)
    per_intent = {}
    for t, p in zip(yh, hand_pred):
        r = per_intent.setdefault(t, [0, 0])
        r[0] += t == p
        r[1] += 1
    mistakes += [{**m, "set": "final"} for m in final_mistakes]
    card = {
        "task": "Classify a question into one of 17 intents",
        "architecture": [n_features, *hidden, len(Q.INTENT_NAMES)],
        "parameters": _n_params(model),
        "training_examples": len(train),
        "templates": sum(len(v) for v in Q.TEMPLATES.values()),
        "training_seconds": round(time.perf_counter() - started, 1),
        "epochs": epochs,
        "accuracy": {"generated_test": round(test_acc, 4), "handwritten": round(hand_acc, 4),
                     "final_handwritten": round(final_acc, 4)},
        "eval_sizes": {"generated_test": len(test), "handwritten": len(yh),
                       "final_handwritten": len(FINAL_QUESTIONS)},
        "baseline_naive_bayes_handwritten": round(baseline, 4),
        "per_intent_handwritten": {k: f"{a}/{b}" for k, (a, b) in per_intent.items()},
        "mistakes": mistakes,
        "loss_history": [round(v, 4) for v in model.loss_history_],
    }
    log(f"  generated test {test_acc:.1%} · hand-written {hand_acc:.1%} · final unseen {final_acc:.1%} · "
        f"NB baseline {baseline:.1%}")
    for m in mistakes:
        log(f"  miss: {m['question']!r}: expected {m['expected']}, got {m['predicted']}")
    return {"vocab": sorted(vocab, key=vocab.get), "n_hash": Q.N_HASH, "model": model.to_dict(), "card": card}


def evaluate_question_set(model, vocab, items):
    """Accuracy of the question model on (sample, question, intent) items."""
    tables = {name: load_sample_table(name) for name in samples.SAMPLES}
    X, y, texts = [], [], []
    for name, text, intent in items:
        parsed = Q.find_mentions(text, tables[name])
        X.append(Q.question_features(parsed.delex, vocab))
        y.append(intent)
        texts.append(text)
    acc, pred = _score(model, X, y)
    mistakes = [{"question": q, "expected": t, "predicted": p} for q, t, p in zip(texts, y, pred) if t != p]
    return acc, mistakes, (X, y, pred)


def _round(model, digits=4):
    model.weights_ = [[[round(v, digits) for v in row] for row in W] for W in model.weights_]
    model.biases_ = [[round(v, digits) for v in b] for b in model.biases_]


def _n_params(model):
    return sum(len(W) * len(W[0]) + len(W) for W in model.weights_)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Train the Data Brain models")
    ap.add_argument("--quick", action="store_true", help="small fast run (lower accuracy)")
    ap.add_argument("--only", choices=["columns", "questions"], help="retrain just one model")
    ap.add_argument("--out", default=MODEL_PATH)
    args = ap.parse_args(argv)
    random.seed(0)
    existing = {}
    if args.only and os.path.exists(args.out):
        with gzip.open(args.out, "rt", encoding="utf-8") as f:
            existing = json.load(f)
    out = dict(existing)
    if args.only in (None, "columns"):
        out["columns"] = train_columns(60, 15) if args.quick else train_columns()
    if args.only in (None, "questions"):
        out["questions"] = train_questions(80, 10) if args.quick else train_questions()
    out["trained_at"] = time.strftime("%Y-%m-%d")
    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    raw = json.dumps(out, separators=(",", ":")).encode("utf-8")
    with open(args.out, "wb") as f, gzip.GzipFile(fileobj=f, mode="wb", mtime=0) as gz:
        gz.write(raw)
    print(f"Saved {args.out} ({os.path.getsize(args.out) / 1024:.0f} KB)")


if __name__ == "__main__":
    main()
