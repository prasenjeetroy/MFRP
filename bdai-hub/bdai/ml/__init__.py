"""
bdai.ml -- A from-scratch machine-learning library in pure Python.

Why from scratch?  Because you are LEARNING.  Libraries like scikit-learn
are wonderful but they hide the ideas behind one-line calls.  Every
algorithm here is a few dozen readable lines, and the API mirrors
scikit-learn so your knowledge transfers 1:1:

    from bdai.ml import datasets, KNNClassifier, train_test_split
    ds = datasets.load_iris()
    X_tr, X_te, y_tr, y_te = train_test_split(ds.X, ds.y, test_size=0.3)
    model = KNNClassifier(k=5).fit(X_tr, y_tr)
    print(model.score(X_te, y_te))

The same in scikit-learn:

    from sklearn.datasets import load_iris
    from sklearn.neighbors import KNeighborsClassifier
    from sklearn.model_selection import train_test_split
"""

from . import datasets, linalg, metrics, text
from .base import Estimator, NotFittedError
from .linear import LinearRegression, LogisticRegression
from .model_selection import (KFold, cross_val_score, grid_search, learning_curve,
                              summarize_scores, train_test_split)
from .naive_bayes import GaussianNB, MultinomialNB
from .neighbors import KNNClassifier, KNNRegressor
from .neural import MLPClassifier, MLPRegressor
from .preprocessing import (LabelEncoder, MinMaxScaler, OneHotEncoder,
                            PolynomialFeatures, StandardScaler)
from .tree import DecisionTreeClassifier, DecisionTreeRegressor, RandomForestClassifier
from .unsupervised import PCA, KMeans, elbow_curve

# ---------------------------------------------------------------------------
# The algorithm catalogue used by the web API, the ML Lab and the DSL.
# Each entry: short name -> class, task, tunable parameters (with UI hints)
# and a plain-English explanation.
# ---------------------------------------------------------------------------

ALGORITHMS = {
    "knn": {
        "class": KNNClassifier, "task": "classification", "label": "k-Nearest Neighbours",
        "params": {"k": {"type": "int", "default": 5, "min": 1, "max": 50},
                   "weights": {"type": "choice", "default": "uniform",
                               "choices": ["uniform", "distance"]},
                   "metric": {"type": "choice", "default": "euclidean",
                              "choices": ["euclidean", "manhattan"]}},
        "explain": "Finds the k closest training points and lets them vote.",
    },
    "logistic": {
        "class": LogisticRegression, "task": "classification", "label": "Logistic Regression",
        "params": {"learning_rate": {"type": "float", "default": 0.1, "min": 0.0001, "max": 5},
                   "epochs": {"type": "int", "default": 200, "min": 1, "max": 2000},
                   "l2": {"type": "float", "default": 0.0, "min": 0, "max": 10}},
        "explain": "A linear boundary + softmax probabilities, trained by gradient descent.",
    },
    "naive_bayes": {
        "class": GaussianNB, "task": "classification", "label": "Gaussian Naive Bayes",
        "params": {"var_smoothing": {"type": "float", "default": 1e-9, "min": 0, "max": 1}},
        "explain": "Bayes' theorem with a bell curve per feature per class. Trains instantly.",
    },
    "tree": {
        "class": DecisionTreeClassifier, "task": "classification", "label": "Decision Tree",
        "params": {"max_depth": {"type": "int", "default": 4, "min": 1, "max": 20},
                   "min_samples_split": {"type": "int", "default": 2, "min": 2, "max": 50},
                   "criterion": {"type": "choice", "default": "gini",
                                 "choices": ["gini", "entropy"]}},
        "explain": "Learns a flowchart of yes/no questions that split the classes apart.",
    },
    "forest": {
        "class": RandomForestClassifier, "task": "classification", "label": "Random Forest",
        "params": {"n_estimators": {"type": "int", "default": 15, "min": 1, "max": 60},
                   "max_depth": {"type": "int", "default": 6, "min": 1, "max": 20}},
        "explain": "Many decision trees on random data subsets, voting together.",
    },
    "mlp": {
        "class": MLPClassifier, "task": "classification", "label": "Neural Network (MLP)",
        "params": {"hidden_layers": {"type": "layers", "default": [16, 16]},
                   "activation": {"type": "choice", "default": "tanh",
                                  "choices": ["tanh", "relu", "sigmoid"]},
                   "learning_rate": {"type": "float", "default": 0.05, "min": 0.0001, "max": 2},
                   "epochs": {"type": "int", "default": 150, "min": 1, "max": 1000}},
        "explain": "Layers of neurons trained with backpropagation. Learns curved boundaries.",
    },
    "linear": {
        "class": LinearRegression, "task": "regression", "label": "Linear Regression",
        "params": {"method": {"type": "choice", "default": "normal", "choices": ["normal", "gd"]},
                   "learning_rate": {"type": "float", "default": 0.01, "min": 0.00001, "max": 1},
                   "epochs": {"type": "int", "default": 500, "min": 1, "max": 5000},
                   "l2": {"type": "float", "default": 0.0, "min": 0, "max": 100}},
        "explain": "Fits a straight line (hyperplane) that minimises squared error.",
    },
    "knn_regressor": {
        "class": KNNRegressor, "task": "regression", "label": "k-NN Regressor",
        "params": {"k": {"type": "int", "default": 5, "min": 1, "max": 50},
                   "weights": {"type": "choice", "default": "distance",
                               "choices": ["uniform", "distance"]}},
        "explain": "Predicts the average target of the k nearest neighbours.",
    },
    "tree_regressor": {
        "class": DecisionTreeRegressor, "task": "regression", "label": "Regression Tree",
        "params": {"max_depth": {"type": "int", "default": 5, "min": 1, "max": 20}},
        "explain": "A decision tree whose leaves predict the average target.",
    },
    "mlp_regressor": {
        "class": MLPRegressor, "task": "regression", "label": "Neural Net Regressor",
        "params": {"hidden_layers": {"type": "layers", "default": [16]},
                   "learning_rate": {"type": "float", "default": 0.01, "min": 0.0001, "max": 1},
                   "epochs": {"type": "int", "default": 150, "min": 1, "max": 1000}},
        "explain": "A neural network with a single linear output neuron.",
    },
}


def coerce_params(algorithm: str, params: dict | None) -> dict:
    """Validate and convert user-supplied hyper-parameters (from JSON or DSL).

    Never trust input from the outside world: clamp numbers to safe ranges so
    nobody can ask the server to train 10 million epochs.
    """
    if algorithm not in ALGORITHMS:
        raise ValueError(f"Unknown algorithm {algorithm!r}. Available: {', '.join(ALGORITHMS)}")
    spec = ALGORITHMS[algorithm]["params"]
    out = {}
    for name, value in (params or {}).items():
        if name not in spec:
            raise ValueError(f"'{algorithm}' has no parameter {name!r}. "
                             f"Valid: {', '.join(spec)}")
        info = spec[name]
        kind = info["type"]
        if kind in ("int", "float"):
            try:
                value = int(value) if kind == "int" else float(value)
            except (TypeError, ValueError):
                raise ValueError(f"{name} must be a number") from None
            value = min(max(value, info["min"]), info["max"])
        elif kind == "choice":
            if value not in info["choices"]:
                raise ValueError(f"{name} must be one of {info['choices']}")
        elif kind == "layers":
            if isinstance(value, (int, float)):
                value = [value]
            try:
                value = [min(max(int(v), 1), 64) for v in value][:4]
            except (TypeError, ValueError):
                raise ValueError(f"{name} must be a list of layer sizes like [16, 8]") from None
        out[name] = value
    return out


def make_model(algorithm: str, params: dict | None = None) -> Estimator:
    """Build an untrained model from a catalogue name + validated params."""
    return ALGORITHMS[algorithm]["class"](**coerce_params(algorithm, params))


def algorithm_catalog() -> list[dict]:
    return [{"name": name, "label": a["label"], "task": a["task"],
             "params": a["params"], "explain": a["explain"]}
            for name, a in ALGORITHMS.items()]
