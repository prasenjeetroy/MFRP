"""
bdai.ml.model_selection -- Honest evaluation.

The #1 mistake beginners make: testing a model on the same data it was
trained on.  A model that memorised the answers scores 100% and is useless
on new data.  This is called OVERFITTING.

Tools here:
  * train_test_split  - hold back some data the model never sees in training
  * KFold / cross_val_score - repeat the split k times and average, so the
                        score doesn't depend on one lucky/unlucky split
  * grid_search       - try every combination of hyper-parameters and keep
                        the best (by cross-validation, never by test score!)
"""

from __future__ import annotations

import itertools
import math
import random


def train_test_split(X, y, test_size: float = 0.2, random_state: int | None = 42,
                     stratify: bool = False):
    """Shuffle and split into (X_train, X_test, y_train, y_test).

    stratify=True keeps the class proportions equal in both parts, which
    matters for small or imbalanced datasets.
    """
    if not 0.0 < test_size < 1.0:
        raise ValueError("test_size must be between 0 and 1")
    rng = random.Random(random_state)
    n = len(X)
    if stratify:
        by_class: dict = {}
        for i, label in enumerate(y):
            by_class.setdefault(label, []).append(i)
        test_idx = []
        for idx in by_class.values():
            rng.shuffle(idx)
            test_idx += idx[: max(1, round(len(idx) * test_size))]
        test_set = set(test_idx)
        train_idx = [i for i in range(n) if i not in test_set]
        rng.shuffle(train_idx)
    else:
        idx = list(range(n))
        rng.shuffle(idx)
        cut = max(1, int(round(n * test_size)))
        test_idx, train_idx = idx[:cut], idx[cut:]
    return ([X[i] for i in train_idx], [X[i] for i in test_idx],
            [y[i] for i in train_idx], [y[i] for i in test_idx])


class KFold:
    """Split indices into k folds; each fold is the test set exactly once."""

    def __init__(self, n_splits: int = 5, shuffle: bool = True, random_state: int = 42):
        if n_splits < 2:
            raise ValueError("n_splits must be at least 2")
        self.n_splits = n_splits
        self.shuffle = shuffle
        self.random_state = random_state

    def split(self, X):
        n = len(X)
        idx = list(range(n))
        if self.shuffle:
            random.Random(self.random_state).shuffle(idx)
        fold_sizes = [n // self.n_splits + (1 if i < n % self.n_splits else 0)
                      for i in range(self.n_splits)]
        start = 0
        for size in fold_sizes:
            test = idx[start:start + size]
            train = idx[:start] + idx[start + size:]
            yield train, test
            start += size


def cross_val_score(estimator, X, y, cv: int = 5, random_state: int = 42):
    """Score a model k times on k different held-out folds.

    `estimator` is cloned for every fold so folds never share learned state.
    Returns the list of scores (accuracy for classifiers, R^2 for regressors).
    """
    scores = []
    for train, test in KFold(cv, random_state=random_state).split(X):
        model = estimator.clone()
        model.fit([X[i] for i in train], [y[i] for i in train])
        scores.append(model.score([X[i] for i in test], [y[i] for i in test]))
    return scores


def summarize_scores(scores):
    m = sum(scores) / len(scores)
    sd = math.sqrt(sum((s - m) ** 2 for s in scores) / len(scores))
    return {"scores": scores, "mean": m, "std": sd}


def grid_search(estimator, param_grid: dict, X, y, cv: int = 3):
    """Exhaustively try all parameter combinations.

    param_grid = {"k": [1, 3, 5], "weights": ["uniform", "distance"]}
    tries 3 x 2 = 6 models, each with cv-fold cross-validation.
    """
    keys = list(param_grid)
    results = []
    for values in itertools.product(*(param_grid[k] for k in keys)):
        params = dict(zip(keys, values))
        model = estimator.clone().set_params(**params)
        summary = summarize_scores(cross_val_score(model, X, y, cv=cv))
        results.append({"params": params, "mean": summary["mean"], "std": summary["std"]})
    results.sort(key=lambda r: r["mean"], reverse=True)
    return {"best_params": results[0]["params"], "best_score": results[0]["mean"],
            "results": results}


def learning_curve(estimator, X_train, y_train, X_test, y_test,
                   fractions=(0.1, 0.25, 0.5, 0.75, 1.0)):
    """Train on growing fractions of the data and record train/test scores.

    A big gap between train and test score = overfitting (high variance).
    Both scores low = underfitting (high bias).
    """
    out = []
    for f in fractions:
        n = max(2, int(len(X_train) * f))
        model = estimator.clone().fit(X_train[:n], y_train[:n])
        out.append({"fraction": f, "n": n,
                    "train": model.score(X_train[:n], y_train[:n]),
                    "test": model.score(X_test, y_test)})
    return out
