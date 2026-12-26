"""
bdai.brain.samples -- Realistic sample tables to try the Data Brain on.

These are made by hand-written code here, NOT by the training generator in
columns.py, so they also serve as part of the model's honest evaluation:
train.py checks that the column model labels every column below the way a
person would (see EXPECTED_TYPES).
"""

from __future__ import annotations

import csv
import datetime as dt
import io
import random

from . import words as W


def _employees(rng):
    depts = {"Engineering": (95000, 18000), "Sales": (62000, 12000), "Marketing": (68000, 11000),
             "Finance": (78000, 14000), "Support": (48000, 7000), "HR": (58000, 9000)}
    cities = ["London", "Berlin", "Lisbon", "Toronto", "Bangalore", "Austin"]
    header = ["employee_id", "full_name", "department", "city", "hire_date", "age", "salary",
              "performance_rating", "remote", "projects_completed"]
    rows = []
    for i in range(140):
        dept = rng.choices(list(depts), weights=[30, 25, 15, 12, 12, 6])[0]
        mu, sd = depts[dept]
        age = rng.randint(22, 63)
        years = max(0, min(age - 21, int(rng.expovariate(1 / 5))))
        hired = dt.date(2024, 6, 30) - dt.timedelta(days=years * 365 + rng.randrange(365))
        salary = round(mu + 1400 * years + rng.gauss(0, sd) / 2, -2)
        rating = min(5, max(1, round(rng.gauss(3.4 + (0.3 if years > 4 else 0), 0.8))))
        projects = max(0, int(rng.gauss(4 + years * 1.5 + rating, 3)))
        rows.append([f"E{1001 + i}", f"{rng.choice(W.KNOWN_FIRST_NAMES + W.EXTRA_FIRST_NAMES)} {rng.choice(W.LAST_NAMES)}",
                     dept, rng.choice(cities), hired.isoformat(), age, int(salary), rating,
                     rng.choice(["Yes", "No", "No"]), projects])
    rows[17][6] = 412000                     # an outlier for the Brain to find
    rows[40][5] = ""                         # and some missing values
    rows[77][3] = ""
    rows[92][7] = ""
    return header, rows


def _sales(rng):
    products = {"Laptop": 899, "Phone": 649, "Tablet": 429, "Monitor": 219, "Headphones": 129, "Keyboard": 59}
    regions = ["North", "South", "East", "West"]
    header = ["order_id", "order_date", "region", "product", "units", "unit_price", "revenue",
              "discount", "payment_method", "customer_email", "returned"]
    rows = []
    start = dt.date(2023, 1, 1)
    for i in range(360):
        day = start + dt.timedelta(days=int(rng.random() ** 0.8 * 545))
        product = rng.choices(list(products), weights=[14, 22, 12, 16, 24, 12])[0]
        region = rng.choices(regions, weights=[30, 20, 28, 22])[0]
        growth = 1 + (day - start).days / 900
        units = max(1, int(rng.expovariate(1 / (2.2 * growth))) + 1)
        discount = rng.choice([0, 0, 0, 0.05, 0.1, 0.15, 0.2])
        price = products[product]
        revenue = round(units * price * (1 - discount), 2)
        first = rng.choice(W.KNOWN_FIRST_NAMES).lower()
        rows.append([f"ORD-{20001 + i}", day.isoformat(), region, product, units, f"{price:.2f}",
                     f"{revenue:.2f}", f"{int(discount * 100)}%", rng.choice(["Card", "Card", "Wallet", "Bank transfer"]),
                     f"{first}.{rng.choice(W.LAST_NAMES).lower()}@example.com",
                     "TRUE" if rng.random() < 0.06 + discount / 4 else "FALSE"])
    rows.sort(key=lambda r: r[1])
    return header, rows


def _students(rng):
    header = ["student", "class", "study_hours_per_week", "attendance", "sleep_hours",
              "exam_score", "passed", "favourite_subject", "teacher_comment"]
    comments = ["Works hard and asks good questions", "Needs to hand in homework on time",
                "Excellent progress this term!", "Often distracted in class",
                "Shows real talent in problem solving", "Should revise more before tests",
                "A pleasure to teach", "Improving steadily, keep it up"]
    rows = []
    for _ in range(90):
        hours = round(max(0, rng.gauss(9, 4)), 1)
        attendance = min(100, max(40, rng.gauss(88, 9)))
        sleep = round(min(10, max(4, rng.gauss(7.3, 1.0))), 1)
        score = min(100, max(10, round(30 + 2.6 * hours + 0.25 * attendance + 2 * (sleep - 7) + rng.gauss(0, 8))))
        rows.append([f"{rng.choice(W.KNOWN_FIRST_NAMES + W.EXTRA_FIRST_NAMES)} {rng.choice(W.LAST_NAMES)}",
                     rng.choice(["10A", "10B", "11A", "11B"]), hours, f"{attendance:.0f}%", sleep, score,
                     "yes" if score >= 55 else "no", rng.choice(["Math", "Physics", "Biology", "History", "Art", "English"]),
                     rng.choice(comments)])
    return header, rows


SAMPLES = {
    "employees": {"build": _employees, "about": "140 employees: department, city, hire date, age, salary, rating"},
    "sales": {"build": _sales, "about": "360 orders over 18 months: region, product, units, price, revenue"},
    "students": {"build": _students, "about": "90 students: study hours, attendance, sleep and exam scores"},
}

EXPECTED_TYPES = {
    "employees": {"employee_id": "id", "full_name": "name", "department": "category", "city": "place",
                  "hire_date": "date", "age": "age", "salary": "money", "performance_rating": "score",
                  "remote": "boolean", "projects_completed": "count"},
    "sales": {"order_id": "id", "order_date": "date", "region": "place", "product": "category",
              "units": "count", "unit_price": "money", "revenue": "money", "discount": "percent",
              "payment_method": "category", "customer_email": "email", "returned": "boolean"},
    "students": {"student": "name", "class": "category", "study_hours_per_week": "measure",
                 "attendance": "percent", "sleep_hours": "measure", "exam_score": "score",
                 "passed": "boolean", "favourite_subject": "category", "teacher_comment": "text"},
}


def build(name: str, seed: int = 7):
    if name not in SAMPLES:
        raise ValueError(f"Unknown sample {name!r}. Available: {', '.join(SAMPLES)}")
    header, rows = SAMPLES[name]["build"](random.Random(seed))
    return header, [[str(v) for v in r] for r in rows]


def as_csv(name: str) -> str:
    header, rows = build(name)
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\n")
    w.writerow(header)
    w.writerows(rows)
    return out.getvalue()


# Columns with headers and values unlike the training generator's, written
# by hand to check that the model generalises (used only for evaluation).
HANDWRITTEN_COLUMNS = [
    ("Remuneration (EUR)", ["€52,300", "€61,000", "€48,750", "€73,200", "€58,900"], "money"),
    ("Kosten", ["12.50", "8.99", "105.00", "42.10", "7.25"], "money"),
    ("ticket_price", ["£12", "£15", "£9", "£12", "£20", "£15"], "money"),
    ("monthly_fee", ["29", "49", "99", "29", "49", "199"], "money"),
    ("Birthday", ["1990-04-12", "1985-11-30", "2001-07-01", "1978-02-14"], "date"),
    ("Last login", ["03/14/2024", "12/01/2023", "07/22/2024", "01/05/2024"], "date"),
    ("week", ["2024-01-08", "2024-01-15", "2024-01-22", "2024-01-29"], "date"),
    ("Opened", ["5 Mar 2021", "17 Aug 2022", "1 Jan 2023", "30 Nov 2020"], "date"),
    ("Contact person", ["Ingrid Olsen", "Tunde Bakare", "Mei Lin", "Rafael Souza"], "name"),
    ("Driver", ["Lewis Hamilton", "Max Verstappen", "Charles Leclerc", "Lando Norris"], "name"),
    ("HQ", ["Reykjavik", "Lyon", "Osaka", "Porto", "Lyon"], "place"),
    ("Country of origin", ["Peru", "Ghana", "Vietnam", "Peru", "Norway"], "place"),
    ("Station", ["Kings Cross", "Paddington", "Waterloo", "Euston", "Victoria"], "place"),
    ("Mood", ["happy", "sad", "neutral", "happy", "happy", "neutral"], "category"),
    ("Blood type", ["A+", "O-", "B+", "O+", "AB+", "O+"], "category"),
    ("Shirt size", ["M", "L", "S", "M", "XL", "M"], "category"),
    ("Organic?", ["Y", "N", "N", "Y", "N"], "boolean"),
    ("On time", ["true", "false", "true", "true", "false"], "boolean"),
    ("Hit rate", ["0.31", "0.27", "0.45", "0.12", "0.38"], "percent"),
    ("Battery %", ["87", "54", "100", "12", "66"], "percent"),
    ("Players", ["11", "5", "7", "11", "15"], "count"),
    ("No. of complaints", ["0", "3", "1", "12", "0", "2"], "count"),
    ("Followers", ["1204", "88", "53011", "7", "642"], "count"),
    ("Stars", ["4", "5", "3", "5", "4"], "score"),
    ("IMDb", ["7.8", "6.2", "8.9", "5.4", "7.1"], "score"),
    ("Weight (kg)", ["72.4", "65.0", "88.1", "59.3", "79.9"], "measure"),
    ("Temp °C", ["-3.5", "12.1", "24.8", "7.0", "18.4"], "measure"),
    ("lap_time_s", ["83.412", "84.097", "82.990", "85.311"], "measure"),
    ("Years old", ["34", "41", "29", "56", "38"], "age"),
    ("Founded", ["1998", "2004", "1987", "2012", "2019"], "year"),
    ("Season", ["2019", "2020", "2021", "2022", "2023"], "year"),
    ("Contact", ["ana@studio.pt", "j.okoro@firm.ng", "li.wei@uni.cn", "sam@mail.com"], "email"),
    ("Helpline", ["+44 20 7946 0958", "+1 (555) 010-7788", "+91 22 2345 6789", "+61 2 9876 5432"], "phone"),
    ("Source", ["https://news.example.com/a/1", "https://blog.site.io/post", "http://data.gov/x"], "url"),
    ("SKU", ["AB-1022", "AB-1023", "CX-0091", "DD-7712"], "id"),
    ("Patient no.", ["P00121", "P00122", "P00123", "P00124"], "id"),
    ("What could we improve?", ["More vegetarian options please", "Faster checkout at the counter",
                                "Nothing, it was perfect!", "The music was far too loud"], "text"),
    ("Abstract", ["We study the effect of sleep on memory in adults.",
                  "A new method for detecting fraud in payments is proposed.",
                  "This paper reviews twenty years of rainfall data."], "text"),
]
