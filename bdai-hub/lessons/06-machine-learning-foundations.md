# Machine learning foundations

> What "learning" means, features and labels, train/test splits, overfitting, metrics and cross-validation — the workflow behind every model, with runnable examples.

You know Python. That covers most of the programming; what ML adds is a **way of thinking**. This lesson covers the vocabulary and the workflow. Lessons 7–10 open up the algorithms.

## 1. What is machine learning?

Normal programming: **rules + data → answers**. You write `if petal_length < 2.5: return "setosa"`.

Machine learning: **data + answers → rules**. You show the computer labelled examples, and an algorithm finds the rules for you.

```bdai
let iris = dataset("iris")
print(iris)
head(iris, 5)
print("features:", iris.features)
print("classes: ", iris.classes)
```

### Vocabulary

| Term | Meaning | Iris example |
|---|---|---|
| **sample** / row | one example | one flower |
| **feature** / X | an input measurement | `petal_length` |
| **label** / target / y | the answer we want to predict | `"versicolor"` |
| **model** | a function with adjustable **parameters** | a decision tree |
| **training** / fitting | adjusting the parameters to fit the data | `model.fit(X, y)` |
| **hyper-parameter** | a setting *you* choose before training | `max_depth = 3` |
| **inference** / prediction | using the trained model on new data | `model.predict(new_flower)` |

### Kinds of learning

- **Supervised:** the labels are known.
  - **Classification**: predict a category (species, spam or not, sentiment).
  - **Regression**: predict a number (house price, temperature).
- **Unsupervised:** no labels. Find structure: **clustering** (lesson 10), **dimensionality reduction** (PCA).
- **Reinforcement learning:** an agent learns by trial and reward (games, robotics). Not covered here.

## 2. The golden rule: test on data the model has never seen

A model that memorises its training data can score 100% and still be useless on new data. So we **split** the data:

```bdai
let parts = dataset("iris") |> shuffle(42) |> split(0.75)
let train_set = parts[0]
let test_set = parts[1]
print("train:", len(train_set), "rows   test:", len(test_set), "rows")

let model = train("knn", train_set, {k: 5})
print("accuracy on TRAIN:", pct(evaluate(model, train_set).accuracy))
print("accuracy on TEST: ", pct(evaluate(model, test_set).accuracy))
```

Why `shuffle` first? `iris.csv` is sorted by species. Without shuffling, the test set would be almost entirely *virginica*, a species the model never saw during training.

In Python with scikit-learn (the library this Hub imitates):

```python run
from sklearn.datasets import load_iris
from sklearn.model_selection import train_test_split
from sklearn.neighbors import KNeighborsClassifier

X, y = load_iris(return_X_y=True)   # the same 150 flowers as iris.csv

X_train, X_test, y_train, y_test = train_test_split(X, y, test_size=0.25, random_state=42, stratify=y)
model = KNeighborsClassifier(n_neighbors=5).fit(X_train, y_train)
print(model.score(X_test, y_test))
```

The Hub's own version is `bdai/ml/model_selection.py::train_test_split`. It also supports `stratify`, which keeps the class proportions equal in both parts.

## 3. Overfitting and underfitting

- **Underfitting**: the model is too simple to capture the pattern, so it does badly on both train and test. Example: a straight line through a spiral.
- **Overfitting**: the model memorises noise, so it does very well on train and badly on test. Example: a decision tree with unlimited depth on noisy data.
- **Good fit**: train and test scores are both high and close to each other.

```bdai
let parts = dataset("moons", {n_samples: 300, noise: 0.35}) |> shuffle(1) |> split(0.7)
for depth in [1, 3, 6, 20] {
  let m = train("tree", parts[0], {max_depth: depth})
  let tr = evaluate(m, parts[0]).accuracy
  let te = evaluate(m, parts[1]).accuracy
  print(format("depth {}: train {}  test {}  gap {}", depth, pct(tr), pct(te), pct(tr - te)))
}
```

A growing gap between the train and test scores is the warning sign. In **ML Lab**, the verdict box under the metrics tells you which case you are in. It is computed by `fit_verdict` in `bdai/api/training.py`.

This trade-off is called the **bias–variance trade-off**. Simple models have high *bias* (systematic error). Flexible models have high *variance* (they are sensitive to which samples they happened to see).

## 4. Measuring classification

### Accuracy, and why it is not enough

Accuracy = correct predictions / total. Now imagine fraud detection where 99% of transactions are legitimate: a model that always says "not fraud" scores 99% and catches nothing.

### The confusion matrix

```bdai
let parts = dataset("iris") |> shuffle(7) |> split(0.7)
let model = train("naive_bayes", parts[0])
confusion(model, parts[1])
```

Rows are the **true** classes and columns are the **predicted** ones. The diagonal holds the correct predictions. Off-diagonal cells show *which* classes get mixed up. On Iris, that is versicolor vs virginica.

### Precision, recall, F1 (per class)

- **Precision**: of everything I *called* positive, how much really was? (Few false alarms.)
- **Recall**: of everything that really *was* positive, how much did I find? (Few misses.)
- **F1**: the harmonic mean of the two. It is high only when both are.

A spam filter wants high **precision**: never bin a real email. A cancer screening test wants high **recall**: never miss a case. `bdai/ml/metrics.py` implements all of these in about 150 lines.

## 5. Measuring regression

| Metric | Formula (intuition) | Units |
|---|---|---|
| **MAE** | average absolute error | same as y |
| **RMSE** | √(average squared error): punishes large misses more | same as y |
| **R²** | 1 − (model error / error of always guessing the mean) | 1 = perfect, 0 = no better than the mean |

```bdai
let homes = dataset("housing") |> shuffle(3) |> split(0.8)
let m = train("linear", homes[0], {scale: true})
let r = evaluate(m, homes[1])
print("R²:", round(r.r2, 3), "  RMSE:", round(r.rmse, 1), "k$   MAE:", round(r.mae, 1), "k$")
```

## 6. Feature scaling and data leakage

Distance-based models (kNN, k-means) and gradient-based ones (logistic regression, neural networks) need features on similar scales. Otherwise `size_m2` (around 100) swamps `rooms` (around 3). **Standardisation** changes each feature to `(x − mean) / std`.

**Leakage trap:** if you compute the mean and std on *all* the data, the test set has influenced training. The correct order is: split → fit the scaler on **train** → transform both. `train(..., {scale: true})` does exactly that. Look at `ModelValue` in `bdai/dsl/ml_builtins.py`, and at `StandardScaler` in `bdai/ml/preprocessing.py`.

```python run
# scikit-learn's leak-proof way: a Pipeline
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
model = make_pipeline(StandardScaler(), KNeighborsClassifier(5)).fit(X_train, y_train)
print(model.score(X_test, y_test))
```

## 7. Cross-validation: a more honest score

One split can be lucky or unlucky. **k-fold cross-validation** splits the data into k folds. It trains on k−1 of them and tests on the remaining one, k times, then reports the mean and standard deviation.

```bdai
let data = dataset("iris")
for algo in ["knn", "logistic", "naive_bayes", "tree"] {
  let cv = cross_validate(algo, data, 5)
  print(format("{}: {} ± {}", algo, pct(cv.mean), pct(cv.std)))
}
```

### Hyper-parameter tuning

Grid search tries every combination and keeps the one with the best *cross-validated* score:

```bdai
let best = tune("knn", dataset("iris"), {k: [1, 3, 5, 9, 15, 25], weights: ["uniform", "distance"]}, 5)
print(best.best_params, pct(best.best_score))
```

> **Careful:** after tuning, the CV score is slightly optimistic, because you chose the settings that happened to do best. In real projects, keep a final **hold-out test set** that you look at only once, at the very end.

## 8. The ML workflow (memorise this)

1. **Define the problem.** What exactly is predicted? Which metric matters?
2. **Get data and explore it** (EDA): the **Data Explorer** app. Look for missing values, distributions, correlations and class balance.
3. **Prepare it:** clean, encode categories, split *before* fitting any preprocessing.
4. **Start with a baseline:** always predict the majority class or the mean. Your model must beat it.
5. **Train a few models** and compare them with cross-validation.
6. **Tune** the most promising one.
7. **Evaluate once** on the held-out test set.
8. **Deploy and monitor.** In the Hub, "Save model" stores it, and `POST /api/ml/models/<id>/predict` serves predictions.

## Exercises

1. In **ML Lab**, pick *moons* and a decision tree. Slide `max_depth` from 1 to 12 and watch the boundary and the train/test gap.
2. Run the cross-validation snippet on `dataset("circles")`. Which algorithm fails, and why? (Hint: lesson 7.)
3. Build your own dataset with `make_dataset(X, y)` from two lists, and train a kNN on it.

```bdai
let X = [[1, 1], [1, 2], [2, 1], [8, 8], [8, 9], [9, 8]]
let y = ["small", "small", "small", "big", "big", "big"]
let d = make_dataset(X, y, ["width", "height"])
let m = train("knn", d, {k: 3})
print(predict(m, [[2, 2], [7, 9]]))
```
