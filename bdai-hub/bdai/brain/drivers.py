"""
bdai.brain.drivers -- "What drives X?": train a model, then ask it.

To find what influences a column, the Data Brain trains a real model to
PREDICT that column from all the others, then measures how much each input
matters with PERMUTATION IMPORTANCE:

    1. score the model on rows it never saw
    2. shuffle one input column (breaking its link to the answer)
    3. score again: the bigger the drop, the more the model relied on it

Unlike a tree's built-in importances, this works for any model, and it
treats a category split into several 0/1 columns ("department=Sales",
"department=HR"...) as ONE input, because they are shuffled together.
"""

from __future__ import annotations

import random

from .. import ml
from ..ml import metrics
from . import columns as C
from .table import Column

MAX_ONE_HOT = 15


def _near_copies(blocks, X, y, regression) -> list:
    """Columns that explain >= 90% of the target alone (R² of the column's
    group means, or squared correlation).  Usually a sign of a derived column."""
    if not regression:
        return []
    out, start = [], 0
    my = sum(y) / len(y)
    sst = sum((v - my) ** 2 for v in y) or 1.0
    for col, names, _ in blocks:
        width = len(names)
        if width == 1:
            xs = [row[start] for row in X]
            mx = sum(xs) / len(xs)
            sxy = sum((a - mx) * (b - my) for a, b in zip(xs, y))
            sxx = sum((a - mx) ** 2 for a in xs) or 1.0
            r2 = sxy * sxy / (sxx * sst)
        else:
            groups = {}
            for row, v in zip(X, y):
                groups.setdefault(tuple(row[start:start + width]), []).append(v)
            ssb = sum(len(g) * (sum(g) / len(g) - my) ** 2 for g in groups.values())
            r2 = ssb / sst
        if r2 >= 0.9:
            out.append(col)
        start += width
    return out


class ForestRegressor:
    """A random forest for numbers: many regression trees, each trained on a
    bootstrap sample with a random subset of columns per split, averaged.
    Averaging smooths out the wild guesses a single deep tree makes."""

    def __init__(self, n_estimators=20, max_depth=6, random_state=0):
        self.n_estimators, self.max_depth, self.random_state = n_estimators, max_depth, random_state

    def fit(self, X, y):
        rng = random.Random(self.random_state)
        k = max(1, int(len(X[0]) ** 0.5 + 0.5)) if len(X[0]) > 3 else None
        self.trees_ = []
        for t in range(self.n_estimators):
            rows = [rng.randrange(len(X)) for _ in range(len(X))]
            tree = ml.DecisionTreeRegressor(max_depth=self.max_depth, min_samples_split=6,
                                            max_features=k, random_state=rng.randrange(10 ** 6))
            self.trees_.append(tree.fit([X[i] for i in rows], [y[i] for i in rows]))
        return self

    def predict(self, X):
        preds = [t.predict(X) for t in self.trees_]
        return [sum(p[i] for p in preds) / len(preds) for i in range(len(X))]

    def score(self, X, y):
        return metrics.r2_score(y, self.predict(X))


def _features(ctx, target: Column):
    """Encode every usable column as numbers. Returns (names, groups, rows_X, idx)."""
    t = ctx.t
    blocks = []                                   # (column, [feature names], encoder)
    for col in t.columns:
        if col is target or col.kind in ("label", "text"):
            continue
        if col.kind == "numeric":
            if sum(1 for v in col.numbers if v is not None) < 0.7 * len(col.numbers):
                continue
            blocks.append((col, [col.name], lambda i, c=col: [c.numbers[i]]))
        elif col.kind == "time" and col.dates:
            blocks.append((col, [f"{col.name} (as a number)"],
                           lambda i, c=col: [None if c.dates[i] is None else c.dates[i].year + c.dates[i].timetuple().tm_yday / 366]))
        elif col.kind == "group" and 2 <= len(col.values) <= MAX_ONE_HOT:
            vals = col.values
            blocks.append((col, [f"{col.name}={v}" for v in vals],
                           lambda i, c=col, vs=vals: [1.0 if c.raw[i].strip() == v else 0.0 for v in vs]))
    return blocks


def explain_target(ctx, target: Column):
    from ..api.training import heavy_job
    t = ctx.t
    blocks = _features(ctx, target)
    if not blocks:
        return {"answer": f"There are no other usable columns to explain '{target.name}' with.", "failed": True,
                "chart": None, "table": None, "code": None, "notes": [], "bullets": [], "value": None}
    regression = target.kind == "numeric"
    X, y = [], []
    for i in ctx.idx:
        if regression:
            yv = target.numbers[i]
        else:
            yv = None if C.is_missing(target.raw[i]) else target.raw[i].strip()
        if yv is None:
            continue
        row = []
        for _, _, enc in blocks:
            row += enc(i)
        if any(v is None for v in row):
            continue
        X.append(row)
        y.append(yv)
    if len(X) < 30:
        return {"answer": f"Only {len(X)} complete rows; I need at least 30 to train a model fairly.", "failed": True,
                "chart": None, "table": None, "code": None, "notes": [], "bullets": [], "value": None}
    classes = None
    if not regression:
        classes = sorted(set(y))
        if len(classes) < 2 or len(classes) > 20:
            return {"answer": f"'{target.name}' has {len(classes)} different values; I can explain a category with 2 to 20 values.",
                    "failed": True, "chart": None, "table": None, "code": None, "notes": [], "bullets": [], "value": None}
        y = [classes.index(v) for v in y]
    notes = ["Importance shows what the model relies on, not proof of cause and effect."]
    if regression:
        # cap extreme values so one outlier can't dominate the model (winsorising)
        s = sorted(y)
        q1, q3 = s[len(s) // 4], s[(3 * len(s)) // 4]
        lo, hi = q1 - 3 * (q3 - q1), q3 + 3 * (q3 - q1)
        capped = sum(1 for v in y if v < lo or v > hi)
        if capped and q3 > q1:
            y = [min(max(v, lo), hi) for v in y]
            notes.append(f"I capped {capped} extreme value(s) of {target.name} while training, so a single outlier can't dominate.")
    Xtr, Xte, ytr, yte = ml.train_test_split(X, y, test_size=0.25, random_state=0, stratify=not regression)
    if regression:
        model = ForestRegressor(n_estimators=20, max_depth=6)
        label = "random forest"
    else:
        model = ml.make_model("forest", {"n_estimators": 25, "max_depth": 6})
        label = "random forest"
    with heavy_job():
        model.fit(Xtr, ytr)
        score = model.score(Xte, yte)
        rng = random.Random(0)
        spans, start = [], 0
        for col, names, _ in blocks:
            spans.append((col, start, start + len(names)))
            start += len(names)
        drops = []
        for col, a, b in spans:
            total = 0.0
            for _ in range(3):
                order = list(range(len(Xte)))
                rng.shuffle(order)
                shuffled = [row[:a] + Xte[order[k]][a:b] + row[b:] for k, row in enumerate(Xte)]
                total += score - model.score(shuffled, yte)
            drops.append((col, max(0.0, total / 3)))
    if regression:
        baseline = 0.0
        quality = f"explains {max(score, 0):.0%} of the variation in {target.phrase} (R² = {score:.2f})"
    else:
        majority = max(set(yte), key=yte.count)
        baseline = yte.count(majority) / len(yte)
        quality = f"predicts {target.phrase} correctly {score:.0%} of the time (always guessing '{classes[majority]}' would score {baseline:.0%})"
    drops.sort(key=lambda d: -d[1])
    total_drop = sum(d for _, d in drops) or 1.0
    useful = [(c, d) for c, d in drops if d > 0.005]
    leaks = _near_copies(blocks, X, y, regression)
    for col in leaks:
        notes.append(f"'{col.name}' almost determines {target.name} on its own, so it may be computed from it "
                     "(like revenue = units × price). Its importance says little about causes.")
    if not useful or score <= baseline + 0.02:
        text = (f"I trained a {label} to predict {target.phrase} from the other columns, and it {quality}. "
                f"That's {'no' if score <= baseline else 'barely'} better than guessing, so none of the columns clearly drives it.")
    else:
        names = [c.name for c, _ in useful[:3]]
        lead = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]
        text = (f"{lead} matter{'s' if len(names) == 1 else ''} most for {target.phrase}. "
                f"A {label} trained on {len(Xtr)} rows {quality} on {len(Xte)} rows it never saw.")
    rows = [[c.name, C.TYPES[c.type]["label"], f"{d / total_drop:.0%}", round(d, 4)] for c, d in drops]
    return {"answer": text, "value": useful[0][0].name if useful else None,
            "chart": {"type": "bar", "labels": [c.name for c, _ in drops[:12]],
                      "values": [round(d / total_drop, 4) for _, d in drops[:12]], "label": "importance", "format": "share"},
            "table": {"columns": ["column", "meaning", "importance", "score drop when shuffled"], "rows": rows},
            "code": ("from sklearn.inspection import permutation_importance\n"
                     f"from sklearn.ensemble import {'RandomForestRegressor' if regression else 'RandomForestClassifier'}\n"
                     f"X = pd.get_dummies(df.drop(columns=[{target.name!r}])); y = df[{target.name!r}]\n"
                     f"model = {'RandomForestRegressor(20, max_depth=6)' if regression else 'RandomForestClassifier(25, max_depth=6)'}.fit(X_train, y_train)\n"
                     "permutation_importance(model, X_test, y_test)"),
            "notes": notes,
            "bullets": [], "model": {"kind": label, "train_rows": len(Xtr), "test_rows": len(Xte),
                                      "score": round(score, 4), "metric": "R²" if regression else "accuracy",
                                      "features": sum(len(n) for _, n, _ in blocks)}}


__all__ = ["explain_target", "metrics"]
