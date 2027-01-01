# A model that understands data

> How the Data Brain reads a table and a plain-English question: synthetic training data, delexicalisation, a sparse neural network, honest evaluation, and why the numbers come from code, not the model.

Text AI learned from 90 sentences. The **Data Brain** learns from about 11,000 examples, and it does something more useful: you give it any table and ask questions like *"average salary by department"* or *"who earns the most?"*. This lesson opens it up. The code is in `bdai/brain/`.

## 1. Split the job: understand with models, compute with code

A tempting design is one big model that reads the table and the question and writes the answer. Large language models can do that, but even they sometimes get arithmetic wrong. The Data Brain splits the work:

```text
CSV ──► column model ──► what each column MEANS ─┐
                                                 ├──► answer engine ──► sentence, chart, table, pandas code
question ──► find names ──► question model ──► what is ASKED ─┘
```

1. **The column model** (a neural network) decides what each column means: money, date, person name, place, yes/no and 12 more.
2. **The question model** (a second network) decides what the question asks: an average, a total, a trend, a ranking… 17 *intents* in all.
3. **The answer engine** (`answer.py`, ordinary Python) filters, groups and adds up. The numbers are exact, and every answer shows the pandas code that gives the same result, so you can check it.

This "model decides, code computes" pattern is how trustworthy data assistants are built.

## 2. Model 1: what does a column mean?

A network needs a fixed-length list of numbers, so `column_features` turns a column into about 360 of them:

| Feature group | Examples | Why |
|---|---|---|
| Value statistics (~40) | share of values that are numbers, that contain `@` or `$`, that look like dates; share between 0 and 1, or between 1900 and 2100; unique ratio; average length | the **values** say a lot: `"$1,204.50"` is money wherever it appears |
| Header words | `"annual_salary"` → `annual`, `salary` | the **name** says a lot too |
| Hashed character trigrams | `<sa`, `sal`, `ala`… | a header it never saw (`"remuneration"`) still lands near related ones |

### Where do labelled columns come from?

There's no big public dataset of labelled columns small enough to ship, so `generate_columns` **writes one**: 5,100 columns in realistic, messy formats, with missing values. One header in six is useless, like `col_7`, so the model has to learn from the values alone. This is **synthetic data**, a common way to start a model before real labelled data exists.

There is a trap, which `words.py` avoids. If the generator used only the city names the model knows, the model would learn "this word is on my list, so it's a city" and fail on every other city. So the generator also uses names and places that are **not** on the model's list. The model must then learn the *shape* of a place name, not just the list.

### Constrained decoding

Sometimes a model's best guess is impossible: "money" for a column of words. `_allowed_types` rules out what the values make impossible (numbers need at least 80% numeric values, an email needs `@`) and takes the best guess that's left. You can also correct any column in the app. Your choice always wins: the person stays in charge.

## 3. Model 2: what is the question asking?

Your columns could be called anything, so the question model can't learn them. The trick is **delexicalisation**: before the model reads a question, every column, value and number is replaced by a placeholder for its *kind*:

```python run
columns = {"salary": "numcol", "department": "catcol", "hire date": "timecol"}
values = {"sales": "value", "london": "value"}

def delexicalise(question):
    q = question.lower().rstrip("?")
    for name, slot in sorted({**columns, **values}.items(), key=lambda kv: -len(kv[0])):
        q = q.replace(name, slot)
    return " ".join("number" if w.isdigit() else w for w in q.split())

for q in ["Average salary per department?",
          "How many people in Sales earn over 50000?",
          "How did salary change by hire date?"]:
    print(f"{q:45} -> {delexicalise(q)}")
```

Now *"average numcol per catcol"* looks the same for employees, football players or rainfall. A model trained on a few thousand questions works on tables it has never seen.

The real version (`find_mentions` in `questions.py`) does more:

- matches plurals and typos (`salry` → `salary`),
- treats words like *people* or *employees* as "each row",
- understands **meaning words**: in *"who earns the most?"*, "earns" points at the money column and "who" at the name column. That only works because model 1 already found which column is money.

### Training data from templates

`questions.py` has about 230 templates, such as `"(average|mean|typical) {num} (by|per|for each) {cat}"`. `generate_questions` fills them with columns from random made-up tables, adds fillers ("can you…", "please") and typos, then runs **the same** delexicaliser the app uses. The model therefore learns from exactly the kind of input it will get later, mistakes included.

## 4. A sparse neural network

The question model's input has about 2,800 features (every word and word pair it knows), but a question switches on only ~30. The general `MLPClassifier` multiplies every input, zeros included. `bdai/brain/net.py` keeps each example as `{feature_index: value}` and updates only the weights of features that are on. It's the same backpropagation as lesson 9, but about 50 times faster in pure Python. The trained weights are then poured into an ordinary `MLPClassifier`.

| | Column model | Question model |
|---|---|---|
| Layers | 358 → 48 → 17 | 2,847 → 64 → 17 |
| Weights | ~18,000 | ~183,000 |
| Training examples | 4,080 columns | 6,800 questions |

Big language models have billions of weights; these have thousands. They're small enough to train on a laptop in minutes (`python3 -m bdai.brain.train`) and to read in full.

## 5. Honest evaluation

A model tested on data from its own generator looks brilliant: about 98–99% here. That only shows it learned the generator. The model cards in the app report three numbers:

1. **Generated test set**: held-out generated examples. This is an upper bound.
2. **Hand-written examples**: columns and questions written by a person, in formats and wordings the generator never makes. This is the realistic number, but it was looked at while the model was being improved, so it is a little optimistic.
3. **Final unseen set**: 48 questions written *after* the model was finished and never used to change anything. This is the most honest number. Keep a set like this in every project, and never tune against it.

There is also a **baseline**: the same features fed to Naive Bayes. A neural network should beat a simpler model, or it isn't worth its cost.

## 6. "What drives X?" trains a model on your data

The `drivers` intent trains a model live: a random forest that predicts the column you named from all the others. It then measures **permutation importance**: shuffle one input column, and the score drop shows how much the model relied on it. It also:

- caps extreme values (winsorising), so one outlier can't dominate the model,
- warns when a column almost *is* the answer (`revenue = units × price`). That's called **target leakage**, and it makes importances meaningless.

## Try it

1. Open **Data Brain**, load *sales*, and ask *"revenue by region"*, then *"is revenue going up?"*.
2. Open "How I understood it" under an answer. Find the delexicalised question and the matched columns.
3. Ask something ambiguous, such as *"salary by department"*. If the model picks *average* but you meant *total*, click the other reading.
4. Change a column's meaning (try making `age` a Category) and ask *"average salary by age"*.
5. Read `generate_questions` and add a template for a phrasing it gets wrong, then retrain. Did the **final unseen** score change? It shouldn't move much from one fix; if it jumps, check you didn't copy a test question.
