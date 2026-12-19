"""
bdai.api.training -- One training pipeline shared by several apps.

ML Lab, Data Explorer (your own CSV) and BDAI Script all train models the
same way, so the logic lives here once (the DRY principle: Don't Repeat
Yourself).  The pipeline is the textbook one:

    split -> (optionally) scale using TRAIN statistics -> fit -> evaluate
          -> build visualisations -> return everything as JSON-friendly data
"""

from __future__ import annotations

import threading
import time

from .. import ml
from ..ml import metrics
from ..ml.datasets import Dataset
from ..web import HTTPError

# At most this many CPU-heavy jobs at once; extra requests get "503 busy"
# instead of slowing everybody down.  (Real systems use job queues.)
HEAVY_JOBS = threading.BoundedSemaphore(4)
MAX_TRAIN_ROWS = 5000


class heavy_job:
    """Context manager:  with heavy_job(): ...  -- acquires a worker slot."""

    def __enter__(self):
        if not HEAVY_JOBS.acquire(timeout=10):
            raise HTTPError(503, "Server is busy training other models. Try again in a moment.")
        return self

    def __exit__(self, *exc):
        HEAVY_JOBS.release()
        return False


def check_budget(algorithm: str, params: dict, n_rows: int):
    """Refuse jobs that would take minutes in pure Python."""
    if n_rows > MAX_TRAIN_ROWS:
        raise HTTPError(400, f"Too many rows ({n_rows}); the limit is {MAX_TRAIN_ROWS}")
    epochs = params.get("epochs", ml.ALGORITHMS[algorithm]["params"].get("epochs", {}).get("default", 1))
    if algorithm.startswith("mlp"):
        layers = params.get("hidden_layers") or ml.ALGORITHMS[algorithm]["params"]["hidden_layers"]["default"]
        width = sum(int(x) for x in layers) or 1
        cost = n_rows * int(epochs) * width
        if cost > 12_000_000:
            raise HTTPError(400, f"That network would take too long to train here "
                                 f"(rows x epochs x neurons = {cost:,}). Reduce epochs, "
                                 f"layer sizes or rows.")
    if algorithm in ("knn", "knn_regressor") and n_rows > 3000:
        raise HTTPError(400, "k-NN on >3000 rows is too slow in pure Python; sample your data")


def train_and_evaluate(data: Dataset, algorithm: str, params: dict | None = None,
                       test_size: float = 0.25, scale: bool = True,
                       random_state: int = 42, with_viz: bool = True) -> tuple:
    """The full pipeline.  Returns (result_dict, fitted_model, scaler)."""
    if algorithm not in ml.ALGORITHMS:
        raise HTTPError(400, f"Unknown algorithm '{algorithm}'")
    spec = ml.ALGORITHMS[algorithm]
    if spec["task"] != data.task:
        raise HTTPError(400, f"'{spec['label']}' is a {spec['task']} algorithm but this "
                             f"dataset is {data.task}")
    try:
        params = ml.coerce_params(algorithm, params or {})
    except ValueError as exc:
        raise HTTPError(400, str(exc)) from None
    check_budget(algorithm, params, data.n_samples)
    if not 0.05 <= test_size <= 0.6:
        raise HTTPError(400, "test_size must be between 0.05 and 0.6")

    X_tr, X_te, y_tr, y_te = ml.train_test_split(
        data.X, data.y, test_size=test_size, random_state=random_state,
        stratify=data.task == "classification")
    scaler = ml.StandardScaler().fit(X_tr) if scale else None
    Xs_tr = scaler.transform(X_tr) if scaler else X_tr
    Xs_te = scaler.transform(X_te) if scaler else X_te

    model = ml.make_model(algorithm, params)
    started = time.perf_counter()
    try:
        model.fit(Xs_tr, y_tr)
    except ValueError as exc:
        raise HTTPError(400, f"Training failed: {exc}") from None
    train_ms = (time.perf_counter() - started) * 1000
    pred_tr = model.predict(Xs_tr)
    pred_te = model.predict(Xs_te)

    result = {
        "algorithm": algorithm, "label": spec["label"], "task": data.task,
        "dataset": data.name, "params": model.get_params(), "scaled": scale,
        "n_train": len(X_tr), "n_test": len(X_te), "train_ms": round(train_ms, 1),
        "features": list(data.feature_names), "classes": data.target_names,
    }
    if data.task == "classification":
        labels = list(range(len(data.target_names)))
        report = metrics.classification_report(y_te, pred_te, data.target_names)
        result["metrics"] = {k: report[k] for k in ("accuracy", "precision", "recall", "f1")}
        result["train_accuracy"] = metrics.accuracy_score(y_tr, pred_tr)
        result["confusion_matrix"] = metrics.confusion_matrix(y_te, pred_te, labels)
        result["per_class"] = report["per_class"]
    else:
        result["metrics"] = metrics.regression_report(y_te, pred_te)
        result["train_r2"] = metrics.r2_score(y_tr, pred_tr)

    result["loss_history"] = _downsample(list(getattr(model, "loss_history_", []) or []), 200)
    imp = getattr(model, "feature_importances_", None)
    if imp:
        result["importances"] = dict(zip(data.feature_names, imp))
    if hasattr(model, "export_text"):
        result["rules"] = model.export_text(data.feature_names, data.target_names)
        result["tree_depth"] = model.depth()
    if algorithm == "linear":
        result["equation"] = {"coef": dict(zip(data.feature_names, model.coef_)),
                              "intercept": model.intercept_,
                              "note": "weights apply to standardised features" if scale else ""}
    result["fit_verdict"] = _fit_verdict(result)

    if with_viz:
        result["viz"] = build_viz(data, model, scaler, X_tr, y_tr, X_te, y_te, pred_te)
    return result, model, scaler


def _fit_verdict(r: dict) -> str:
    """Plain-English diagnosis of under/over-fitting."""
    if r["task"] == "classification":
        train, test = r["train_accuracy"], r["metrics"]["accuracy"]
    else:
        train, test = r["train_r2"], r["metrics"]["r2"]
    gap = train - test
    if train < 0.7:
        return "Underfitting: the model can't even fit the training data. Try a more flexible model."
    if gap > 0.12:
        return (f"Overfitting: train score {train:.2f} vs test {test:.2f}. Try simpler settings "
                "(lower depth, larger k, more regularisation).")
    return f"Good fit: train {train:.2f} and test {test:.2f} are close."


def _downsample(values: list, n: int) -> list:
    if len(values) <= n:
        return values
    step = len(values) / n
    return [values[int(i * step)] for i in range(n)] + [values[-1]]


def build_viz(data, model, scaler, X_tr, y_tr, X_te, y_te, pred_te) -> dict:
    """Pick the most informative picture for this dataset/model."""
    if data.task == "regression":
        return {"kind": "regression",
                "points": [[t, p] for t, p in zip(y_te, pred_te)][:600]}
    if data.n_features == 2:
        return {"kind": "boundary", **decision_boundary(model, scaler, data.X),
                "train": [[x[0], x[1], y] for x, y in zip(X_tr, y_tr)][:800],
                "test": [[x[0], x[1], y, int(y == p)] for x, y, p in zip(X_te, y_te, pred_te)][:400],
                "x_label": data.feature_names[0], "y_label": data.feature_names[1]}
    pca = ml.PCA(2).fit(data.X)
    Z = pca.transform(X_te)
    return {"kind": "pca", "points": [[z[0], z[1], y, int(y == p)]
                                      for z, y, p in zip(Z, y_te, pred_te)],
            "explained": pca.explained_variance_ratio_}


def decision_boundary(model, scaler, X, resolution: int = 48) -> dict:
    """Predict on a grid covering the data, so the browser can paint regions."""
    xs = [r[0] for r in X]
    ys = [r[1] for r in X]
    pad_x = (max(xs) - min(xs)) * 0.1 or 1
    pad_y = (max(ys) - min(ys)) * 0.1 or 1
    x0, x1 = min(xs) - pad_x, max(xs) + pad_x
    y0, y1 = min(ys) - pad_y, max(ys) + pad_y
    grid = []
    for i in range(resolution):
        gy = y1 - (y1 - y0) * (i + 0.5) / resolution
        grid += [[x0 + (x1 - x0) * (j + 0.5) / resolution, gy] for j in range(resolution)]
    G = scaler.transform(grid) if scaler else grid
    if hasattr(model, "predict_proba"):
        proba = model.predict_proba(G)
        classes = [max(range(len(p)), key=p.__getitem__) for p in proba]
        conf = [max(p) for p in proba]
        model_classes = getattr(model, "classes_", None)
        if model_classes:
            classes = [model_classes[c] for c in classes]
    else:
        classes = model.predict(G)
        conf = [1.0] * len(classes)
    return {"grid": {"resolution": resolution, "bounds": [x0, x1, y0, y1],
                     "classes": classes, "confidence": [round(c, 3) for c in conf]}}


def save_model(db, user_id: int, name: str, result: dict, model, scaler, dataset_meta: dict) -> int:
    import json
    blob = {"model": model.to_dict(), "scaler": scaler.to_dict() if scaler else None,
            "features": result["features"], "classes": result["classes"], **dataset_meta}
    return db.execute(
        "INSERT INTO models (user_id, name, algorithm, dataset, task, metrics, params, blob, "
        "created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (user_id, name[:80], result["algorithm"], result["dataset"], result["task"],
         json.dumps(result["metrics"]), json.dumps(result["params"]), json.dumps(blob),
         time.time()))
