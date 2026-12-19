"""Interactive data sets: summarise any CSV and fit a straight line."""

import csv
import io
import math
import statistics

MAX_CSV_BYTES = 500_000
MAX_ROWS = 10_000

# Small sample data sets. They are made up for practice and say so.
SAMPLES = {
    "study_hours": {
        "title": "Study hours vs exam score (made-up practice data)",
        "csv": "student,hours,score,sleep_hours\n"
               "A,1,52,8\nB,2,55,7\nC,2.5,61,7.5\nD,3,60,6\nE,4,68,7\nF,4.5,71,8\n"
               "G,5,74,6.5\nH,6,79,7\nI,6.5,83,8\nJ,7,85,6\nK,8,88,7\nL,9,93,7.5\n",
    },
    "city_temperatures": {
        "title": "Monthly average temperature in °C (made-up practice data)",
        "csv": "month,month_number,city_a,city_b\n"
               "Jan,1,18,-2\nFeb,2,21,0\nMar,3,26,5\nApr,4,30,11\nMay,5,33,16\n"
               "Jun,6,32,20\nJul,7,30,23\nAug,8,29,22\nSep,9,29,17\nOct,10,27,11\n"
               "Nov,11,23,5\nDec,12,19,0\n",
    },
}


class DataError(ValueError):
    """Raised for data that cannot be analysed."""


def _number(value):
    try:
        x = float(value.replace(",", "")) if isinstance(value, str) else float(value)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def parse_csv(text: str):
    if not text or not text.strip():
        raise DataError("Paste some CSV data or pick a sample")
    if len(text.encode("utf-8")) > MAX_CSV_BYTES:
        raise DataError("CSV is too large (500 KB max)")
    try:
        dialect = csv.Sniffer().sniff(text[:2000], delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    reader = csv.reader(io.StringIO(text.strip()), dialect)
    rows = [r for r in reader if any(cell.strip() for cell in r)]
    if len(rows) < 2:
        raise DataError("Need a header row and at least one data row")
    header = [h.strip() or f"column_{i + 1}" for i, h in enumerate(rows[0])]
    data = rows[1:MAX_ROWS + 1]
    width = len(header)
    data = [(r + [""] * width)[:width] for r in data]  # pad or trim ragged rows
    return header, data


def _quantile(sorted_values, q):
    if len(sorted_values) == 1:
        return sorted_values[0]
    pos = (len(sorted_values) - 1) * q
    lo, hi = math.floor(pos), math.ceil(pos)
    return sorted_values[lo] + (sorted_values[hi] - sorted_values[lo]) * (pos - lo)


def describe_column(name, cells):
    values = [_number(c) for c in cells if c.strip() != ""]
    numbers = [v for v in values if v is not None]
    missing = sum(1 for c in cells if c.strip() == "")
    # Call a column numeric when nearly all its filled cells are numbers.
    if values and len(numbers) >= 0.9 * len(values):
        s = sorted(numbers)
        return {
            "name": name, "type": "number", "count": len(s), "missing": missing,
            "mean": statistics.fmean(s), "median": statistics.median(s),
            "stdev": statistics.stdev(s) if len(s) > 1 else 0.0,
            "min": s[0], "q1": _quantile(s, 0.25), "q3": _quantile(s, 0.75),
            "max": s[-1], "sum": math.fsum(s),
        }
    texts = [c.strip() for c in cells if c.strip()]
    counts = {}
    for t in texts:
        counts[t] = counts.get(t, 0) + 1
    top = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:5]
    return {"name": name, "type": "text", "count": len(texts), "missing": missing,
            "unique": len(counts), "top": [{"value": v, "count": c} for v, c in top]}


def correlation(xs, ys):
    pairs = [(x, y) for x, y in zip(xs, ys) if x is not None and y is not None]
    if len(pairs) < 3:
        return None
    try:
        return statistics.correlation([p[0] for p in pairs], [p[1] for p in pairs])
    except statistics.StatisticsError:
        return None  # one of the columns is constant


def regression(xs, ys):
    pairs = [(x, y) for x, y in zip(xs, ys) if x is not None and y is not None]
    if len(pairs) < 3:
        raise DataError("Need at least 3 rows with numbers in both columns")
    px, py = [p[0] for p in pairs], [p[1] for p in pairs]
    try:
        slope, intercept = statistics.linear_regression(px, py)
    except statistics.StatisticsError:
        raise DataError("The x column has the same value in every row") from None
    r = correlation(px, py)
    return {"slope": slope, "intercept": intercept,
            "r": r, "r_squared": r * r if r is not None else None,
            "points": [{"x": x, "y": y} for x, y in pairs[:2000]]}


def analyse(text: str, x_column=None, y_column=None) -> dict:
    header, data = parse_csv(text)
    columns = [describe_column(name, [row[i] for row in data])
               for i, name in enumerate(header)]
    numeric = [c["name"] for c in columns if c["type"] == "number"]
    as_numbers = {name: [_number(row[header.index(name)]) for row in data]
                  for name in numeric}

    matrix = [[correlation(as_numbers[a], as_numbers[b]) if a != b else 1.0
               for b in numeric] for a in numeric]

    fit = None
    if len(numeric) >= 2:
        x_column = x_column if x_column in numeric else numeric[0]
        y_column = y_column if y_column in numeric and y_column != x_column else \
            next(n for n in numeric if n != x_column)
        fit = {"x": x_column, "y": y_column,
               **regression(as_numbers[x_column], as_numbers[y_column])}

    return {"rows": len(data), "header": header, "preview": data[:25],
            "columns": columns, "numeric_columns": numeric,
            "correlation": {"columns": numeric, "matrix": matrix},
            "regression": fit}
