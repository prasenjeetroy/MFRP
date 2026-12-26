"""
bdai.dsl.ml_builtins -- The "BDAI" part of BDAI Script: data & AI built-ins.

This is where the DSL meets the ML library.  Two new value types appear in
scripts:

    dataset  -- wraps bdai.ml.datasets.Dataset
    model    -- a trained estimator plus everything needed to use it
                (feature names, class names, the scaler it was trained with)

A typical pipeline reads almost like English thanks to the |> operator:

    let parts = dataset("iris") |> shuffle() |> split(0.8)
    let model = train("forest", parts[0], {n_estimators: 20})
    print(evaluate(model, parts[1]))
"""

from __future__ import annotations

import random

from .. import ml
from ..ml import datasets as ds_mod
from ..ml import metrics
from .builtins import _int, _list, _num, _str, builtin
from .datatypes import py_keys, record
from .errors import DSLRuntimeError
from .interpreter import to_str, type_name


# ---------------------------------------------------------------------------
# Value wrappers
# ---------------------------------------------------------------------------

class DatasetValue:
    dsl_type = "dataset"
    dsl_fields = ("name", "rows", "features", "classes", "task", "X", "y", "labels")

    def __init__(self, data: ds_mod.Dataset):
        self.data = data

    def dsl_len(self):
        return self.data.n_samples

    def dsl_member(self, name):
        d = self.data
        if name == "name":
            return d.name
        if name == "rows":
            return d.n_samples
        if name == "features":
            return list(d.feature_names)
        if name == "classes":
            return list(d.target_names) if d.target_names else None
        if name == "task":
            return d.task
        if name == "X":
            return [list(r) for r in d.X]
        if name == "y":
            return None if d.y is None else list(d.y)
        if name == "labels":
            return None if d.y is None else [d.label_name(v) for v in d.y]
        raise KeyError(name)

    def dsl_index(self, index):
        """ds[0] -> a row as a dict;  ds["petal_length"] -> a column as a list."""
        d = self.data
        if isinstance(index, str):
            if index in d.feature_names:
                j = d.feature_names.index(index)
                return [row[j] for row in d.X]
            if index in ("target", "y") and d.y is not None:
                return list(d.y)
            raise DSLRuntimeError(f"Dataset has no column '{index}'. "
                                  f"Columns: {', '.join(d.feature_names)}")
        if isinstance(index, int) and not isinstance(index, bool):
            if not -d.n_samples <= index < d.n_samples:
                raise DSLRuntimeError(f"Row {index} out of range ({d.n_samples} rows)")
            row = dict(zip(d.feature_names, d.X[index]))
            if d.y is not None:
                row["target"] = d.label_name(d.y[index])
            return record(row)                   # row.petal_length, row.target
        raise DSLRuntimeError("Dataset index must be a row number or a column name")

    def __repr__(self):
        d = self.data
        extra = f", {len(d.target_names)} classes" if d.target_names else f", {d.task}"
        return f"<dataset {d.name}: {d.n_samples} rows x {d.n_features} features{extra}>"


class ModelValue:
    dsl_type = "model"
    dsl_fields = ("algorithm", "task", "params", "features", "classes", "loss_history",
                  "importances", "trained_on")

    def __init__(self, algorithm, estimator, dataset: ds_mod.Dataset, scaler=None):
        self.algorithm = algorithm
        self.estimator = estimator
        self.feature_names = list(dataset.feature_names)
        self.target_names = dataset.target_names
        self.task = dataset.task
        self.trained_on = dataset.name
        self.scaler = scaler

    def prepare(self, X):
        return self.scaler.transform(X) if self.scaler else X

    def dsl_member(self, name):
        est = self.estimator
        if name == "algorithm":
            return self.algorithm
        if name == "task":
            return self.task
        if name == "params":
            return record(est.get_params())
        if name == "features":
            return list(self.feature_names)
        if name == "classes":
            return list(self.target_names) if self.target_names else None
        if name == "loss_history":
            return list(getattr(est, "loss_history_", []) or [])
        if name == "importances":
            imp = getattr(est, "feature_importances_", None)
            return dict(zip(self.feature_names, imp)) if imp else None
        if name == "trained_on":
            return self.trained_on
        raise KeyError(name)

    def __repr__(self):
        return f"<model {self.algorithm} trained on {self.trained_on}>"


def _dataset(value, what="argument") -> ds_mod.Dataset:
    if not isinstance(value, DatasetValue):
        raise DSLRuntimeError(f"{what} must be a dataset, got {type_name(value)}")
    return value.data


def _model(value) -> ModelValue:
    if not isinstance(value, ModelValue):
        raise DSLRuntimeError(f"expected a model (from train()), got {type_name(value)}")
    return value


def _options(args, i):
    if len(args) > i and args[i] is not None:
        if not isinstance(args[i], dict):
            raise DSLRuntimeError(f"options must be a dict like {{k: 5}}, got {type_name(args[i])}")
        return py_keys(args[i])
    return {}


# ---------------------------------------------------------------------------
# Datasets
# ---------------------------------------------------------------------------

@builtin("datasets", 0, 0, "data")
def b_datasets(interp, args, node):
    """datasets() -- names of the built-in datasets."""
    return list(ds_mod.DATASETS)


@builtin("dataset", 1, 2, "data")
def b_dataset(interp, args, node):
    """dataset(name, options?) -- load data. e.g. dataset("moons", {n_samples: 300, noise: 0.2})."""
    try:
        return DatasetValue(ds_mod.load(_str(args[0], "dataset name"), **_options(args, 1)))
    except ValueError as exc:
        raise DSLRuntimeError(str(exc)) from None


@builtin("make_dataset", 2, 3, "data")
def b_make_dataset(interp, args, node):
    """make_dataset(X, y, feature_names?) -- build your own dataset from lists."""
    X = [[_num(v, "feature value") for v in _list(row, "row")] for row in _list(args[0], "X")]
    y = _list(args[1], "y")
    if len(X) != len(y):
        raise DSLRuntimeError("X and y must have the same length")
    if not X:
        raise DSLRuntimeError("dataset cannot be empty")
    names = [to_str(n) for n in _list(args[2])] if len(args) > 2 else \
        [f"x{i + 1}" for i in range(len(X[0]))]
    if all(isinstance(v, str) for v in y):
        classes = sorted(set(y))
        return DatasetValue(ds_mod.Dataset("custom", X, [classes.index(v) for v in y],
                                           names, classes, "classification"))
    yn = [_num(v, "target") for v in y]
    is_class = all(float(v).is_integer() for v in yn) and len(set(yn)) <= 10
    if is_class:
        classes = sorted(set(int(v) for v in yn))
        return DatasetValue(ds_mod.Dataset("custom", X, [classes.index(int(v)) for v in yn], names,
                                           [str(c) for c in classes], "classification"))
    return DatasetValue(ds_mod.Dataset("custom", X, yn, names, None, "regression"))


@builtin("shuffle", 1, 2, "data")
def b_shuffle(interp, args, node):
    """shuffle(dataset_or_list, seed?) -- random order (returns a new value)."""
    seed = _int(args[1], "seed") if len(args) > 1 else None
    rng = random.Random(seed) if seed is not None else interp._rng
    if isinstance(args[0], list):
        out = list(args[0])
        rng.shuffle(out)
        return out
    d = _dataset(args[0])
    idx = list(range(d.n_samples))
    rng.shuffle(idx)
    return DatasetValue(d.subset(idx))


def split_dataset(interp, args, node):
    d = _dataset(args[0])
    ratio = _num(args[1], "ratio") if len(args) > 1 else 0.8
    if not 0 < ratio < 1:
        raise DSLRuntimeError("split ratio must be between 0 and 1 (e.g. 0.8 = 80% train)")
    cut = max(1, min(d.n_samples - 1, round(d.n_samples * ratio)))
    idx = list(range(d.n_samples))
    return [DatasetValue(d.subset(idx[:cut], d.name + "/train")),
            DatasetValue(d.subset(idx[cut:], d.name + "/test"))]


@builtin("head", 1, 2, "data")
def b_head(interp, args, node):
    """head(dataset, n?) -- show the first n rows as a table (default 5)."""
    d = _dataset(args[0])
    n = _int(args[1]) if len(args) > 1 else 5
    p = d.preview(n)
    interp.emit({"type": "table", "title": f"{d.name} (first {min(n, d.n_samples)} rows)",
                 "columns": p["columns"],
                 "rows": [[to_str(r[c]) for c in p["columns"]] for r in p["rows"]]})
    return None


@builtin("describe", 1, 1, "data")
def b_describe(interp, args, node):
    """describe(dataset) -- summary statistics per feature (and returns them as a dict)."""
    d = _dataset(args[0])
    stats = {}
    rows = []
    for j, name in enumerate(d.feature_names):
        col = [r[j] for r in d.X]
        s = record({"mean": ml.linalg.mean(col), "std": ml.linalg.std(col),
                    "min": min(col), "median": ml.linalg.median(col), "max": max(col)})
        stats[name] = s
        rows.append([name] + [to_str(round(v, 3)) for v in s.values()])
    interp.emit({"type": "table", "title": f"describe({d.name}) - {d.n_samples} rows",
                 "columns": ["feature", "mean", "std", "min", "median", "max"], "rows": rows})
    return record(stats)


@builtin("select", 2, 2, "data")
def b_select(interp, args, node):
    """select(dataset, ["feat_a", "feat_b"]) -- keep only some feature columns."""
    d = _dataset(args[0])
    names = [_str(n, "feature name") for n in _list(args[1], "feature list")]
    for n in names:
        if n not in d.feature_names:
            raise DSLRuntimeError(f"No feature '{n}'. Features: {', '.join(d.feature_names)}")
    idx = [d.feature_names.index(n) for n in names]
    return DatasetValue(d.with_X([[r[j] for j in idx] for r in d.X], names))


@builtin("where", 2, 2, "data")
def b_where(interp, args, node):
    """where(dataset, (row) ==> bool) -- keep rows matching a condition."""
    d = _dataset(args[0])
    fn = args[1]
    keep = []
    for i in range(d.n_samples):
        row = dict(zip(d.feature_names, d.X[i]))
        if d.y is not None:
            row["target"] = d.label_name(d.y[i])
        if interp.call(fn, [record(row)], node):
            keep.append(i)
    if not keep:
        raise DSLRuntimeError("where(): no rows matched")
    return DatasetValue(d.subset(keep))


@builtin("scale", 1, 1, "data")
def b_scale(interp, args, node):
    """scale(dataset) -- standardise features to mean 0 / std 1.
    Tip: train(..., {scale: true}) does this the leak-free way."""
    d = _dataset(args[0])
    return DatasetValue(d.with_X(ml.StandardScaler().fit_transform(d.X)))


@builtin("correlation", 3, 3, "data")
def b_correlation(interp, args, node):
    """correlation(dataset, feat_a, feat_b) -- Pearson correlation in [-1, 1]."""
    d = _dataset(args[0])
    cols = []
    for name in args[1:]:
        if name not in d.feature_names:
            raise DSLRuntimeError(f"No feature '{name}'")
        j = d.feature_names.index(name)
        cols.append([r[j] for r in d.X])
    return ml.linalg.correlation(*cols)


# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------

@builtin("algorithms", 0, 0, "ml")
def b_algorithms(interp, args, node):
    """algorithms() -- names of trainable algorithms."""
    return list(ml.ALGORITHMS)


@builtin("train", 2, 3, "ml")
def b_train(interp, args, node):
    """train(algorithm, dataset, params?) -- fit a model. Extra param scale: true standardises.
    e.g. train("knn", train_set, {k: 7, scale: true})"""
    algo = _str(args[0], "algorithm name")
    d = _dataset(args[1])
    params = dict(_options(args, 2))
    want_scale = bool(params.pop("scale", False))
    if d.y is None:
        raise DSLRuntimeError("Cannot train a supervised model on unlabeled data")
    spec = ml.ALGORITHMS.get(algo)
    if spec is None:
        raise DSLRuntimeError(f"Unknown algorithm '{algo}'. Try: {', '.join(ml.ALGORITHMS)}")
    if spec["task"] != d.task:
        raise DSLRuntimeError(f"'{algo}' is for {spec['task']} but '{d.name}' is a {d.task} "
                              f"dataset")
    try:
        model = ml.make_model(algo, params)
        scaler = ml.StandardScaler().fit(d.X) if want_scale else None
        X = scaler.transform(d.X) if scaler else d.X
        model.fit(X, d.y)
    except ValueError as exc:
        raise DSLRuntimeError(str(exc)) from None
    return ModelValue(algo, model, d, scaler)


@builtin("predict", 2, 2, "ml")
def b_predict(interp, args, node):
    """predict(model, data) -- data may be a dataset, a list of rows, one row, or a dict row."""
    m = _model(args[0])
    data = args[1]
    single = False
    if isinstance(data, DatasetValue):
        X = data.data.X
    elif isinstance(data, dict):
        try:
            X = [[_num(data[f], f) for f in m.feature_names]]
        except KeyError as exc:
            raise DSLRuntimeError(f"Row is missing feature {exc}") from None
        single = True
    elif isinstance(data, list) and data and not isinstance(data[0], list):
        X, single = [[_num(v) for v in data]], True
    else:
        X = [[_num(v) for v in _list(r)] for r in _list(data)]
    if X and len(X[0]) != len(m.feature_names):
        raise DSLRuntimeError(f"Model expects {len(m.feature_names)} features "
                              f"({', '.join(m.feature_names)}), got {len(X[0])}")
    preds = m.estimator.predict(m.prepare(X))
    if m.target_names:
        preds = [m.target_names[p] for p in preds]
    return preds[0] if single else preds


@builtin("evaluate", 2, 2, "ml")
def b_evaluate(interp, args, node):
    """evaluate(model, test_dataset) -- metrics dict (accuracy/f1 or rmse/r2)."""
    m = _model(args[0])
    d = _dataset(args[1])
    preds = m.estimator.predict(m.prepare(d.X))
    if m.task == "classification":
        prf = metrics.precision_recall_f1(d.y, preds)
        return record({"accuracy": metrics.accuracy_score(d.y, preds), "precision": prf["precision"],
                       "recall": prf["recall"], "f1": prf["f1"]})
    return record(metrics.regression_report(d.y, preds))


@builtin("confusion", 2, 2, "ml")
def b_confusion(interp, args, node):
    """confusion(model, test_dataset) -- show & return the confusion matrix."""
    m = _model(args[0])
    d = _dataset(args[1])
    if m.task != "classification":
        raise DSLRuntimeError("confusion() is only for classifiers")
    preds = m.estimator.predict(m.prepare(d.X))
    labels = list(range(len(m.target_names)))
    cm = metrics.confusion_matrix(d.y, preds, labels)
    interp.emit({"type": "table", "title": "Confusion matrix (rows = true, cols = predicted)",
                 "columns": ["true \\ pred"] + list(m.target_names),
                 "rows": [[m.target_names[i]] + [str(v) for v in row] for i, row in enumerate(cm)]})
    return cm


@builtin("cross_validate", 2, 4, "ml")
def b_cross_validate(interp, args, node):
    """cross_validate(algorithm, dataset, k?, params?) -- k-fold CV -> {scores, mean, std}."""
    algo = _str(args[0])
    d = _dataset(args[1])
    k = _int(args[2], "k") if len(args) > 2 and args[2] is not None else 5
    if not 2 <= k <= 20:
        raise DSLRuntimeError("k must be between 2 and 20")
    params = _options(args, 3)
    try:
        model = ml.make_model(algo, params)
    except ValueError as exc:
        raise DSLRuntimeError(str(exc)) from None
    return record(ml.summarize_scores(ml.cross_val_score(model, d.X, d.y, cv=k)))


@builtin("tune", 3, 4, "ml")
def b_tune(interp, args, node):
    """tune(algorithm, dataset, {param: [values...]}, k?) -- grid search with CV."""
    algo = _str(args[0])
    d = _dataset(args[1])
    grid = args[2]
    if not isinstance(grid, dict) or not grid:
        raise DSLRuntimeError("grid must be a dict like {k: [1, 3, 5]}")
    grid = py_keys(grid)
    total = 1
    for key, values in grid.items():
        _list(values, f"grid values for '{key}'")
        total *= len(values)
        ml.coerce_params(algo, {key: values[0]})
    if total > 30:
        raise DSLRuntimeError(f"Grid has {total} combinations; keep it at 30 or fewer")
    k = _int(args[3]) if len(args) > 3 else 3
    result = ml.grid_search(ml.make_model(algo), grid, d.X, d.y, cv=k)
    interp.emit({"type": "table", "title": f"tune({algo}) - {k}-fold CV",
                 "columns": ["params", "mean", "std"],
                 "rows": [[to_str(r["params"]), f"{r['mean']:.4f}", f"{r['std']:.4f}"]
                          for r in result["results"]]})
    return record({"best_params": record(result["best_params"]), "best_score": result["best_score"]})


@builtin("explain", 1, 1, "ml")
def b_explain(interp, args, node):
    """explain(model) -- print what the model learned (rules, weights or importances)."""
    m = _model(args[0])
    est = m.estimator
    if hasattr(est, "export_text"):
        interp.emit({"type": "code", "text": est.export_text(m.feature_names, m.target_names)})
    elif m.algorithm == "linear":
        terms = " + ".join(f"{w:.3f}*{f}" for w, f in zip(est.coef_, m.feature_names))
        interp.print(f"y = {terms} + {est.intercept_:.3f}")
    imp = getattr(est, "feature_importances_", None)
    if imp:
        interp.emit({"type": "chart", "spec": chart_spec(
            "bar", dict(zip(m.feature_names, imp)), {"title": "Feature importance"})})
    elif not hasattr(est, "export_text") and m.algorithm != "linear":
        interp.print(f"{m.algorithm}: {ml.ALGORITHMS[m.algorithm]['explain']}")
    return None


# ---------------------------------------------------------------------------
# Unsupervised
# ---------------------------------------------------------------------------

@builtin("kmeans", 2, 2, "ml")
def b_kmeans(interp, args, node):
    """kmeans(dataset, k) -- cluster rows -> {labels, centers, inertia, silhouette}."""
    d = _dataset(args[0])
    k = _int(args[1], "k")
    if not 1 <= k <= 12:
        raise DSLRuntimeError("k must be between 1 and 12")
    km = ml.KMeans(n_clusters=k).fit(d.X)
    sil = metrics.silhouette_score(d.X, km.labels_) if k > 1 and d.n_samples <= 600 else None
    return record({"labels": km.labels_, "centers": km.cluster_centers_, "inertia": km.inertia_,
                   "silhouette": sil})


@builtin("pca", 1, 2, "ml")
def b_pca(interp, args, node):
    """pca(dataset, n?) -- project onto the top-n principal components (default 2)."""
    d = _dataset(args[0])
    n = _int(args[1]) if len(args) > 1 else 2
    p = ml.PCA(n_components=n).fit(d.X)
    names = [f"PC{i + 1}" for i in range(len(p.components_))]
    out = d.with_X(p.transform(d.X), names, d.name + "/pca")
    out.meta["explained_variance_ratio"] = p.explained_variance_ratio_
    interp.print("explained variance: " + ", ".join(
        f"{n_}={r:.1%}" for n_, r in zip(names, p.explained_variance_ratio_)))
    return DatasetValue(out)


# ---------------------------------------------------------------------------
# Text AI
# ---------------------------------------------------------------------------

@builtin("tokenize", 1, 1, "text")
def b_tokenize(interp, args, node):
    """tokenize(text) -- lower-case word tokens without stop-words."""
    return ml.text.tokenize(_str(args[0]))


@builtin("sentiment", 1, 1, "text")
def b_sentiment(interp, args, node):
    """sentiment(text) -- {label, confidence} from a Naive Bayes model."""
    r = ml.text.sentiment_analyzer().analyze(_str(args[0]))
    return record({"label": r["label"], "confidence": r["confidence"]})


# ---------------------------------------------------------------------------
# Charts
# ---------------------------------------------------------------------------

def chart_spec(kind: str, data, options: dict) -> dict:
    title = to_str(options.get("title")) if options.get("title") is not None else None
    if kind == "line":
        if isinstance(data, list):
            series = {"value": [_num(v) for v in data]}
        elif isinstance(data, dict):
            series = {to_str(k): [_num(v) for v in _list(vals)] for k, vals in data.items()}
        else:
            raise DSLRuntimeError("line chart needs a list of numbers or a dict of lists")
        return {"kind": "line", "series": series, "title": title}
    if kind == "bar":
        if isinstance(data, dict):
            labels, values = [to_str(k) for k in data], [_num(v) for v in data.values()]
        else:
            values = [_num(v) for v in _list(data)]
            labels = [str(i) for i in range(len(values))]
        return {"kind": "bar", "labels": labels, "values": values, "title": title}
    if kind == "scatter":
        if isinstance(data, DatasetValue):
            d = data.data
            if d.n_features < 2:
                raise DSLRuntimeError("scatter of a dataset needs at least 2 features "
                                      "(tip: pca(ds) first)")
            groups = [d.y[i] if d.task == "classification" else 0 for i in range(d.n_samples)]
            color_by = options.get("color")
            if isinstance(color_by, list) and len(color_by) == d.n_samples:
                groups = [int(_num(v)) if isinstance(v, (int, float)) else 0 for v in color_by]
            return {"kind": "scatter", "points": [[r[0], r[1]] for r in d.X], "groups": groups,
                    "group_names": d.target_names if color_by is None else None,
                    "x_label": d.feature_names[0], "y_label": d.feature_names[1],
                    "title": title or d.name}
        pts = [[_num(p[0]), _num(p[1])] for p in _list(data) if isinstance(p, list) and len(p) >= 2]
        return {"kind": "scatter", "points": pts, "groups": [0] * len(pts), "title": title}
    raise DSLRuntimeError(f"Unknown chart kind '{kind}'. Use line, bar or scatter")
