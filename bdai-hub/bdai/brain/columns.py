"""
bdai.brain.columns -- Model 1: what does each column MEAN?

Data Explorer can tell "numbers" from "text".  A person looking at a table
sees much more: this column is money, that one is a date, this is a
person's name, that is a yes/no flag.  Knowing the MEANING is what lets the
Data Brain answer "who earns the most?" (it needs the money column AND the
name column) or "how did sales change over time?" (it needs the date).

How the model sees a column
---------------------------
A neural network needs a fixed-length list of numbers, so every column is
turned into a FEATURE VECTOR (`column_features`):

  * ~40 value statistics: how many values parse as numbers, look like
    dates, contain "@", "%" or a currency sign, how long they are, how many
    are unique, whether they fall between 0 and 1, 1900 and 2100...
  * the header's words ("annual_salary" -> "annual", "salary"), as a bag of
    words over the vocabulary seen in training,
  * hashed character trigrams of the header, so a header word it never saw
    ("remuneration") still lights up similar inputs to related words.

Where the training data comes from
----------------------------------
There is no big public dataset of labelled columns that fits in a repo, so
`generate_columns` WRITES one: thousands of realistic columns (with messy
formats, missing values and, 1 time in 6, a useless header like "col_7"
so the model must learn from the values alone).  This is called SYNTHETIC
DATA, and it is how many real systems bootstrap a model before real
labelled data exists.  The catch, which train.py measures honestly: the
model can only be as realistic as the generator.
"""

from __future__ import annotations

import datetime as dt
import math
import random
import re
import zlib

from . import words as W

# ---------------------------------------------------------------------------
# The meanings the model can recognise
# ---------------------------------------------------------------------------
# kind = how the answer engine may use the column:
#   numeric  -> average, total, max, min, histogram, correlation
#   time     -> trends over time
#   group    -> group by, count per value, filter by value
#   label    -> names a row ("who"), never averaged
#   text     -> free text, only counted

TYPES = {
    "id":       {"label": "ID",           "kind": "label",   "about": "A unique code for each row. Not a number to add up."},
    "name":     {"label": "Person name",  "kind": "label",   "about": "Who the row is about. Used to answer 'who…?' questions."},
    "email":    {"label": "Email",        "kind": "label",   "about": "An email address."},
    "phone":    {"label": "Phone number", "kind": "label",   "about": "A phone number. Digits, but not a quantity."},
    "url":      {"label": "Web address",  "kind": "label",   "about": "A link to a web page."},
    "place":    {"label": "Place",        "kind": "group",   "about": "A city, country or region. Good for 'where…?' and per-place totals."},
    "category": {"label": "Category",     "kind": "group",   "about": "A small set of repeating labels. Good for grouping and counting."},
    "boolean":  {"label": "Yes / no",     "kind": "group",   "about": "A two-valued flag."},
    "date":     {"label": "Date",         "kind": "time",    "about": "A calendar date. Enables trends over time."},
    "year":     {"label": "Year",         "kind": "time",    "about": "A calendar year."},
    "money":    {"label": "Money",        "kind": "numeric", "about": "An amount of money. Totals and averages make sense."},
    "percent":  {"label": "Percentage",   "kind": "numeric", "about": "A share or rate. Average it; adding it up rarely makes sense."},
    "age":      {"label": "Age",          "kind": "numeric", "about": "An age in years."},
    "count":    {"label": "Count",        "kind": "numeric", "about": "A whole-number quantity, like units or visits."},
    "score":    {"label": "Score / rating", "kind": "numeric", "about": "A rating or mark on a fixed scale."},
    "measure":  {"label": "Measurement",  "kind": "numeric", "about": "A continuous measurement, like a length, weight or temperature."},
    "text":     {"label": "Free text",    "kind": "text",    "about": "Sentences people wrote, like comments or reviews."},
}
TYPE_NAMES = list(TYPES)
NUMERIC_TYPES = {t for t, v in TYPES.items() if v["kind"] == "numeric"}

MISSING = {"", "na", "n/a", "nan", "null", "none", "?", "-", "--"}
FEATURE_VERSION = 3          # bump when column_features changes; the model must be retrained

# ---------------------------------------------------------------------------
# Parsing helpers (shared with the answer engine)
# ---------------------------------------------------------------------------

_CURRENCY = "$€£¥₹"
_NUM_RE = re.compile(r"^[+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d+)?$")
_THOUSANDS_RE = re.compile(r"^[+-]?\d{1,3}(,\d{3})+(\.\d+)?$")


def is_missing(value: str) -> bool:
    return value.strip().lower() in MISSING


def parse_number(value: str):
    """'$1,234.50' -> 1234.5, '45%' -> 45.0, '(12)' -> -12.0, 'abc' -> None."""
    s = value.strip()
    if not s:
        return None
    neg = s.startswith("(") and s.endswith(")")
    if neg:
        s = s[1:-1].strip()
    s = s.strip(_CURRENCY).strip()
    for code in ("USD", "EUR", "GBP", "INR", "JPY"):
        if s.upper().endswith(code):
            s = s[:-3].strip()
        elif s.upper().startswith(code):
            s = s[3:].strip()
    if s.startswith("-") and s[1:2] in _CURRENCY:
        s = "-" + s[2:]
    if s.endswith("%"):
        s = s[:-1].strip()
    if _THOUSANDS_RE.match(s):
        s = s.replace(",", "")
    if not _NUM_RE.match(s):
        return None
    v = float(s)
    if not math.isfinite(v):
        return None
    return -v if neg else v


DATE_FORMATS = ["%Y-%m-%d", "%Y/%m/%d", "%d/%m/%Y", "%m/%d/%Y", "%d-%m-%Y", "%d.%m.%Y",
                "%d %b %Y", "%d %B %Y", "%b %d, %Y", "%B %d, %Y", "%b %d %Y", "%Y-%m",
                "%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%m/%d/%y",
                "%d/%m/%y", "%b %Y", "%B %Y"]
_DATE_HINT = re.compile(r"\d{1,4}[-/.]\d{1,2}([-/.]\d{1,4})?|[A-Za-z]{3,9}\.? \d{1,2},? \d{4}|"
                        r"\d{1,2} [A-Za-z]{3,9}\.? \d{4}|[A-Za-z]{3,9} \d{4}")


def detect_date_format(values: list[str]):
    """The format that parses the most values (so 03/04 is read consistently)."""
    sample = [v.strip() for v in values if v.strip()][:60]
    if not sample or sum(1 for v in sample if _DATE_HINT.search(v)) < 0.6 * len(sample):
        return None
    best, best_hits = None, 0
    for fmt in DATE_FORMATS:
        hits = 0
        for v in sample:
            try:
                dt.datetime.strptime(v, fmt)
                hits += 1
            except ValueError:
                pass
        if hits > best_hits:
            best, best_hits = fmt, hits
    return best if best_hits >= max(1, 0.6 * len(sample)) else None


def parse_date(value: str, fmt: str):
    try:
        return dt.datetime.strptime(value.strip(), fmt)
    except ValueError:
        return None


# ---------------------------------------------------------------------------
# Header words
# ---------------------------------------------------------------------------

_CAMEL = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")


_NOT_PLURAL = {"does", "has", "was", "is", "this", "yes", "less", "its", "as", "us", "across",
               "always", "series", "species", "plus", "analysis", "gps", "bus", "status", "bonus",
               "whereas", "news", "physics", "mathematics", "sales"}


def singular(word: str) -> str:
    if word in _NOT_PLURAL:
        return word
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 3 and word.endswith("s") and not word.endswith(("ss", "us", "is")):
        return word[:-1]
    return word


def header_tokens(header: str) -> list[str]:
    """'annualSalary_USD' -> ['annual', 'salary', 'usd']."""
    spaced = _CAMEL.sub(" ", header or "")
    return [singular(t) for t in re.findall(r"[a-z]+", spaced.lower())]


def _trigram_buckets(tokens, n_buckets):
    out = [0.0] * n_buckets
    grams = []
    for t in tokens:
        padded = f"<{t}>"
        grams += [padded[i:i + 3] for i in range(len(padded) - 2)]
    for g in grams:
        out[zlib.crc32(g.encode()) % n_buckets] = 1.0
    return out


# ---------------------------------------------------------------------------
# Feature extraction
# ---------------------------------------------------------------------------

_EMAIL_RE = re.compile(r"^[\w.+-]+@[\w-]+(\.[\w-]+)+$")
_URL_RE = re.compile(r"^(https?://|www\.)\S+$|^\S+\.(com|org|net|io|edu|gov|co)(/\S*)?$", re.I)
_PHONE_RE = re.compile(r"^\+?[\d\s().-]{7,20}$")
_CODE_RE = re.compile(r"^[A-Za-z]{1,5}[-_]?\d{2,}$|^[A-Fa-f0-9]{6,}$|^\d+[-_][A-Za-z0-9]+$")
_NAME_RE = re.compile(r"^[A-Z][a-z'-]+( [A-Z]\.?)?( [A-Z][a-z'-]+){1,2}$|^[A-Z][a-z'-]+, [A-Z][a-z'-]+$")
_BOOL_WORDS = {"yes", "no", "y", "n", "true", "false", "t", "f"}
_KNOWN_FIRST = {n.lower() for n in W.KNOWN_FIRST_NAMES}
_KNOWN_LAST = {n.lower() for n in W.LAST_NAMES}
_KNOWN_PLACES = {p.lower() for p in W.KNOWN_PLACES}

VALUE_FEATURES = [
    "numeric", "integer", "currency_sign", "percent_sign", "thousands_sep", "two_decimals",
    "in_0_1", "in_0_10", "in_0_100", "in_0_120_int", "year_like", "negative", "magnitude",
    "spread", "sequential", "int_small_unique", "date", "email", "url", "phone", "code",
    "person_shape", "first_name", "last_name", "known_place", "bool_word", "zero_one",
    "unique_ratio", "few_unique", "avg_len", "len_spread", "avg_words", "capitalised",
    "alpha_only", "digit_share", "has_space", "punctuation", "long_text", "missing",
    "empty_header",
]


def column_features(header: str, values: list[str], vocab: dict, n_buckets: int) -> list[float]:
    """Turn one column (header + raw string values) into the model's input vector."""
    raw = [str(v) for v in values]
    present = [v.strip() for v in raw if not is_missing(v)][:300]
    n = len(present) or 1
    nums = [parse_number(v) for v in present]
    numbers = [x for x in nums if x is not None]
    k = len(numbers) or 1
    frac = lambda cond: sum(1 for v in present if cond(v)) / n  # noqa: E731
    nfrac = lambda cond: sum(1 for x in numbers if cond(x)) / k  # noqa: E731
    is_int = [x for x in numbers if float(x).is_integer()]
    uniq = len(set(present))
    lengths = [len(v) for v in present] or [0]
    mean_len = sum(lengths) / len(lengths)
    len_sd = math.sqrt(sum((x - mean_len) ** 2 for x in lengths) / len(lengths))
    date_fmt = detect_date_format(present)
    date_share = (sum(1 for v in present[:60] if parse_date(v, date_fmt)) / min(n, 60)) if date_fmt else 0.0
    sequential = 0.0
    if len(numbers) >= 3:
        diffs = [b - a for a, b in zip(numbers, numbers[1:])]
        sequential = sum(1 for d in diffs if d == 1) / len(diffs)
    mx = max((abs(x) for x in numbers), default=0.0)
    rng = (max(numbers) - min(numbers)) if numbers else 0.0

    def first_tok(v):
        return v.split()[0].strip(",").lower() if v.split() else ""

    def last_tok(v):
        return v.replace(",", " ").split()[-1].lower() if v.split() else ""

    numeric = len(numbers) / n
    f = {
        "numeric": numeric,
        "integer": len(is_int) / k if numbers else 0.0,
        "currency_sign": frac(lambda v: any(c in v for c in _CURRENCY) or v[-3:].upper() in ("USD", "EUR", "GBP", "INR")),
        "percent_sign": frac(lambda v: v.endswith("%")),
        "thousands_sep": frac(lambda v: bool(_THOUSANDS_RE.match(v.strip(_CURRENCY + " -")))),
        "two_decimals": frac(lambda v: bool(re.search(r"\.\d\d$", v))),
        "in_0_1": nfrac(lambda x: 0 <= x <= 1) * numeric,
        "in_0_10": nfrac(lambda x: 0 <= x <= 10) * numeric,
        "in_0_100": nfrac(lambda x: 0 <= x <= 100) * numeric,
        "in_0_120_int": nfrac(lambda x: 0 <= x <= 120 and float(x).is_integer()) * numeric,
        "year_like": nfrac(lambda x: 1900 <= x <= 2100 and float(x).is_integer()) * numeric,
        "negative": nfrac(lambda x: x < 0) * numeric,
        "magnitude": min(math.log10(mx + 1) / 7, 1.0),
        "spread": min(math.log10(rng + 1) / 7, 1.0),
        "sequential": sequential,
        "int_small_unique": 1.0 if numbers and len(is_int) == len(numbers) and len(set(numbers)) <= 11 else 0.0,
        "date": date_share,
        "email": frac(lambda v: bool(_EMAIL_RE.match(v))),
        "url": frac(lambda v: bool(_URL_RE.match(v))),
        "phone": frac(lambda v: bool(_PHONE_RE.match(v)) and 7 <= sum(c.isdigit() for c in v) <= 15
                      and not _NUM_RE.match(v)),
        "code": frac(lambda v: bool(_CODE_RE.match(v))),
        "person_shape": frac(lambda v: bool(_NAME_RE.match(v))),
        "first_name": frac(lambda v: first_tok(v) in _KNOWN_FIRST),
        "last_name": frac(lambda v: last_tok(v) in _KNOWN_LAST),
        "known_place": frac(lambda v: v.lower() in _KNOWN_PLACES or v.split(",")[0].strip().lower() in _KNOWN_PLACES),
        "bool_word": frac(lambda v: v.lower() in _BOOL_WORDS),
        "zero_one": nfrac(lambda x: x in (0.0, 1.0)) * numeric,
        "unique_ratio": uniq / n,
        "few_unique": 1.0 if uniq <= 12 else (0.5 if uniq <= 30 else 0.0),
        "avg_len": min(mean_len / 40, 1.0),
        "len_spread": min(len_sd / 15, 1.0),
        "avg_words": min(sum(len(v.split()) for v in present) / n / 8, 1.0),
        "capitalised": frac(lambda v: v[:1].isupper()),
        "alpha_only": frac(lambda v: v.replace(" ", "").replace("-", "").isalpha()),
        "digit_share": sum(sum(c.isdigit() for c in v) / max(len(v), 1) for v in present) / n,
        "has_space": frac(lambda v: " " in v),
        "punctuation": frac(lambda v: bool(re.search(r"[!?]|[a-z][.,;] [a-z]", v))),
        "long_text": frac(lambda v: len(v.split()) >= 4),
        "missing": (len(raw) - len(present)) / max(len(raw), 1),
        "empty_header": 1.0 if not [t for t in header_tokens(header) if t not in ("col", "column", "field", "var", "unnamed", "x")] else 0.0,
    }
    vec = [f[name] for name in VALUE_FEATURES]
    tokens = header_tokens(header)
    bag = [0.0] * len(vocab)
    for t in tokens:
        j = vocab.get(t)
        if j is not None:
            bag[j] = 1.0
    return vec + bag + _trigram_buckets(tokens, n_buckets)


# ---------------------------------------------------------------------------
# The synthetic training data generator
# ---------------------------------------------------------------------------

HEADERS = {
    "id": ["id", "ID", "employee_id", "order_id", "customer_id", "user id", "OrderID", "record_no",
           "ticket", "invoice_number", "sku", "product_code", "account_no", "student_id", "ref",
           "transaction id", "booking_ref", "case_number", "uid", "serial"],
    "name": ["name", "full_name", "Name", "employee", "customer", "customer_name", "student",
             "author", "manager", "contact", "first_name", "last_name", "patient", "player",
             "owner", "assignee", "salesperson", "teacher", "applicant", "member"],
    "email": ["email", "Email", "e-mail", "email_address", "contact_email", "work email", "mail"],
    "phone": ["phone", "Phone", "phone_number", "mobile", "tel", "telephone", "contact_no", "cell"],
    "url": ["url", "website", "link", "homepage", "web", "profile_url", "page"],
    "place": ["city", "City", "country", "region", "location", "office", "state", "branch",
              "hometown", "destination", "origin", "store_location", "market", "territory",
              "warehouse", "site", "area", "capital"],
    "category": ["category", "department", "type", "status", "product", "segment", "level",
                 "plan", "team", "genre", "priority", "class", "species", "grade", "channel",
                 "payment_method", "tier", "group", "colour", "size", "brand", "role", "shift",
                 "subject", "mode", "gender", "label", "kind"],
    "boolean": ["active", "is_active", "churned", "paid", "member", "remote", "verified",
                "subscribed", "returned", "has_discount", "is_fraud", "passed", "approved",
                "smoker", "married", "in_stock", "flag", "vip"],
    "date": ["date", "Date", "order_date", "created_at", "hire_date", "signup date", "dob",
             "birth_date", "start_date", "end_date", "timestamp", "joined", "date_of_purchase",
             "shipped_on", "visit_date", "due", "updated", "month", "day", "closed_at"],
    "year": ["year", "Year", "yr", "model_year", "year_built", "fiscal_year", "release_year",
             "graduation_year", "season", "vintage"],
    "money": ["price", "Price", "salary", "revenue", "amount", "cost", "total", "sales",
              "income", "profit", "budget", "fee", "unit_price", "balance", "spend", "payment",
              "wage", "rent", "value_usd", "expenses", "tax", "discount_amount", "net_pay",
              "bonus", "gross", "earnings", "fare", "deposit"],
    "percent": ["percent", "rate", "discount", "growth", "share", "margin", "conversion_rate",
                "pct", "completion", "humidity", "tax_rate", "interest_rate", "win_rate",
                "attendance", "accuracy", "churn_rate", "progress", "utilisation"],
    "age": ["age", "Age", "age_years", "customer_age", "patient_age", "years_old"],
    "count": ["quantity", "qty", "units", "count", "visits", "clicks", "orders", "items",
              "views", "downloads", "employees", "students", "rooms", "children", "stock",
              "num_purchases", "likes", "attempts", "tickets", "seats", "pages", "goals",
              "followers", "calls"],
    "score": ["rating", "score", "stars", "satisfaction", "grade_points", "review_score",
              "nps", "exam_score", "marks", "points", "feedback", "test_score", "quality",
              "gpa", "performance"],
    "measure": ["height", "weight", "temperature", "distance", "length", "width", "speed",
                "duration", "petal_length", "sepal_width", "bmi", "area_m2", "size_m2",
                "volume", "depth", "pressure", "voltage", "latitude", "longitude", "km",
                "elevation", "rainfall", "wind_speed", "time_minutes", "hours"],
    "text": ["comment", "comments", "review", "notes", "description", "feedback_text",
             "message", "summary", "remarks", "bio", "title", "reason", "body", "details"],
}
GENERIC_HEADERS = ["col", "column_3", "field7", "var_2", "x", "Unnamed: 4", "c5", "attr", "value",
                   "data", "f1", "column", ""]


def _pick(rng, seq):
    return seq[rng.randrange(len(seq))]


def _first(rng):
    return _pick(rng, W.KNOWN_FIRST_NAMES if rng.random() < 0.6 else W.EXTRA_FIRST_NAMES)


def _gen_id(rng, n):
    style = rng.randrange(5)
    start = rng.randrange(1, 5000)
    prefix = _pick(rng, ["EMP", "ORD", "C", "INV", "SKU", "U", "T", "ST", "TX", "AC"])
    width = rng.choice([3, 4, 5, 6])
    if style == 0:
        return [str(start + i) for i in range(n)]
    if style == 1:
        sep = rng.choice(["-", "", "_"])
        return [f"{prefix}{sep}{start + i:0{width}d}" for i in range(n)]
    if style == 2:
        return [f"{rng.getrandbits(32):08x}" for _ in range(n)]
    if style == 3:
        ids = rng.sample(range(10 ** (width - 1), 10 ** width), min(n, 9 * 10 ** (width - 1)))
        return [str(v) for v in ids]
    return [f"{prefix}{rng.randrange(10, 99)}-{rng.randrange(1000, 9999)}" for _ in range(n)]


def _gen_name(rng, n):
    style = rng.choices(range(4), weights=[6, 2, 1, 1])[0]
    out = []
    for _ in range(n):
        first, last = _first(rng), _pick(rng, W.LAST_NAMES)
        out.append([f"{first} {last}", first, f"{last}, {first}", f"{first} {last[0]}. {_pick(rng, W.LAST_NAMES)}"][style]
                   if style != 3 else f"{first} {last}")
    return out


def _gen_email(rng, n):
    doms = ["gmail.com", "example.com", "mail.co", "company.org", "outlook.com", "uni.edu", "corp.io"]
    out = []
    for _ in range(n):
        first, last = _first(rng).lower(), _pick(rng, W.LAST_NAMES).lower()
        user = rng.choice([f"{first}.{last}", f"{first[0]}{last}", f"{first}{rng.randrange(1, 99)}", first])
        out.append(f"{user}@{_pick(rng, doms)}")
    return out


def _gen_phone(rng, n):
    style = rng.randrange(5)
    out = []
    for _ in range(n):
        d = [rng.randrange(10) for _ in range(10)]
        s = "".join(map(str, d))
        out.append([f"+1 {s[:3]}-{s[3:6]}-{s[6:]}", f"({s[:3]}) {s[3:6]} {s[6:]}", f"0{s[:3]} {s[3:6]} {s[6:9]}",
                    f"+91 {s[:5]} {s[5:]}", f"{s[:3]}.{s[3:6]}.{s[6:]}"][style])
    return out


def _gen_url(rng, n):
    tlds = ["com", "org", "io", "net", "edu"]
    out = []
    for _ in range(n):
        site = _pick(rng, W.WORDS) + _pick(rng, W.WORDS)
        path = rng.choice(["", f"/{_pick(rng, W.WORDS)}", f"/p/{rng.randrange(100, 9999)}"])
        out.append(rng.choice(["https://www.", "http://", "https://", "www."]) + f"{site}.{_pick(rng, tlds)}{path}")
    return out


def _gen_place(rng, n):
    pool_size = rng.randint(3, 25)
    pool = [_pick(rng, W.KNOWN_PLACES if rng.random() < 0.55 else W.EXTRA_PLACES) for _ in range(pool_size)]
    if rng.random() < 0.15:
        pool = [f"{p}, {_pick(rng, ['USA', 'UK', 'India', 'Spain', 'Brazil'])}" for p in pool]
    return [_pick(rng, pool) for _ in range(n)]


def _gen_category(rng, n):
    r = rng.random()
    if r < 0.15:
        pool = [f"{_pick(rng, W.WORDS).title()}" for _ in range(rng.randint(2, 8))]
    elif r < 0.25:                                   # short codes: 10A, B2, T-3, L4
        style = rng.randrange(4)
        pool = list({[f"{rng.randint(1, 12)}{_pick(rng, 'ABCD')}", f"{_pick(rng, 'ABCDEFGH')}{rng.randint(1, 9)}",
                      f"T-{rng.randint(1, 9)}", f"L{rng.randint(1, 6)}"][style] for _ in range(rng.randint(2, 8))})
    else:
        base = _pick(rng, W.CATEGORY_POOLS)
        pool = rng.sample(base, rng.randint(min(2, len(base)), len(base)))
    if rng.random() < 0.15:
        pool = [p.lower() for p in pool]
    weights = [rng.random() + 0.2 for _ in pool]
    return rng.choices(pool, weights=weights, k=n)


def _gen_boolean(rng, n):
    pair = _pick(rng, [("Yes", "No"), ("yes", "no"), ("TRUE", "FALSE"), ("True", "False"),
                       ("true", "false"), ("Y", "N"), ("1", "0"), ("T", "F")])
    p = rng.uniform(0.1, 0.9)
    return [pair[0] if rng.random() < p else pair[1] for _ in range(n)]


def _gen_date(rng, n):
    fmt = _pick(rng, ["%Y-%m-%d", "%Y-%m-%d", "%d/%m/%Y", "%m/%d/%Y", "%d %b %Y", "%b %d, %Y",
                      "%Y-%m-%d %H:%M", "%Y/%m/%d", "%d.%m.%Y", "%Y-%m", "%B %d, %Y", "%Y-%m-%dT%H:%M:%S"])
    start = dt.datetime(rng.randint(1950 if rng.random() < 0.2 else 2010, 2024), rng.randint(1, 12), rng.randint(1, 28))
    span = rng.choice([30, 365, 365 * 3, 365 * 30])
    return [(start + dt.timedelta(days=rng.randrange(span), minutes=rng.randrange(1440))).strftime(fmt) for _ in range(n)]


def _gen_year(rng, n):
    lo = rng.randint(1950, 2018)
    hi = min(2030, lo + rng.randint(3, 40))
    return [str(rng.randint(lo, hi)) for _ in range(n)]


def _money_str(rng, v, style):
    if style == 0:
        return f"{v:.2f}"
    if style == 1:
        return f"${v:,.2f}"
    if style == 2:
        return str(int(round(v)))
    if style == 3:
        return f"{_pick(rng, '€£₹')}{v:,.0f}"
    if style == 4:
        return f"{v:,.2f}"
    return f"{v:.1f}"


def _gen_money(rng, n):
    kind = rng.randrange(4)
    style = rng.randrange(6)
    out = []
    for _ in range(n):
        if kind == 0:      # prices
            v = math.exp(rng.uniform(0, 7.5))
        elif kind == 1:    # salaries
            v = rng.uniform(25000, 180000)
        elif kind == 2:    # revenues, sometimes negative profits
            v = rng.gauss(5000, 4000)
        else:              # small fees
            v = rng.uniform(1, 300)
        out.append(_money_str(rng, v, style))
    return out


def _gen_percent(rng, n):
    style = rng.randrange(4)
    out = []
    for _ in range(n):
        p = rng.betavariate(2, 3)
        out.append([f"{p * 100:.1f}%", f"{p:.3f}", f"{p * 100:.1f}", f"{round(p * 100)}%"][style])
    return out


def _gen_age(rng, n):
    lo, hi = rng.choice([(18, 70), (0, 95), (5, 18), (20, 45), (60, 99)])
    return [str(rng.randint(lo, hi)) for _ in range(n)]


def _gen_count(rng, n):
    scale = math.exp(rng.uniform(0.5, 8))
    return [str(int(rng.expovariate(1 / scale))) for _ in range(n)]


def _gen_score(rng, n):
    style = rng.randrange(5)
    out = []
    for _ in range(n):
        if style == 0:
            out.append(str(rng.randint(1, 5)))
        elif style == 1:
            out.append(f"{rng.uniform(1, 5):.1f}")
        elif style == 2:
            out.append(str(rng.randint(0, 10)))
        elif style == 3:
            out.append(str(max(0, min(100, int(rng.gauss(68, 15))))))
        else:
            out.append(f"{rng.uniform(1.5, 4.0):.2f}")
    return out


def _gen_measure(rng, n):
    mu = math.exp(rng.uniform(-1, 7))
    sd = mu * rng.uniform(0.05, 0.6)
    if rng.random() < 0.15:
        mu = rng.uniform(-10, 30)           # temperatures, coordinates
        sd = rng.uniform(2, 20)
    digits = rng.choice([1, 1, 2, 3])
    return [f"{rng.gauss(mu, sd):.{digits}f}" for _ in range(n)]


def _gen_text(rng, n):
    out = []
    for _ in range(n):
        s = _pick(rng, W.TEXT_SNIPPETS)
        if rng.random() < 0.4:
            s += ". " + _pick(rng, W.TEXT_SNIPPETS).lower()
        out.append(s)
    return out


GENERATORS = {
    "id": _gen_id, "name": _gen_name, "email": _gen_email, "phone": _gen_phone, "url": _gen_url,
    "place": _gen_place, "category": _gen_category, "boolean": _gen_boolean, "date": _gen_date,
    "year": _gen_year, "money": _gen_money, "percent": _gen_percent, "age": _gen_age,
    "count": _gen_count, "score": _gen_score, "measure": _gen_measure, "text": _gen_text,
}


def _decorate_header(rng, header):
    style = rng.randrange(6)
    if style == 0:
        return header.upper()
    if style == 1:
        return header.replace("_", " ").title()
    if style == 2 and "_" in header:
        parts = header.split("_")
        return parts[0] + "".join(p.title() for p in parts[1:])
    return header


def generate_columns(n_per_type: int, seed: int = 0) -> list[tuple[str, list[str], str]]:
    """Return [(header, values, type)] with n_per_type columns of every type."""
    rng = random.Random(seed)
    out = []
    for t in TYPE_NAMES:
        for _ in range(n_per_type):
            n = rng.choice([8, 15, 30, 60, 120])
            values = GENERATORS[t](rng, n)
            if rng.random() < 0.3:                       # sprinkle missing values
                for i in rng.sample(range(n), max(1, n // 12)):
                    values[i] = _pick(rng, ["", "NA", "null", "-"])
            if rng.random() < 1 / 6:
                header = _pick(rng, GENERIC_HEADERS)
            else:
                header = _decorate_header(rng, _pick(rng, HEADERS[t]))
            out.append((header, values, t))
    rng.shuffle(out)
    return out
