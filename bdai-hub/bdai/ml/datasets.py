"""
bdai.ml.datasets -- Data to learn from.

Real dataset:
    iris      Fisher's 1936 flower measurements: 150 rows, 4 features,
              3 species.  The "hello world" of machine learning.

Synthetic generators (you control size and noise, great for intuition):
    blobs     Gaussian clusters            -> classification / clustering
    moons     two interleaving half-circles -> needs a NON-linear model
    circles   a ring around a core          -> needs a NON-linear model
    spiral    k interleaved spiral arms     -> hard; neural nets shine here
    xor       the classic problem a single linear neuron cannot solve
    housing   synthetic house prices        -> regression
    linear    y = 3x + 4 + noise            -> simplest regression

Every loader returns a `Dataset` with X, y, feature_names, target_names.
"""

from __future__ import annotations

import csv
import math
import os
import random
from dataclasses import dataclass, field

_DATA_DIR = os.path.join(os.path.dirname(__file__), "data")


@dataclass
class Dataset:
    """A table of samples.

    X             : list of rows (each a list of floats)
    y             : list of targets (ints for classification, floats for
                    regression, None for unlabelled data)
    feature_names : column names for X
    target_names  : class names (classification only); y[i] indexes into it
    task          : "classification" | "regression" | "unlabeled"
    """

    name: str
    X: list
    y: list | None
    feature_names: list
    target_names: list | None = None
    task: str = "classification"
    description: str = ""
    meta: dict = field(default_factory=dict)

    @property
    def n_samples(self) -> int:
        return len(self.X)

    @property
    def n_features(self) -> int:
        return len(self.feature_names)

    def subset(self, indices, name: str | None = None) -> "Dataset":
        return Dataset(name or self.name, [self.X[i] for i in indices],
                       None if self.y is None else [self.y[i] for i in indices],
                       list(self.feature_names), self.target_names, self.task,
                       self.description, dict(self.meta))

    def with_X(self, X, feature_names=None, name=None) -> "Dataset":
        return Dataset(name or self.name, X, self.y,
                       feature_names or list(self.feature_names), self.target_names,
                       self.task, self.description, dict(self.meta))

    def label_name(self, value):
        if self.target_names and isinstance(value, int) and 0 <= value < len(self.target_names):
            return self.target_names[value]
        return value

    def preview(self, n: int = 10) -> dict:
        rows = []
        for i in range(min(n, self.n_samples)):
            row = {f: round(v, 4) for f, v in zip(self.feature_names, self.X[i])}
            if self.y is not None:
                row["target"] = self.label_name(self.y[i])
            rows.append(row)
        return {"columns": list(self.feature_names) + (["target"] if self.y is not None else []),
                "rows": rows}

    def summary(self) -> dict:
        info = {"name": self.name, "task": self.task, "samples": self.n_samples,
                "features": list(self.feature_names), "description": self.description}
        if self.target_names:
            counts = [0] * len(self.target_names)
            for v in self.y:
                counts[v] += 1
            info["classes"] = dict(zip(self.target_names, counts))
        return info


# ---------------------------------------------------------------------------
# Real data
# ---------------------------------------------------------------------------

def load_iris() -> Dataset:
    with open(os.path.join(_DATA_DIR, "iris.csv"), newline="") as f:
        rows = list(csv.reader(f))
    header, body = rows[0], rows[1:]
    species = sorted({r[-1] for r in body})
    X = [[float(v) for v in r[:-1]] for r in body]
    y = [species.index(r[-1]) for r in body]
    return Dataset("iris", X, y, header[:-1], species, "classification",
                   "Fisher's Iris flowers (1936): petal & sepal size in cm for 3 species.")


# ---------------------------------------------------------------------------
# Synthetic generators
# ---------------------------------------------------------------------------

def make_blobs(n_samples: int = 300, centers: int = 3, std: float = 0.8,
               random_state: int = 42) -> Dataset:
    rng = random.Random(random_state)
    cs = [(rng.uniform(-6, 6), rng.uniform(-6, 6)) for _ in range(centers)]
    X, y = [], []
    for i in range(n_samples):
        k = i % centers
        X.append([rng.gauss(cs[k][0], std), rng.gauss(cs[k][1], std)])
        y.append(k)
    return Dataset("blobs", X, y, ["x1", "x2"], [f"blob {k}" for k in range(centers)],
                   "classification", f"{centers} Gaussian clusters in 2-D.")


def make_moons(n_samples: int = 200, noise: float = 0.15, random_state: int = 42) -> Dataset:
    rng = random.Random(random_state)
    X, y = [], []
    for i in range(n_samples):
        t = rng.uniform(0, math.pi)
        if i % 2 == 0:
            X.append([math.cos(t) + rng.gauss(0, noise), math.sin(t) + rng.gauss(0, noise)])
            y.append(0)
        else:
            X.append([1 - math.cos(t) + rng.gauss(0, noise),
                      0.5 - math.sin(t) + rng.gauss(0, noise)])
            y.append(1)
    return Dataset("moons", X, y, ["x1", "x2"], ["upper moon", "lower moon"],
                   "classification", "Two interleaving half-circles. Not linearly separable.")


def make_circles(n_samples: int = 200, noise: float = 0.08, factor: float = 0.45,
                 random_state: int = 42) -> Dataset:
    rng = random.Random(random_state)
    X, y = [], []
    for i in range(n_samples):
        t = rng.uniform(0, 2 * math.pi)
        r = 1.0 if i % 2 == 0 else factor
        X.append([r * math.cos(t) + rng.gauss(0, noise), r * math.sin(t) + rng.gauss(0, noise)])
        y.append(i % 2)
    return Dataset("circles", X, y, ["x1", "x2"], ["outer ring", "inner core"],
                   "classification", "A ring around a core. Needs a curved boundary.")


def make_spiral(n_samples: int = 240, classes: int = 3, noise: float = 0.2,
                random_state: int = 42) -> Dataset:
    rng = random.Random(random_state)
    per = n_samples // classes
    X, y = [], []
    for k in range(classes):
        for i in range(per):
            r = i / per * 4
            t = k * 2 * math.pi / classes + r * 1.4 + rng.gauss(0, noise)
            X.append([r * math.cos(t), r * math.sin(t)])
            y.append(k)
    return Dataset("spiral", X, y, ["x1", "x2"], [f"arm {k}" for k in range(classes)],
                   "classification", f"{classes} interleaved spiral arms. A real challenge.")


def make_xor(n_samples: int = 200, noise: float = 0.35, random_state: int = 42) -> Dataset:
    rng = random.Random(random_state)
    X, y = [], []
    for _ in range(n_samples):
        a, b = rng.choice((-1, 1)), rng.choice((-1, 1))
        X.append([a + rng.gauss(0, noise), b + rng.gauss(0, noise)])
        y.append(0 if a * b > 0 else 1)
    return Dataset("xor", X, y, ["x1", "x2"], ["same sign", "different sign"],
                   "classification", "The XOR problem: famously impossible for one neuron.")


def make_linear(n_samples: int = 100, noise: float = 1.5, random_state: int = 42) -> Dataset:
    rng = random.Random(random_state)
    X, y = [], []
    for _ in range(n_samples):
        x = rng.uniform(0, 10)
        X.append([x])
        y.append(3 * x + 4 + rng.gauss(0, noise))
    return Dataset("linear", X, y, ["x"], None, "regression",
                   "y = 3x + 4 + noise. Can your model recover 3 and 4?")


def make_housing(n_samples: int = 300, noise: float = 15.0, random_state: int = 42) -> Dataset:
    """Synthetic house prices (in $1000s).  The 'true' formula is hidden in
    the generator -- a model's job is to rediscover it from examples."""
    rng = random.Random(random_state)
    X, y = [], []
    for _ in range(n_samples):
        size = rng.uniform(50, 250)            # square metres
        rooms = max(1, round(size / 35 + rng.gauss(0, 0.8)))
        age = rng.uniform(0, 60)               # years
        distance = rng.uniform(0.5, 30)        # km to the city centre
        price = (60 + 2.1 * size + 9 * rooms - 1.1 * age
                 - 4.5 * distance + 0.05 * distance ** 2 + rng.gauss(0, noise))
        X.append([round(size, 1), float(rooms), round(age, 1), round(distance, 2)])
        y.append(round(price, 2))
    return Dataset("housing", X, y, ["size_m2", "rooms", "age_years", "distance_km"], None,
                   "regression", "Synthetic house prices ($1000s) from size, rooms, age, distance.")


# ---------------------------------------------------------------------------
# Registry
# ---------------------------------------------------------------------------

DATASETS = {
    "iris": load_iris,
    "blobs": make_blobs,
    "moons": make_moons,
    "circles": make_circles,
    "spiral": make_spiral,
    "xor": make_xor,
    "housing": make_housing,
    "linear": make_linear,
}

# Parameters a caller may tweak for each generator (with safe limits).
_ALLOWED = {"n_samples": (10, 2000), "noise": (0.0, 3.0), "centers": (1, 8),
            "classes": (2, 6), "std": (0.05, 5.0), "factor": (0.05, 0.95),
            "random_state": (0, 10 ** 9)}


def load(name: str, **options) -> Dataset:
    """Load a dataset by name, with optional generator options."""
    try:
        loader = DATASETS[name]
    except KeyError:
        raise ValueError(f"Unknown dataset {name!r}. Available: {', '.join(DATASETS)}") from None
    import inspect
    accepted = inspect.signature(loader).parameters
    kwargs = {}
    for key, value in options.items():
        if key not in accepted or key not in _ALLOWED:
            continue
        lo, hi = _ALLOWED[key]
        value = type(accepted[key].default)(value)
        kwargs[key] = min(max(value, lo), hi)
    return loader(**kwargs)


def catalog() -> list[dict]:
    out = []
    for name in DATASETS:
        ds = load(name)
        out.append({"name": name, "task": ds.task, "samples": ds.n_samples,
                    "features": ds.feature_names, "classes": ds.target_names,
                    "description": ds.description})
    return out
