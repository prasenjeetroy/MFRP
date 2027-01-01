"""
bdai.ml.linear -- Linear and logistic regression.

LINEAR REGRESSION predicts a number as a weighted sum of the features:

        y_hat = w1*x1 + w2*x2 + ... + b

"Learning" means finding the weights w and bias b that make the squared
error between y_hat and the true y as small as possible.  Two ways:

  1. Normal equation (closed form):  w = (X^T X)^-1 X^T y
     Exact, one step, but inverting a matrix is slow for many features.

  2. Gradient descent (iterative): start with w = 0, then repeatedly take a
     small step DOWNHILL on the error surface:
         w <- w - learning_rate * d(error)/dw
     This is the same algorithm that trains giant neural networks.

LOGISTIC REGRESSION is a *classifier* despite its name: it squashes the
weighted sum through softmax to get class probabilities, and is trained by
gradient descent on cross-entropy loss.
"""

from __future__ import annotations

import math
import random

from . import linalg as la
from .base import ClassifierMixin, Estimator, RegressorMixin, check_X_y


class LinearRegression(RegressorMixin, Estimator):
    """Ordinary least squares, optionally with L2 (ridge) regularisation.

    Parameters
    ----------
    method : "normal" (closed form) or "gd" (gradient descent)
    learning_rate, epochs : used only by gradient descent
    l2 : ridge penalty; larger values shrink weights toward 0, which reduces
         overfitting when there are many features.
    """

    _state_attrs = ("coef_", "intercept_")

    def __init__(self, method: str = "normal", learning_rate: float = 0.01,
                 epochs: int = 1000, l2: float = 0.0):
        self.method = method
        self.learning_rate = learning_rate
        self.epochs = epochs
        self.l2 = l2
        self.coef_ = None
        self.intercept_ = None
        self.loss_history_: list[float] = []

    def fit(self, X, y):
        X, y = check_X_y(X, y)
        y = [float(v) for v in y]
        if self.method == "normal":
            self._fit_normal(X, y)
        elif self.method == "gd":
            self._fit_gd(X, y)
        else:
            raise ValueError("method must be 'normal' or 'gd'")
        return self

    def _fit_normal(self, X, y):
        # Prepend a column of 1s so the bias becomes just another weight.
        Xb = [[1.0] + row for row in X]
        Xt = la.transpose(Xb)
        XtX = la.matmul(Xt, Xb)
        for i in range(1, len(XtX)):          # never regularise the bias
            XtX[i][i] += self.l2
        for i in range(len(XtX)):              # tiny jitter keeps it invertible
            XtX[i][i] += 1e-10
        w = la.matvec(la.inverse(XtX), la.matvec(Xt, y))
        self.intercept_, self.coef_ = w[0], w[1:]
        preds = self.predict(X)
        self.loss_history_ = [sum((p - t) ** 2 for p, t in zip(preds, y)) / len(y)]

    def _fit_gd(self, X, y):
        n, d = len(X), len(X[0])
        w, b = [0.0] * d, 0.0
        self.loss_history_ = []
        for _ in range(self.epochs):
            # 1) predictions and errors with the current weights
            errors = [la.dot(w, x) + b - t for x, t in zip(X, y)]
            loss = sum(e * e for e in errors) / n
            self.loss_history_.append(loss)
            if not math.isfinite(loss):
                raise ValueError("Gradient descent diverged: lower the learning_rate "
                                 "or scale your features")
            # 2) gradients of MSE:  dL/dw_j = 2/n * sum(error * x_j)
            grad_w = [2.0 / n * sum(e * x[j] for e, x in zip(errors, X)) + 2 * self.l2 * w[j]
                      for j in range(d)]
            grad_b = 2.0 / n * sum(errors)
            # 3) step downhill
            w = [wj - self.learning_rate * g for wj, g in zip(w, grad_w)]
            b -= self.learning_rate * grad_b
        self.coef_, self.intercept_ = w, b

    def predict(self, X):
        self._check_fitted()
        return [la.dot(self.coef_, row) + self.intercept_ for row in X]


class LogisticRegression(ClassifierMixin, Estimator):
    """Multi-class (softmax) logistic regression trained with mini-batch GD.

    For each class k we learn a weight vector w_k.  The score of class k is
    z_k = w_k . x + b_k, and softmax turns scores into probabilities.
    The gradient of cross-entropy w.r.t. z_k is beautifully simple:
                        p_k - [k == true class]
    """

    _state_attrs = ("weights_", "bias_", "classes_")

    def __init__(self, learning_rate: float = 0.1, epochs: int = 300,
                 l2: float = 0.0, batch_size: int = 32, random_state: int = 42):
        self.learning_rate = learning_rate
        self.epochs = epochs
        self.l2 = l2
        self.batch_size = batch_size
        self.random_state = random_state
        self.weights_ = None     # one row per class
        self.bias_ = None
        self.classes_ = None
        self.loss_history_: list[float] = []

    def fit(self, X, y):
        X, y = check_X_y(X, y)
        self.classes_ = sorted(set(y))
        index = {c: i for i, c in enumerate(self.classes_)}
        targets = [index[v] for v in y]
        k, d, n = len(self.classes_), len(X[0]), len(X)
        W = la.zeros(k, d)
        b = [0.0] * k
        rng = random.Random(self.random_state)
        order = list(range(n))
        self.loss_history_ = []
        for _ in range(self.epochs):
            rng.shuffle(order)
            epoch_loss = 0.0
            for start in range(0, n, self.batch_size):
                batch = order[start:start + self.batch_size]
                gW = la.zeros(k, d)
                gb = [0.0] * k
                for i in batch:
                    x = X[i]
                    p = la.softmax([la.dot(W[c], x) + b[c] for c in range(k)])
                    epoch_loss -= math.log(max(p[targets[i]], 1e-12))
                    for c in range(k):
                        g = p[c] - (1.0 if c == targets[i] else 0.0)
                        gb[c] += g
                        row = gW[c]
                        for j in range(d):
                            row[j] += g * x[j]
                m = len(batch)
                for c in range(k):
                    for j in range(d):
                        W[c][j] -= self.learning_rate * (gW[c][j] / m + self.l2 * W[c][j])
                    b[c] -= self.learning_rate * gb[c] / m
            self.loss_history_.append(epoch_loss / n)
        self.weights_, self.bias_ = W, b
        return self

    def predict_proba(self, X):
        self._check_fitted()
        return [la.softmax([la.dot(w, x) + bk for w, bk in zip(self.weights_, self.bias_)])
                for x in X]

    def predict(self, X):
        return [self.classes_[la.argmax(p)] for p in self.predict_proba(X)]
