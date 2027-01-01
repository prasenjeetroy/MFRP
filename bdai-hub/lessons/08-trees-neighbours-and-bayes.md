# Trees, neighbours and Bayes

> Three classic algorithms that are not trained by gradient descent: k-nearest neighbours, Naive Bayes and decision trees — plus random forests, the ensemble that wins on tabular data.

Lesson 7's models learn weights by gradient descent. The algorithms in this lesson learn in completely different ways: by **remembering** the data, by **counting** it, and by **asking questions** about it. On spreadsheet-style (tabular) data, tree ensembles often beat neural networks even today.

## 1. k-nearest neighbours: "you are who your neighbours are"

**Training:** store the data. That's it. kNN is a *lazy learner*.
**Prediction:** find the k training points closest to the new point and let them vote.

```python
def predict_one(self, x):
    nearest = sorted(range(len(self.X_)), key=lambda i: distance(x, self.X_[i]))[:self.k]
    return Counter(self.y_[i] for i in nearest).most_common(1)[0][0]
```

`bdai/ml/neighbors.py` adds:

- `weights="distance"`: closer neighbours get a bigger vote (1/distance).
- `metric="manhattan"`: |Δx| + |Δy| instead of the straight-line distance.
- `KNNRegressor`: average the neighbours' values instead of voting.

### Choosing k

```bdai
let parts = dataset("moons", {n_samples: 120, noise: 0.3}) |> shuffle(4) |> split(0.6)
for k in [1, 3, 7, 15, 31, 49] {
  let m = train("knn", parts[0], {k: k})
  print(format("k = {}: train {}  test {}", k, pct(evaluate(m, parts[0]).accuracy), pct(evaluate(m, parts[1]).accuracy)))
}
```

- **k = 1:** 100% on train, because every point is its own neighbour, but the boundary is jagged: **overfitting**.
- **Very large k:** the vote covers a large part of the training set, so the boundary blurs and both scores fall: **underfitting**. With only 72 training rows, k = 49 asks two-thirds of the data to vote.
- In between (here k ≈ 3–15) the test score peaks. That is the value to pick, ideally chosen with cross-validation (lesson 6). The Hub caps k at 50.

Watch it happen in **ML Lab** with the *k* slider.

### Pros and cons

- ✔ Simple, no training time, handles any shape of boundary.
- ✘ Prediction is slow: O(n) distances per query. Real libraries use KD-trees or approximate search.
- ✘ **Needs scaled features.**
- ✘ The **curse of dimensionality**: with hundreds of features, every point is about equally far from every other point, so "nearest" stops meaning anything.

Vector databases, the retrieval step behind ChatGPT-style "chat with your documents" apps, are kNN on text embeddings at massive scale.

## 2. Naive Bayes: counting with probabilities

Bayes' theorem turned around for classification:

```text
P(class | features) ∝ P(class) × P(features | class)
```

The **naive** assumption: features are independent within each class, so

```text
P(features | class) = P(x₁ | class) × P(x₂ | class) × …
```

The assumption is almost never true, yet the classifier works surprisingly well.

### Gaussian NB (numbers)

Training means computing, for each class and feature, the **mean and variance**. One pass over the data. Prediction plugs x into each class's bell curves:

```bdai
let parts = dataset("iris") |> shuffle(11) |> split(0.7)
let nb = train("naive_bayes", parts[0])
print("Gaussian NB accuracy:", pct(evaluate(nb, parts[1]).accuracy))
explain(nb)
```

### Multinomial NB (word counts)

For text, the features are word counts. P(word | positive) is "how often this word appears in positive reviews". The **Text AI** app is exactly this (see `bdai/ml/text.py`), and spam filters were first built on it. Lesson 12 has more on text.

### Two implementation lessons

1. **Work with logarithms.** Multiplying 200 probabilities like 0.001 gives about 10⁻⁶⁰⁰, which floating point rounds to **0.0**. So we *add* log-probabilities instead: `log(a·b) = log a + log b`.
2. **Smoothing.** If "awesome" never appeared in negative reviews, P(awesome | neg) = 0, and one word would wipe out all the other evidence. **Laplace smoothing** adds a small count (`alpha`) to everything. `GaussianNB` does something similar with `var_smoothing`.

## 3. Decision trees: twenty questions

A tree is a flowchart learned from the data:

```text
petal_length <= 2.45 ?
├── yes → setosa
└── no  → petal_width <= 1.75 ?
          ├── yes → versicolor
          └── no  → virginica
```

```bdai
let parts = dataset("iris") |> shuffle(7) |> split(0.75)
let tree = train("tree", parts[0], {max_depth: 3})
explain(tree)
print("test accuracy:", pct(evaluate(tree, parts[1]).accuracy))
print("importances:", tree.importances)
```

### How a split is chosen

At each node, try **every feature × every threshold** and keep the question that makes the two groups the most **pure**:

```text
Gini impurity = 1 − Σ pₖ²        # 0 means one class only; 0.5 is a 50/50 mix of two classes
Entropy       = −Σ pₖ log₂ pₖ
gain = impurity(parent) − weighted impurity(children)
```

```bdai
define gini(counts) {
  let total = sum(counts)
  return 1 - sum(map(counts, (c) ==> (c / total) * (c / total)))
}
print("pure [10, 0]:     ", gini([10, 0]))
print("mixed [5, 5]:     ", gini([5, 5]))
print("three-way [5,5,5]:", round(gini([5, 5, 5]), 3))
```

### The fast split search

The naive approach is O(n²) per feature: for each threshold, count both sides again. `_best_split` in `bdai/ml/tree.py` **sorts once** and sweeps from left to right, moving one sample from the "right" counts to the "left" counts at each step. That is O(n log n). Real libraries use the same trick (plus histograms).

### Stopping, and feature importance

Without limits, a tree keeps splitting until every leaf is pure, which means it memorises the noise. The brakes are `max_depth` and `min_samples_split`. **Feature importance** adds up the impurity decrease contributed by each feature across all splits.

Trees need **no scaling** (they only compare values), handle mixed feature types, and are **explainable**: `export_text` prints the rules. Banks and hospitals value that.

### Regression trees

The same algorithm, with impurity replaced by **variance**. Each leaf predicts the mean of its samples. Train `tree_regressor` on *housing* in ML Lab and you will see the prediction is a **staircase**.

## 4. Random forests: wisdom of the crowd

One deep tree overfits. Many deep trees, each overfitting *differently*, average out to something robust:

1. **Bagging:** each tree trains on a **bootstrap sample**, n rows drawn *with replacement* (about 63% of the unique rows).
2. **Feature randomness:** each split only considers a random subset of features (`max_features="sqrt"`), so the trees don't all ask the same first question.
3. **Vote** (classification) or **average** (regression).

```bdai
let data = dataset("moons", {n_samples: 300, noise: 0.3})
print("single tree:", pct(cross_validate("tree", data, 5, {max_depth: 12}).mean))
print("forest:     ", pct(cross_validate("forest", data, 5, {n_estimators: 25, max_depth: 12}).mean))
```

**Gradient boosting** (XGBoost, LightGBM, CatBoost) takes this further. It trains trees *one after another*, and each new tree fixes the errors of the ones before it. For tabular data it is the industry's default.

## 5. Choosing an algorithm: a cheat sheet

| Situation | Try first |
|---|---|
| Small tabular dataset, need a quick baseline | logistic regression, then random forest |
| Must explain every decision | a shallow decision tree, logistic regression |
| Text classification, little data | Naive Bayes, then logistic regression on TF-IDF |
| Tabular data, want maximum accuracy | gradient boosting |
| Images, audio, raw text at scale | neural networks (lesson 9) |
| Very few features, odd-shaped boundary | kNN (scaled!) |

## In scikit-learn

```python run
from sklearn.datasets import load_iris
from sklearn.neighbors import KNeighborsClassifier
from sklearn.naive_bayes import GaussianNB, MultinomialNB
from sklearn.tree import DecisionTreeClassifier, export_text
from sklearn.ensemble import RandomForestClassifier, HistGradientBoostingClassifier

iris = load_iris()
X, y, names = iris.data, iris.target, iris.feature_names

tree = DecisionTreeClassifier(max_depth=3).fit(X, y)
print(export_text(tree, feature_names=names))
print(RandomForestClassifier(n_estimators=200).fit(X, y).feature_importances_)
```

## Exercises

1. In ML Lab, train a tree on *XOR*. Why does the first split have almost **zero** gain even though depth 2 solves it perfectly? (This is the greedy algorithm's blind spot.)
2. Compare `criterion: "gini"` and `"entropy"` with `cross_validate`. Do they differ much?
3. Use `tune("forest", ...)` to search `n_estimators` and `max_depth` on *circles*.
