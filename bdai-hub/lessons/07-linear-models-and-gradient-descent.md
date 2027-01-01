# Linear models and gradient descent

> Linear regression two ways (closed form and gradient descent), logistic regression with softmax and cross-entropy, regularisation — and gradient descent written by hand.

Gradient descent is the most important algorithm in modern ML. It trains linear regression, logistic regression, every neural network and every large language model. This lesson builds it from scratch.

## 1. Linear regression: fit a line

Model: **ŷ = w·x + b**. With several features, ŷ = w₁x₁ + w₂x₂ + … + b.

How do we decide what makes a line "good"? We pick a **loss function** that measures how wrong the predictions are. For regression we usually use the **mean squared error**:

```text
MSE(w, b) = (1/n) Σ (ŷᵢ − yᵢ)²
```

Squaring makes all errors positive and punishes large misses more. Training means: **find the w and b that minimise the loss.**

### Way 1: the closed form (normal equation)

Calculus gives an exact answer: **w = (XᵀX)⁻¹Xᵀy**. `LinearRegression(method="normal")` in `bdai/ml/linear.py` does exactly this. It puts a column of 1s in front of X so the bias becomes just another weight, then calls `la.inverse` from `bdai/ml/linalg.py`, which is Gauss–Jordan elimination written with Python lists.

This is exact and instant for a few features. Inverting a d×d matrix costs O(d³), though, so it does not scale to millions of features, and it has no equivalent for neural networks.

### Way 2: gradient descent

Imagine standing on a hilly landscape (the loss surface) in fog. To get down, you feel the slope under your feet and take a small step downhill. Repeat.

```text
repeat:
    gradient = ∂Loss/∂w            # which way is uphill?
    w = w − learning_rate × gradient # step the other way
```

For MSE, the gradients are:

```text
∂L/∂wⱼ = (2/n) Σ (ŷᵢ − yᵢ) · xᵢⱼ
∂L/∂b  = (2/n) Σ (ŷᵢ − yᵢ)
```

Now write it yourself. This fits `y = 3x + 2` from noisy points:

```bdai
seed(1)
let xs = map(range(40), (i) ==> i / 10)
let ys = map(xs, (x) ==> 3 * x + 2 + (random(0, 1, "float") - 0.5))

let w = 0
let b = 0
let lr = 0.05
let losses = []
for epoch in range(200) {
  let errors = map(range(len(xs)), (i) ==> w * xs[i] + b - ys[i])
  push(losses, mean(map(errors, (e) ==> e * e)))
  let gw = 2 * mean(map(range(len(xs)), (i) ==> errors[i] * xs[i]))
  let gb = 2 * mean(errors)
  w -= lr * gw
  b -= lr * gb
}
print("learned: y =", round(w, 3), "* x +", round(b, 3), "  (truth: 3x + 2)")
chart("line", losses, {title: "MSE per epoch"})
```

Compare it with the library's version in `LinearRegression._fit_gd`. The loop has the same three steps: predict, compute the gradients, step.

### The learning rate

- **Too small:** it converges painfully slowly.
- **Too big:** it overshoots the valley, and the loss **grows** until it becomes `inf`. The library notices this and raises *"Gradient descent diverged: lower the learning_rate or scale your features"*.
- Unscaled features make the loss surface a long, narrow valley, so the steps zig-zag. **Scaling** makes the valley round. That is why `{scale: true}` matters so much for gradient descent.

Try `lr = 0.5` in the snippet above, then `lr = 0.001`.

### Regularisation (ridge / L2)

Add `λ·Σw²` to the loss. Large weights now cost something, so the model prefers simpler explanations, which reduces overfitting when there are many features. In the code this is the `l2` parameter: `+ 2 * self.l2 * w[j]` in the gradient. The bias is never regularised.

```bdai
let homes = dataset("housing") |> shuffle(5) |> split(0.8)
let m = train("linear", homes[0], {scale: true})
explain(m)
```

`explain` prints the learned equation. With scaled features, the size of each weight shows how strongly that feature matters. A negative weight on `age_years` and `distance_km` means older houses, and houses further from the centre, sell for less.

## 2. Logistic regression: a linear classifier

For classification we want **probabilities**. For two classes we squash the linear score through the **sigmoid**:

```text
p(y = 1 | x) = σ(w·x + b),    σ(z) = 1 / (1 + e^(−z))
```

For k classes, give each class its own weights and use the **softmax**:

```text
zₖ = wₖ·x + bₖ           pₖ = e^(zₖ) / Σⱼ e^(zⱼ)
```

`la.softmax` subtracts `max(z)` before taking the exponent. That avoids overflow and does not change the result, a standard numerical trick.

```bdai
let z = [2.0, 1.0, 0.1]
let ez = map(z, (v) ==> exp(v))
let total = sum(ez)
print("softmax:", map(ez, (v) ==> round(v / total, 3)))
```

### Cross-entropy loss

For classification we don't use MSE. We use **cross-entropy**: −log(probability given to the true class).

- 90% confident and right → loss 0.105
- 50% → loss 0.69
- 1% confident in the truth (confidently wrong) → loss 4.6

It punishes confident mistakes heavily. Its gradient is also very simple:

```text
∂L/∂zₖ = pₖ − [k is the true class]
```

"Predicted probability minus the truth." That one line drives `LogisticRegression.fit`:

```python
g = p[c] - (1.0 if c == targets[i] else 0.0)
```

### Mini-batch stochastic gradient descent

Computing the gradient over all n rows for every step is slow. **SGD** estimates it from a small random batch (32 rows here), so it takes many cheap, noisy steps. Each pass over the data is one **epoch**. The noise even helps it escape poor regions. Every deep-learning framework trains this way.

```bdai
let parts = dataset("iris") |> shuffle(2) |> split(0.75)
let m = train("logistic", parts[0], {learning_rate: 0.1, epochs: 200, scale: true})
print("test accuracy:", pct(evaluate(m, parts[1]).accuracy))
chart("line", m.loss_history, {title: "Cross-entropy per epoch"})
print(predict(m, {sepal_length: 5.9, sepal_width: 3.0, petal_length: 5.1, petal_width: 1.8}))
```

## 3. The limitation: straight boundaries

A linear model's decision boundary is a straight line (a hyperplane in more dimensions). Open **ML Lab** and train logistic regression on *circles* or *XOR*: it cannot separate them.

There are two ways around this:

1. **Feature engineering:** add x₁², x₂² and x₁x₂ (`PolynomialFeatures` in `bdai/ml/preprocessing.py`). A circle is linear in squared features!
2. **Learn the features:** that is what a neural network does (lesson 9).

## 4. The same thing in real libraries

```python run
# scikit-learn
from sklearn.datasets import load_iris
from sklearn.model_selection import train_test_split
from sklearn.linear_model import LinearRegression, LogisticRegression, Ridge

X, y = load_iris(return_X_y=True)
X_train, X_test, y_train, y_test = train_test_split(X, y, random_state=0)
Ridge(alpha=1.0).fit(X_train, y_train)
print(LogisticRegression(max_iter=500).fit(X_train, y_train).predict_proba(X_test[:3]).round(3))
```

```python run
# NumPy gradient descent: the loop above, vectorised
import numpy as np
rng = np.random.default_rng(0)
X = rng.uniform(0, 10, (200, 2))                      # made-up data where
y = X @ np.array([3.0, -2.0]) + 5 + rng.normal(0, 0.5, 200)   # y = 3·x1 − 2·x2 + 5 + noise
n, w, b, lr, epochs = len(y), np.zeros(2), 0.0, 0.01, 3000

for _ in range(epochs):
    err = X @ w + b - y
    w -= lr * 2 / n * (X.T @ err)
    b -= lr * 2 / n * err.sum()
print(w.round(2), round(b, 2))                        # close to [3, -2] and 5
```

NumPy runs the inner loops in C, which makes it 100–1000× faster than plain lists. The Hub uses lists so that you can read every step; in real projects, use NumPy.

## Exercises

1. In the hand-written gradient descent, print `w` and `b` every 20 epochs to watch them converge.
2. Change the snippet to fit `y = −2x + 7`. What learning rates still work?
3. In **ML Lab**, compare `linear` with `method: normal` and with `gd` on *housing*. Do they reach the same R²?
4. Read `LogisticRegression.predict_proba`. How would you turn it into a binary classifier with a custom threshold, say 0.8 for "fraud"?
