"""
bdai.ml.linalg -- Linear algebra from scratch.

Every machine-learning algorithm is, at its core, arithmetic on vectors and
matrices.  NumPy does this in fast C code; here we do it in plain Python so
that you can READ every step.

Conventions used across the whole ML package:
    * a *vector* is a list of floats:          [1.0, 2.0, 3.0]
    * a *matrix* is a list of row vectors:     [[1, 2], [3, 4]]
    * X (capital) is a matrix of samples:      one row per sample,
                                               one column per feature
    * y (lower case) is a vector of targets

NumPy equivalents are given in each docstring so you can translate later.
"""

from __future__ import annotations

import math
import random
from typing import Iterable, Sequence

Vector = list[float]
Matrix = list[list[float]]


# ---------------------------------------------------------------------------
# Construction helpers
# ---------------------------------------------------------------------------

def zeros(rows: int, cols: int | None = None):
    """Create a zero vector (cols=None) or a rows x cols zero matrix.

    NumPy: np.zeros(rows) / np.zeros((rows, cols))
    """
    if cols is None:
        return [0.0] * rows
    return [[0.0] * cols for _ in range(rows)]


def identity(n: int) -> Matrix:
    """n x n identity matrix.  NumPy: np.eye(n)"""
    return [[1.0 if i == j else 0.0 for j in range(n)] for i in range(n)]


def random_matrix(rows: int, cols: int, scale: float = 1.0,
                  rng: random.Random | None = None) -> Matrix:
    """Matrix of Gaussian random numbers with standard deviation `scale`.

    NumPy: rng.normal(0, scale, size=(rows, cols))
    """
    rng = rng or random.Random()
    return [[rng.gauss(0.0, scale) for _ in range(cols)] for _ in range(rows)]


def shape(M: Matrix) -> tuple[int, int]:
    """(rows, cols) of a matrix.  NumPy: M.shape"""
    return (len(M), len(M[0]) if M else 0)


def copy_matrix(M: Matrix) -> Matrix:
    """Deep copy of a matrix (rows are new lists)."""
    return [list(row) for row in M]


# ---------------------------------------------------------------------------
# Vector operations
# ---------------------------------------------------------------------------

def dot(a: Sequence[float], b: Sequence[float]) -> float:
    """Dot product: sum of element-wise products.  NumPy: a @ b"""
    return sum(x * y for x, y in zip(a, b))


def add(a: Sequence[float], b: Sequence[float]) -> Vector:
    """Element-wise a + b."""
    return [x + y for x, y in zip(a, b)]


def sub(a: Sequence[float], b: Sequence[float]) -> Vector:
    """Element-wise a - b."""
    return [x - y for x, y in zip(a, b)]


def scale(a: Sequence[float], k: float) -> Vector:
    """Multiply each element by scalar k."""
    return [x * k for x in a]


def norm(a: Sequence[float]) -> float:
    """Euclidean length ||a||.  NumPy: np.linalg.norm(a)"""
    return math.sqrt(dot(a, a))


def euclidean(a: Sequence[float], b: Sequence[float]) -> float:
    """Straight-line distance between two points."""
    return math.sqrt(sum((x - y) ** 2 for x, y in zip(a, b)))


def squared_euclidean(a: Sequence[float], b: Sequence[float]) -> float:
    """Squared distance -- cheaper (no sqrt) and fine for comparisons."""
    return sum((x - y) ** 2 for x, y in zip(a, b))


def manhattan(a: Sequence[float], b: Sequence[float]) -> float:
    """'City block' distance: sum of absolute differences."""
    return sum(abs(x - y) for x, y in zip(a, b))


def argmax(values: Sequence[float]) -> int:
    """Index of the largest value.  NumPy: np.argmax(values)"""
    best_i, best_v = 0, values[0]
    for i, v in enumerate(values):
        if v > best_v:
            best_i, best_v = i, v
    return best_i


def argmin(values: Sequence[float]) -> int:
    """Index of the smallest value.  NumPy: np.argmin(values)"""
    best_i, best_v = 0, values[0]
    for i, v in enumerate(values):
        if v < best_v:
            best_i, best_v = i, v
    return best_i


# ---------------------------------------------------------------------------
# Matrix operations
# ---------------------------------------------------------------------------

def transpose(M: Matrix) -> Matrix:
    """Swap rows and columns.  NumPy: M.T"""
    return [list(col) for col in zip(*M)]


def matvec(M: Matrix, v: Sequence[float]) -> Vector:
    """Matrix-vector product.  NumPy: M @ v"""
    return [dot(row, v) for row in M]


def matmul(A: Matrix, B: Matrix) -> Matrix:
    """Matrix-matrix product.  NumPy: A @ B

    (r x n) @ (n x c) -> (r x c).  We transpose B once so the inner loop can
    use the fast `dot` on two rows.
    """
    Bt = transpose(B)
    return [[dot(row, col) for col in Bt] for row in A]


def mat_add(A: Matrix, B: Matrix) -> Matrix:
    return [add(a, b) for a, b in zip(A, B)]


def mat_scale(A: Matrix, k: float) -> Matrix:
    return [scale(a, k) for a in A]


def outer(a: Sequence[float], b: Sequence[float]) -> Matrix:
    """Outer product: a column times a row.  NumPy: np.outer(a, b)"""
    return [[x * y for y in b] for x in a]


def inverse(A: Matrix) -> Matrix:
    """Invert a square matrix with Gauss-Jordan elimination.

    We write [A | I], then use row operations to turn the left half into I;
    the right half becomes A^-1.  Partial pivoting (swapping in the row with
    the largest pivot) keeps the arithmetic numerically stable.

    NumPy: np.linalg.inv(A)
    """
    n = len(A)
    aug = [list(map(float, A[i])) + identity(n)[i] for i in range(n)]
    for col in range(n):
        pivot = max(range(col, n), key=lambda r: abs(aug[r][col]))
        if abs(aug[pivot][col]) < 1e-12:
            raise ValueError("Matrix is singular (not invertible)")
        aug[col], aug[pivot] = aug[pivot], aug[col]
        p = aug[col][col]
        aug[col] = [x / p for x in aug[col]]
        for r in range(n):
            if r != col and aug[r][col] != 0.0:
                factor = aug[r][col]
                aug[r] = [x - factor * y for x, y in zip(aug[r], aug[col])]
    return [row[n:] for row in aug]


def solve(A: Matrix, b: Sequence[float]) -> Vector:
    """Solve A x = b.  NumPy: np.linalg.solve(A, b)"""
    return matvec(inverse(A), b)


# ---------------------------------------------------------------------------
# Statistics on columns (features)
# ---------------------------------------------------------------------------

def mean(values: Iterable[float]) -> float:
    values = list(values)
    return sum(values) / len(values) if values else 0.0


def variance(values: Iterable[float], ddof: int = 0) -> float:
    """Average squared distance from the mean (ddof=1 -> sample variance)."""
    values = list(values)
    if len(values) <= ddof:
        return 0.0
    m = mean(values)
    return sum((v - m) ** 2 for v in values) / (len(values) - ddof)


def std(values: Iterable[float], ddof: int = 0) -> float:
    return math.sqrt(variance(values, ddof))


def median(values: Iterable[float]) -> float:
    s = sorted(values)
    if not s:
        return 0.0
    mid = len(s) // 2
    return s[mid] if len(s) % 2 else (s[mid - 1] + s[mid]) / 2


def column(X: Matrix, j: int) -> Vector:
    """Extract feature j from every sample.  NumPy: X[:, j]"""
    return [row[j] for row in X]


def column_means(X: Matrix) -> Vector:
    """Mean of every column.  NumPy: X.mean(axis=0)"""
    n = len(X)
    return [sum(col) / n for col in zip(*X)]


def column_stds(X: Matrix) -> Vector:
    """Standard deviation of every column.  NumPy: X.std(axis=0)"""
    return [std(col) for col in zip(*X)]


def center(X: Matrix, means: Sequence[float] | None = None) -> Matrix:
    """Subtract the column means so every feature has mean 0."""
    means = means if means is not None else column_means(X)
    return [[v - m for v, m in zip(row, means)] for row in X]


def covariance_matrix(X: Matrix) -> Matrix:
    """Feature covariance matrix (n_features x n_features).

    cov[i][j] > 0  -> features i and j grow together
    cov[i][j] < 0  -> one grows while the other shrinks
    NumPy: np.cov(X, rowvar=False)
    """
    Xc = center(X)
    n = len(X)
    Xt = transpose(Xc)
    d = len(Xt)
    cov = zeros(d, d)
    for i in range(d):
        for j in range(i, d):
            c = dot(Xt[i], Xt[j]) / (n - 1 if n > 1 else 1)
            cov[i][j] = cov[j][i] = c
    return cov


def correlation(a: Sequence[float], b: Sequence[float]) -> float:
    """Pearson correlation in [-1, 1].  NumPy: np.corrcoef(a, b)[0, 1]"""
    ma, mb = mean(a), mean(b)
    num = sum((x - ma) * (y - mb) for x, y in zip(a, b))
    den = math.sqrt(sum((x - ma) ** 2 for x in a) * sum((y - mb) ** 2 for y in b))
    return num / den if den else 0.0


# ---------------------------------------------------------------------------
# Eigenvectors (used by PCA)
# ---------------------------------------------------------------------------

def power_iteration(M: Matrix, iterations: int = 200, tol: float = 1e-10,
                    rng: random.Random | None = None) -> tuple[float, Vector]:
    """Find the dominant eigenvalue/eigenvector of a symmetric matrix.

    Idea: repeatedly multiply a random vector by M.  Each multiplication
    stretches the vector most along the dominant eigenvector, so after enough
    steps the vector points in that direction.
    """
    rng = rng or random.Random(0)
    v = [rng.random() + 0.1 for _ in range(len(M))]
    n = norm(v)
    v = [x / n for x in v]
    eigenvalue = 0.0
    for _ in range(iterations):
        w = matvec(M, v)
        n = norm(w)
        if n == 0:
            return 0.0, v
        w = [x / n for x in w]
        new_eigenvalue = dot(w, matvec(M, w))
        if abs(new_eigenvalue - eigenvalue) < tol:
            v, eigenvalue = w, new_eigenvalue
            break
        v, eigenvalue = w, new_eigenvalue
    return eigenvalue, v


def top_eigenvectors(M: Matrix, k: int) -> tuple[Vector, Matrix]:
    """Top-k eigenpairs of a symmetric matrix using power iteration +
    *deflation* (subtract each found component, then search again)."""
    M = copy_matrix(M)
    values, vectors = [], []
    for _ in range(k):
        val, vec = power_iteration(M)
        values.append(val)
        vectors.append(vec)
        M = [[M[i][j] - val * vec[i] * vec[j] for j in range(len(M))]
             for i in range(len(M))]
    return values, vectors


# ---------------------------------------------------------------------------
# Numerically stable helpers for probabilities
# ---------------------------------------------------------------------------

def sigmoid(z: float) -> float:
    """Squash any real number into (0, 1)."""
    if z >= 0:
        return 1.0 / (1.0 + math.exp(-z))
    ez = math.exp(z)  # avoids overflow for very negative z
    return ez / (1.0 + ez)


def softmax(z: Sequence[float]) -> Vector:
    """Turn scores into probabilities that sum to 1.

    Subtracting max(z) first does not change the result but prevents
    math.exp from overflowing for large scores.
    """
    m = max(z)
    exps = [math.exp(v - m) for v in z]
    s = sum(exps)
    return [e / s for e in exps]


def logsumexp(z: Sequence[float]) -> float:
    """log(sum(exp(z))) computed without overflow."""
    m = max(z)
    return m + math.log(sum(math.exp(v - m) for v in z))


def clip(x: float, lo: float, hi: float) -> float:
    return lo if x < lo else hi if x > hi else x
