"""
bdai.brain.questions -- Model 2: what is the question ASKING?

"What's the average salary per department?" and "Mean salary by dept?"
are the same request in different words.  The question model's job is to
map any wording to one of a fixed set of INTENTS (average, total, trend,
correlation...).  Which columns and values the question is about are
found separately, by looking them up in the table.

The trick that makes a small model work: DELEXICALISATION
----------------------------------------------------------
Your columns could be called anything, and the model has never seen them.
So before the model reads a question, every mention of a column, a value
or a number is replaced by a placeholder that says what KIND of thing it
is:

    "average salary per department in Berlin"
 -> "average NUMCOL per CATCOL in VALUE"

Now "average NUMCOL per CATCOL" looks the same whether your table is about
employees, football players or rainfall, so a model trained on a few
thousand questions generalises to tables it has never seen.  (Real
assistants used this technique for years before large language models.)

Training data
-------------
`generate_questions` fills about 230 question templates with column names
from random made-up tables, adds filler words and typos, and then runs
the SAME delexicaliser the live app uses.  So the model learns from
exactly the kind of input it will see later, mistakes included.
"""

from __future__ import annotations

import difflib
import random
import re
import zlib
from dataclasses import dataclass, field

from . import columns as C
from .table import Column, Table

INTENTS = {
    "overview":        "Summarise the whole table",
    "count_rows":      "Count rows, optionally with a filter",
    "count_by":        "Count rows per group",
    "average":         "Average of a number, optionally per group",
    "total":           "Sum of a number, optionally per group",
    "highest":         "The largest value, and whose it is",
    "lowest":          "The smallest value, and whose it is",
    "rank":            "Top or bottom N rows by a number",
    "distribution":    "How a number is spread out (histogram)",
    "correlation":     "Whether two numbers move together",
    "trend":           "How something changes over time",
    "unique_values":   "The distinct values of a column",
    "missing":         "Missing or empty values",
    "outliers":        "Unusual values",
    "drivers":         "What predicts a column (trains a model)",
    "describe_column": "Everything about one column",
    "show_rows":       "Show the rows that match a filter",
}
INTENT_NAMES = list(INTENTS)

# Placeholders the model sees instead of names
PLACEHOLDER = {"numeric": "numcol", "group": "catcol", "time": "timecol", "label": "labelcol",
               "text": "textcol"}

# Words that point at a column by its MEANING when its name isn't used:
# "who earns the most?" -> the money column, "who is the oldest?" -> age.
TYPE_WORDS = {
    "money": {"earn", "earns", "earned", "earning", "paid", "pay", "pays", "cost", "costs", "costly",
              "expensive", "cheap", "cheaper", "cheapest", "spend", "spends", "spent", "pricey",
              "pricier", "priciest", "make", "makes", "money", "richest", "highest-paid", "sales", "revenue",
              "income", "turnover", "spending", "takings"},
    "age": {"old", "older", "oldest", "young", "younger", "youngest", "aged"},
    "score": {"rated", "scored", "scores", "best-rated", "rating", "performer", "performers"},
    "place": {"where"},
    "count": {"sold", "sells", "bought"},
}
WHO_WORDS = {"who", "whom", "whose"}
ENTITY_WORDS = {"row", "record", "entry", "item", "people", "person", "everyone", "everybody",
                "anyone", "line", "observation", "sample", "staff", "member", "worker", "employee",
                "customer", "client", "user", "student", "order", "product", "transaction", "patient",
                "player", "pupil", "learner", "colleague", "case", "booking", "purchase", "sale"}

_NUMBER_RE = re.compile(r"^\d+(\.\d+)?$")
_TOKEN_RE = re.compile(r"[a-z0-9]+(?:\.[0-9]+)?|[<>=]+")


def normalise(question: str) -> str:
    q = question.lower().strip()
    q = re.sub(r"(?<=\d),(?=\d{3}\b)", "", q)                      # 50,000 -> 50000
    q = re.sub(r"[$€£₹]\s*(?=\d)", "", q)                          # $500 -> 500
    q = re.sub(r"\b(\d+(?:\.\d+)?)\s*k\b", lambda m: str(int(float(m.group(1)) * 1000)), q)
    q = re.sub(r"\b(\d+(?:\.\d+)?)\s*(m|mn|million)\b", lambda m: str(int(float(m.group(1)) * 1_000_000)), q)
    q = q.replace("'s ", " ").replace("’s ", " ")
    return q


def tokenize(question: str) -> list[str]:
    return _TOKEN_RE.findall(normalise(question))


# ---------------------------------------------------------------------------
# Finding columns, values and numbers in a question
# ---------------------------------------------------------------------------

@dataclass
class Mention:
    start: int
    end: int                 # token span [start, end)
    kind: str                # column | value | number | entity | implicit | who
    column: Column | None = None
    value: object = None
    placeholder: str = ""

    def describe(self) -> dict:
        return {"kind": self.kind, "column": self.column.name if self.column else None,
                "value": self.value, "tokens": [self.start, self.end]}


@dataclass
class Parsed:
    question: str
    tokens: list
    mentions: list = field(default_factory=list)
    delex: list = field(default_factory=list)

    def columns(self, *kinds) -> list[Column]:
        out = []
        for m in self.mentions:
            if m.kind in ("column", "implicit") and m.column and (not kinds or m.column.kind in kinds):
                if m.column not in out:
                    out.append(m.column)
        return out

    def values(self) -> list[Mention]:
        return [m for m in self.mentions if m.kind == "value"]

    def numbers(self) -> list[Mention]:
        return [m for m in self.mentions if m.kind == "number"]

    def has(self, *words) -> bool:
        return any(w in self.tokens for w in words)


def _column_phrases(col: Column, entity: str) -> list[tuple[str, ...]]:
    toks = tuple(col.tokens)
    if not toks:
        return []
    phrases = {toks}
    joined = "".join(toks)
    if len(toks) > 1:
        phrases.add((joined,))
        content = tuple(t for t in toks if t not in ("id", "no", "num", "number", "of", "the", "is", "in", "usd", "eur", "pct", "m2", "yr"))
        if content and content != toks:
            phrases.add(content)
        head = toks[-1]
        if head not in ("id", "no", "num", "number", "at", "on", "usd", "name", "date", "m2", "pct", "code", "rate", "value") and len(head) > 2:
            phrases.add((head,))
        if toks[0] not in (entity, "is", "has", "num", "no") and len(toks[0]) > 3 and col.kind == "numeric":
            phrases.add((toks[0],))
        if toks[-1] in ("date", "name", "rate", "value", "code") and len(toks) == 2:
            phrases.add((toks[0], toks[1]))
    return [p for p in phrases if p]


def _value_phrases(col: Column, limit: int = 300):
    out = []
    for v in col.values[:limit]:
        toks = tuple(C.singular(t) for t in _TOKEN_RE.findall(v.lower()))
        if toks and not (len(toks) == 1 and (len(toks[0]) < 2 or _NUMBER_RE.match(toks[0]))):
            out.append((toks, v))
    return out


def find_mentions(question: str, table: Table) -> Parsed:
    """Locate columns, values, numbers and 'entity' words in a question."""
    tokens = tokenize(question)
    stems = [C.singular(t) for t in tokens]
    entity = table.entity
    taken = [False] * len(tokens)
    mentions: list[Mention] = []

    candidates = []                         # (phrase, priority, factory)
    for col in table.columns:
        for ph in _column_phrases(col, entity):
            if col.kind == "label" and ph == (entity,):
                continue
            candidates.append((ph, 2, ("column", col, None)))
        if col.kind in ("group", "label"):
            for ph, raw in _value_phrases(col):
                candidates.append((ph, 1, ("value", col, raw)))
    candidates.append(((entity,), 0, ("entity", None, entity)))
    for w in ENTITY_WORDS:
        candidates.append(((w,), 0, ("entity", None, w)))
    # longest phrase first, then column > value > entity
    candidates.sort(key=lambda c: (-len(c[0]), -c[1]))

    for phrase, _prio, (kind, col, value) in candidates:
        n = len(phrase)
        for i in range(len(stems) - n + 1):
            if any(taken[i:i + n]):
                continue
            if tuple(stems[i:i + n]) == phrase or (n == 1 and tokens[i] == phrase[0]):
                for k in range(i, i + n):
                    taken[k] = True
                mentions.append(Mention(i, i + n, kind, col, value))

    # fuzzy single-word column matches for typos ("salry" -> "salary")
    single = {}
    for col in table.columns:
        for ph in _column_phrases(col, entity):
            if len(ph) == 1 and len(ph[0]) >= 5:
                single.setdefault(ph[0], col)
    for i, s in enumerate(stems):
        if taken[i] or len(s) < 5 or s in TYPE_WORDS_ALL or _NUMBER_RE.match(s):
            continue
        match = difflib.get_close_matches(s, list(single), n=1, cutoff=0.84)
        if match:
            taken[i] = True
            mentions.append(Mention(i, i + 1, "column", single[match[0]], None))

    # numbers
    for i, t in enumerate(tokens):
        if not taken[i] and _NUMBER_RE.match(t):
            taken[i] = True
            mentions.append(Mention(i, i + 1, "number", None, float(t)))

    # meaning words ("earns", "oldest", "where") and "who"
    have = {m.column for m in mentions if m.column}
    for i, t in enumerate(tokens):
        if taken[i]:
            continue
        if t in WHO_WORDS:
            lab = table.label_column()
            if lab:
                mentions.append(Mention(i, i + 1, "who", lab, None))
            continue
        for typ, wordset in TYPE_WORDS.items():
            if t in wordset:
                cols = table.of_type(typ)
                if not cols and typ == "count":
                    continue
                if not cols and typ == "age":
                    cols = [c for c in table.of_kind("time") if c.type == "date" and {"birth", "dob", "born"} & set(c.tokens)]
                if cols and cols[0] not in have:
                    mentions.append(Mention(i, i + 1, "implicit", cols[0], t))
                    have.add(cols[0])
                break
    mentions.sort(key=lambda m: m.start)
    parsed = Parsed(question, tokens, mentions)
    parsed.delex = delexicalise(tokens, mentions, table)
    return parsed


TYPE_WORDS_ALL = set().union(*TYPE_WORDS.values())


def delexicalise(tokens, mentions, table) -> list[str]:
    out = []
    starts = {m.start: m for m in mentions if m.kind in ("column", "value", "number", "entity")}
    i = 0
    while i < len(tokens):
        m = starts.get(i)
        if m is None:
            out.append(C.singular(tokens[i]))
            i += 1
            continue
        if m.kind == "column":
            out.append(PLACEHOLDER[m.column.kind])
        elif m.kind == "value":
            out.append("value")
        elif m.kind == "entity":
            out.append("entity")
        else:
            v = m.value
            has_time = bool(table.of_kind("time"))
            out.append("yearnum" if has_time and float(v).is_integer() and 1900 <= v <= 2100 else "number")
        i = m.end
    return out


# ---------------------------------------------------------------------------
# Turning a delexicalised question into model input
# ---------------------------------------------------------------------------

N_HASH = 256


def question_features(delex: list[str], vocab: dict) -> dict[int, float]:
    """Sparse features: {index: value}.  Unigrams + bigrams (from the learned
    vocabulary) + hashed character trigrams of the ordinary words, which
    keep misspelt words ("avrage") close to the real ones."""
    feats = {}
    grams = list(delex) + [f"{a} {b}" for a, b in zip(["<s>"] + delex, delex + ["</s>"])]
    for g in grams:
        j = vocab.get(g)
        if j is not None:
            feats[j] = 1.0
    base = len(vocab)
    for w in delex:
        if w in ("numcol", "catcol", "timecol", "labelcol", "textcol", "value", "number", "yearnum", "entity"):
            continue
        p = f"<{w}>"
        for k in range(len(p) - 2):
            feats[base + zlib.crc32(p[k:k + 3].encode()) % N_HASH] = 0.5
    return feats


# ---------------------------------------------------------------------------
# Synthetic training questions
# ---------------------------------------------------------------------------
# Template mini-language:  (a|b|c) picks one,  [x] is optional,
# {num} {num2} {cat} {val} {date} {label} {entity} {entity1} {n} {x} {year}
# are filled from a random made-up table.

TEMPLATES = {
    "overview": [
        "(summarize|summarise|describe|explain|give me an overview of|tell me about|what is in|what's in) (this|the) (data|dataset|table|file|spreadsheet)",
        "what (is|does) (this|the) (data|dataset|table) (about|contain|show)",
        "(give me|show me|i want|i need) a [quick] summary",
        "what can you tell me about (this|the|my) (data|dataset|{entity})",
        "[give me an] overview",
        "what (kind of|type of|sort of) data is this",
        "help me understand (this|the|my) (data|dataset|table)",
        "what is (interesting|important) (here|in this data|about this table)",
        "(any|show me|give me) (insights|interesting findings|key facts|highlights)",
        "what (columns|fields) (are there|does it have|do we have)",
        "(walk me through|explain) (this|the) (table|spreadsheet|file)",
        "what stands out [in this data]",
    ],
    "count_rows": [
        "how many {entity} (are there|do we have|are in the (data|dataset|table|file)|in total|are listed)",
        "how many {entity} (are in|are from|in|from|have|work in|live in|belong to) {val}",
        "how many {entity} (have|with|where) {num} (over|above|more than|under|below|less than|greater than|at least) {x}",
        "(count|number of|total number of) [the] {entity}",
        "(count|number of) {entity} (in|from|with) {val}",
        "how many (rows|records|entries|lines) (are there|does it have|in the (table|file))",
        "what is the (number|count) of {entity} [in {val}]",
        "how many {val} {entity} (are there|do we have)",
        "how (big|large) is (the|this) (dataset|table|file)",
        "how many {entity} (were added|joined|signed up|were created|were recorded) in {year}",
        "count {entity} where {cat} is {val}",
        "how many {entity} (are|were) {val}",
        "how many {entity} (earn|have|cost|score) (more|less) than {x}",
        "how many {entity} (are|were) (over|under|above|below) {x}",
        "count the {val} (ones|entries|rows)",
    ],
    "count_by": [
        "how many {entity} (per|by|in each|for each|across|for every) {cat}",
        "(count|number of) {entity} (per|by|for each|in each) {cat}",
        "(breakdown|split|distribution) (of {entity}|) by {cat}",
        "which {cat} has the (most|highest number of|largest number of) {entity}",
        "which {cat} (has|have) the (fewest|least|smallest number of) {entity}",
        "(show|give me) (counts|the count|the counts|the numbers) (per|by|for each) {cat}",
        "how are {entity} (split|distributed|spread|divided) (across|between|among|by) {cat}",
        "how many {entity} does each {cat} have",
        "what is the most (common|frequent|popular) {cat}",
        "what is the (least common|rarest|least popular) {cat}",
        "{cat} (counts|breakdown|frequencies|frequency)",
        "where do most {entity} (come from|live|work|go)",
        "how often does each {cat} (appear|occur|show up)",
        "(group|break down) {entity} by {cat}",
        "(count|tally) by {cat}",
        "what share of {entity} (is|are) in each {cat}",
    ],
    "average": [
        "what is the (average|mean|typical) {num} [of (the|all) {entity}]",
        "(average|mean|avg) {num}",
        "(average|mean|avg) {num} (by|per|for each|across|in each) {cat}",
        "what is the (average|mean) {num} (in|for|of) {val}",
        "which {cat} has the (highest|best|biggest) (average|mean) {num}",
        "which {cat} has the (lowest|worst|smallest) (average|mean) {num}",
        "on average, (how much|what) {num} (do|does) {entity} have",
        "compare [the] [average] {num} (between|across|by|among) {cat}",
        "how does {num} (compare|differ|vary) (across|between|by|among) {cat}",
        "what is the typical {num} (for|of) {val} {entity}",
        "how much do {entity} (earn|make|get paid|spend|pay) on average",
        "what do {entity} (usually|typically|normally) (pay|spend|earn|cost)",
        "how old are {entity} on average",
        "what is the average age [of {entity}]",
        "mean of [the] {num}",
        "(what is|show) the {num} per {cat} on average",
        "is {num} higher in {val} than (elsewhere|in other {cat})",
        "(average|mean) {num} (in|for) {year}",
    ],
    "total": [
        "what is the (total|sum of [the]|overall|combined) {num}",
        "(total|sum|sum of) {num}",
        "(total|sum of|sum) {num} (per|by|for each|in each|across) {cat}",
        "how much {num} (did we|do we|was|were) (make|made|have|generate|generated|earn|sell) [in total]",
        "which {cat} (has|had|made|brought in|generated|earned) the (most|highest total|biggest total) {num}",
        "which {cat} (has|had) the (lowest total|least|smallest total) {num}",
        "how much {num} (came from|was from|is in|was in|did) {val} [make|have]",
        "add up [all] [the] {num}",
        "what is the combined {num} (of|for|in) {val}",
        "(total|sum of) {num} in {year}",
        "how much (did|do) {entity} (spend|pay|earn|cost) in total",
        "what is the grand total of {num}",
        "how much {num} in total",
        "(total|sum) up {num} by {cat}",
        "what is {val} total {num}",
    ],
    "highest": [
        "what is the (highest|largest|biggest|maximum|max|top|greatest) {num}",
        "(who|which {label}) (has|had|got) the (highest|most|largest|biggest|max|top) {num}",
        "which {entity1} has the (highest|biggest|largest|most|top) {num}",
        "who (earns|makes|gets paid|is paid) the most",
        "who is the oldest [{entity1}]",
        "what is the (most expensive|priciest) {entity1}",
        "which {entity1} (sold|has|had) the most {num}",
        "(max|maximum|highest) {num}",
        "what is the (highest|best|biggest) {num} in {val}",
        "(find|show|give me) the {entity1} with the (highest|maximum|biggest|largest) {num}",
        "what is the (peak|record|top) {num}",
        "who scored (highest|the highest|the most|best)",
        "which {entity1} (costs|costed) the most",
        "what is the (most expensive|priciest|most costly) {cat}",
        "which {cat} is the (most expensive|priciest|oldest|best rated|highest rated)",
        "who is the (best rated|top rated|best performer|top performer)",
        "who has the most {num}",
        "(which|what) is the (largest|biggest) {num} [value]",
    ],
    "lowest": [
        "what is the (lowest|smallest|minimum|min|least) {num}",
        "(who|which {label}) (has|had|got) the (lowest|least|smallest|min|fewest) {num}",
        "which {entity1} has the (lowest|smallest|least|fewest) {num}",
        "who (earns|makes|gets paid|is paid) the least",
        "who is the youngest [{entity1}]",
        "what is the (cheapest|least expensive) {entity1}",
        "which {entity1} (sold|has|had) the (least|fewest) {num}",
        "(min|minimum|lowest) {num}",
        "what is the (lowest|worst|smallest) {num} in {val}",
        "(find|show|give me) the {entity1} with the (lowest|minimum|smallest) {num}",
        "who scored (lowest|the lowest|the least|worst)",
        "which {entity1} costs the least",
        "what is the (cheapest|least expensive|least costly) {cat}",
        "which {cat} is the (cheapest|least expensive|youngest|worst rated|lowest rated)",
        "who is the (worst rated|lowest rated|worst performer)",
        "who has the (least|fewest) {num}",
        "(which|what) is the smallest {num} [value]",
        "what is the bottom {num}",
    ],
    "rank": [
        "(show|list|give me) [the] top {n} {entity} by {num}",
        "top {n} {entity} (by|for|in terms of) {num}",
        "(who are|which are|what are) the top {n} {entity} [by {num}]",
        "(rank|sort|order) [the] {entity} by {num}",
        "(show|list|give me) the bottom {n} {entity} by {num}",
        "the {n} (highest|best|biggest|most expensive|largest) {entity}",
        "the {n} (lowest|worst|cheapest|smallest) {entity}",
        "top {n} {num}",
        "(sort|order) by {num} (descending|ascending|from high to low|from low to high|from highest to lowest)",
        "(leaderboard|ranking|league table) (of|by|for) {num}",
        "who are the {n} (highest paid|best rated|oldest|youngest|top) {entity}",
        "which {n} {entity} have the (most|highest|biggest) {num}",
        "{n} (largest|smallest|highest|lowest) {num}",
        "(list|show) {entity} (sorted|ordered|ranked) by {num}",
        "(top|bottom) {n} by {num}",
        "best {n} {entity}",
    ],
    "distribution": [
        "(show|plot|draw|make) [me] (the|a) (distribution|histogram|spread) (of|for) {num}",
        "how is {num} (distributed|spread|spread out)",
        "what does the distribution of {num} look like",
        "(histogram|distribution) (of|for) {num}",
        "(what is|show) the range of {num}",
        "how (spread out|varied|variable) (is|are) [the] {num}",
        "(show|what are) [the] {num} (ranges|buckets|bands)",
        "how do {num} values vary",
        "is {num} skewed",
        "what is the spread of {num}",
        "how many {entity} fall in each {num} range",
        "(chart|graph) of {num} values",
        "what are typical {num} ranges",
    ],
    "correlation": [
        "is {num} (related|correlated|linked|connected) (to|with) {num2}",
        "(what is|show) the (relationship|correlation|connection|link) between {num} and {num2}",
        "does {num} (affect|influence|depend on|go up with|increase with|rise with) {num2}",
        "do {entity} with (more|higher) {num} have (more|higher|lower) {num2}",
        "(plot|scatter|chart) {num} (against|vs|versus) {num2}",
        "{num} (vs|versus) {num2}",
        "how does {num} relate to {num2}",
        "which (columns|variables|numbers|fields) are (correlated|related)",
        "what correlates (most )?with {num}",
        "is there a (link|correlation|relationship|connection) between {num} and {num2}",
        "(strongest|biggest) (correlation|relationship)",
        "when {num} goes up, does {num2} go up",
        "(correlation|correlations) [matrix]",
    ],
    "trend": [
        "how (has|did|does) {num} (change|grow|evolve|develop|move) over time",
        "(show|plot|chart) [the] {num} (trend|over time|by month|per month|by year|per year|monthly|yearly)",
        "(trend|trends) (of|in|for) {num}",
        "(monthly|yearly|weekly|daily|annual) {num}",
        "{num} (by|per|over) {date}",
        "is {num} (going up|going down|increasing|decreasing|growing|rising|falling|declining)",
        "how many {entity} (per month|per year|over time|each month|each year|by month|by year)",
        "what happened to {num} (in|during|since|after) {year}",
        "(plot|show) {num} (over|by|against) {date}",
        "(has|did) {num} (improved|grown|dropped|increased) over time",
        "(growth|change) (of|in) {num} over (time|the years|the months)",
        "when (was|were) {num} (highest|at its peak|lowest|at its best)",
        "{num} over time",
        "(time series|timeline) of {num}",
    ],
    "unique_values": [
        "what (are the|kinds of|types of) {cat} (are there|exist|do we have)",
        "(list|show) [all] [the] (unique|distinct|different|possible) {cat}",
        "which {cat} (are there|exist|are in the data|appear)",
        "what {cat} (values|options|categories) (are there|exist)",
        "how many (different|unique|distinct) {cat} (are there|exist|do we have)",
        "(list|show me|name) [all] [the] {cat}",
        "what are the possible values of {cat}",
        "(distinct|unique) {cat} [values]",
        "what {cat} do we have",
        "which {cat} are (covered|included|represented)",
    ],
    "missing": [
        "(are there|do we have|any|is there) (missing|empty|blank|null) (values|cells|data|entries) [in {num}]",
        "which (columns|fields) have (missing|empty|blank|null) (values|data|cells)",
        "how many (values|cells|entries) are missing [in {cat}]",
        "(is|is there) (any|anything) missing",
        "how (complete|clean) is (the|this|my) data",
        "(check|find|look) for (missing|null|empty|blank) values",
        "data quality [check|report]",
        "what data is missing",
        "are there any gaps in (the|this) data",
        "how many blanks (are there|in {num})",
        "(where|which rows) (are|have) (missing|empty) values",
    ],
    "outliers": [
        "(are there|any|find|show) (outliers|anomalies|unusual values|extreme values) [in {num}]",
        "which {entity} (are|look|seem) (unusual|abnormal|strange|suspicious|odd)",
        "(find|detect|spot) (anomalies|outliers|weird values|unusual {num})",
        "is anything (unusual|odd|weird|off) (about|in) {num}",
        "(any|are there) (extreme|abnormal) {num} values",
        "which {num} values are (unusual|outliers|too high|too low|suspicious)",
        "(show|list) [the] (outliers|anomalies)",
        "does {num} have (outliers|anomalies)",
        "(spot|find) (errors|mistakes) in {num}",
    ],
    "drivers": [
        "what (affects|drives|influences|determines|predicts|impacts) {num}",
        "(predict|forecast|model) {num}",
        "what (factors|columns|features|variables) (affect|influence|matter for|explain|drive) {num}",
        "why do some {entity} have (higher|more|lower|less) {num}",
        "(can you|could you) predict {num} [from the other columns]",
        "which (features|columns|variables) (matter|are important) [most] (for|to) {num}",
        "what makes {num} (go up|higher|increase|high|bigger)",
        "(build|train|make) a model (for|to predict|that predicts) {num}",
        "what explains {num}",
        "(predict|classify) {cat}",
        "what (determines|predicts|drives) {cat}",
        "what (affects|influences) whether {entity} (are|were|get) {val}",
        "how can we (increase|improve|raise) {num}",
        "what is the biggest (factor|driver) (of|behind|for) {num}",
    ],
    "describe_column": [
        "(tell me about|describe|explain|summarize|summarise) [the] {num} [column]",
        "what (is|does) [the] {num} [column] (mean|contain|look like|hold)",
        "(stats|statistics|summary|details|numbers) (for|of|on|about) {num}",
        "(give me|show) [the] {num} (stats|statistics|summary|details)",
        "what is in the {cat} column",
        "(describe|explain|tell me about) [the] {cat} [column]",
        "{num} (statistics|stats|summary)",
        "what can you tell me about [the] {num}",
        "what kind of (column|data) is {cat}",
        "(info|information) (on|about) {num}",
        "what does {date} contain",
        "(tell me about|describe) [the] {date} [column]",
    ],
    "show_rows": [
        "(show|list|display|give me) [all] [the] {entity} (in|from|with|for) {val}",
        "(show|list) [the] {entity} (where|with|whose) {num} is (over|above|more than|under|below|less than|at least) {x}",
        "(show|list|find) {entity} (with|having) {num} (over|above|below|under|greater than|less than) {x}",
        "which {entity} (are in|are from|work in|live in|belong to|are) {val}",
        "(show|display|list) (rows|records|entries) (where|with) {cat} (is|=|equals) {val}",
        "(filter|find|get) [the] {entity} (in|from|with) {val}",
        "(show|give me|display) [the] (first|some|a few|example) (rows|records|entries|{entity})",
        "(show|preview|display) (the|this|my) (data|table)",
        "who (is|are|works|work) in {val}",
        "(find|show) {entity} (who|that) (are|were) {val}",
        "(list|show) {entity} (from|in|since) {year}",
        "(show|list) [me] [the] {val} {entity}",
        "(show|list) {entity} (earning|costing|scoring) (over|above|under|below) {x}",
    ],
}

FILLERS_BEFORE = ["", "", "", "", "please ", "can you ", "could you tell me ", "i want to know ",
                  "hey, ", "quick question: ", "tell me ", "i'd like to see ", "show me "]
FILLERS_AFTER = ["", "", "", "?", "?", " please", " for me", " in this data", " here"]

_ALT = re.compile(r"\(([^()]*)\)")
_OPT = re.compile(r"\[([^\[\]]*)\]")


def expand(template: str, rng: random.Random) -> str:
    """'(a|b) [c]' -> 'b c' or 'a'."""
    s = template
    while True:
        new = _OPT.sub(lambda m: m.group(1) if rng.random() < 0.5 else "", s)
        new = _ALT.sub(lambda m: rng.choice(m.group(1).split("|")), new)
        if new == s:
            return re.sub(r"\s+", " ", s).strip()
        s = new


def _typo(word: str, rng) -> str:
    if len(word) < 5:
        return word
    i = rng.randrange(1, len(word) - 1)
    op = rng.randrange(3)
    if op == 0:
        return word[:i] + word[i + 1:]
    if op == 1:
        return word[:i] + word[i + 1] + word[i] + word[i + 2:]
    return word[:i] + word[i] + word[i:]


def random_table(rng: random.Random) -> Table:
    """A small made-up table with the column types questions need."""
    from .columns import GENERATORS, HEADERS
    spec = [("id", 1), ("name", rng.random() < 0.6), ("money", 1), ("count", rng.random() < 0.6),
            ("score", rng.random() < 0.5), ("age", rng.random() < 0.4), ("measure", rng.random() < 0.4),
            ("percent", rng.random() < 0.3), ("category", 1), ("place", rng.random() < 0.6),
            ("boolean", rng.random() < 0.4), ("date", rng.random() < 0.7), ("text", rng.random() < 0.2)]
    header, types, cols = [], [], []
    for typ, keep in spec:
        if not keep:
            continue
        for _ in range(2 if typ in ("money", "category", "count") and rng.random() < 0.3 else 1):
            name = rng.choice(HEADERS[typ])
            if name in header:
                continue
            header.append(name)
            types.append(typ)
            cols.append(GENERATORS[typ](rng, 24))
    rows = [list(r) for r in zip(*cols)]
    t = Table(header, rows, rng.choice(["data.csv", "sales.csv", "employees.csv", "orders.csv",
                                        "customers.csv", "students.csv", "products.csv", "export.csv"]))
    for col, typ in zip(t.columns, types):
        col.type = typ
    return t.finish()


def _fill(template: str, table: Table, rng: random.Random) -> str | None:
    nums = [c for c in table.of_kind("numeric")]
    cats = [c for c in table.of_kind("group") if c.values]
    times = table.of_kind("time")
    labels = table.of_kind("label")
    needs = re.findall(r"\{(\w+)\}", template)
    if ("num" in needs and not nums) or ("num2" in needs and len(nums) < 2) or \
       (("cat" in needs or "val" in needs) and not cats) or ("date" in needs and not times):
        return None
    num = rng.choice(nums) if nums else None
    num2 = rng.choice([c for c in nums if c is not num]) if len(nums) > 1 else None
    cat = rng.choice(cats) if cats else None
    if "val" in needs and "cat" not in needs and cats:
        cat = rng.choice(cats)

    def say(col):
        p = col.phrase
        r = rng.random()
        if r < 0.15:
            return col.name
        if r < 0.25 and not p.endswith("s"):
            return p + "s"
        if r < 0.32 and len(col.tokens) > 1:
            return col.tokens[-1]
        return p

    entity = table.entities if rng.random() < 0.8 else rng.choice(["rows", "records", "people", "entries"])
    fills = {
        "num": say(num) if num else "", "num2": say(num2) if num2 else "",
        "cat": say(cat) if cat else "", "val": rng.choice(cat.values[:8]) if cat else "",
        "date": say(times[0]) if times else "", "label": say(labels[0]) if labels else table.entity,
        "entity": entity, "entity1": table.entity, "n": str(rng.choice([3, 5, 5, 10, 20])),
        "x": str(rng.choice([10, 50, 100, 500, 1000, 2500, 40000, 75000, 3, 4.5])),
        "year": str(rng.randint(2015, 2024)),
    }
    return re.sub(r"\{(\w+)\}", lambda m: fills[m.group(1)], template)


def generate_questions(n_per_intent: int, seed: int = 0, n_tables: int = 120):
    """Return [(question, delex_tokens, intent)]."""
    rng = random.Random(seed)
    tables = [random_table(rng) for _ in range(n_tables)]
    out = []
    for intent, templates in TEMPLATES.items():
        made = 0
        tries = 0
        while made < n_per_intent and tries < n_per_intent * 20:
            tries += 1
            table = rng.choice(tables)
            text = _fill(expand(rng.choice(templates), rng), table, rng)
            if text is None:
                continue
            text = rng.choice(FILLERS_BEFORE) + text + rng.choice(FILLERS_AFTER)
            if rng.random() < 0.15:
                ws = text.split()
                k = rng.randrange(len(ws))
                ws[k] = _typo(ws[k], rng)
                text = " ".join(ws)
            if rng.random() < 0.3:
                text = text[:1].upper() + text[1:]
            parsed = find_mentions(text, table)
            out.append((text, parsed.delex, intent))
            made += 1
    rng.shuffle(out)
    return out
