"""
bdai.brain.table -- A parsed CSV plus what the Data Brain understood about it.

`Table` is the shared object: the column model fills in each column's
meaning, the question model looks up column names and values in it, and
the answer engine computes on its parsed numbers and dates.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field

from . import columns as C


@dataclass(eq=False)
class Column:
    name: str
    index: int
    type: str = "category"
    confidence: float = 0.0
    alternatives: list = field(default_factory=list)
    raw: list = field(default_factory=list)
    numbers: list = field(default_factory=list)      # float or None per row
    dates: list = field(default_factory=list)        # datetime or None per row
    date_format: str | None = None
    tokens: list = field(default_factory=list)       # header words
    values: list = field(default_factory=list)       # distinct values (group/label columns)

    @property
    def kind(self) -> str:
        return C.TYPES[self.type]["kind"]

    @property
    def label(self) -> str:
        return C.TYPES[self.type]["label"]

    @property
    def phrase(self) -> str:
        """How to say this column in a sentence: 'unit_price' -> 'unit price'."""
        return " ".join(re.findall(r"[A-Za-z0-9]+", C._CAMEL.sub(" ", self.name))).lower() or self.name

    def present(self):
        return [v for v in self.raw if not C.is_missing(v)]


class Table:
    def __init__(self, header: list[str], rows: list[list[str]], name: str = "data.csv"):
        self.header = header
        self.rows = rows
        self.name = name
        self.columns = [Column(h, j, raw=[r[j] for r in rows], tokens=C.header_tokens(h))
                        for j, h in enumerate(header)]

    # -- filled in by understand() -----------------------------------------
    def finish(self):
        """Parse numbers and dates once the column meanings are known."""
        for col in self.columns:
            col.numbers = [C.parse_number(v) if not C.is_missing(v) else None for v in col.raw]
            if col.kind == "time":
                col.date_format = C.detect_date_format(col.present())
                if col.date_format:
                    col.dates = [C.parse_date(v, col.date_format) if not C.is_missing(v) else None
                                 for v in col.raw]
                elif col.type == "year":
                    import datetime as dt
                    col.dates = [dt.datetime(int(x), 1, 1) if x is not None and 1 <= x <= 9999 else None
                                 for x in col.numbers]
            if col.kind in ("group", "label"):
                seen = {}
                for v in col.present():
                    v = v.strip()
                    seen[v] = seen.get(v, 0) + 1
                col.values = sorted(seen, key=lambda v: -seen[v])
        return self

    # -- lookups --------------------------------------------------------------
    def of_kind(self, *kinds) -> list[Column]:
        return [c for c in self.columns if c.kind in kinds]

    def of_type(self, *types) -> list[Column]:
        return [c for c in self.columns if c.type in types]

    def find(self, name: str) -> Column | None:
        return next((c for c in self.columns if c.name == name), None)

    @property
    def entity(self) -> str:
        """What one row is: 'employee_id' -> 'employee'; 'sales.csv' -> 'sale'."""
        for col in self.columns:
            if col.type in ("id", "name") and len(col.tokens) >= 1:
                words = [t for t in col.tokens if t not in ("id", "no", "number", "name", "full", "code", "ref", "uid", "first", "last")]
                if words:
                    return words[0]
        stem = os.path.splitext(os.path.basename(self.name))[0].lower()
        words = [C.singular(w) for w in re.findall(r"[a-z]+", stem)
                 if w not in ("data", "dataset", "export", "sample", "file", "table", "csv", "pasted", "upload", "final")]
        return words[-1] if words else "row"

    @property
    def entities(self) -> str:
        e = self.entity
        if e.endswith("s"):
            return e
        if e.endswith("y") and not e.endswith(("ay", "ey", "oy")):
            return e[:-1] + "ies"
        return e + ("es" if e.endswith(("s", "x", "ch", "sh")) else "s")

    def main_numeric(self) -> Column | None:
        """The column people most likely mean by 'the amount'."""
        preferred = ["revenue", "sales", "sale", "total", "amount", "income", "salary", "profit",
                     "spend", "price", "score"]
        for types in (("money",), ("count",), ("score",), ("measure", "percent", "age")):
            cols = [c for c in self.of_type(*types) if any(v is not None for v in c.numbers)]
            if cols:
                rank = lambda c: min((preferred.index(t) for t in c.tokens if t in preferred), default=99)  # noqa: E731
                return min(cols, key=rank)
        return None

    def label_column(self) -> Column | None:
        names = self.of_type("name")
        return names[0] if names else (self.of_type("id") or [None])[0]
