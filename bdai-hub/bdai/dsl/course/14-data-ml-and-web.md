---
title: Data, machine learning and the web
summary: Datasets, training and testing models, charts, and web requests.
minutes: 14
---
# Data, machine learning and the web

## Datasets

`dataset(name)` loads a built-in dataset; `datasets()` lists them. `head` and `describe` look inside:

```bdai
iris = dataset("iris")
print(iris)
head(iris, 3)
describe(iris)
```

## Train, test, explain

The usual recipe: shuffle, split into a training part and a testing part, train on one and test on the other.

```bdai
parts = dataset("iris") |> shuffle(7) |> split(0.75)
model = train("tree", parts[0], {max_depth: 3})
scores = evaluate(model, parts[1])
print("accuracy:", pct(scores.accuracy))
confusion(model, parts[1])
explain(model)

flower = {sepal_length: 6.1, sepal_width: 2.8, petal_length: 4.7, petal_width: 1.2}
print("A new flower is a", predict(model, flower))
```

Try other algorithms in place of `"tree"`, or compare several (Examples 4–9 in the **Load example…** menu go further: regression, tuning, clustering, neural networks and text).

## Web requests

`requests` works like Python's. Requests come from the server and may only reach public internet addresses:

```bdai norun
r = requests.get("https://api.github.com/zen")
print(r.status_code, r.text)
p = requests.post("https://httpbin.org/post", {json: {name: "Asha"}})
print(p.json()["json"]["name"])   # JSON keys are quoted
```

## Where next

- **Load example…** in the editor has 17 complete programs.
- The **Built-ins** list beside the editor documents every function; `help()` lists them in the console, and `help(plot3d)` or `help(algebra)` explains one.
- The **Cheat sheet** has one line for each feature.

**Your turn:** train a model on another dataset from `datasets()` and see how accurate you can make it.
