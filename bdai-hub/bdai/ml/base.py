"""
bdai.ml.base -- The common interface every model shares.

scikit-learn made one idea famous: *every* model has the same methods.

    model = SomeModel(**hyperparameters)
    model.fit(X_train, y_train)      # learn from data
    model.predict(X_test)            # use what was learned
    model.score(X_test, y_test)      # how good is it?

Because the interface is identical, you can swap a decision tree for a
neural network by changing one line.  This file defines that interface,
plus JSON save/load so trained models can be stored in the database.

Python concepts on show here:
    * class inheritance and "mixins"
    * __init_subclass__  (a hook that runs when a subclass is *defined*)
    * inspect.signature (reading a function's parameters at runtime)
"""

from __future__ import annotations

import inspect
from typing import Any

from . import metrics


class NotFittedError(RuntimeError):
    """Raised when predict() is called before fit()."""


class Estimator:
    """Base class for all models.

    Subclasses list the names of their learned attributes in `_state_attrs`
    (by convention learned attributes end with an underscore, e.g. `coef_`).
    """

    _registry: dict[str, type["Estimator"]] = {}
    _state_attrs: tuple[str, ...] = ()
    task: str = "classification"   # or "regression" / "clustering" / "transform"

    def __init_subclass__(cls, **kwargs):
        # Runs once for every subclass -> automatic model registry.
        super().__init_subclass__(**kwargs)
        Estimator._registry[cls.__name__] = cls

    # -- hyper-parameters ---------------------------------------------------
    @classmethod
    def param_names(cls) -> list[str]:
        """Names of the __init__ parameters (the hyper-parameters)."""
        sig = inspect.signature(cls.__init__)
        return [p for p in sig.parameters if p != "self"]

    def get_params(self) -> dict[str, Any]:
        return {name: getattr(self, name) for name in self.param_names()}

    def set_params(self, **params) -> "Estimator":
        valid = set(self.param_names())
        for key, value in params.items():
            if key not in valid:
                raise ValueError(f"{type(self).__name__} has no parameter '{key}'. "
                                 f"Valid: {sorted(valid)}")
            setattr(self, key, value)
        return self

    def clone(self) -> "Estimator":
        """A fresh, *unfitted* copy with the same hyper-parameters."""
        return type(self)(**self.get_params())

    # -- fitted state -------------------------------------------------------
    def is_fitted(self) -> bool:
        return all(getattr(self, a, None) is not None for a in self._state_attrs)

    def _check_fitted(self):
        if not self.is_fitted():
            raise NotFittedError(f"{type(self).__name__} is not fitted yet; call fit() first")

    def __repr__(self) -> str:
        args = ", ".join(f"{k}={v!r}" for k, v in self.get_params().items())
        return f"{type(self).__name__}({args})"

    # -- persistence --------------------------------------------------------
    def to_dict(self) -> dict:
        """Serialise to plain JSON-compatible data."""
        self._check_fitted()
        return {
            "class": type(self).__name__,
            "params": self.get_params(),
            "state": {a: getattr(self, a) for a in self._state_attrs},
        }

    @staticmethod
    def from_dict(data: dict) -> "Estimator":
        """Rebuild a fitted model from to_dict() output."""
        cls = Estimator._registry.get(data["class"])
        if cls is None:
            raise ValueError(f"Unknown model class {data['class']!r}")
        model = cls(**data["params"])
        for attr, value in data["state"].items():
            setattr(model, attr, value)
        return model


class ClassifierMixin:
    task = "classification"

    def score(self, X, y) -> float:
        """Classification score = accuracy (fraction of correct labels)."""
        return metrics.accuracy_score(y, self.predict(X))


class RegressorMixin:
    task = "regression"

    def score(self, X, y) -> float:
        """Regression score = R^2 (1.0 is perfect, 0.0 = predicting the mean)."""
        return metrics.r2_score(y, self.predict(X))


def check_X_y(X, y=None):
    """Validate shapes and convert everything to floats.

    Garbage in, garbage out: catching bad input early gives clear errors
    instead of confusing ones deep inside an algorithm.
    """
    if not X:
        raise ValueError("X is empty")
    width = len(X[0])
    Xf = []
    for i, row in enumerate(X):
        if len(row) != width:
            raise ValueError(f"Row {i} has {len(row)} features, expected {width}")
        Xf.append([float(v) for v in row])
    if y is None:
        return Xf
    if len(y) != len(X):
        raise ValueError(f"X has {len(X)} rows but y has {len(y)} values")
    return Xf, list(y)
