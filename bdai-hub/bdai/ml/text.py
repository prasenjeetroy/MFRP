"""
bdai.ml.text -- Natural Language Processing (NLP) basics.

Models need NUMBERS, but text is made of words.  The classic bridge:

  1. tokenize:    "I love ML!"        -> ["love", "ml"]   (lower-case, split,
                                                          drop stop-words)
  2. vectorize:   count each vocabulary word in the document
                  ("bag of words": word ORDER is thrown away)
  3. weight:      TF-IDF down-weights words that appear in every document
                  (like "the") and up-weights distinctive words.
  4. classify:    feed the vectors to Naive Bayes / logistic regression.

Modern LLMs replace steps 1-3 with learned *embeddings*, but this pipeline
is still a strong, fast baseline -- and it is easy to understand.
"""

from __future__ import annotations

import csv
import math
import os
import re
import threading
from collections import Counter

from .naive_bayes import MultinomialNB

STOP_WORDS = frozenset("""
a an and are as at be but by for from has have i in is it its of on or so
that the this to was were will with my me we our you your they them he she
his her am been do does did very what which who how all just than then there
""".split())

_TOKEN_RE = re.compile(r"[a-z0-9']+")


def tokenize(text: str, remove_stop_words: bool = True) -> list[str]:
    """Lower-case and split text into word tokens."""
    words = _TOKEN_RE.findall(text.lower())
    if remove_stop_words:
        words = [w for w in words if w not in STOP_WORDS]
    return words


def ngrams(tokens: list[str], n: int) -> list[str]:
    """['not', 'good'] with n=2 -> ['not good'].  Bigrams capture negation."""
    return [" ".join(tokens[i:i + n]) for i in range(len(tokens) - n + 1)]


class CountVectorizer:
    """Bag-of-words: documents -> count vectors over a learned vocabulary."""

    def __init__(self, max_features: int | None = None, ngram_range=(1, 1),
                 remove_stop_words: bool = True):
        self.max_features = max_features
        self.ngram_range = tuple(ngram_range)
        self.remove_stop_words = remove_stop_words
        self.vocabulary_: dict[str, int] | None = None

    def _analyze(self, doc: str) -> list[str]:
        tokens = tokenize(doc, self.remove_stop_words)
        lo, hi = self.ngram_range
        out = []
        for n in range(lo, hi + 1):
            out += tokens if n == 1 else ngrams(tokens, n)
        return out

    def fit(self, docs):
        counts = Counter()
        for doc in docs:
            counts.update(set(self._analyze(doc)))
        terms = [t for t, _ in counts.most_common(self.max_features)]
        self.vocabulary_ = {t: i for i, t in enumerate(sorted(terms))}
        return self

    def transform(self, docs):
        if self.vocabulary_ is None:
            raise RuntimeError("CountVectorizer is not fitted")
        out = []
        for doc in docs:
            row = [0.0] * len(self.vocabulary_)
            for term in self._analyze(doc):
                j = self.vocabulary_.get(term)
                if j is not None:
                    row[j] += 1.0
            out.append(row)
        return out

    def fit_transform(self, docs):
        return self.fit(docs).transform(docs)

    def feature_names(self) -> list[str]:
        return sorted(self.vocabulary_, key=self.vocabulary_.get)


class TfidfVectorizer(CountVectorizer):
    """TF-IDF = term frequency x inverse document frequency.

    idf(t) = log((1 + N) / (1 + df(t))) + 1      (the sklearn formula)
    Each row is then L2-normalised so long documents don't dominate.
    """

    def fit(self, docs):
        docs = list(docs)
        super().fit(docs)
        df = [0] * len(self.vocabulary_)
        for doc in docs:
            for term in set(self._analyze(doc)):
                j = self.vocabulary_.get(term)
                if j is not None:
                    df[j] += 1
        n = len(docs)
        self.idf_ = [math.log((1 + n) / (1 + d)) + 1 for d in df]
        return self

    def transform(self, docs):
        rows = super().transform(docs)
        out = []
        for row in rows:
            weighted = [c * w for c, w in zip(row, self.idf_)]
            length = math.sqrt(sum(v * v for v in weighted)) or 1.0
            out.append([v / length for v in weighted])
        return out


def top_terms(text: str, k: int = 8) -> list[tuple[str, int]]:
    """Most frequent non-stop-words in a text."""
    return Counter(tokenize(text)).most_common(k)


# ---------------------------------------------------------------------------
# A tiny pre-trained sentiment model (trained lazily on bundled data)
# ---------------------------------------------------------------------------

_DATA_DIR = os.path.join(os.path.dirname(__file__), "data")
_sentiment_lock = threading.Lock()
_sentiment_model = None


def load_sentiment_corpus():
    with open(os.path.join(_DATA_DIR, "sentiment.csv"), newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    return [r["text"] for r in rows], [r["label"] for r in rows]


class SentimentAnalyzer:
    """CountVectorizer (unigrams + bigrams) + Multinomial Naive Bayes."""

    def __init__(self):
        texts, labels = load_sentiment_corpus()
        self.vectorizer = CountVectorizer(ngram_range=(1, 2))
        X = self.vectorizer.fit_transform(texts)
        self.model = MultinomialNB(alpha=0.5).fit(X, labels)
        self.n_documents = len(texts)

    def analyze(self, text: str) -> dict:
        vec = self.vectorizer.transform([text])[0]
        proba = self.model.predict_proba([vec])[0]
        classes = self.model.classes_
        best = max(range(len(classes)), key=proba.__getitem__)
        # which known words pushed the decision?  (log-prob difference pos vs neg)
        vocab = self.vectorizer.feature_names()
        pos_i, neg_i = classes.index("pos"), classes.index("neg")
        lp = self.model.feature_log_prob_
        evidence = sorted(
            ({"term": vocab[j], "weight": round(lp[pos_i][j] - lp[neg_i][j], 3)}
             for j, c in enumerate(vec) if c),
            key=lambda e: abs(e["weight"]), reverse=True)
        known = sum(1 for c in vec if c)
        return {
            "label": "positive" if classes[best] == "pos" else "negative",
            "confidence": proba[best],
            "probabilities": {("positive" if c == "pos" else "negative"): p
                              for c, p in zip(classes, proba)},
            "tokens": tokenize(text),
            "known_terms": known,
            "evidence": evidence[:10],
            "note": None if known else "No known words -- the model is guessing from priors.",
        }


def sentiment_analyzer() -> SentimentAnalyzer:
    """Thread-safe lazy singleton: train once, reuse forever."""
    global _sentiment_model
    if _sentiment_model is None:
        with _sentiment_lock:
            if _sentiment_model is None:
                _sentiment_model = SentimentAnalyzer()
    return _sentiment_model
