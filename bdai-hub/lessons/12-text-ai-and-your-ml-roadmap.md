# Text AI, real-world data and your ML roadmap

> Bag-of-words, TF-IDF and Naive Bayes sentiment; exploring a CSV like a data scientist; then a concrete path from this Hub to NumPy, pandas, scikit-learn, PyTorch and LLMs.

You have now seen every part of a working ML system. This last lesson covers text, real messy data, and **what to learn next and in what order**.

## 1. Machine learning on text

Models need numbers. How do you turn a sentence into numbers?

### Tokenisation

```bdai
print(tokenize("The server is FAST, and the login page isn't broken!"))
```

The text is lower-cased, split into words and stripped of punctuation. **Stop words** ("the", "and", "is") are dropped because they carry little meaning. See `tokenize` in `bdai/ml/text.py`.

### Bag of words

Each document becomes a vector of **word counts** over a vocabulary. Word order is lost, which is why it is called a *bag*.

```text
vocabulary:        [fast, slow, server, login, love]
"fast server"    → [1,    0,    1,      0,     0]
"slow slow login"→ [0,    2,    0,      1,     0]
```

**N-grams** keep a little of the order. The bigram "not good" becomes its own feature, so it is no longer just "not" plus "good".

### TF-IDF

Plain counts favour words that are common everywhere. **TF-IDF** gives more weight to words that are frequent in *this* document but rare across the collection:

```text
tfidf(word, doc) = tf(word, doc) × (log((1 + N) / (1 + df(word))) + 1)    # then each row is L2-normalised
```

`TfidfVectorizer` in `bdai/ml/text.py` implements this, using the same smoothing and L2 normalisation that scikit-learn uses by default.

### Sentiment with Naive Bayes

The **Text AI** app trains a `MultinomialNB` on unigram and bigram counts from `bdai/ml/data/sentiment.csv` (90 labelled sentences) when the server starts. Each word's **evidence** is its log-likelihood ratio, log P(word | pos) − log P(word | neg). The app shows those as + and − chips.

```bdai
for text in ["I love this clear tutorial", "The server crashed again, terrible", "not bad at all"] {
  let s = sentiment(text)
  print(format("{}  {}  ← {}", s.label, pct(s.confidence, 0), text))
}
```

"not bad at all" comes out positive only because the training set contains a few "not bad …" sentences, so the bigram `not bad` became a feature. Now try sarcasm such as "Oh great, another crash." It is classified as positive with high confidence. Bag-of-words has no sense of context: "great" is simply a positive word.

### From counting to understanding

| Era | Idea | Example |
|---|---|---|
| 1990s–2000s | counts + Naive Bayes / logistic regression | spam filters, this Hub |
| 2013 | **word embeddings**: words become dense vectors, so similar words get similar vectors | word2vec, GloVe |
| 2017 → | **transformers**: attention reads every word in the context of every other word | BERT, GPT, Claude |

Large language models are neural networks (lesson 9) trained with gradient descent (lesson 7) on next-token prediction. They use tokenisation (this lesson) and embeddings looked up by similarity, which is kNN from lesson 8. You already know the building blocks.

## 2. Real data is messy: the EDA habit

Open **Data Explorer** and load `iris.csv` or `housing.csv` (the download buttons), or drop in your own CSV. For every column it reports:

- the detected **type** (numeric or categorical), missing values and unique values
- statistics: mean, std, min, quartiles and max
- a **histogram**, so you can spot skew, outliers and odd spikes
- a **correlation heatmap**: features that are strongly correlated with each other carry duplicate information, and a feature strongly correlated with the target is a useful predictor
- auto-generated **insights** (`profile()` in `bdai/api/data_api.py`)

Then choose a target column and train a model on your CSV straight from the browser.

### A data-cleaning checklist

1. **Missing values:** drop the rows, fill them with the median or mode, or add a "was missing" flag.
2. **Categorical features:** one-hot encode them (`OneHotEncoder` in `bdai/ml/preprocessing.py`). Never feed arbitrary integer codes to linear models.
3. **Outliers:** are they errors or real extremes? Check before deleting anything.
4. **Leakage:** remove features that would not be available at prediction time, such as `refund_issued` when predicting fraud.
5. **Class imbalance:** use stratified splits, look at precision and recall, and consider class weights.
6. **Units and scaling:** standardise for distance- and gradient-based models.

## 3. Your roadmap: from this Hub to industry tools

You know Python, so you can move fast. Here is a suggested order, each stage tied to something you have already built here.

### Stage 1: NumPy (1–2 weeks)

Everything in `bdai/ml/linalg.py`, but vectorised in C.

```python run
import numpy as np
rows = [[50, 2], [80, 3], [120, 4], [65, 2], [95, 3]]   # size_m2, rooms
y = np.array([150, 235, 340, 185, 270])                 # price, in thousands
X = np.array(rows)                  # shape (n, d)
print(X.mean(axis=0), X.std(axis=0))   # StandardScaler in one line
w = np.linalg.solve(X.T @ X, X.T @ y)   # the normal equation from lesson 7
print(w.round(2))                   # price per m² and per room
```

**Exercise:** rewrite `LinearRegression._fit_gd` with NumPy and time both versions on 100k rows.

### Stage 2: pandas + matplotlib (2 weeks)

Data Explorer, as a library:

```python
import pandas as pd
df = pd.read_csv("housing.csv")
df.info(); df.describe(); df.corr(numeric_only=True)
df["price_per_m2"] = df.price / df.size_m2
df.groupby("rooms").price.mean().plot.bar()
```

### Stage 3: scikit-learn (3–4 weeks), the core of classical ML

The Hub's `Estimator` API (`fit` / `predict` / `get_params`) was modelled on it, so it will feel familiar.

```python run
from sklearn.datasets import load_iris
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.ensemble import RandomForestClassifier
from sklearn.model_selection import cross_val_score, GridSearchCV, train_test_split

X, y = load_iris(return_X_y=True)
X_train, X_test, y_train, y_test = train_test_split(X, y, random_state=0)

pipe = make_pipeline(StandardScaler(), RandomForestClassifier(random_state=0))
grid = GridSearchCV(pipe, {"randomforestclassifier__n_estimators": [100, 300],
                           "randomforestclassifier__max_depth": [None, 8]}, cv=5)
grid.fit(X_train, y_train)
print(grid.best_params_, grid.score(X_test, y_test))
```

| Hub | scikit-learn |
|---|---|
| `bdai.ml.KNNClassifier(k=5)` | `KNeighborsClassifier(n_neighbors=5)` |
| `DecisionTreeClassifier(max_depth=3)` | same name! |
| `cross_val_score`, `grid_search` | `cross_val_score`, `GridSearchCV` |
| `train(..., {scale: true})` | `make_pipeline(StandardScaler(), model)` |
| `model.to_dict()` → SQLite | `joblib.dump(model, "model.joblib")` |

**Projects:** Kaggle's *Titanic* (classification), *House Prices* (regression), and a spam classifier built with `TfidfVectorizer` + `LogisticRegression`.

### Stage 4: gradient boosting (1 week)

`xgboost` / `lightgbm` / `HistGradientBoostingClassifier`. These win most tabular competitions.

### Stage 5: deep learning with PyTorch (6–8 weeks)

Start from lesson 9's comparison table. Train an MLP on MNIST digits, then a small CNN, then fine-tune a pretrained model. Recommended courses: fast.ai *Practical Deep Learning*, and Andrej Karpathy's *Neural Networks: Zero to Hero* (it builds backprop from scratch, just like `neural.py`).

### Stage 6: LLMs and applications

Calling LLM APIs, embeddings and vector search (kNN!), retrieval-augmented generation, and evaluating outputs. Your full-stack skills matter here: most AI products are **web apps around a model**, exactly like this Hub.

## 4. Putting a model behind an API (full-stack + ML)

You have already used the pattern: `POST /api/ml/train` saves a model, and `POST /api/ml/models/<id>/predict` serves it. In production you would typically use:

```python
# FastAPI + scikit-learn
from fastapi import FastAPI
from pydantic import BaseModel
import joblib

app = FastAPI()
model = joblib.load("model.joblib")

class House(BaseModel):
    size_m2: float
    rooms: int
    age_years: float
    distance_km: float

@app.post("/predict")
def predict(h: House):
    return {"price": float(model.predict([[h.size_m2, h.rooms, h.age_years, h.distance_km]])[0])}
```

…and a React or vanilla JS front end calling it with `fetch`, the same pattern as `static/js/core/api.js`.

## 5. Capstone ideas built on this codebase

1. **Add an algorithm:** implement `LinearSVC` (hinge loss + gradient descent) in `bdai/ml/linear.py`, add it to `ALGORITHMS` in `bdai/ml/__init__.py`, and it appears in ML Lab and the DSL.
2. **Add a dataset:** a `make_` generator in `bdai/ml/datasets.py`.
3. **Model monitoring:** log every prediction to a new table and chart prediction drift in System Monitor.
4. **Collaborative notes:** share a note with another user (new table, new endpoints, authorisation checks).
5. **Port one app to React:** rebuild Tasks with React + Vite against the same API, and compare.

## Final words

Most people learn ML by calling `model.fit()` and hoping for the best. You have now seen what happens *inside* `fit()`, inside the HTTP request that triggered it, and inside the login that protected it. That understanding is what lets you debug real systems. Keep building.

```bdai
let skills = ["functions", "HTTP", "security", "frontend", "regression", "trees", "neural nets", "clustering", "languages", "text"]
print("You covered", len(skills), "topics:")
skills |> map(fn(s) => "  ✓ " + s) |> join("\n") |> print()
```
