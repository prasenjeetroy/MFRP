"""
bdai.ml.neighbors -- k-Nearest Neighbours (k-NN).

The laziest learner there is: `fit` just memorises the training data.
To predict a new point we find the k training points closest to it and
let them vote (classification) or average them (regression).

    "Tell me who your neighbours are and I'll tell you who you are."

Things to notice:
  * small k  -> wiggly decision boundary, sensitive to noise (overfits)
  * large k  -> smooth boundary, may miss detail (underfits)
  * Features MUST be on similar scales, otherwise one feature dominates the
    distance.  Try it in the ML Lab with and without scaling!
"""

from __future__ import annotations

from collections import Counter

from . import linalg as la
from .base import ClassifierMixin, Estimator, RegressorMixin, check_X_y

_METRICS = {"euclidean": la.euclidean, "manhattan": la.manhattan}


class _KNNBase(Estimator):
    _state_attrs = ("X_", "y_")

    def __init__(self, k: int = 5, weights: str = "uniform", metric: str = "euclidean"):
        self.k = k
        self.weights = weights
        self.metric = metric
        self.X_ = None
        self.y_ = None

    def fit(self, X, y):
        if self.metric not in _METRICS:
            raise ValueError(f"metric must be one of {sorted(_METRICS)}")
        if self.weights not in ("uniform", "distance"):
            raise ValueError("weights must be 'uniform' or 'distance'")
        self.X_, self.y_ = check_X_y(X, y)
        return self

    def kneighbors(self, x):
        """Return [(distance, label), ...] for the k closest training points."""
        self._check_fitted()
        dist = _METRICS[self.metric]
        pairs = sorted(((dist(x, xi), yi) for xi, yi in zip(self.X_, self.y_)),
                       key=lambda p: p[0])
        return pairs[: max(1, int(self.k))]


class KNNClassifier(ClassifierMixin, _KNNBase):

    def predict_one(self, x):
        neighbours = self.kneighbors(x)
        if self.weights == "uniform":
            return Counter(label for _, label in neighbours).most_common(1)[0][0]
        votes: dict = {}
        for d, label in neighbours:
            votes[label] = votes.get(label, 0.0) + 1.0 / (d + 1e-9)
        return max(votes, key=votes.get)

    def predict(self, X):
        return [self.predict_one(x) for x in X]

    def predict_proba(self, X):
        classes = sorted(set(self.y_))
        out = []
        for x in X:
            counts = Counter(label for _, label in self.kneighbors(x))
            total = sum(counts.values())
            out.append([counts.get(c, 0) / total for c in classes])
        return out


class KNNRegressor(RegressorMixin, _KNNBase):

    def predict_one(self, x):
        neighbours = self.kneighbors(x)
        if self.weights == "uniform":
            return sum(v for _, v in neighbours) / len(neighbours)
        w = [1.0 / (d + 1e-9) for d, _ in neighbours]
        return sum(wi * v for wi, (_, v) in zip(w, neighbours)) / sum(w)

    def predict(self, X):
        return [self.predict_one(x) for x in X]
