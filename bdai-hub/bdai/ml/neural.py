"""
bdai.ml.neural -- A neural network (multi-layer perceptron) from scratch.

A neural network is layers of "neurons".  Each layer does:

        h = activation( W @ x + b )

Stacking layers with NON-LINEAR activations lets the network learn curved
decision boundaries that linear models cannot (try the "moons" or "spiral"
datasets in the Neural Playground).

Training = BACKPROPAGATION + GRADIENT DESCENT:
    1. forward pass:  compute every layer's output, ending in softmax probs
    2. loss:          cross-entropy between probs and the true label
    3. backward pass: use the chain rule to compute d(loss)/d(every weight),
                      going from the last layer back to the first
    4. update:        w <- w - learning_rate * gradient  (with momentum)

This file is deliberately loop-based so each formula is visible.  PyTorch
does exactly this, but on whole matrices at once and on the GPU.
"""

from __future__ import annotations

import math
import random

from . import linalg as la
from .base import ClassifierMixin, Estimator, RegressorMixin, check_X_y


# ---------------------------------------------------------------------------
# Activation functions and their derivatives.
# Derivatives are written in terms of the activation's OUTPUT `a`,
# which is what we have stored after the forward pass.
# ---------------------------------------------------------------------------

def _relu(z):
    return z if z > 0 else 0.0


def _relu_grad(a):
    return 1.0 if a > 0 else 0.0


def _tanh_grad(a):
    return 1.0 - a * a


def _sigmoid_grad(a):
    return a * (1.0 - a)


ACTIVATIONS = {
    "relu": (_relu, _relu_grad),
    "tanh": (math.tanh, _tanh_grad),
    "sigmoid": (la.sigmoid, _sigmoid_grad),
}


class _MLPBase(Estimator):
    _state_attrs = ("weights_", "biases_")

    def __init__(self, hidden_layers=(16, 16), activation: str = "tanh",
                 learning_rate: float = 0.05, epochs: int = 200, batch_size: int = 16,
                 momentum: float = 0.9, l2: float = 0.0001, random_state: int = 42):
        self.hidden_layers = list(hidden_layers)
        self.activation = activation
        self.learning_rate = learning_rate
        self.epochs = epochs
        self.batch_size = batch_size
        self.momentum = momentum
        self.l2 = l2
        self.random_state = random_state
        self.weights_ = None   # weights_[L][j][i]: from neuron i (layer L) to j (layer L+1)
        self.biases_ = None
        self.loss_history_: list[float] = []

    # -- setup ----------------------------------------------------------------
    def _init_params(self, n_in, n_out, rng):
        sizes = [n_in] + [int(h) for h in self.hidden_layers] + [n_out]
        self.weights_, self.biases_ = [], []
        for fan_in, fan_out in zip(sizes, sizes[1:]):
            # Xavier/He initialisation: keeps signals from exploding or vanishing
            std = math.sqrt(2.0 / fan_in) if self.activation == "relu" else math.sqrt(1.0 / fan_in)
            self.weights_.append(la.random_matrix(fan_out, fan_in, std, rng))
            self.biases_.append([0.0] * fan_out)

    # -- forward ----------------------------------------------------------------
    def _forward(self, x):
        """Return the list of activations of every layer (input first)."""
        act = ACTIVATIONS[self.activation][0]
        activations = [x]
        a = x
        last = len(self.weights_) - 1
        for L, (W, b) in enumerate(zip(self.weights_, self.biases_)):
            z = [la.dot(row, a) + bj for row, bj in zip(W, b)]
            a = self._output(z) if L == last else [act(v) for v in z]
            activations.append(a)
        return activations

    # -- training loop ---------------------------------------------------------
    def _train(self, X, targets, n_out, callback=None):
        if self.activation not in ACTIVATIONS:
            raise ValueError(f"activation must be one of {sorted(ACTIVATIONS)}")
        rng = random.Random(self.random_state)
        self._init_params(len(X[0]), n_out, rng)
        grad_act = ACTIVATIONS[self.activation][1]
        vel_W = [la.zeros(len(W), len(W[0])) for W in self.weights_]
        vel_b = [[0.0] * len(b) for b in self.biases_]
        order = list(range(len(X)))
        self.loss_history_ = []
        n_layers = len(self.weights_)

        for epoch in range(int(self.epochs)):
            rng.shuffle(order)
            total_loss = 0.0
            for start in range(0, len(order), int(self.batch_size)):
                batch = order[start:start + int(self.batch_size)]
                gW = [la.zeros(len(W), len(W[0])) for W in self.weights_]
                gb = [[0.0] * len(b) for b in self.biases_]
                for i in batch:
                    acts = self._forward(X[i])
                    loss, delta = self._loss_and_delta(acts[-1], targets[i])
                    total_loss += loss
                    # backward pass: walk layers from last to first
                    for L in range(n_layers - 1, -1, -1):
                        a_prev = acts[L]
                        gWL, gbL = gW[L], gb[L]
                        for j, d in enumerate(delta):
                            if d == 0.0:
                                continue
                            gbL[j] += d
                            row = gWL[j]
                            for k, a in enumerate(a_prev):
                                row[k] += d * a
                        if L > 0:
                            W = self.weights_[L]
                            delta = [sum(W[j][k] * delta[j] for j in range(len(delta)))
                                     * grad_act(acts[L][k]) for k in range(len(a_prev))]
                m = len(batch)
                lr, mu = self.learning_rate, self.momentum
                for L in range(n_layers):
                    W, b, vW, vb = self.weights_[L], self.biases_[L], vel_W[L], vel_b[L]
                    for j in range(len(W)):
                        for k in range(len(W[j])):
                            g = gW[L][j][k] / m + self.l2 * W[j][k]
                            vW[j][k] = mu * vW[j][k] - lr * g
                            W[j][k] += vW[j][k]
                        vb[j] = mu * vb[j] - lr * gb[L][j] / m
                        b[j] += vb[j]
            epoch_loss = total_loss / len(X)
            if not math.isfinite(epoch_loss):
                raise ValueError("Training diverged (loss is NaN/inf). Lower learning_rate.")
            self.loss_history_.append(epoch_loss)
            if callback:
                callback(epoch, epoch_loss)


class MLPClassifier(ClassifierMixin, _MLPBase):
    """Neural network classifier with a softmax output layer."""

    _state_attrs = ("weights_", "biases_", "classes_")

    def __init__(self, hidden_layers=(16, 16), activation: str = "tanh",
                 learning_rate: float = 0.05, epochs: int = 200, batch_size: int = 16,
                 momentum: float = 0.9, l2: float = 0.0001, random_state: int = 42):
        super().__init__(hidden_layers, activation, learning_rate, epochs,
                         batch_size, momentum, l2, random_state)
        self.classes_ = None

    def _output(self, z):
        return la.softmax(z)

    def _loss_and_delta(self, probs, target):
        # softmax + cross-entropy has the gradient (p - one_hot)
        loss = -math.log(max(probs[target], 1e-12))
        delta = [p - (1.0 if k == target else 0.0) for k, p in enumerate(probs)]
        return loss, delta

    def fit(self, X, y, callback=None):
        X, y = check_X_y(X, y)
        self.classes_ = sorted(set(y))
        index = {c: i for i, c in enumerate(self.classes_)}
        self._train(X, [index[v] for v in y], len(self.classes_), callback)
        return self

    def predict_proba(self, X):
        self._check_fitted()
        return [self._forward(x)[-1] for x in X]

    def predict(self, X):
        return [self.classes_[la.argmax(p)] for p in self.predict_proba(X)]


class MLPRegressor(RegressorMixin, _MLPBase):
    """Neural network for regression: linear output + mean squared error.

    Targets are standardised internally, because networks train much more
    reliably when outputs are around 0 with unit spread.
    """

    _state_attrs = ("weights_", "biases_", "y_mean_", "y_std_")

    def __init__(self, hidden_layers=(16,), activation: str = "tanh",
                 learning_rate: float = 0.01, epochs: int = 200, batch_size: int = 16,
                 momentum: float = 0.9, l2: float = 0.0001, random_state: int = 42):
        super().__init__(hidden_layers, activation, learning_rate, epochs,
                         batch_size, momentum, l2, random_state)
        self.y_mean_ = None
        self.y_std_ = None

    def _output(self, z):
        return z

    def _loss_and_delta(self, out, target):
        err = out[0] - target
        return err * err, [2.0 * err]

    def fit(self, X, y, callback=None):
        X, y = check_X_y(X, y)
        y = [float(v) for v in y]
        self.y_mean_ = la.mean(y)
        self.y_std_ = la.std(y) or 1.0
        ys = [(v - self.y_mean_) / self.y_std_ for v in y]
        self._train(X, ys, 1, callback)
        return self

    def predict(self, X):
        self._check_fitted()
        return [self._forward(x)[-1][0] * self.y_std_ + self.y_mean_ for x in X]
