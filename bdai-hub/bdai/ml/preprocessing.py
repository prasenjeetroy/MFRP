"""
bdai.ml.preprocessing -- Getting data ready for models.

Many algorithms (k-NN, neural networks, gradient descent) care about the
*scale* of features.  If one feature is "house size in square feet"
(~1000s) and another is "number of rooms" (~1-10), distance-based models
will think size is 1000x more important.  Scaling fixes that.

Golden rule:  fit the scaler on the TRAINING data only, then use it to
transform both train and test.  Fitting on all data "leaks" information
about the test set into training.
"""

from __future__ import annotations

from itertools import combinations_with_replacement

from .base import Estimator


class StandardScaler(Estimator):
    """Transform each feature to mean 0, standard deviation 1.

        z = (x - mean) / std
    sklearn: sklearn.preprocessing.StandardScaler
    """

    task = "transform"
    _state_attrs = ("mean_", "scale_")

    def __init__(self):
        self.mean_ = None
        self.scale_ = None

    def fit(self, X, y=None):
        n = len(X)
        cols = list(zip(*X))
        self.mean_ = [sum(c) / n for c in cols]
        self.scale_ = []
        for c, m in zip(cols, self.mean_):
            sd = (sum((v - m) ** 2 for v in c) / n) ** 0.5
            self.scale_.append(sd if sd > 1e-12 else 1.0)  # avoid divide-by-zero
        return self

    def transform(self, X):
        self._check_fitted()
        return [[(v - m) / s for v, m, s in zip(row, self.mean_, self.scale_)] for row in X]

    def fit_transform(self, X, y=None):
        return self.fit(X).transform(X)

    def inverse_transform(self, X):
        return [[v * s + m for v, m, s in zip(row, self.mean_, self.scale_)] for row in X]


class MinMaxScaler(Estimator):
    """Squash each feature into the range [0, 1].

        x' = (x - min) / (max - min)
    """

    task = "transform"
    _state_attrs = ("min_", "range_")

    def __init__(self):
        self.min_ = None
        self.range_ = None

    def fit(self, X, y=None):
        cols = list(zip(*X))
        self.min_ = [min(c) for c in cols]
        self.range_ = [(max(c) - min(c)) or 1.0 for c in cols]
        return self

    def transform(self, X):
        self._check_fitted()
        return [[(v - lo) / r for v, lo, r in zip(row, self.min_, self.range_)] for row in X]

    def fit_transform(self, X, y=None):
        return self.fit(X).transform(X)


class LabelEncoder(Estimator):
    """Map text labels to integers:  ["cat", "dog", "cat"] -> [0, 1, 0]."""

    task = "transform"
    _state_attrs = ("classes_",)

    def __init__(self):
        self.classes_ = None

    def fit(self, y):
        self.classes_ = sorted(set(y), key=str)
        return self

    def transform(self, y):
        index = {c: i for i, c in enumerate(self.classes_)}
        try:
            return [index[v] for v in y]
        except KeyError as exc:
            raise ValueError(f"Unseen label {exc.args[0]!r}") from None

    def fit_transform(self, y):
        return self.fit(y).transform(y)

    def inverse_transform(self, codes):
        return [self.classes_[c] for c in codes]


class OneHotEncoder(Estimator):
    """Turn a category into a vector of 0s with a single 1.

        "red"   -> [1, 0, 0]
        "green" -> [0, 1, 0]
    Use it for categories with NO natural order (colours, cities).
    """

    task = "transform"
    _state_attrs = ("categories_",)

    def __init__(self):
        self.categories_ = None

    def fit(self, values):
        self.categories_ = sorted(set(values), key=str)
        return self

    def transform(self, values):
        index = {c: i for i, c in enumerate(self.categories_)}
        out = []
        for v in values:
            row = [0.0] * len(self.categories_)
            if v in index:
                row[index[v]] = 1.0
            out.append(row)
        return out


class PolynomialFeatures(Estimator):
    """Add squared and interaction terms so linear models can fit curves.

    [a, b] with degree=2  ->  [a, b, a*a, a*b, b*b]
    """

    task = "transform"
    _state_attrs = ("n_features_",)

    def __init__(self, degree: int = 2):
        self.degree = degree
        self.n_features_ = None

    def fit(self, X, y=None):
        self.n_features_ = len(X[0])
        return self

    def transform(self, X):
        self._check_fitted()
        idx = range(self.n_features_)
        combos = [c for d in range(2, self.degree + 1)
                  for c in combinations_with_replacement(idx, d)]
        out = []
        for row in X:
            extra = []
            for combo in combos:
                p = 1.0
                for i in combo:
                    p *= row[i]
                extra.append(p)
            out.append(list(row) + extra)
        return out

    def fit_transform(self, X, y=None):
        return self.fit(X).transform(X)
