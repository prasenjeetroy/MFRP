"""
bdai.api.ml_api -- Endpoints for ML Lab, Neural Playground, Cluster Lab and Text AI.
"""

from __future__ import annotations

import json
import time

from .. import ml
from ..ml import datasets, metrics
from ..ml.base import Estimator
from ..web import HTTPError
from .training import (decision_boundary, heavy_job, save_model,
                       train_and_evaluate)


def _load_dataset(name, options=None):
    try:
        return datasets.load(str(name), **(options or {}))
    except (ValueError, TypeError) as exc:
        raise HTTPError(400, str(exc)) from None


def _owned_model(db, user_id, model_id):
    row = db.one("SELECT * FROM models WHERE id = ? AND user_id = ?", (model_id, user_id))
    if row is None:
        raise HTTPError(404, "Model not found")
    return row


def register(app, ctx):
    db = ctx.db

    # -- catalogues -----------------------------------------------------------
    @app.get("/api/ml/algorithms", auth=True, summary="Trainable algorithms and their parameters")
    def algorithms(req):
        return {"algorithms": ml.algorithm_catalog()}

    @app.get("/api/ml/datasets", auth=True, summary="Built-in datasets")
    def dataset_list(req):
        return {"datasets": datasets.catalog()}

    @app.get("/api/ml/datasets/<slug:name>", auth=True,
             summary="Preview a dataset: summary, first rows, 2-D projection")
    def dataset_detail(req, name):
        opts = {k: float(v) for k, v in req.query.items() if k in ("n_samples", "noise")}
        data = _load_dataset(name, opts)
        if data.n_features >= 2:
            if data.n_features == 2:
                pts, axes = [[r[0], r[1]] for r in data.X], data.feature_names
            else:
                pca = ml.PCA(2).fit(data.X)
                pts, axes = pca.transform(data.X), ["PC1", "PC2"]
            scatter = {"points": [[p[0], p[1], (data.y[i] if data.task == "classification" else 0)]
                                  for i, p in enumerate(pts)], "axes": axes}
        else:
            scatter = {"points": [[r[0], t, 0] for r, t in zip(data.X, data.y)],
                       "axes": [data.feature_names[0], "target"]}
        return {"summary": data.summary(), "preview": data.preview(12), "scatter": scatter,
                "target_names": data.target_names}

    # -- training ---------------------------------------------------------------
    @app.post("/api/ml/train", auth=True,
              summary="Train + evaluate a model on a built-in dataset (optionally save it)")
    def train(req):
        body = req.json_object()
        data = _load_dataset(body.get("dataset", "iris"), body.get("dataset_options") or {})
        with heavy_job():
            result, model, scaler = train_and_evaluate(
                data, str(body.get("algorithm", "knn")), body.get("params") or {},
                float(body.get("test_size", 0.25)), bool(body.get("scale", True)))
        if body.get("save"):
            name = str(body.get("name") or f"{result['label']} on {data.name}")
            result["model_id"] = save_model(db, req.user["id"], name, result, model, scaler,
                                            {"dataset_options": body.get("dataset_options") or {}})
            db.log(req.user["id"], "ml", f"Saved model '{name}'")
        score = result["metrics"].get("accuracy", result["metrics"].get("r2"))
        db.log(req.user["id"], "ml", f"Trained {result['label']} on {data.name}: score {score:.3f}")
        return result

    @app.get("/api/ml/models", auth=True, summary="Your saved models")
    def list_models(req):
        rows = db.query("SELECT id, name, algorithm, dataset, task, metrics, params, created_at "
                        "FROM models WHERE user_id = ? ORDER BY created_at DESC", (req.user["id"],))
        for r in rows:
            r["metrics"] = json.loads(r["metrics"])
            r["params"] = json.loads(r["params"])
        return {"models": rows}

    @app.get("/api/ml/models/<int:model_id>", auth=True, summary="One saved model's details")
    def get_model(req, model_id):
        row = _owned_model(db, req.user["id"], model_id)
        blob = json.loads(row.pop("blob"))
        row["metrics"] = json.loads(row["metrics"])
        row["params"] = json.loads(row["params"])
        row["features"] = blob["features"]
        row["classes"] = blob["classes"]
        return {"model": row}

    @app.delete("/api/ml/models/<int:model_id>", auth=True, summary="Delete a saved model")
    def delete_model(req, model_id):
        _owned_model(db, req.user["id"], model_id)
        db.execute("DELETE FROM models WHERE id = ?", (model_id,))
        return {"ok": True}

    @app.post("/api/ml/models/<int:model_id>/predict", auth=True,
              summary="Predict with a saved model. Body: {rows: [[...]] or [{feature: value}]}")
    def predict(req, model_id):
        row = _owned_model(db, req.user["id"], model_id)
        blob = json.loads(row["blob"])
        model = Estimator.from_dict(blob["model"])
        scaler = Estimator.from_dict(blob["scaler"]) if blob["scaler"] else None
        features = blob["features"]
        rows = req.json_object().get("rows")
        if not isinstance(rows, list) or not rows or len(rows) > 1000:
            raise HTTPError(400, "Send 'rows': a list of 1-1000 rows")
        X = []
        for r in rows:
            try:
                vec = [float(r[f]) for f in features] if isinstance(r, dict) else [float(v) for v in r]
            except (KeyError, TypeError, ValueError) as exc:
                raise HTTPError(400, f"Bad row {r!r}: {exc}") from None
            if len(vec) != len(features):
                raise HTTPError(400, f"Each row needs {len(features)} values: {', '.join(features)}")
            X.append(vec)
        Xs = scaler.transform(X) if scaler else X
        preds = model.predict(Xs)
        out = {"predictions": preds}
        if blob["classes"]:
            out["labels"] = [blob["classes"][p] for p in preds]
            if hasattr(model, "predict_proba"):
                out["probabilities"] = [[round(v, 4) for v in p] for p in model.predict_proba(Xs)]
        return out

    # -- neural network playground ------------------------------------------------
    @app.post("/api/ml/playground", auth=True,
              summary="Train a small neural net on 2-D data; returns boundary snapshots")
    def playground(req):
        b = req.json_object()
        name = b.get("dataset", "moons")
        if name not in ("moons", "circles", "spiral", "xor", "blobs"):
            raise HTTPError(400, "Playground datasets: moons, circles, spiral, xor, blobs")
        n = int(min(max(int(b.get("n_samples", 200)), 50), 400))
        data = _load_dataset(name, {"n_samples": n, "noise": float(b.get("noise", 0.15))})
        params = ml.coerce_params("mlp", {
            "hidden_layers": b.get("hidden_layers", [8, 8]),
            "activation": b.get("activation", "tanh"),
            "learning_rate": b.get("learning_rate", 0.05),
            "epochs": min(int(b.get("epochs", 150)), 400)})
        width = sum(params["hidden_layers"])
        if n * params["epochs"] * width > 6_000_000:
            raise HTTPError(400, "Too much work for the playground: reduce epochs or neurons")
        model = ml.MLPClassifier(**params)
        scaler = ml.StandardScaler().fit(data.X)
        Xs = scaler.transform(data.X)
        snap_every = max(1, params["epochs"] // 8)
        frames = []

        def on_epoch(epoch, loss):
            if (epoch + 1) % snap_every == 0 or epoch == 0:
                acc = metrics.accuracy_score(data.y, model.predict(Xs))
                frames.append({"epoch": epoch + 1, "loss": loss, "accuracy": acc,
                               **decision_boundary(model, scaler, data.X, 32)})

        started = time.perf_counter()
        with heavy_job():
            model.fit(Xs, data.y, callback=on_epoch)
        return {"frames": frames, "loss_history": model.loss_history_,
                "points": [[x[0], x[1], y] for x, y in zip(data.X, data.y)],
                "accuracy": metrics.accuracy_score(data.y, model.predict(Xs)),
                "architecture": [2] + params["hidden_layers"] + [len(data.target_names)],
                "weights": model.weights_, "n_params": sum(len(W) * len(W[0]) + len(W)
                                                           for W in model.weights_),
                "ms": round((time.perf_counter() - started) * 1000)}

    # -- clustering -------------------------------------------------------------
    @app.post("/api/ml/cluster", auth=True,
              summary="k-means clustering with elbow curve and silhouette score")
    def cluster(req):
        b = req.json_object()
        data = _load_dataset(b.get("dataset", "blobs"), b.get("dataset_options") or {})
        k = int(min(max(int(b.get("k", 3)), 1), 10))
        scale = bool(b.get("scale", False))
        X = ml.StandardScaler().fit_transform(data.X) if scale else data.X
        with heavy_job():
            km = ml.KMeans(n_clusters=k).fit(X)
            elbow = ml.elbow_curve(X, range(1, 9))
            sil = metrics.silhouette_score(X, km.labels_) if k > 1 and len(X) <= 800 else None
        if data.n_features == 2:
            pts, centers, axes = X, km.cluster_centers_, data.feature_names
        else:
            pca = ml.PCA(2).fit(X)
            pts, centers, axes = pca.transform(X), pca.transform(km.cluster_centers_), ["PC1", "PC2"]
        agreement = None
        if data.task == "classification":
            # How well do clusters match the real classes?  (majority label per cluster)
            correct = 0
            for c in range(k):
                members = [data.y[i] for i, lab in enumerate(km.labels_) if lab == c]
                if members:
                    correct += max(members.count(v) for v in set(members))
            agreement = correct / len(X)
        return {"points": [[p[0], p[1], lab, (data.y[i] if data.task == "classification" else 0)]
                           for i, (p, lab) in enumerate(zip(pts, km.labels_))],
                "centers": [[c[0], c[1]] for c in centers], "axes": axes,
                "inertia": km.inertia_, "iterations": km.n_iter_, "history": km.history_,
                "elbow": elbow, "silhouette": sil, "agreement": agreement,
                "sizes": [km.labels_.count(c) for c in range(k)]}

    # -- text AI ------------------------------------------------------------------
    @app.post("/api/ml/text", auth=True,
              summary="Sentiment analysis + tokens + term frequencies for a text")
    def text_ai(req):
        text = str(req.json_object().get("text", ""))[:5000]
        if not text.strip():
            raise HTTPError(400, "Enter some text")
        analysis = ml.text.sentiment_analyzer().analyze(text)
        sentences = [s.strip() for s in text.replace("!", ".").replace("?", ".").split(".")
                     if s.strip()]
        per_sentence = [{"text": s, **{k: v for k, v in ml.text.sentiment_analyzer().analyze(s).items()
                                       if k in ("label", "confidence")}}
                        for s in sentences[:20]]
        words = ml.text.tokenize(text, remove_stop_words=False)
        return {**analysis, "sentences": per_sentence,
                "top_terms": ml.text.top_terms(text, 12),
                "stats": {"characters": len(text), "words": len(words),
                          "unique_words": len(set(words)), "sentences": len(sentences),
                          "avg_word_length": round(sum(map(len, words)) / len(words), 2)
                          if words else 0}}
