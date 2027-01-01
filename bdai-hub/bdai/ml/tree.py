"""
bdai.ml.tree -- Decision trees and random forests.

A decision tree is a flowchart of yes/no questions learned from data:

        petal_length <= 2.45 ?
        ├── yes -> setosa
        └── no  -> petal_width <= 1.75 ?
                   ├── yes -> versicolor
                   └── no  -> virginica

Training is greedy: at each node, try every feature and every threshold,
and keep the question that makes the two child groups as "pure" as
possible.  Purity is measured with:

    Gini impurity   = 1 - sum(p_k^2)          (0 = perfectly pure)
    Entropy         = -sum(p_k * log2 p_k)
    Variance        (for regression trees)

The split search here sorts each feature once and sweeps left-to-right,
updating class counts incrementally -- O(n log n) per feature instead of
the naive O(n^2).  That trick is what makes real tree libraries fast.

A RANDOM FOREST trains many trees on random subsets of rows and features,
then lets them vote.  Individual trees overfit in different ways; the
average of many is far more robust ("wisdom of the crowd").
"""

from __future__ import annotations

import math
import random
from collections import Counter

from .base import ClassifierMixin, Estimator, RegressorMixin, check_X_y


# ---------------------------------------------------------------------------
# Impurity measures
# ---------------------------------------------------------------------------

def gini(counts, total) -> float:
    if total == 0:
        return 0.0
    return 1.0 - sum((c / total) ** 2 for c in counts)


def entropy(counts, total) -> float:
    if total == 0:
        return 0.0
    return -sum((c / total) * math.log2(c / total) for c in counts if c)


_CRITERIA = {"gini": gini, "entropy": entropy}


def _feature_subset(n_features, max_features, rng):
    """Which features may this node look at?  (Random forests use a subset.)"""
    if max_features in (None, "all"):
        return list(range(n_features))
    if max_features == "sqrt":
        k = max(1, int(math.sqrt(n_features)))
    elif max_features == "log2":
        k = max(1, int(math.log2(n_features)))
    else:
        k = max(1, min(n_features, int(max_features)))
    return rng.sample(range(n_features), k)


# ---------------------------------------------------------------------------
# Classification tree
# ---------------------------------------------------------------------------

class DecisionTreeClassifier(ClassifierMixin, Estimator):
    """CART-style classification tree.

    Parameters
    ----------
    max_depth : stop splitting below this depth (the main overfitting knob)
    min_samples_split : a node needs at least this many samples to split
    criterion : "gini" or "entropy"
    max_features : None, "sqrt", "log2" or an int (used by random forests)
    """

    _state_attrs = ("tree_", "classes_", "n_features_", "feature_importances_")

    def __init__(self, max_depth: int = 5, min_samples_split: int = 2,
                 criterion: str = "gini", max_features=None, random_state: int = 42):
        self.max_depth = max_depth
        self.min_samples_split = min_samples_split
        self.criterion = criterion
        self.max_features = max_features
        self.random_state = random_state
        self.tree_ = None
        self.classes_ = None
        self.n_features_ = None
        self.feature_importances_ = None

    # -- training -------------------------------------------------------------
    def fit(self, X, y):
        if self.criterion not in _CRITERIA:
            raise ValueError(f"criterion must be one of {sorted(_CRITERIA)}")
        X, y = check_X_y(X, y)
        self.classes_ = sorted(set(y))
        index = {c: i for i, c in enumerate(self.classes_)}
        targets = [index[v] for v in y]
        self.n_features_ = len(X[0])
        self._importance = [0.0] * self.n_features_
        self._rng = random.Random(self.random_state)
        self._impurity = _CRITERIA[self.criterion]
        self.tree_ = self._build(X, targets, list(range(len(X))), depth=0)
        total = sum(self._importance) or 1.0
        self.feature_importances_ = [v / total for v in self._importance]
        return self

    def _leaf(self, targets, rows):
        counts = Counter(targets[i] for i in rows)
        k = len(self.classes_)
        proba = [counts.get(c, 0) / len(rows) for c in range(k)]
        best = max(range(k), key=lambda c: proba[c])
        return {"leaf": True, "value": best, "proba": proba, "samples": len(rows)}

    def _build(self, X, targets, rows, depth):
        k = len(self.classes_)
        counts = [0] * k
        for i in rows:
            counts[targets[i]] += 1
        node_impurity = self._impurity(counts, len(rows))
        if (depth >= self.max_depth or len(rows) < self.min_samples_split
                or node_impurity == 0.0):
            return self._leaf(targets, rows)

        best = self._best_split(X, targets, rows, counts, node_impurity)
        if best is None:
            return self._leaf(targets, rows)
        gain, feature, threshold = best
        self._importance[feature] += gain * len(rows)
        left = [i for i in rows if X[i][feature] <= threshold]
        right = [i for i in rows if X[i][feature] > threshold]
        return {
            "leaf": False, "feature": feature, "threshold": threshold,
            "gain": gain, "samples": len(rows),
            "left": self._build(X, targets, left, depth + 1),
            "right": self._build(X, targets, right, depth + 1),
        }

    def _best_split(self, X, targets, rows, counts, node_impurity):
        n = len(rows)
        best = None
        for f in _feature_subset(self.n_features_, self.max_features, self._rng):
            ordered = sorted(rows, key=lambda i: X[i][f])
            left = [0] * len(counts)
            right = list(counts)
            for pos in range(n - 1):
                c = targets[ordered[pos]]
                left[c] += 1
                right[c] -= 1
                v, v_next = X[ordered[pos]][f], X[ordered[pos + 1]][f]
                if v == v_next:
                    continue          # can't split between equal values
                n_left = pos + 1
                n_right = n - n_left
                child = (n_left * self._impurity(left, n_left)
                         + n_right * self._impurity(right, n_right)) / n
                gain = node_impurity - child
                if best is None or gain > best[0] + 1e-12:
                    best = (gain, f, (v + v_next) / 2)
        if best is None or best[0] <= 0:
            return None
        return best

    # -- prediction -----------------------------------------------------------
    def _walk(self, x):
        node = self.tree_
        while not node["leaf"]:
            node = node["left"] if x[node["feature"]] <= node["threshold"] else node["right"]
        return node

    def predict(self, X):
        self._check_fitted()
        return [self.classes_[self._walk(x)["value"]] for x in X]

    def predict_proba(self, X):
        self._check_fitted()
        return [list(self._walk(x)["proba"]) for x in X]

    # -- inspection -----------------------------------------------------------
    def depth(self, node=None) -> int:
        node = node or self.tree_
        if node["leaf"]:
            return 0
        return 1 + max(self.depth(node["left"]), self.depth(node["right"]))

    def n_leaves(self, node=None) -> int:
        node = node or self.tree_
        if node["leaf"]:
            return 1
        return self.n_leaves(node["left"]) + self.n_leaves(node["right"])

    def export_text(self, feature_names=None, class_names=None) -> str:
        """Human-readable drawing of the learned rules."""
        feature_names = feature_names or [f"x{i}" for i in range(self.n_features_)]
        class_names = class_names or [str(c) for c in self.classes_]
        lines: list[str] = []

        def walk(node, prefix):
            if node["leaf"]:
                conf = max(node["proba"])
                lines.append(f"{prefix}-> {class_names[node['value']]} "
                             f"({node['samples']} samples, {conf:.0%} sure)")
                return
            name = feature_names[node["feature"]]
            lines.append(f"{prefix}{name} <= {node['threshold']:.3f}?")
            walk(node["left"], prefix + "|   ")
            lines.append(f"{prefix}{name} >  {node['threshold']:.3f}:")
            walk(node["right"], prefix + "|   ")

        walk(self.tree_, "")
        return "\n".join(lines)


# ---------------------------------------------------------------------------
# Regression tree
# ---------------------------------------------------------------------------

class DecisionTreeRegressor(RegressorMixin, Estimator):
    """Tree that predicts the MEAN target of the samples in each leaf.

    The split criterion is variance reduction, computed incrementally from
    running sums:  var = E[y^2] - E[y]^2.
    """

    _state_attrs = ("tree_", "n_features_")

    def __init__(self, max_depth: int = 5, min_samples_split: int = 4,
                 max_features=None, random_state: int = 42):
        self.max_depth = max_depth
        self.min_samples_split = min_samples_split
        self.max_features = max_features
        self.random_state = random_state
        self.tree_ = None
        self.n_features_ = None

    def fit(self, X, y):
        X, y = check_X_y(X, y)
        y = [float(v) for v in y]
        self.n_features_ = len(X[0])
        self._rng = random.Random(self.random_state)
        self.tree_ = self._build(X, y, list(range(len(X))), 0)
        return self

    def _build(self, X, y, rows, depth):
        values = [y[i] for i in rows]
        mean = sum(values) / len(values)
        var = sum((v - mean) ** 2 for v in values) / len(values)
        if depth >= self.max_depth or len(rows) < self.min_samples_split or var < 1e-12:
            return {"leaf": True, "value": mean, "samples": len(rows)}
        n = len(rows)
        best = None
        total_sum = sum(values)
        total_sq = sum(v * v for v in values)
        for f in _feature_subset(self.n_features_, self.max_features, self._rng):
            ordered = sorted(rows, key=lambda i: X[i][f])
            ls = lsq = 0.0
            for pos in range(n - 1):
                v = y[ordered[pos]]
                ls += v
                lsq += v * v
                a, b = X[ordered[pos]][f], X[ordered[pos + 1]][f]
                if a == b:
                    continue
                nl, nr = pos + 1, n - pos - 1
                rs, rsq = total_sum - ls, total_sq - lsq
                sse = (lsq - ls * ls / nl) + (rsq - rs * rs / nr)
                if best is None or sse < best[0]:
                    best = (sse, f, (a + b) / 2)
        if best is None:
            return {"leaf": True, "value": mean, "samples": n}
        _, f, t = best
        left = [i for i in rows if X[i][f] <= t]
        right = [i for i in rows if X[i][f] > t]
        return {"leaf": False, "feature": f, "threshold": t, "samples": n,
                "left": self._build(X, y, left, depth + 1),
                "right": self._build(X, y, right, depth + 1)}

    def predict(self, X):
        self._check_fitted()
        out = []
        for x in X:
            node = self.tree_
            while not node["leaf"]:
                node = node["left"] if x[node["feature"]] <= node["threshold"] else node["right"]
            out.append(node["value"])
        return out


# ---------------------------------------------------------------------------
# Random forest
# ---------------------------------------------------------------------------

class RandomForestClassifier(ClassifierMixin, Estimator):
    """An ensemble of decision trees trained on bootstrap samples.

    Bootstrap = sample n rows WITH replacement, so each tree sees a slightly
    different dataset (~63% unique rows).  Combined with random feature
    subsets, the trees make different mistakes that cancel out when voting.
    """

    _state_attrs = ("trees_", "classes_", "feature_importances_")

    def __init__(self, n_estimators: int = 15, max_depth: int = 6,
                 max_features="sqrt", min_samples_split: int = 2,
                 random_state: int = 42):
        self.n_estimators = n_estimators
        self.max_depth = max_depth
        self.max_features = max_features
        self.min_samples_split = min_samples_split
        self.random_state = random_state
        self.trees_ = None
        self.classes_ = None
        self.feature_importances_ = None

    def fit(self, X, y):
        X, y = check_X_y(X, y)
        self.classes_ = sorted(set(y))
        rng = random.Random(self.random_state)
        n = len(X)
        self._fitted_trees = []
        for t in range(int(self.n_estimators)):
            idx = [rng.randrange(n) for _ in range(n)]
            tree = DecisionTreeClassifier(max_depth=self.max_depth,
                                          min_samples_split=self.min_samples_split,
                                          max_features=self.max_features,
                                          random_state=rng.randrange(10 ** 9))
            Xb = [X[i] for i in idx]
            yb = [y[i] for i in idx]
            # make sure every class is represented so proba vectors line up
            for c in self.classes_:
                if c not in yb:
                    j = y.index(c)
                    Xb.append(X[j])
                    yb.append(c)
            tree.fit(Xb, yb)
            self._fitted_trees.append(tree)
        self.trees_ = [tr.to_dict() for tr in self._fitted_trees]
        d = len(X[0])
        imp = [sum(tr.feature_importances_[j] for tr in self._fitted_trees) for j in range(d)]
        s = sum(imp) or 1.0
        self.feature_importances_ = [v / s for v in imp]
        return self

    def _trees(self):
        if not getattr(self, "_fitted_trees", None):
            self._fitted_trees = [Estimator.from_dict(t) for t in self.trees_]
        return self._fitted_trees

    def predict_proba(self, X):
        self._check_fitted()
        trees = self._trees()
        k = len(self.classes_)
        out = []
        for x in X:
            acc = [0.0] * k
            for tree in trees:
                p = tree._walk(x)["proba"]
                for c in range(k):
                    acc[c] += p[c]
            out.append([v / len(trees) for v in acc])
        return out

    def predict(self, X):
        return [self.classes_[max(range(len(p)), key=p.__getitem__)]
                for p in self.predict_proba(X)]
