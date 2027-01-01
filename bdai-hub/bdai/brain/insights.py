"""
bdai.brain.insights -- Facts worth knowing, and questions worth asking.

Once the Data Brain knows what each column means, it can look for the
things an analyst would check first, without being asked: the biggest
group, the trend over time, the strongest relationship, gaps, outliers.
It also writes example questions using YOUR column names, so you can see
what it understands.
"""

from __future__ import annotations

from . import columns as C
from .questions import Parsed
from .table import Table


def describe_table(t: Table) -> str:
    kinds = {}
    for c in t.columns:
        kinds.setdefault(c.kind, []).append(c.name)
    parts = []
    names = {"numeric": "number", "group": "grouping", "time": "date", "label": "label", "text": "free-text"}
    for kind in ("numeric", "group", "time", "label", "text"):
        cols = kinds.get(kind)
        if cols:
            listed = ", ".join(cols[:4]) + ("…" if len(cols) > 4 else "")
            parts.append(f"{len(cols)} {names[kind]} column{'s' if len(cols) != 1 else ''} ({listed})")
    return (f"Each row is one {t.entity}. There are {len(t.rows):,} {t.entities} and {len(t.columns)} columns: "
            + "; ".join(parts) + ".")


def _ask(t: Table, question: str, intent: str):
    from .answer import answer
    from .questions import find_mentions
    try:
        parsed: Parsed = find_mentions(question, t)
        r = answer(t, parsed, intent)
        return None if r.get("failed") else r["answer"]
    except Exception:          # an insight must never break the page
        return None


# Rows that are EVENTS (an order, a payment) can be added up over time;
# rows that are THINGS (an employee, a product) usually can't.
EVENT_WORDS = {"order", "sale", "sales", "transaction", "purchase", "booking", "payment", "invoice",
               "visit", "ticket", "trip", "delivery", "shipment", "call", "session", "event", "donation"}
# Amounts per item: averages make sense, totals rarely do.
RATE_WORDS = {"price", "salary", "wage", "fee", "rent", "cost", "fare", "rate", "pay", "income"}


def total_or_average(col) -> str:
    if col.type in ("money", "count") and not RATE_WORDS & set(col.tokens):
        return "total"
    return "average"


def _main_group(t: Table):
    groups = [c for c in t.of_kind("group") if 2 <= len(c.values) <= 30]
    return sorted(groups, key=lambda c: (c.type == "boolean", c.type == "place"))


def insights(t: Table, limit: int = 6) -> list[str]:
    out = []
    money = t.main_numeric()
    groups = _main_group(t)
    times = [c for c in t.of_kind("time") if c.dates]
    if money and groups:
        how = total_or_average(money)
        r = _ask(t, f"{how} {money.name} by {groups[0].name}", how)
        if r:
            out.append(r)
    if times:
        if money and t.entity in EVENT_WORDS:
            r = _ask(t, f"{money.name} over time", "trend")
        else:
            r = _ask(t, f"how many {t.entities} over time", "trend")
        if r:
            out.append(r)
    if len(groups) > 1:
        r = _ask(t, f"how many per {groups[1].name}", "count_by")
        if r:
            out.append(r)
    if len([c for c in t.of_kind("numeric") if c.type != "id"]) >= 2:
        r = _ask(t, "strongest correlation", "correlation")
        if r:
            out.append(r.split(" Remember")[0])
    r = _ask(t, "outliers", "outliers")
    if r and not r.startswith("No unusual"):
        out.append(r)
    missing = sum(1 for c in t.columns for v in c.raw if C.is_missing(v))
    if missing:
        r = _ask(t, "missing values", "missing")
        if r:
            out.append(r)
    return out[:limit]


def suggestions(t: Table, limit: int = 8) -> list[str]:
    num = t.main_numeric()
    nums = [c for c in t.of_kind("numeric") if c.type != "id"]
    groups = [c for c in _main_group(t) if c.type != "boolean"]
    times = [c for c in t.of_kind("time") if c.dates]
    lab = t.label_column()
    out = [f"How many {t.entities} are there?"]
    if num and groups:
        out.append(f"{total_or_average(num).capitalize()} {num.phrase} by {groups[0].phrase}")
    if num:
        out.append(f"Who has the highest {num.phrase}?" if lab and lab.type == "name" else f"Top 5 {t.entities} by {num.phrase}")
    if times and num and t.entity in EVENT_WORDS:
        out.append(f"How did {num.phrase} change over time?")
    elif times:
        out.append(f"How many {t.entities} per year?")
    if groups:
        g = groups[-1]
        out.append(f"How many {t.entities} per {g.phrase}?")
        if g.values:
            out.append(f"Average {num.phrase} in {g.values[0]}" if num else f"Show {t.entities} in {g.values[0]}")
    if len(nums) >= 2:
        a, b = nums[0], nums[1] if nums[1] is not num else nums[0]
        if a is not b:
            out.append(f"Is {a.phrase} related to {b.phrase}?")
    if num:
        out.append(f"What drives {num.phrase}?")
        out.append(f"Show the distribution of {num.phrase}")
    out.append("Are there any outliers?")
    out.append("Is any data missing?")
    seen, uniq = set(), []
    for q in out:
        if q not in seen:
            seen.add(q)
            uniq.append(q)
    return uniq[:limit]
