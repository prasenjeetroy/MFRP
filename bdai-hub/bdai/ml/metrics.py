"""
bdai.ml.metrics -- How good is a model?

A model is only as useful as our ability to *measure* it.  This module has
the standard metrics.  scikit-learn has functions with the same names in
`sklearn.metrics`, so what you learn here transfers directly.

Classification (predicting a category):
    accuracy   = correct / total
    precision  = of the things I called "cat", how many really were cats?
    recall     = of all the real cats, how many did I find?
    f1         = harmonic mean of precision and recall

Regression (predicting a number):
    MSE / RMSE = average squared error (RMSE is in the target's units)
    MAE        = average absolute error (robust to outliers)
    R^2        = fraction of variance explained (1 is perfect)
"""

from __future__ import annotations

import math
from typing import Sequence


# ---------------------------------------------------------------------------
# Classification
# ---------------------------------------------------------------------------

def accuracy_score(y_true: Sequence, y_pred: Sequence) -> float:
    if not y_true:
        return 0.0
    return sum(1 for t, p in zip(y_true, y_pred) if t == p) / len(y_true)


def confusion_matrix(y_true: Sequence, y_pred: Sequence, labels: Sequence | None = None):
    """Rows = true label, columns = predicted label.

    The diagonal holds the correct predictions; everything off the diagonal is
    a specific kind of mistake ("predicted versicolor but it was virginica").
    """
    if labels is None:
        labels = sorted(set(y_true) | set(y_pred))
    index = {label: i for i, label in enumerate(labels)}
    m = [[0] * len(labels) for _ in labels]
    for t, p in zip(y_true, y_pred):
        if t in index and p in index:
            m[index[t]][index[p]] += 1
    return m


def precision_recall_f1(y_true: Sequence, y_pred: Sequence, labels: Sequence | None = None):
    """Per-class precision, recall and F1 plus their macro averages."""
    if labels is None:
        labels = sorted(set(y_true) | set(y_pred))
    per_class = {}
    for label in labels:
        tp = sum(1 for t, p in zip(y_true, y_pred) if t == label and p == label)
        fp = sum(1 for t, p in zip(y_true, y_pred) if t != label and p == label)
        fn = sum(1 for t, p in zip(y_true, y_pred) if t == label and p != label)
        precision = tp / (tp + fp) if tp + fp else 0.0
        recall = tp / (tp + fn) if tp + fn else 0.0
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
        per_class[label] = {"precision": precision, "recall": recall, "f1": f1,
                            "support": tp + fn}
    n = len(labels) or 1
    return {
        "precision": sum(c["precision"] for c in per_class.values()) / n,
        "recall": sum(c["recall"] for c in per_class.values()) / n,
        "f1": sum(c["f1"] for c in per_class.values()) / n,
        "per_class": per_class,
    }


def classification_report(y_true, y_pred, target_names=None) -> dict:
    """Everything you usually want to know about a classifier in one dict."""
    labels = sorted(set(y_true) | set(y_pred))
    prf = precision_recall_f1(y_true, y_pred, labels)
    names = {lab: (target_names[lab] if target_names and isinstance(lab, int)
                   and lab < len(target_names) else str(lab)) for lab in labels}
    return {
        "accuracy": accuracy_score(y_true, y_pred),
        "precision": prf["precision"],
        "recall": prf["recall"],
        "f1": prf["f1"],
        "per_class": {names[lab]: v for lab, v in prf["per_class"].items()},
        "confusion_matrix": confusion_matrix(y_true, y_pred, labels),
        "labels": [names[lab] for lab in labels],
    }


def log_loss(y_true: Sequence[int], proba: Sequence[Sequence[float]], eps: float = 1e-12) -> float:
    """Cross-entropy: punishes confident wrong answers very strongly.

    loss = -mean( log( probability assigned to the TRUE class ) )
    """
    total = 0.0
    for t, p in zip(y_true, proba):
        total -= math.log(min(max(p[t], eps), 1 - eps))
    return total / len(y_true)


# ---------------------------------------------------------------------------
# Regression
# ---------------------------------------------------------------------------

def mean_squared_error(y_true: Sequence[float], y_pred: Sequence[float]) -> float:
    return sum((t - p) ** 2 for t, p in zip(y_true, y_pred)) / len(y_true)


def root_mean_squared_error(y_true, y_pred) -> float:
    return math.sqrt(mean_squared_error(y_true, y_pred))


def mean_absolute_error(y_true, y_pred) -> float:
    return sum(abs(t - p) for t, p in zip(y_true, y_pred)) / len(y_true)


def r2_score(y_true: Sequence[float], y_pred: Sequence[float]) -> float:
    """R^2 = 1 - (model's squared error) / (squared error of predicting the mean)."""
    m = sum(y_true) / len(y_true)
    ss_res = sum((t - p) ** 2 for t, p in zip(y_true, y_pred))
    ss_tot = sum((t - m) ** 2 for t in y_true)
    return 1.0 - ss_res / ss_tot if ss_tot else 0.0


def regression_report(y_true, y_pred) -> dict:
    return {
        "mse": mean_squared_error(y_true, y_pred),
        "rmse": root_mean_squared_error(y_true, y_pred),
        "mae": mean_absolute_error(y_true, y_pred),
        "r2": r2_score(y_true, y_pred),
    }


# ---------------------------------------------------------------------------
# Clustering
# ---------------------------------------------------------------------------

def inertia(X, labels, centers) -> float:
    """Sum of squared distances from each point to its cluster centre."""
    return sum(sum((a - b) ** 2 for a, b in zip(x, centers[c]))
               for x, c in zip(X, labels))


def silhouette_score(X, labels) -> float:
    """How well separated are the clusters?  Range [-1, 1], higher is better.

    For each point: a = mean distance to its own cluster,
                    b = mean distance to the nearest other cluster,
                    s = (b - a) / max(a, b)
    O(n^2) -- fine for the small datasets we use.
    """
    clusters = sorted(set(labels))
    if len(clusters) < 2:
        return 0.0

    def dist(p, q):
        return math.sqrt(sum((a - b) ** 2 for a, b in zip(p, q)))

    scores = []
    for i, x in enumerate(X):
        sums = {c: 0.0 for c in clusters}
        counts = {c: 0 for c in clusters}
        for j, other in enumerate(X):
            if i != j:
                sums[labels[j]] += dist(x, other)
                counts[labels[j]] += 1
        own = labels[i]
        if counts[own] == 0:
            scores.append(0.0)
            continue
        a = sums[own] / counts[own]
        b = min(sums[c] / counts[c] for c in clusters if c != own and counts[c])
        scores.append((b - a) / max(a, b) if max(a, b) else 0.0)
    return sum(scores) / len(scores)
