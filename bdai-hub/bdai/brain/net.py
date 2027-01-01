"""
bdai.brain.net -- Training a neural network on SPARSE inputs, fast.

The question model's input has about 2,000 features (every word pair it
knows), but a question switches on only ~30 of them; the other 1,970 are
zero.  The general MLPClassifier in bdai.ml multiplies all of them anyway,
which is fine for the Neural Playground's 2 inputs but makes this training
take over an hour in pure Python.

This trainer stores each example as {feature_index: value} and only
touches the weights of features that are switched on.  Same maths
(tanh hidden layers, softmax output, cross-entropy loss, mini-batch
gradient descent with momentum) and the same result, about 50x faster.
The trained weights are poured into an ordinary `MLPClassifier`, so the
app predicts with the same class you can read in bdai/ml/neural.py.
"""

from __future__ import annotations

import math
import random

from ..ml.linalg import softmax
from ..ml.neural import MLPClassifier


def train_sparse_mlp(X: list[dict], y: list, n_features: int, hidden=(48,), epochs: int = 30,
                     learning_rate: float = 0.05, momentum: float = 0.9, l2: float = 1e-5,
                     batch_size: int = 32, seed: int = 0, callback=None) -> MLPClassifier:
    """X: list of {index: value}; y: labels.  Returns a fitted MLPClassifier."""
    rng = random.Random(seed)
    classes = sorted(set(y))
    index = {c: i for i, c in enumerate(classes)}
    targets = [index[v] for v in y]
    sizes = [n_features, *hidden, len(classes)]
    W = [[[rng.gauss(0, math.sqrt(1.0 / max(1, fan_in))) for _ in range(fan_in)]
          for _ in range(fan_out)] for fan_in, fan_out in zip(sizes, sizes[1:])]
    B = [[0.0] * fan_out for fan_out in sizes[1:]]
    # first layer stored by INPUT feature for sparse access: W0T[k][j]
    W0T = [list(col) for col in zip(*W[0])]
    vW0T = [[0.0] * sizes[1] for _ in range(n_features)]
    vW = [None] + [[[0.0] * len(r) for r in M] for M in W[1:]]
    vB = [[0.0] * len(b) for b in B]
    order = list(range(len(X)))
    history = []
    n_layers = len(W)

    for epoch in range(epochs):
        rng.shuffle(order)
        total = 0.0
        for start in range(0, len(order), batch_size):
            batch = order[start:start + batch_size]
            g0 = {}                                            # sparse grads for layer 0: k -> [dj]
            gW = [None] + [[[0.0] * len(r) for r in M] for M in W[1:]]
            gB = [[0.0] * len(b) for b in B]
            for i in batch:
                x = X[i]
                # forward
                z = list(B[0])
                for k, v in x.items():
                    row = W0T[k]
                    for j in range(len(z)):
                        z[j] += row[j] * v
                acts = [math.tanh(v) for v in z]
                layers = [acts]
                for L in range(1, n_layers):
                    prev = layers[-1]
                    zz = [sum(wv * a for wv, a in zip(Wr, prev)) + b for Wr, b in zip(W[L], B[L])]
                    layers.append(softmax(zz) if L == n_layers - 1 else [math.tanh(v) for v in zz])
                probs = layers[-1]
                t = targets[i]
                total += -math.log(max(probs[t], 1e-12))
                delta = [p - (1.0 if c == t else 0.0) for c, p in enumerate(probs)]
                # backward through dense layers
                for L in range(n_layers - 1, 0, -1):
                    prev = layers[L - 1]
                    gWL, gBL = gW[L], gB[L]
                    for j, d in enumerate(delta):
                        gBL[j] += d
                        row = gWL[j]
                        for k, a in enumerate(prev):
                            row[k] += d * a
                    delta = [sum(W[L][j][k] * delta[j] for j in range(len(delta))) * (1 - prev[k] * prev[k])
                             for k in range(len(prev))]
                # first layer: only the active inputs
                for j, d in enumerate(delta):
                    gB[0][j] += d
                for k, v in x.items():
                    g = g0.get(k)
                    if g is None:
                        g = g0[k] = [0.0] * len(delta)
                    for j, d in enumerate(delta):
                        g[j] += d * v
            m = len(batch)
            lr = learning_rate
            for k, g in g0.items():
                row, vel = W0T[k], vW0T[k]
                for j in range(len(row)):
                    vel[j] = momentum * vel[j] - lr * (g[j] / m + l2 * row[j])
                    row[j] += vel[j]
            for L in range(1, n_layers):
                for j in range(len(W[L])):
                    for k in range(len(W[L][j])):
                        vW[L][j][k] = momentum * vW[L][j][k] - lr * (gW[L][j][k] / m + l2 * W[L][j][k])
                        W[L][j][k] += vW[L][j][k]
            for L in range(n_layers):
                for j in range(len(B[L])):
                    vB[L][j] = momentum * vB[L][j] - lr * gB[L][j] / m
                    B[L][j] += vB[L][j]
        loss = total / len(X)
        if not math.isfinite(loss):
            raise ValueError("Training diverged; lower the learning rate")
        history.append(loss)
        if callback:
            callback(epoch, loss)

    model = MLPClassifier(hidden_layers=list(hidden), activation="tanh", learning_rate=learning_rate,
                          epochs=epochs, batch_size=batch_size, momentum=momentum, l2=l2, random_state=seed)
    model.weights_ = [[list(r) for r in zip(*W0T)]] + W[1:]
    model.biases_ = B
    model.classes_ = classes
    model.loss_history_ = history
    return model


def sparse_predict_proba(model: MLPClassifier, x: dict) -> list[float]:
    """Forward pass for one sparse example (what MLPClassifier does, minus the zeros)."""
    W, B = model.weights_, model.biases_
    z = list(B[0])
    for j, row in enumerate(W[0]):
        z[j] += sum(row[k] * v for k, v in x.items())
    acts = [math.tanh(v) for v in z]
    for L in range(1, len(W)):
        zz = [sum(wv * a for wv, a in zip(Wr, acts)) + b for Wr, b in zip(W[L], B[L])]
        acts = softmax(zz) if L == len(W) - 1 else [math.tanh(v) for v in zz]
    return acts


def dense_to_sparse(vec: list[float]) -> dict:
    return {k: v for k, v in enumerate(vec) if v}
