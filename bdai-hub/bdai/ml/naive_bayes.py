"""
bdai.ml.naive_bayes -- Probabilistic classifiers built on Bayes' theorem.

    P(class | features)  is proportional to  P(class) * P(features | class)

The "naive" assumption: features are independent given the class, so
P(features | class) is just the product of P(feature_i | class).  The
assumption is almost never true, yet the classifier works surprisingly well
-- especially for text (spam filters were built on this!).

We add LOG probabilities instead of multiplying raw probabilities, because
multiplying hundreds of small numbers underflows to 0.0 in floating point.
"""

from __future__ import annotations

import math

from . import linalg as la
from .base import ClassifierMixin, Estimator, check_X_y


class GaussianNB(ClassifierMixin, Estimator):
    """Assumes each feature is normally distributed within each class.

    Learning = computing, for each class, the mean and variance of every
    feature.  That's it -- training is a single pass over the data.
    """

    _state_attrs = ("classes_", "priors_", "means_", "vars_")

    def __init__(self, var_smoothing: float = 1e-9):
        self.var_smoothing = var_smoothing
        self.classes_ = None
        self.priors_ = None
        self.means_ = None
        self.vars_ = None

    def fit(self, X, y):
        X, y = check_X_y(X, y)
        self.classes_ = sorted(set(y))
        # smoothing proportional to the largest feature variance keeps vars > 0
        eps = self.var_smoothing * max(la.variance(c) for c in zip(*X))
        self.priors_, self.means_, self.vars_ = [], [], []
        for c in self.classes_:
            rows = [x for x, t in zip(X, y) if t == c]
            self.priors_.append(len(rows) / len(X))
            cols = list(zip(*rows))
            self.means_.append([la.mean(col) for col in cols])
            self.vars_.append([la.variance(col) + eps + 1e-12 for col in cols])
        return self

    def _joint_log_likelihood(self, x):
        scores = []
        for prior, means, variances in zip(self.priors_, self.means_, self.vars_):
            s = math.log(prior)
            for v, m, var in zip(x, means, variances):
                # log of the normal probability density function
                s += -0.5 * math.log(2 * math.pi * var) - (v - m) ** 2 / (2 * var)
            scores.append(s)
        return scores

    def predict_proba(self, X):
        self._check_fitted()
        out = []
        for x in X:
            jll = self._joint_log_likelihood(x)
            norm = la.logsumexp(jll)
            out.append([math.exp(s - norm) for s in jll])
        return out

    def predict(self, X):
        return [self.classes_[la.argmax(p)] for p in self.predict_proba(X)]


class MultinomialNB(ClassifierMixin, Estimator):
    """Naive Bayes for COUNT features, e.g. word counts in a document.

    P(word | class) = (count of word in class + alpha) / (total words + alpha*V)
    alpha is "Laplace smoothing": without it, one unseen word would make the
    whole probability 0.
    """

    _state_attrs = ("classes_", "class_log_prior_", "feature_log_prob_")

    def __init__(self, alpha: float = 1.0):
        self.alpha = alpha
        self.classes_ = None
        self.class_log_prior_ = None
        self.feature_log_prob_ = None

    def fit(self, X, y):
        X, y = check_X_y(X, y)
        self.classes_ = sorted(set(y))
        n_features = len(X[0])
        self.class_log_prior_, self.feature_log_prob_ = [], []
        for c in self.classes_:
            rows = [x for x, t in zip(X, y) if t == c]
            self.class_log_prior_.append(math.log(len(rows) / len(X)))
            counts = [sum(col) + self.alpha for col in zip(*rows)]
            total = sum(counts)
            self.feature_log_prob_.append([math.log(cnt / total) for cnt in counts])
            assert len(counts) == n_features
        return self

    def predict_log_scores(self, X):
        self._check_fitted()
        return [[prior + sum(v * lp for v, lp in zip(x, logp) if v)
                 for prior, logp in zip(self.class_log_prior_, self.feature_log_prob_)]
                for x in X]

    def predict_proba(self, X):
        out = []
        for scores in self.predict_log_scores(X):
            norm = la.logsumexp(scores)
            out.append([math.exp(s - norm) for s in scores])
        return out

    def predict(self, X):
        return [self.classes_[la.argmax(s)] for s in self.predict_log_scores(X)]
