"""
bdai.api.data_api -- Data Explorer: upload a CSV, profile it, train on it.

This is the "Big Data" workflow in miniature:
    1. INGEST    parse raw CSV text (delimiter sniffing, header detection)
    2. PROFILE   infer column types, count missing values, compute stats,
                 histograms and a correlation matrix
    3. MODEL     pick a target column and train any algorithm on the rest

With pandas the profiling step is `df.describe()` and `df.corr()`; here
you can see how those are actually computed.
"""

from __future__ import annotations

import csv
import io
import math

from .. import ml
from ..ml import linalg as la
from ..ml.datasets import Dataset, load
from ..web import HTTPError
from .training import heavy_job, save_model, train_and_evaluate

MAX_ROWS = 5000
MAX_COLS = 60
MISSING = {"", "na", "n/a", "nan", "null", "none", "?", "-"}


def parse_csv(text: str) -> tuple[list[str], list[list[str]]]:
    if not isinstance(text, str) or not text.strip():
        raise HTTPError(400, "The CSV is empty")
    sample = text[:4096]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    rows = [r for r in csv.reader(io.StringIO(text), dialect) if any(c.strip() for c in r)]
    if len(rows) < 3:
        raise HTTPError(400, "Need a header row plus at least 2 data rows")
    header = [h.strip() or f"column_{i + 1}" for i, h in enumerate(rows[0])]
    if len(header) > MAX_COLS:
        raise HTTPError(400, f"Too many columns (max {MAX_COLS})")
    seen = {}
    for i, h in enumerate(header):                 # make duplicate names unique
        if h in seen:
            seen[h] += 1
            header[i] = f"{h}_{seen[h]}"
        else:
            seen[h] = 0
    body = rows[1:MAX_ROWS + 1]
    width = len(header)
    body = [(r + [""] * width)[:width] for r in body]
    return header, body


def _to_float(value: str):
    v = value.strip().replace(",", "") if value.count(",") and value.count(".") else value.strip()
    if v.lower() in MISSING:
        return None
    try:
        f = float(v)
        return f if math.isfinite(f) else None
    except ValueError:
        return None


def profile(header, body) -> dict:
    columns = []
    numeric_cols = {}
    for j, name in enumerate(header):
        raw = [r[j].strip() for r in body]
        missing = sum(1 for v in raw if v.lower() in MISSING)
        present = [v for v in raw if v.lower() not in MISSING]
        nums = [_to_float(v) for v in present]
        n_numeric = sum(1 for v in nums if v is not None)
        col = {"name": name, "missing": missing, "count": len(present),
               "unique": len(set(present))}
        if present and n_numeric / len(present) >= 0.9:
            values = sorted(v for v in nums if v is not None)
            numeric_cols[name] = [_to_float(v) for v in raw]
            q = lambda p: values[min(len(values) - 1, int(p * (len(values) - 1) + 0.5))]  # noqa: E731
            col.update({"type": "numeric", "mean": la.mean(values), "std": la.std(values),
                        "min": values[0], "q1": q(0.25), "median": la.median(values),
                        "q3": q(0.75), "max": values[-1], "histogram": _histogram(values)})
            if col["unique"] <= 10 and all(float(v).is_integer() for v in values):
                col["hint"] = "few distinct integers - could be a class label"
        else:
            counts: dict = {}
            for v in present:
                counts[v] = counts.get(v, 0) + 1
            top = sorted(counts.items(), key=lambda kv: -kv[1])[:10]
            col.update({"type": "categorical", "top": [{"value": k, "count": c} for k, c in top]})
            if 2 <= col["unique"] <= 20:
                col["hint"] = "good candidate for a classification target"
            elif col["unique"] == len(present):
                col["hint"] = "every value unique - probably an ID; don't use as a feature"
        columns.append(col)

    names = list(numeric_cols)[:15]
    corr = []
    for a in names:
        row = []
        for b in names:
            pairs = [(x, y) for x, y in zip(numeric_cols[a], numeric_cols[b])
                     if x is not None and y is not None]
            row.append(round(la.correlation([p[0] for p in pairs], [p[1] for p in pairs]), 3)
                       if len(pairs) > 2 else 0.0)
        corr.append(row)
    insights = []
    for i, a in enumerate(names):
        for j in range(i + 1, len(names)):
            if abs(corr[i][j]) >= 0.8:
                insights.append(f"'{a}' and '{names[j]}' are strongly "
                                f"{'positively' if corr[i][j] > 0 else 'negatively'} correlated "
                                f"(r = {corr[i][j]:.2f})")
    for c in columns:
        if c["missing"]:
            insights.append(f"'{c['name']}' has {c['missing']} missing values "
                            f"({c['missing'] / len(body):.0%})")
    return {"rows": len(body), "columns": columns,
            "correlation": {"names": names, "matrix": corr}, "insights": insights[:12],
            "preview": [dict(zip(header, r)) for r in body[:15]]}


def _histogram(values, bins: int = 12):
    lo, hi = values[0], values[-1]
    if lo == hi:
        return {"edges": [lo, hi], "counts": [len(values)]}
    width = (hi - lo) / bins
    counts = [0] * bins
    for v in values:
        counts[min(bins - 1, int((v - lo) / width))] += 1
    return {"edges": [lo + i * width for i in range(bins + 1)], "counts": counts}


def build_dataset(header, body, target: str, features: list | None, name: str) -> Dataset:
    if target not in header:
        raise HTTPError(400, f"Unknown target column '{target}'")
    t = header.index(target)
    feats = features or [h for h in header if h != target]
    idx = []
    for f in feats:
        if f not in header or f == target:
            raise HTTPError(400, f"Bad feature column '{f}'")
        idx.append(header.index(f))
    # keep only numeric feature columns
    numeric_idx = [j for j in idx
                   if sum(_to_float(r[j]) is not None for r in body) >= 0.9 * len(body)]
    if not numeric_idx:
        raise HTTPError(400, "No numeric feature columns. Text columns can't be used directly.")
    X, y_raw = [], []
    for r in body:
        vec = [_to_float(r[j]) for j in numeric_idx]
        label = r[t].strip()
        if any(v is None for v in vec) or label.lower() in MISSING:
            continue                       # simplest missing-data strategy: drop the row
        X.append(vec)
        y_raw.append(label)
    if len(X) < 10:
        raise HTTPError(400, "Fewer than 10 complete rows after dropping missing values")
    as_num = [_to_float(v) for v in y_raw]
    distinct = set(y_raw)
    is_numeric_target = all(v is not None for v in as_num)
    if is_numeric_target and len(distinct) > 15:
        return Dataset(name, X, as_num, [header[j] for j in numeric_idx], None, "regression",
                       f"Uploaded CSV, predicting '{target}'")
    if len(distinct) > 50:
        raise HTTPError(400, f"Target '{target}' has {len(distinct)} categories; too many to classify")
    classes = sorted(distinct, key=lambda v: (_to_float(v) is None, _to_float(v) or 0, v))
    return Dataset(name, X, [classes.index(v) for v in y_raw], [header[j] for j in numeric_idx],
                   classes, "classification", f"Uploaded CSV, predicting '{target}'")


def register(app, ctx):
    db = ctx.db

    @app.post("/api/data/analyze", auth=True, summary="Profile a CSV: types, stats, correlations")
    def analyze(req):
        body = req.json_object()
        header, rows = parse_csv(body.get("csv"))
        result = profile(header, rows)
        db.log(req.user["id"], "data", f"Profiled '{body.get('name', 'data.csv')}' "
                                       f"({result['rows']} rows x {len(header)} cols)")
        return result

    @app.post("/api/data/train", auth=True, summary="Train a model on an uploaded CSV")
    def train_csv(req):
        body = req.json_object()
        header, rows = parse_csv(body.get("csv"))
        name = str(body.get("name") or "upload.csv")[:60]
        data = build_dataset(header, rows, str(body.get("target", "")),
                             body.get("features"), name)
        algorithm = body.get("algorithm") or ("forest" if data.task == "classification" else "linear")
        with heavy_job():
            result, model, scaler = train_and_evaluate(data, algorithm, body.get("params") or {},
                                                       float(body.get("test_size", 0.25)),
                                                       bool(body.get("scale", True)))
        if body.get("save"):
            result["model_id"] = save_model(db, req.user["id"], f"{result['label']} on {name}",
                                            result, model, scaler, {})
        db.log(req.user["id"], "data", f"Trained {result['label']} on {name}")
        return result

    @app.get("/api/data/sample/<slug:name>", auth=True, summary="A built-in dataset as CSV text")
    def sample(req, name):
        try:
            data = load(name)
        except ValueError as exc:
            raise HTTPError(404, str(exc)) from None
        out = io.StringIO()
        w = csv.writer(out)
        w.writerow(list(data.feature_names) + ["target"])
        for x, y in zip(data.X, data.y):
            w.writerow([round(v, 4) for v in x] + [data.label_name(y)])
        return {"name": f"{name}.csv", "csv": out.getvalue()}


__all__ = ["register", "parse_csv", "profile", "build_dataset", "ml"]
