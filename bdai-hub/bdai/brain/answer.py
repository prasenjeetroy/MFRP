"""
bdai.brain.answer -- The answer engine: intent + table -> a real answer.

The models decide WHAT is being asked.  This file then does the actual
work with plain, checkable code: filter the rows, group, add up, rank,
find the trend.  Every answer comes with:

    answer   one or two sentences in plain English
    chart    what to draw (bar, line, histogram, scatter) or None
    table    the numbers behind the answer
    code     the same computation in pandas, so you can check it or reuse it
    notes    every assumption made ("I used 'salary' because you didn't name a column")

Splitting the job this way (a model to understand, ordinary code to
compute) is how trustworthy data assistants are built: the numbers never
come from a model's guess.
"""

from __future__ import annotations

import math
from collections import Counter

from . import columns as C
from .questions import Parsed
from .table import Column, Table

DESC_WORDS = {"highest", "most", "largest", "biggest", "max", "maximum", "top", "best", "greatest", "peak"}
ASC_WORDS = {"lowest", "least", "fewest", "smallest", "min", "minimum", "bottom", "worst", "cheapest",
             "youngest", "ascending", "shortest", "rarest", "lightest"}
CMP_BEFORE = {"over": ">", "above": ">", "exceed": ">", "exceeds": ">", "exceeding": ">", "beyond": ">",
              "under": "<", "below": "<", "after": ">", "since": ">=", "before": "<"}
CMP_THAN = {"more": ">", "greater": ">", "higher": ">", "bigger": ">", "larger": ">", "older": ">",
            "longer": ">", "less": "<", "fewer": "<", "lower": "<", "smaller": "<", "cheaper": "<",
            "younger": "<", "shorter": "<"}
SUM_TYPES = {"money", "count"}


# ---------------------------------------------------------------------------
# Formatting
# ---------------------------------------------------------------------------

def _currency(col: Column) -> str:
    syms = Counter(ch for v in col.raw[:200] for ch in v.strip()[:1] if ch in "$€£¥₹")
    return syms.most_common(1)[0][0] if syms else ""


def _has_decimals(col: Column) -> bool:
    return any(x is not None and not float(x).is_integer() for x in col.numbers[:300])


def fmt(v, col: Column | None = None, digits: int | None = None) -> str:
    if v is None or (isinstance(v, float) and not math.isfinite(v)):
        return "–"
    if col is not None and col.type == "money":
        sym = _currency(col)
        d = 2 if _has_decimals(col) or (abs(v) < 100 and not float(v).is_integer()) else 0
        s = f"{abs(v):,.{d if digits is None else digits}f}"
        return f"-{sym}{s}" if v < 0 else f"{sym}{s}"
    if col is not None and col.type == "percent":
        raw_pct = any(r.strip().endswith("%") for r in col.raw[:50])
        nums = [x for x in col.numbers if x is not None]
        if not raw_pct and nums and max(abs(x) for x in nums) <= 1:
            return f"{v * 100:.1f}%"
        return f"{v:.1f}%"
    if float(v).is_integer() and abs(v) < 1e15:
        return f"{int(v):,}"
    a = abs(v)
    d = digits if digits is not None else (2 if a >= 1 else 3)
    return f"{v:,.{d}f}"


def _q(name: str) -> str:
    return repr(name)


def _plural(n, word):
    return f"{n:,} {word}" if n == 1 else f"{n:,} {word if word.endswith('s') else word + 's'}"


# ---------------------------------------------------------------------------
# Context: filters and column choices shared by every intent
# ---------------------------------------------------------------------------

# A yes/no column named in these questions means "only the yes rows":
# "how many orders were returned?", "total revenue of returned orders".
BOOLEAN_FILTER_INTENTS = {"count_rows", "show_rows", "total", "average", "highest", "lowest", "rank",
                          "trend", "distribution"}


class Ctx:
    def __init__(self, table: Table, parsed: Parsed, intent: str = ""):
        self.t = table
        self.p = parsed
        self.intent = intent
        self.notes: list[str] = []
        self.filters: list[str] = []           # human readable
        self.code_filters: list[str] = []      # pandas
        self.filter_cols: set = set()
        self.used_numbers: set = set()
        self.idx = list(range(len(table.rows)))
        self._apply_filters()

    # -- filters --------------------------------------------------------------
    def _apply_filters(self):
        t, p = self.t, self.p
        by_col = {}
        for m in p.values():
            by_col.setdefault(m.column, []).append(m.value)
        for col, vals in by_col.items():
            wanted = {v.strip().lower() for v in vals}
            self.idx = [i for i in self.idx if col.raw[i].strip().lower() in wanted]
            self.filter_cols.add(col)
            shown = " or ".join(vals)
            self.filters.append(f"{col.name} = {shown}")
            if len(vals) == 1:
                self.code_filters.append(f"(df[{_q(col.name)}] == {_q(vals[0])})")
            else:
                self.code_filters.append(f"df[{_q(col.name)}].isin({vals!r})")
        if self.intent in BOOLEAN_FILTER_INTENTS:
            self._boolean_filters()
        toks = p.tokens
        times = t.of_kind("time")
        for m in p.numbers():
            i = m.start
            op = None
            prev = toks[i - 1] if i >= 1 else ""
            prev2 = toks[i - 2] if i >= 2 else ""
            if prev in CMP_BEFORE:
                op = CMP_BEFORE[prev]
            elif prev == "than" and prev2 in CMP_THAN:
                op = CMP_THAN[prev2]
            elif prev in ("least",) and prev2 == "at":
                op = ">="
            elif prev in ("most",) and prev2 == "at":
                op = "<="
            elif prev == "between":
                continue
            value = m.value
            is_year = float(value).is_integer() and 1900 <= value <= 2100
            if is_year and times and (op in (">", "<", ">=") or prev in ("in", "during", "of", "for", "year")):
                col = next((c for c in p.columns("time")), times[0])
                if not col.dates:
                    continue
                cmp = {"in": "==", "during": "==", "of": "==", "for": "==", "year": "=="}.get(prev, op)
                keep = []
                for i2 in self.idx:
                    d = col.dates[i2]
                    if d is None:
                        continue
                    y = d.year
                    if (cmp == "==" and y == value) or (cmp == ">" and y > value) or \
                       (cmp == ">=" and y >= value) or (cmp == "<" and y < value):
                        keep.append(i2)
                self.idx = keep
                self.filter_cols.add(col)
                self.used_numbers.add(m.start)
                word = {"==": "in", ">": "after", ">=": "since", "<": "before"}[cmp]
                self.filters.append(f"{col.name} {word} {int(value)}")
                self.code_filters.append(f"(pd.to_datetime(df[{_q(col.name)}]).dt.year {cmp} {int(value)})")
                continue
            if op is None:
                continue
            col = self._number_column_for(m.start)
            if col is None:
                continue
            self.idx = [i2 for i2 in self.idx if col.numbers[i2] is not None and _cmp(col.numbers[i2], op, value)]
            self.filter_cols.add(col)
            self.used_numbers.add(m.start)
            self.filters.append(f"{col.name} {op} {fmt(value, col)}")
            self.code_filters.append(f"(df[{_q(col.name)}] {op} {value:g})")
        # "between A and B"
        nums = p.numbers()
        for a, b in zip(nums, nums[1:]):
            if a.start >= 1 and toks[a.start - 1] == "between" and b.start == a.start + 2 and toks[a.start + 1] == "and":
                col = self._number_column_for(a.start)
                if col:
                    lo, hi = sorted((a.value, b.value))
                    self.idx = [i for i in self.idx if col.numbers[i] is not None and lo <= col.numbers[i] <= hi]
                    self.filter_cols.add(col)
                    self.used_numbers |= {a.start, b.start}
                    self.filters.append(f"{col.name} between {fmt(lo, col)} and {fmt(hi, col)}")
                    self.code_filters.append(f"df[{_q(col.name)}].between({lo:g}, {hi:g})")

    TRUE_WORDS = {"yes", "y", "true", "t", "1"}

    def _boolean_filters(self):
        """'how many orders were returned?' -> returned = TRUE (and 'not returned' -> FALSE)."""
        toks = self.p.tokens
        for m in self.p.mentions:
            col = m.column
            if m.kind != "column" or col is None or col.type != "boolean" or col in self.filter_cols:
                continue
            if any(k in toks[max(0, m.start - 3):m.start] for k in ("by", "per", "each", "predict", "whether")):
                continue
            neg = any(w in toks[max(0, m.start - 2):m.start] for w in ("not", "non", "never", "no"))
            yes = next((v for v in col.values if v.strip().lower() in self.TRUE_WORDS), None)
            no = next((v for v in col.values if v.strip().lower() not in self.TRUE_WORDS), None)
            want = no if neg else yes
            if want is None:
                continue
            self.idx = [i for i in self.idx if col.raw[i].strip() == want]
            self.filter_cols.add(col)
            self.filters.append(f"{col.name} = {want}")
            self.code_filters.append(f"(df[{_q(col.name)}] == {_q(want)})")

    def _number_column_for(self, pos: int) -> Column | None:
        numeric = [m for m in self.p.mentions if m.kind in ("column", "implicit") and m.column and m.column.kind == "numeric"]
        before = [m for m in numeric if m.start < pos]
        after = [m for m in numeric if m.start > pos]
        if before:
            return before[-1].column
        if after:
            return after[0].column
        col = self.t.main_numeric()
        if col:
            self.notes.append(f"I compared the number with '{col.name}', the main amount in this table.")
        return col

    # -- column choices ---------------------------------------------------------
    def numeric(self, required=True, exclude=()) -> Column | None:
        cols = [c for c in self.p.columns("numeric") if c not in exclude]
        unfiltered = [c for c in cols if c not in self.filter_cols]
        if unfiltered:
            return unfiltered[0]
        if cols:
            return cols[0]
        if not required:
            return None
        col = self.t.main_numeric()
        if col and col not in exclude:
            self.notes.append(f"You didn't name a number column, so I used '{col.name}'.")
            return col
        return None

    def group(self) -> Column | None:
        explicit = [m.column for m in self.p.mentions if m.kind in ("column", "implicit") and m.column
                    and m.column.kind == "group" and m.column not in self.filter_cols]
        return explicit[0] if explicit else None

    def label(self) -> Column | None:
        return self.t.label_column()

    @property
    def descending(self) -> bool:
        return not (set(self.p.tokens) & ASC_WORDS)

    @property
    def scope(self) -> str:
        return f" ({', '.join(self.filters)})" if self.filters else ""

    def df(self) -> str:
        return f"df[{' & '.join(self.code_filters)}]" if self.code_filters else "df"

    def nums(self, col: Column) -> list[tuple[int, float]]:
        return [(i, col.numbers[i]) for i in self.idx if col.numbers[i] is not None]


def _cmp(x, op, v):
    return {">": x > v, "<": x < v, ">=": x >= v, "<=": x <= v}[op]


def _pct(a, b):
    return f"{a / b:.0%}" if b else "0%"


def _stats(values: list[float]) -> dict:
    v = sorted(values)
    n = len(v)
    q = lambda p: v[min(n - 1, max(0, int(round(p * (n - 1)))))]  # noqa: E731
    mean = sum(v) / n
    sd = math.sqrt(sum((x - mean) ** 2 for x in v) / n)
    return {"count": n, "mean": mean, "median": q(0.5), "min": v[0], "max": v[-1], "q1": q(0.25),
            "q3": q(0.75), "std": sd, "sum": sum(v)}


def _reply(text, **kw) -> dict:
    out = {"answer": text, "value": None, "chart": None, "table": None, "code": None, "notes": [], "bullets": []}
    out.update(kw)
    return out


def _need(text) -> dict:
    return _reply(text, failed=True)


def _group_values(ctx: Ctx, cat: Column, num: Column | None, how: str):
    groups: dict[str, list] = {}
    for i in ctx.idx:
        key = cat.raw[i].strip()
        if C.is_missing(key):
            continue
        if num is None:
            groups.setdefault(key, []).append(1.0)
        elif num.numbers[i] is not None:
            groups.setdefault(key, []).append(num.numbers[i])
    out = []
    for key, vals in groups.items():
        if not vals:
            continue
        agg = {"mean": sum(vals) / len(vals), "sum": sum(vals), "count": len(vals),
               "max": max(vals), "min": min(vals)}[how]
        out.append((key, agg, len(vals)))
    return out


# ---------------------------------------------------------------------------
# One function per intent
# ---------------------------------------------------------------------------

def a_overview(ctx: Ctx):
    from .insights import describe_table, insights
    t = ctx.t
    return _reply(describe_table(t), bullets=insights(t, limit=6),
                  code="df = pd.read_csv(...)\ndf.info()\ndf.describe()")


def a_count_rows(ctx: Ctx):
    t, n = ctx.t, len(ctx.idx)
    total = len(t.rows)
    if ctx.filters:
        text = f"{_plural(n, t.entity)} {'matches' if n == 1 else 'match'} {' and '.join(ctx.filters)}: {_pct(n, total)} of all {total:,}."
    else:
        text = f"There are {_plural(n, t.entity)} in this table."
    return _reply(text, value=f"{n:,}", code=f"len({ctx.df()})")


def a_count_by(ctx: Ctx):
    t = ctx.t
    cat = ctx.group() or next((m.column for m in ctx.p.mentions if m.column and m.column.kind == "group"), None)
    if cat is None:
        groups = t.of_kind("group")
        if not groups:
            return _need("I need a column of categories (like a department or a city) to count by, and this table has none.")
        cat = groups[0]
        ctx.notes.append(f"You didn't say what to count by, so I used '{cat.name}'.")
    rows = _group_values(ctx, cat, None, "count")
    rows.sort(key=lambda r: -r[1] if ctx.descending else r[1])
    if not rows:
        return _need("No rows match that.")
    total = sum(r[1] for r in rows)
    first = rows[0]
    word = "the most" if ctx.descending else "the fewest"
    text = (f"{first[0]} has {word} {t.entities}{ctx.scope}: {int(first[1]):,} ({_pct(first[1], total)}). "
            f"There are {len(rows)} different {cat.phrase} values in total.")
    if len(rows) > 1 and ctx.descending:
        text = text.replace(". There", f", followed by {rows[1][0]} ({int(rows[1][1]):,}). There", 1)
    top = rows[:20]
    return _reply(text, value=str(first[0]),
                  chart={"type": "bar", "labels": [r[0] for r in top], "values": [r[1] for r in top], "label": f"{t.entities}"},
                  table={"columns": [cat.name, "count", "share"], "rows": [[r[0], int(r[1]), _pct(r[1], total)] for r in rows]},
                  code=f"{ctx.df()}[{_q(cat.name)}].value_counts()")


def _aggregate(ctx: Ctx, how: str):
    t = ctx.t
    num = ctx.numeric()
    if num is None:
        return _need("I couldn't find a number column to work with. Try naming one, for example "
                     f"'{('average ' + t.of_kind('numeric')[0].name) if t.of_kind('numeric') else 'average price'}'.")
    word = {"mean": "average", "sum": "total"}[how]
    if how == "sum" and num.type not in SUM_TYPES:
        ctx.notes.append(f"'{num.name}' looks like {C.TYPES[num.type]['label'].lower()}; adding those up is unusual. The average is often more useful.")
    cat = ctx.group()
    pd_fn = "mean" if how == "mean" else "sum"
    if cat is None:
        vals = [v for _, v in ctx.nums(num)]
        if not vals:
            return _need("No rows with a value match that.")
        s = _stats(vals)
        result = s["mean"] if how == "mean" else s["sum"]
        extra = f" (median {fmt(s['median'], num)})" if how == "mean" else f" from {_plural(len(vals), t.entity)}"
        text = f"The {word} {num.phrase}{ctx.scope} is {fmt(result, num)}{extra}."
        if how == "mean" and ctx.filters:
            all_vals = [x for x in num.numbers if x is not None]
            overall = sum(all_vals) / len(all_vals)
            diff = (result - overall) / overall if overall else 0
            text += f" That is {abs(diff):.0%} {'above' if diff >= 0 else 'below'} the overall average of {fmt(overall, num)}."
        return _reply(text, value=fmt(result, num),
                      code=f"{ctx.df()}[{_q(num.name)}].{pd_fn}()")
    rows = _group_values(ctx, cat, num, how)
    if not rows:
        return _need("No rows with a value match that.")
    rows.sort(key=lambda r: -r[1] if ctx.descending else r[1])
    best, worst = rows[0], rows[-1]
    hi_lo = "highest" if ctx.descending else "lowest"
    text = f"{best[0]} has the {hi_lo} {word} {num.phrase}{ctx.scope}: {fmt(best[1], num)}."
    if len(rows) > 1:
        text += f" {worst[0]} has the {'lowest' if ctx.descending else 'highest'}: {fmt(worst[1], num)}."
    top = rows[:20]
    return _reply(text, value=str(best[0]),
                  chart={"type": "bar", "labels": [r[0] for r in top], "values": [r[1] for r in top],
                         "label": f"{word} {num.phrase}", "format": num.type},
                  table={"columns": [cat.name, f"{word} {num.name}", "rows"], "rows": [[r[0], fmt(r[1], num), r[2]] for r in rows]},
                  code=f"{ctx.df()}.groupby({_q(cat.name)})[{_q(num.name)}].{pd_fn}().sort_values(ascending={not ctx.descending})")


def a_average(ctx):
    return _aggregate(ctx, "mean")


def a_total(ctx):
    return _aggregate(ctx, "sum")


def _context_columns(ctx: Ctx, num: Column) -> list[Column]:
    lab = ctx.label()
    cols = ([lab] if lab else []) + [num]
    cols += [c for c in ctx.t.of_kind("group") if c not in cols][:2]
    return cols


def _extreme(ctx: Ctx, highest: bool):
    t = ctx.t
    num = ctx.numeric(required=False)
    time_words = {"oldest", "earliest", "first", "newest", "latest", "recent", "last"}
    if num is None and (set(ctx.p.tokens) & time_words) and t.of_kind("time"):
        return _time_extreme(ctx, highest)
    if ctx.group():
        if num is None:                             # "which department is the biggest?" = most rows
            return a_count_by(ctx)
        return _aggregate(ctx, "mean")
    num = num or ctx.numeric()
    if num is None:
        return _need("I couldn't find a number column for that. Try naming one.")
    pairs = ctx.nums(num)
    if not pairs:
        return _need("No rows with a value match that.")
    pairs.sort(key=lambda p: -p[1] if highest else p[1])
    i, v = pairs[0]
    ties = [j for j, w in pairs if w == v]
    lab = ctx.label()
    word = "highest" if highest else "lowest"
    who = lab.raw[i].strip() if lab else f"Row {i + 1}"
    if len(ties) > 1 and lab:
        names = ", ".join(lab.raw[j].strip() for j in ties[:5])
        text = f"{len(ties)} {t.entities} share the {word} {num.phrase}{ctx.scope}, {fmt(v, num)}: {names}{'…' if len(ties) > 5 else ''}."
    else:
        text = f"{who} has the {word} {num.phrase}{ctx.scope}: {fmt(v, num)}."
    vals = [w for _, w in pairs]
    mean = sum(vals) / len(vals)
    text += f" The average is {fmt(mean, num)}."
    cols = _context_columns(ctx, num)
    top = pairs[:5]
    fn = "nlargest" if highest else "nsmallest"
    return _reply(text, value=fmt(v, num),
                  table={"columns": [c.name for c in cols], "rows": [[c.raw[j] for c in cols] for j, _ in top]},
                  code=f"{ctx.df()}.{fn}(1, {_q(num.name)})")


def _time_extreme(ctx: Ctx, latest: bool):
    col = next(iter(ctx.p.columns("time")), None) or ctx.t.of_kind("time")[0]
    words = set(ctx.p.tokens)
    if words & {"oldest", "earliest", "first"}:
        latest = False
    elif words & {"newest", "latest", "recent", "last"}:
        latest = True
    pairs = [(i, col.dates[i]) for i in ctx.idx if col.dates and col.dates[i] is not None]
    if not pairs:
        return _need(f"I couldn't read the dates in '{col.name}'.")
    pairs.sort(key=lambda p: p[1], reverse=latest)
    i, d = pairs[0]
    lab = ctx.label()
    who = lab.raw[i].strip() if lab else f"Row {i + 1}"
    text = f"{who} has the {'latest' if latest else 'earliest'} {col.phrase}: {col.raw[i].strip()}."
    cols = ([lab] if lab else []) + [col] + ctx.t.of_kind("group")[:2]
    return _reply(text, value=col.raw[i].strip(),
                  table={"columns": [c.name for c in cols], "rows": [[c.raw[j] for c in cols] for j, _ in pairs[:5]]},
                  code=f"{ctx.df()}.sort_values({_q(col.name)}, ascending={not latest}).head(1)")


def a_highest(ctx):
    return _extreme(ctx, True)


def a_lowest(ctx):
    return _extreme(ctx, False)


def a_rank(ctx: Ctx):
    t = ctx.t
    num = ctx.numeric()
    if num is None:
        return _need("I couldn't find a number column to rank by.")
    n = 5
    for m in ctx.p.numbers():
        if m.start not in ctx.used_numbers and float(m.value).is_integer() and 1 <= m.value <= 500:
            n = int(m.value)
            break
    desc = ctx.descending
    pairs = sorted(ctx.nums(num), key=lambda p: -p[1] if desc else p[1])[:n]
    if not pairs:
        return _need("No rows with a value match that.")
    lab = ctx.label()
    cols = _context_columns(ctx, num)
    names = [lab.raw[i].strip() if lab else f"row {i + 1}" for i, _ in pairs]
    word = "Top" if desc else "Bottom"
    text = f"{word} {len(pairs)} {t.entities} by {num.phrase}{ctx.scope}: " + \
        ", ".join(f"{nm} ({fmt(v, num)})" for nm, (_, v) in zip(names[:5], pairs[:5])) + \
        ("…" if len(pairs) > 5 else ".")
    return _reply(text,
                  chart={"type": "bar", "labels": names, "values": [v for _, v in pairs], "label": num.phrase, "format": num.type},
                  table={"columns": ["#"] + [c.name for c in cols], "rows": [[k + 1] + [c.raw[i] for c in cols] for k, (i, _) in enumerate(pairs)]},
                  code=f"{ctx.df()}.{'nlargest' if desc else 'nsmallest'}({n}, {_q(num.name)})")


def _histogram(values, bins=12):
    lo, hi = min(values), max(values)
    if lo == hi:
        return {"edges": [lo, hi + 1], "counts": [len(values)]}
    width = (hi - lo) / bins
    counts = [0] * bins
    for v in values:
        counts[min(bins - 1, int((v - lo) / width))] += 1
    return {"edges": [lo + k * width for k in range(bins + 1)], "counts": counts}


def a_distribution(ctx: Ctx):
    num = ctx.numeric(required=False)
    if num is None and ctx.group():
        return a_count_by(ctx)
    num = num or ctx.numeric()
    if num is None:
        return _need("I couldn't find a number column to draw.")
    vals = [v for _, v in ctx.nums(num)]
    if len(vals) < 2:
        return _need("There are too few values to show a distribution.")
    s = _stats(vals)
    skew = (s["mean"] - s["median"]) / s["std"] if s["std"] else 0
    shape = ("skewed to the right: most values are low, with a few large ones pulling the average up" if skew > 0.15 else
             "skewed to the left: most values are high, with a few small ones" if skew < -0.15 else
             "fairly symmetric around the middle")
    text = (f"{num.phrase.capitalize()}{ctx.scope} ranges from {fmt(s['min'], num)} to {fmt(s['max'], num)}. "
            f"The middle half lies between {fmt(s['q1'], num)} and {fmt(s['q3'], num)}, and the median is "
            f"{fmt(s['median'], num)}. The shape is {shape}.")
    return _reply(text, chart={"type": "histogram", **_histogram(vals), "label": num.phrase},
                  table={"columns": ["statistic", num.name],
                         "rows": [[k, fmt(s[k], num)] for k in ("count", "min", "q1", "median", "mean", "q3", "max", "std")]},
                  code=f"{ctx.df()}[{_q(num.name)}].describe()\n{ctx.df()}[{_q(num.name)}].plot.hist(bins=12)")


def _corr(ctx, a: Column, b: Column):
    pairs = [(a.numbers[i], b.numbers[i]) for i in ctx.idx if a.numbers[i] is not None and b.numbers[i] is not None]
    if len(pairs) < 3:
        return None, pairs
    xs, ys = zip(*pairs)
    mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
    sx = math.sqrt(sum((x - mx) ** 2 for x in xs))
    sy = math.sqrt(sum((y - my) ** 2 for y in ys))
    if not sx or not sy:
        return None, pairs
    return sum((x - mx) * (y - my) for x, y in pairs) / (sx * sy), pairs


def _strength(r, article=False):
    a = abs(r)
    word = "very strong" if a >= 0.8 else "strong" if a >= 0.6 else "moderate" if a >= 0.4 else "weak" if a >= 0.2 else "almost no"
    direction = "" if a < 0.2 else (" positive" if r > 0 else " negative")
    if article and a >= 0.2:
        return f"a {word}{direction}"
    return f"{word}{direction}"


def a_correlation(ctx: Ctx):
    t = ctx.t
    nums = [c for c in ctx.p.columns("numeric")]
    if len(nums) == 1 and ctx.group():
        reply = _aggregate(ctx, "mean")
        reply["notes"] = reply.get("notes", []) + [f"'{ctx.group().name}' is a category, so I compared the average {nums[0].phrase} of each group instead of a correlation."]
        return reply
    candidates = [c for c in t.of_kind("numeric") if sum(1 for v in c.numbers if v is not None) >= 3]
    if len(nums) >= 2:
        a, b = nums[0], nums[1]
        r, pairs = _corr(ctx, a, b)
        if r is None:
            return _need("Not enough rows have both values to compare.")
        meaning = ("when one goes up, the other tends to go up too" if r >= 0.2 else
                   "when one goes up, the other tends to go down" if r <= -0.2 else "they barely move together")
        text = (f"{a.phrase.capitalize()} and {b.phrase} have {_strength(r, True)} correlation (r = {r:.2f}){ctx.scope}: {meaning}. "
                "Remember that correlation alone doesn't prove one causes the other.")
        return _reply(text, value=f"r = {r:.2f}",
                      chart={"type": "scatter", "points": [[x, y, 0] for x, y in pairs[:800]], "xLabel": a.name, "yLabel": b.name},
                      code=f"{ctx.df()}[[{_q(a.name)}, {_q(b.name)}]].corr()")
    if len(candidates) < 2:
        return _need("I need at least two number columns to look for a relationship.")
    base = nums[0] if nums else None
    pairs_r = []
    for i, a in enumerate(candidates):
        for b in candidates[i + 1:]:
            if base is not None and base not in (a, b):
                continue
            if a.type == "id" or b.type == "id":
                continue
            r, _ = _corr(ctx, a, b)
            if r is not None:
                pairs_r.append((a, b, r))
    if not pairs_r:
        return _need("No pair of number columns has enough values to compare.")
    pairs_r.sort(key=lambda x: -abs(x[2]))
    a, b, r = pairs_r[0]
    if base is not None:
        other = b if a is base else a
        text = f"{other.phrase.capitalize()} is the column most related to {base.phrase}: {_strength(r, True)} correlation (r = {r:.2f})."
    else:
        text = f"The strongest relationship is between {a.phrase} and {b.phrase}: {_strength(r, True)} correlation (r = {r:.2f})."
    _, pts = _corr(ctx, a, b)
    return _reply(text, value=f"r = {r:.2f}",
                  chart={"type": "scatter", "points": [[x, y, 0] for x, y in pts[:800]], "xLabel": a.name, "yLabel": b.name},
                  table={"columns": ["column A", "column B", "r", "strength"],
                         "rows": [[x.name, y.name, round(rr, 3), _strength(rr)] for x, y, rr in pairs_r[:12]]},
                  code=f"{ctx.df()}.corr(numeric_only=True)")


def _period(d, unit):
    if unit == "day":
        return d.strftime("%Y-%m-%d")
    if unit == "month":
        return d.strftime("%Y-%m")
    return str(d.year)


def a_trend(ctx: Ctx):
    t = ctx.t
    times = [c for c in (ctx.p.columns("time") or t.of_kind("time")) if c.dates]
    if not times:
        return _need("I need a date or year column to show a trend, and I couldn't find one I can read.")
    tc = times[0]
    num = ctx.numeric(required=False)
    if num is None:
        ctx.notes.append(f"You didn't name a number, so I counted {t.entities} per period. "
                         f"Name a column (for example '{(t.main_numeric() or tc).name} over time') to see that instead.")
    dates = [tc.dates[i] for i in ctx.idx if tc.dates[i] is not None]
    if len(dates) < 2:
        return _need("Too few dated rows to show a trend.")
    span = (max(dates) - min(dates)).days
    unit = "day" if span <= 62 else "month" if span <= 3 * 366 else "year"
    if tc.type == "year":
        unit = "year"
    how = "sum" if num is None or num.type in SUM_TYPES else "mean"
    buckets: dict[str, list] = {}
    for i in ctx.idx:
        d = tc.dates[i]
        if d is None:
            continue
        if num is None:
            buckets.setdefault(_period(d, unit), []).append(1.0)
        elif num.numbers[i] is not None:
            buckets.setdefault(_period(d, unit), []).append(num.numbers[i])
    keys = sorted(buckets)
    series = [sum(buckets[k]) if how == "sum" else sum(buckets[k]) / len(buckets[k]) for k in keys]
    if len(keys) < 2:
        return _need("All rows fall in the same period, so there is no trend to show.")
    what = f"{'total' if how == 'sum' else 'average'} {num.phrase}" if num else f"number of {t.entities}"
    first, last = series[0], series[-1]
    change = (last - first) / abs(first) if first else 0
    peak = max(range(len(series)), key=series.__getitem__)
    # least-squares slope gives the overall direction even when the ends are noisy
    n = len(series)
    mx, my = (n - 1) / 2, sum(series) / n
    slope = sum((k - mx) * (y - my) for k, y in enumerate(series)) / (sum((k - mx) ** 2 for k in range(n)) or 1)
    direction = "rising" if slope > 0.01 * abs(my) else "falling" if slope < -0.01 * abs(my) else "roughly flat"
    f = (lambda v: fmt(v, num)) if num else (lambda v: f"{v:,.0f}")
    text = (f"The {what} per {unit}{ctx.scope} went from {f(first)} in {keys[0]} to {f(last)} in {keys[-1]} "
            f"({'+' if change >= 0 else ''}{change:.0%}). Overall it is {direction}; the peak was {f(series[peak])} in {keys[peak]}.")
    if unit == "month" and len(keys) > 2 and keys[-1] == _period(max(dates), "month") and max(dates).day < 25:
        ctx.notes.append(f"The last month ({keys[-1]}) may be incomplete, which can make the end of the line dip.")
    pd_fn = "sum" if how == "sum" else "mean"
    freq = {"day": "D", "month": "M", "year": "Y"}[unit]
    target = f"[{_q(num.name)}].{pd_fn}()" if num else ".size()"
    return _reply(text, chart={"type": "line", "labels": keys, "series": {what: series}, "format": num.type if num else None},
                  table={"columns": [unit, what], "rows": [[k, f(v)] for k, v in zip(keys, series)]},
                  code=f"d = {ctx.df()}.copy()\nd[{_q(tc.name)}] = pd.to_datetime(d[{_q(tc.name)}])\n"
                       f"d.groupby(d[{_q(tc.name)}].dt.to_period({_q(freq)})){target}")


def a_unique_values(ctx: Ctx):
    t = ctx.t
    col = ctx.group() or next((c for c in ctx.p.columns("group", "label")), None)
    if col is None:
        groups = t.of_kind("group")
        if not groups:
            return _need("Name a column to list, for example a category or a city column.")
        col = groups[0]
        ctx.notes.append(f"You didn't name a column, so I listed '{col.name}'.")
    counts = Counter(col.raw[i].strip() for i in ctx.idx if not C.is_missing(col.raw[i]))
    values = [v for v, _ in counts.most_common()]
    shown = ", ".join(values[:12]) + (f" and {len(values) - 12} more" if len(values) > 12 else "")
    text = f"There are {len(values)} different {col.phrase} values{ctx.scope}: {shown}."
    return _reply(text, value=str(len(values)),
                  table={"columns": [col.name, "rows"], "rows": [[v, c] for v, c in counts.most_common(100)]},
                  code=f"{ctx.df()}[{_q(col.name)}].unique()")


def a_missing(ctx: Ctx):
    t = ctx.t
    counts = [(c, sum(1 for v in c.raw if C.is_missing(v))) for c in t.columns]
    gaps = [(c, n) for c, n in counts if n]
    cells = len(t.rows) * len(t.columns)
    if not gaps:
        return _reply(f"No values are missing: all {cells:,} cells are filled in.", value="0",
                      code="df.isna().sum()")
    total = sum(n for _, n in gaps)
    worst = max(gaps, key=lambda g: g[1])
    text = (f"{total:,} of {cells:,} cells are missing ({total / cells:.1%}), in {len(gaps)} of {len(t.columns)} columns. "
            f"'{worst[0].name}' has the most gaps ({worst[1]:,}, {_pct(worst[1], len(t.rows))} of its rows).")
    complete = sum(1 for r in t.rows if not any(C.is_missing(v) for v in r))
    text += f" {complete:,} rows are complete."
    return _reply(text, value=f"{total:,}",
                  chart={"type": "bar", "labels": [c.name for c, _ in gaps], "values": [n for _, n in gaps], "label": "missing values"},
                  table={"columns": ["column", "missing", "share of rows"], "rows": [[c.name, n, _pct(n, len(t.rows))] for c, n in gaps]},
                  code="df.isna().sum()")


def _outliers_in(ctx, col: Column):
    """Tukey's rule: outside [Q1 - 1.5 IQR, Q3 + 1.5 IQR] is unusual."""
    pairs = ctx.nums(col)
    if len(pairs) < 8 or col.type == "id":
        return [], None
    s = _stats([v for _, v in pairs])
    iqr = s["q3"] - s["q1"]
    if iqr == 0:
        return [], None
    lo, hi = s["q1"] - 1.5 * iqr, s["q3"] + 1.5 * iqr
    if s["min"] >= 0:
        lo = max(lo, 0.0)
    out = [(i, v) for i, v in pairs if v < lo or v > hi]
    return out, (lo, hi, s["median"], iqr)


def _range_text(col, lo, hi, values_min):
    if lo <= values_min:
        return f"anything above {fmt(hi, col)} is unusual"
    return f"the normal range is about {fmt(lo, col)} to {fmt(hi, col)}"


def a_outliers(ctx: Ctx):
    t = ctx.t
    named = ctx.p.columns("numeric")
    cols = named or [c for c in t.of_kind("numeric")]
    found = []
    for c in cols:
        out, fence = _outliers_in(ctx, c)
        if fence:
            found.append((c, out, fence))
    if not found:
        return _need("I need a number column with enough values to look for outliers.")
    flagged = [(c, o, f) for c, o, f in found if o]
    lab = ctx.label()
    if not flagged:
        names = ", ".join(c.name for c, _, _ in found)
        return _reply(f"No unusual values: everything in {names} lies within the normal range (1.5 × IQR rule).",
                      value="0", code="# IQR rule: below Q1 - 1.5*IQR or above Q3 + 1.5*IQR")
    rows, best = [], None
    for c, out, (lo, hi, med, iqr) in flagged:
        for i, v in sorted(out, key=lambda p: -abs(p[1] - med))[:10]:
            rows.append([lab.raw[i] if lab else f"row {i + 1}", c.name, fmt(v, c), f"{fmt(lo, c)} – {fmt(hi, c)}"])
            z = abs(v - med) / iqr               # how many IQRs from the middle
            if best is None or z > best[0]:
                best = (z, c, i, v, lo, hi)
    _, c, i0, v0, lo0, hi0 = best
    who = lab.raw[i0].strip() if lab else f"Row {i0 + 1}"
    vmin = min(v for _, v in ctx.nums(c))
    n_out = sum(len(o) for _, o, _ in flagged)
    text = (f"I found {n_out} unusual value{'s' if n_out != 1 else ''} in {len(flagged)} column{'s' if len(flagged) != 1 else ''}. "
            f"The most extreme is {who}'s {c.phrase} of {fmt(v0, c)}: {_range_text(c, lo0, hi0, vmin)}. "
            "Check whether it's a real value or a typo.")
    return _reply(text, value=str(sum(len(o) for _, o, _ in flagged)),
                  table={"columns": ["row", "column", "value", "normal range"], "rows": rows},
                  chart={"type": "histogram", **_histogram([v for _, v in ctx.nums(c)]), "label": c.phrase},
                  code=f"q1, q3 = df[{_q(c.name)}].quantile([.25, .75])\niqr = q3 - q1\n"
                       f"df[(df[{_q(c.name)}] < q1 - 1.5*iqr) | (df[{_q(c.name)}] > q3 + 1.5*iqr)]")


def a_drivers(ctx: Ctx):
    from .drivers import explain_target
    t = ctx.t
    target = next(iter(ctx.p.columns("numeric", "group")), None)
    if target is None:
        target = t.main_numeric()
        if target is None:
            return _need("Tell me which column to explain, for example 'what drives price?'.")
        ctx.notes.append(f"You didn't name a column, so I explained '{target.name}'.")
    return explain_target(ctx, target)


def a_describe_column(ctx: Ctx):
    t = ctx.t
    col = next((m.column for m in ctx.p.mentions if m.kind in ("column", "implicit") and m.column), None)
    if col is None:
        return a_overview(ctx)
    info = C.TYPES[col.type]
    present = col.present()
    head = (f"'{col.name}' looks like {info['label'].lower()} ({col.confidence:.0%} sure). {info['about']} "
            f"{len(present):,} of {len(col.raw):,} rows have a value")
    head += f" ({len(col.raw) - len(present)} missing)." if len(present) < len(col.raw) else "."
    if col.kind == "numeric":
        reply = a_distribution(ctx_for(ctx, col))
        reply["answer"] = head + " " + reply["answer"]
        return reply
    if col.kind == "time" and col.dates:
        ds = [d for d in col.dates if d is not None]
        text = head + f" They run from {min(ds).date()} to {max(ds).date()}."
        return _reply(text, code=f"pd.to_datetime(df[{_q(col.name)}]).describe()")
    if col.kind in ("group", "label"):
        counts = Counter(v.strip() for v in present)
        top = counts.most_common(8)
        text = head + f" There are {len(counts):,} different values; the most common is {top[0][0]} ({top[0][1]:,} rows)."
        chart = {"type": "bar", "labels": [k for k, _ in top], "values": [v for _, v in top], "label": "rows"} if col.kind == "group" else None
        return _reply(text, chart=chart, table={"columns": [col.name, "rows"], "rows": [list(x) for x in top]},
                      code=f"df[{_q(col.name)}].value_counts()")
    words = [len(v.split()) for v in present]
    text = head + f" Entries are {sum(words) / max(len(words), 1):.1f} words long on average."
    return _reply(text, table={"columns": ["example"], "rows": [[v] for v in present[:5]]},
                  code=f"df[{_q(col.name)}].str.split().str.len().describe()")


def ctx_for(ctx: Ctx, col: Column) -> Ctx:
    """A copy of ctx whose only named column is `col` (keeps the filters)."""
    from .questions import Mention, Parsed
    p = Parsed(ctx.p.question, ctx.p.tokens, [Mention(0, 0, "column", col)] + ctx.p.values(), ctx.p.delex)
    new = Ctx(ctx.t, p, ctx.intent)
    new.idx = ctx.idx
    return new


def a_show_rows(ctx: Ctx):
    t = ctx.t
    n = len(ctx.idx)
    limit = 25
    for m in ctx.p.numbers():
        if m.start not in ctx.used_numbers and float(m.value).is_integer() and 1 <= m.value <= 200:
            limit = int(m.value)
            break
    if not ctx.filters:
        limit = min(limit, 10)
        text = f"Here are the first {min(limit, n)} of {_plural(len(t.rows), t.entity)}."
    else:
        text = f"{_plural(n, t.entity)} {'matches' if n == 1 else 'match'} {' and '.join(ctx.filters)}." + (f" Showing the first {limit}." if n > limit else "")
    rows = [t.rows[i] for i in ctx.idx[:limit]]
    return _reply(text, value=f"{n:,}", table={"columns": t.header, "rows": rows},
                  code=f"{ctx.df()}.head({limit})")


HANDLERS = {
    "overview": a_overview, "count_rows": a_count_rows, "count_by": a_count_by, "average": a_average,
    "total": a_total, "highest": a_highest, "lowest": a_lowest, "rank": a_rank,
    "distribution": a_distribution, "correlation": a_correlation, "trend": a_trend,
    "unique_values": a_unique_values, "missing": a_missing, "outliers": a_outliers,
    "drivers": a_drivers, "describe_column": a_describe_column, "show_rows": a_show_rows,
}


def answer(table: Table, parsed: Parsed, intent: str) -> dict:
    ctx = Ctx(table, parsed, intent)
    reply = HANDLERS[intent](ctx)
    reply["notes"] = list(dict.fromkeys(ctx.notes + reply.get("notes", [])))
    reply["filters"] = ctx.filters
    reply["matched_rows"] = len(ctx.idx)
    if reply.get("code"):
        reply["code"] = "import pandas as pd\ndf = pd.read_csv(" + repr(table.name) + ")\n" + \
            reply["code"].replace("df = pd.read_csv(...)\n", "")
    return reply


__all__ = ["answer", "fmt", "HANDLERS"]
