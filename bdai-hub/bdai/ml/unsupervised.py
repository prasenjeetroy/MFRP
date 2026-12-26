"""
bdai.ml.unsupervised -- Learning WITHOUT labels.

K-MEANS CLUSTERING groups points into k clusters:
    1. pick k starting centres (k-means++ picks them spread out)
    2. assign every point to its nearest centre
    3. move every centre to the mean of its points
    4. repeat 2-3 until nothing changes
It minimises "inertia" = total squared distance to the assigned centre.

PCA (Principal Component Analysis) finds the directions in which the data
varies the most.  Projecting onto the top 2 directions lets us *draw* a
dataset that has 4, 10 or 100 features -- that is how the ML Lab plots Iris.
"""

from __future__ import annotations

import random

from . import linalg as la
from .base import Estimator, check_X_y


class KMeans(Estimator):
    """k-means clustering with k-means++ initialisation and multiple restarts."""

    task = "clustering"
    _state_attrs = ("cluster_centers_", "inertia_")

    def __init__(self, n_clusters: int = 3, max_iter: int = 100, n_init: int = 4,
                 tol: float = 1e-6, random_state: int = 42):
        self.n_clusters = n_clusters
        self.max_iter = max_iter
        self.n_init = n_init
        self.tol = tol
        self.random_state = random_state
        self.cluster_centers_ = None
        self.inertia_ = None
        self.labels_ = None
        self.history_: list[float] = []
        self.n_iter_ = 0

    # k-means++: each new centre is chosen with probability proportional to
    # its squared distance from the closest existing centre.
    def _init_centers(self, X, rng):
        centers = [list(X[rng.randrange(len(X))])]
        while len(centers) < self.n_clusters:
            d2 = [min(la.squared_euclidean(x, c) for c in centers) for x in X]
            total = sum(d2)
            if total == 0:
                centers.append(list(X[rng.randrange(len(X))]))
                continue
            r, acc = rng.random() * total, 0.0
            for x, d in zip(X, d2):
                acc += d
                if acc >= r:
                    centers.append(list(x))
                    break
        return centers

    def _run_once(self, X, rng):
        centers = self._init_centers(X, rng)
        history = []
        labels = [0] * len(X)
        it = 0
        for it in range(1, self.max_iter + 1):
            # assignment step
            labels = [la.argmin([la.squared_euclidean(x, c) for c in centers]) for x in X]
            # update step
            new_centers = []
            for k in range(self.n_clusters):
                members = [x for x, lab in zip(X, labels) if lab == k]
                new_centers.append(la.column_means(members) if members
                                   else list(X[rng.randrange(len(X))]))
            shift = sum(la.squared_euclidean(a, b) for a, b in zip(centers, new_centers))
            centers = new_centers
            history.append(_inertia(X, labels, centers))
            if shift < self.tol:
                break
        labels = [la.argmin([la.squared_euclidean(x, c) for c in centers]) for x in X]
        return centers, labels, _inertia(X, labels, centers), history, it

    def fit(self, X, y=None):
        X = check_X_y(X)
        if self.n_clusters > len(X):
            raise ValueError("n_clusters cannot exceed the number of samples")
        rng = random.Random(self.random_state)
        best = None
        for _ in range(max(1, int(self.n_init))):
            result = self._run_once(X, rng)
            if best is None or result[2] < best[2]:
                best = result
        (self.cluster_centers_, self.labels_, self.inertia_,
         self.history_, self.n_iter_) = best
        return self

    def predict(self, X):
        self._check_fitted()
        return [la.argmin([la.squared_euclidean(x, c) for c in self.cluster_centers_])
                for x in X]

    def fit_predict(self, X, y=None):
        return self.fit(X).labels_


def _inertia(X, labels, centers):
    return sum(la.squared_euclidean(x, centers[k]) for x, k in zip(X, labels))


def elbow_curve(X, k_values=range(1, 9), random_state: int = 42):
    """Inertia for several k.  Look for the 'elbow' where gains flatten."""
    return [{"k": k, "inertia": KMeans(n_clusters=k, n_init=2,
                                       random_state=random_state).fit(X).inertia_}
            for k in k_values if k <= len(X)]


class PCA(Estimator):
    """Principal Component Analysis via eigenvectors of the covariance matrix."""

    task = "transform"
    _state_attrs = ("components_", "mean_", "explained_variance_",
                    "explained_variance_ratio_")

    def __init__(self, n_components: int = 2):
        self.n_components = n_components
        self.components_ = None
        self.mean_ = None
        self.explained_variance_ = None
        self.explained_variance_ratio_ = None

    def fit(self, X, y=None):
        X = check_X_y(X)
        k = min(int(self.n_components), len(X[0]))
        self.mean_ = la.column_means(X)
        cov = la.covariance_matrix(X)
        values, vectors = la.top_eigenvectors(cov, k)
        # Fix the sign so results are deterministic (largest |component| > 0).
        fixed = []
        for v in vectors:
            big = max(v, key=abs)
            fixed.append([x if big >= 0 else -x for x in v])
        total_var = sum(cov[i][i] for i in range(len(cov))) or 1.0
        self.components_ = fixed
        self.explained_variance_ = values
        self.explained_variance_ratio_ = [v / total_var for v in values]
        return self

    def transform(self, X):
        self._check_fitted()
        Xc = la.center(X, self.mean_)
        return [[la.dot(row, comp) for comp in self.components_] for row in Xc]

    def fit_transform(self, X, y=None):
        return self.fit(X).transform(X)

    def inverse_transform(self, Z):
        out = []
        for z in Z:
            row = list(self.mean_)
            for coef, comp in zip(z, self.components_):
                row = [r + coef * c for r, c in zip(row, comp)]
            out.append(row)
        return out
