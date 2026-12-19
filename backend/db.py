"""SQL storage (SQLite) for employees, TechKnowledge articles and saved BDAI scripts.

SQLite ships with Python, so the database is a single file in ``data/``
and needs no separate server. Every method opens its own short-lived
connection, which keeps things safe when the web server is multi-threaded.
"""

import csv
import io
import re
import sqlite3
from contextlib import contextmanager
from datetime import date
from pathlib import Path

from . import PROJECTS

DEFAULT_DB_PATH = Path(__file__).resolve().parent.parent / "data" / "app.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS employees (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    first_name  TEXT NOT NULL,
    last_name   TEXT NOT NULL,
    email       TEXT NOT NULL UNIQUE,
    department  TEXT NOT NULL,
    role        TEXT NOT NULL,
    salary      REAL NOT NULL CHECK (salary >= 0),
    hire_date   TEXT NOT NULL,
    project     TEXT NOT NULL DEFAULT '',
    created_at  TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    manager_id  INTEGER REFERENCES employees(id)
);

CREATE TABLE IF NOT EXISTS articles (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    title       TEXT NOT NULL,
    category    TEXT NOT NULL,
    tags        TEXT NOT NULL DEFAULT '',
    body        TEXT NOT NULL,
    created_at  TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at  TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- DSL Studio's "My scripts": each person's saved BDAI Script programs,
-- which `import name` can load.
CREATE TABLE IF NOT EXISTS bdai_scripts (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL,
    name        TEXT NOT NULL,
    source      TEXT NOT NULL,
    updated_at  TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (user_id, name)
);
"""

# Sample rows so the app has something to show on first run.
SAMPLE_EMPLOYEES = [
    ("Aarav", "Sharma", "aarav.sharma@example.com", "Engineering", "Backend Developer", 72000, "2021-03-15", "DatabellSoftwareLabs"),
    ("Priya", "Patel", "priya.patel@example.com", "Data Science", "Data Scientist", 81000, "2020-07-01", "Mathopea"),
    ("Rohan", "Das", "rohan.das@example.com", "Research", "Research Scientist", 76000, "2019-11-20", "Experimentium"),
    ("Ananya", "Iyer", "ananya.iyer@example.com", "Engineering", "Frontend Developer", 68000, "2022-01-10", "TechEnhance"),
    ("Vikram", "Singh", "vikram.singh@example.com", "Engineering", "Tech Lead", 98000, "2017-05-08", "DatabellSoftwareLabs"),
    ("Meera", "Nair", "meera.nair@example.com", "Content", "Technical Writer", 54000, "2023-02-27", "TechKnowledge"),
    ("Kabir", "Mehta", "kabir.mehta@example.com", "Data Science", "ML Engineer", 88000, "2021-09-13", "Mathopea"),
    ("Isha", "Gupta", "isha.gupta@example.com", "Research", "Lab Analyst", 59000, "2022-06-06", "Experimentium"),
    ("Arjun", "Reddy", "arjun.reddy@example.com", "Operations", "DevOps Engineer", 79000, "2020-03-02", "TechEnhance"),
    ("Sara", "Khan", "sara.khan@example.com", "Content", "Knowledge Manager", 63000, "2018-10-15", "TechKnowledge"),
    ("Dev", "Banerjee", "dev.banerjee@example.com", "Engineering", "Database Engineer", 84000, "2019-04-22", "DatabellSoftwareLabs"),
    ("Neha", "Roy", "neha.roy@example.com", "Data Science", "Data Analyst", 61000, "2023-08-01", "Mathopea"),
    ("Aditya", "Kulkarni", "aditya.kulkarni@example.com", "Operations", "Project Manager", 91000, "2016-12-05", "Experimentium"),
    ("Tara", "Joshi", "tara.joshi@example.com", "Engineering", "QA Engineer", 57000, "2024-01-15", "TechEnhance"),
]

# Who reports to whom in the sample data (employee email -> manager email).
SAMPLE_MANAGERS = {
    "vikram.singh@example.com": "aditya.kulkarni@example.com",
    "kabir.mehta@example.com": "aditya.kulkarni@example.com",
    "sara.khan@example.com": "aditya.kulkarni@example.com",
    "rohan.das@example.com": "aditya.kulkarni@example.com",
    "aarav.sharma@example.com": "vikram.singh@example.com",
    "ananya.iyer@example.com": "vikram.singh@example.com",
    "dev.banerjee@example.com": "vikram.singh@example.com",
    "tara.joshi@example.com": "vikram.singh@example.com",
    "arjun.reddy@example.com": "vikram.singh@example.com",
    "priya.patel@example.com": "kabir.mehta@example.com",
    "neha.roy@example.com": "kabir.mehta@example.com",
    "meera.nair@example.com": "sara.khan@example.com",
    "isha.gupta@example.com": "rohan.das@example.com",
}

SAMPLE_ARTICLES = [
    ("Getting started with SQL", "DatabellSoftwareLabs", "sql, databases, beginner",
     "SQL (Structured Query Language) is how we talk to relational databases.\n\n"
     "Try this in the SQL console:\n\nSELECT department, COUNT(*) AS people, ROUND(AVG(salary)) AS avg_salary\n"
     "FROM employees\nGROUP BY department\nORDER BY avg_salary DESC;"),
    ("What is a harmonic number?", "Mathopea", "math, series",
     "The n-th harmonic number is H(n) = 1 + 1/2 + 1/3 + ... + 1/n.\n\n"
     "It grows without bound, but very slowly: H(n) is close to ln(n) + 0.5772 "
     "(the Euler-Mascheroni constant)."),
    ("Monte Carlo methods", "Experimentium", "simulation, probability",
     "A Monte Carlo method answers a question by running many random trials.\n\n"
     "To estimate pi, scatter random points in a square: the fraction landing "
     "inside the quarter circle approaches pi/4."),
    ("How this app is built", "TechKnowledge", "architecture, python, javascript",
     "Backend: Python (standard library http.server) exposes a JSON API under /api/.\n"
     "Storage: SQLite, a file-based SQL database.\n"
     "Frontend: HTML for structure, CSS for styling, JavaScript (fetch) to call the API "
     "and draw charts on <canvas>."),
    ("Hashing vs encoding", "TechEnhance", "security, tools",
     "Base64 is an encoding: anyone can reverse it. It is not encryption.\n\n"
     "A hash such as SHA-256 is one-way: you cannot get the input back from it. "
     "Use it to check that data has not changed."),
]

EMPLOYEE_FIELDS = ["first_name", "last_name", "email", "department", "role",
                   "salary", "hire_date", "project", "manager_id"]
EMPLOYEE_SORTS = {"id", "first_name", "last_name", "email", "department",
                  "role", "salary", "hire_date", "project"}
ARTICLE_CATEGORIES = PROJECTS + ["General"]
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
QUERY_ROW_LIMIT = 500
# Tables the SQL console must never read: password hashes, login sessions,
# and each person's own saved scripts.
PRIVATE_TABLES = {"users", "sessions", "bdai_scripts"}
SCRIPT_NAME_MAX = 60
SCRIPT_SOURCE_MAX = 50_000
SCRIPTS_PER_USER = 200


class ValidationError(ValueError):
    """Raised when submitted data is not valid."""


class NotFound(LookupError):
    """Raised when a row does not exist."""


def _text(data, field, max_len=120, required=True):
    value = str(data.get(field, "") or "").strip()
    if required and not value:
        raise ValidationError(f"'{field}' is required")
    if len(value) > max_len:
        raise ValidationError(f"'{field}' must be at most {max_len} characters")
    return value


def validate_employee(data: dict) -> dict:
    clean = {
        "first_name": _text(data, "first_name", 60),
        "last_name": _text(data, "last_name", 60),
        "email": _text(data, "email", 120).lower(),
        "department": _text(data, "department", 60),
        "role": _text(data, "role", 80),
        "project": _text(data, "project", 60, required=False),
    }
    if not EMAIL_RE.match(clean["email"]):
        raise ValidationError("'email' is not a valid email address")
    if clean["project"] and clean["project"] not in PROJECTS:
        raise ValidationError(f"'project' must be one of: {', '.join(PROJECTS)}")
    try:
        clean["salary"] = round(float(data.get("salary")), 2)
    except (TypeError, ValueError):
        raise ValidationError("'salary' must be a number") from None
    if not 0 <= clean["salary"] <= 100_000_000:
        raise ValidationError("'salary' must be between 0 and 100,000,000")
    try:
        clean["hire_date"] = date.fromisoformat(str(data.get("hire_date", ""))).isoformat()
    except ValueError:
        raise ValidationError("'hire_date' must be a date like 2024-01-31") from None
    manager = data.get("manager_id")
    if manager in (None, ""):
        clean["manager_id"] = None
    else:
        try:
            clean["manager_id"] = int(manager)
        except (TypeError, ValueError):
            raise ValidationError("'manager_id' must be an employee id") from None
    return clean


def validate_article(data: dict) -> dict:
    clean = {
        "title": _text(data, "title", 150),
        "category": _text(data, "category", 60),
        "tags": _text(data, "tags", 200, required=False),
        "body": _text(data, "body", 20_000),
    }
    if clean["category"] not in ARTICLE_CATEGORIES:
        raise ValidationError(
            f"'category' must be one of: {', '.join(ARTICLE_CATEGORIES)}")
    # Normalise tags: "a,  b ,a" -> "a, b"
    tags = []
    for tag in clean["tags"].split(","):
        tag = tag.strip().lower()
        if tag and tag not in tags:
            tags.append(tag)
    clean["tags"] = ", ".join(tags)
    return clean


class Database:
    def __init__(self, path=DEFAULT_DB_PATH):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.setup()

    @contextmanager
    def connect(self):
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def setup(self):
        """Create tables, and fill them with sample rows if they are empty."""
        with self.connect() as conn:
            conn.executescript(SCHEMA)
            columns = {r["name"] for r in conn.execute("PRAGMA table_info(employees)")}
            # Databases made before the org chart existed get the new column,
            # and the sample people get their sample managers.
            add_managers = "manager_id" not in columns
            if add_managers:
                conn.execute("ALTER TABLE employees ADD COLUMN manager_id INTEGER"
                             " REFERENCES employees(id)")
            if conn.execute("SELECT COUNT(*) FROM employees").fetchone()[0] == 0:
                conn.executemany(
                    "INSERT INTO employees (first_name, last_name, email, department,"
                    " role, salary, hire_date, project) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    SAMPLE_EMPLOYEES)
                add_managers = True
            # "BDAI Mathopea" became "Mathopea": BDAI is the parent company.
            conn.execute("UPDATE employees SET project = 'Mathopea' WHERE project = 'BDAI Mathopea'")
            conn.execute("UPDATE articles SET category = 'Mathopea' WHERE category = 'BDAI Mathopea'")
            if add_managers:
                conn.executemany(
                    "UPDATE employees SET manager_id ="
                    " (SELECT id FROM employees WHERE email = ?) WHERE email = ?",
                    [(boss, person) for person, boss in SAMPLE_MANAGERS.items()])
            if conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0] == 0:
                conn.executemany(
                    "INSERT INTO articles (title, category, tags, body) VALUES (?, ?, ?, ?)",
                    SAMPLE_ARTICLES)

    # ------------------------------------------------------------------ employees

    def list_employees(self, search="", department="", project="",
                       sort="id", order="asc", limit=50, offset=0):
        where, params = [], []
        if search:
            like = f"%{search}%"
            where.append("(first_name LIKE ? OR last_name LIKE ? OR email LIKE ? OR role LIKE ?)")
            params += [like] * 4
        if department:
            where.append("department = ?")
            params.append(department)
        if project:
            where.append("project = ?")
            params.append(project)
        where_sql = f"WHERE {' AND '.join(where)}" if where else ""
        # Column names cannot be SQL parameters, so they come from a whitelist.
        sort = sort if sort in EMPLOYEE_SORTS else "id"
        order = "DESC" if str(order).lower() == "desc" else "ASC"
        limit = max(1, min(int(limit), 500))
        offset = max(0, int(offset))

        with self.connect() as conn:
            total = conn.execute(f"SELECT COUNT(*) FROM employees {where_sql}", params).fetchone()[0]
            rows = conn.execute(
                f"SELECT * FROM employees {where_sql} ORDER BY {sort} {order}, id ASC"
                " LIMIT ? OFFSET ?", params + [limit, offset]).fetchall()
            items = self._with_manager_names(conn, rows)
        return {"total": total, "items": items}

    @staticmethod
    def _with_manager_names(conn, rows):
        names = {r["id"]: f"{r['first_name']} {r['last_name']}" for r in conn.execute(
            "SELECT id, first_name, last_name FROM employees")}
        items = []
        for row in rows:
            item = dict(row)
            item["manager_name"] = names.get(item.get("manager_id"), "")
            items.append(item)
        return items

    def get_employee(self, employee_id: int) -> dict:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM employees WHERE id = ?", (employee_id,)).fetchone()
            if row is None:
                raise NotFound(f"Employee {employee_id} not found")
            return self._with_manager_names(conn, [row])[0]

    def employee_names(self) -> list:
        """Everyone's id and name, for choosing a manager."""
        with self.connect() as conn:
            return [dict(r) for r in conn.execute(
                "SELECT id, first_name || ' ' || last_name AS name, role FROM employees"
                " ORDER BY first_name, last_name")]

    @staticmethod
    def _check_manager(conn, employee_id, manager_id):
        """A manager must exist, and must not be the person or one of their reports."""
        if manager_id is None:
            return
        if manager_id == employee_id:
            raise ValidationError("Someone cannot be their own manager")
        bosses = dict(conn.execute("SELECT id, manager_id FROM employees").fetchall())
        if manager_id not in bosses:
            raise ValidationError(f"Manager {manager_id} does not exist")
        seen, current = set(), manager_id
        while current is not None and current not in seen:
            if current == employee_id:
                raise ValidationError(
                    "That manager reports to this person, which would make a loop")
            seen.add(current)
            current = bosses.get(current)

    def create_employee(self, data: dict) -> dict:
        clean = validate_employee(data)
        try:
            with self.connect() as conn:
                self._check_manager(conn, None, clean["manager_id"])
                cur = conn.execute(
                    f"INSERT INTO employees ({', '.join(EMPLOYEE_FIELDS)})"
                    f" VALUES ({', '.join('?' * len(EMPLOYEE_FIELDS))})",
                    [clean[f] for f in EMPLOYEE_FIELDS])
                new_id = cur.lastrowid
        except sqlite3.IntegrityError:
            raise ValidationError("An employee with this email already exists") from None
        return self.get_employee(new_id)

    def update_employee(self, employee_id: int, data: dict) -> dict:
        self.get_employee(employee_id)
        clean = validate_employee(data)
        try:
            with self.connect() as conn:
                self._check_manager(conn, employee_id, clean["manager_id"])
                conn.execute(
                    f"UPDATE employees SET {', '.join(f + ' = ?' for f in EMPLOYEE_FIELDS)}"
                    " WHERE id = ?", [clean[f] for f in EMPLOYEE_FIELDS] + [employee_id])
        except sqlite3.IntegrityError:
            raise ValidationError("An employee with this email already exists") from None
        return self.get_employee(employee_id)

    def delete_employee(self, employee_id: int):
        with self.connect() as conn:
            row = conn.execute("SELECT manager_id FROM employees WHERE id = ?",
                               (employee_id,)).fetchone()
            if row is None:
                raise NotFound(f"Employee {employee_id} not found")
            # Their reports move up to their manager rather than being left orphaned.
            conn.execute("UPDATE employees SET manager_id = ? WHERE manager_id = ?",
                         (row["manager_id"], employee_id))
            conn.execute("DELETE FROM employees WHERE id = ?", (employee_id,))

    def all_employees(self) -> list:
        with self.connect() as conn:
            return [dict(r) for r in conn.execute("SELECT * FROM employees ORDER BY id")]

    def employee_stats(self) -> dict:
        with self.connect() as conn:
            summary = dict(conn.execute(
                "SELECT COUNT(*) AS count, ROUND(AVG(salary), 2) AS avg_salary,"
                " MIN(salary) AS min_salary, MAX(salary) AS max_salary,"
                " COUNT(DISTINCT department) AS departments FROM employees").fetchone())
            by_department = [dict(r) for r in conn.execute(
                "SELECT department, COUNT(*) AS count, ROUND(AVG(salary), 2) AS avg_salary"
                " FROM employees GROUP BY department ORDER BY count DESC, department")]
            by_project = [dict(r) for r in conn.execute(
                "SELECT CASE WHEN project = '' THEN 'Unassigned' ELSE project END AS project,"
                " COUNT(*) AS count FROM employees GROUP BY 1 ORDER BY count DESC, 1")]
            hires_by_year = [dict(r) for r in conn.execute(
                "SELECT substr(hire_date, 1, 4) AS year, COUNT(*) AS count"
                " FROM employees GROUP BY year ORDER BY year")]
            departments = [r[0] for r in conn.execute(
                "SELECT DISTINCT department FROM employees ORDER BY department")]
        return {"summary": summary, "by_department": by_department,
                "by_project": by_project, "hires_by_year": hires_by_year,
                "departments": departments}

    def employees_csv(self) -> str:
        with self.connect() as conn:
            rows = conn.execute("SELECT * FROM employees ORDER BY id").fetchall()
        out = io.StringIO()
        writer = csv.writer(out)
        if rows:
            writer.writerow(rows[0].keys())
            writer.writerows([tuple(r) for r in rows])
        return out.getvalue()

    # ------------------------------------------------------------------ articles

    def list_articles(self, search="", category=""):
        where, params = [], []
        if search:
            like = f"%{search}%"
            where.append("(title LIKE ? OR body LIKE ? OR tags LIKE ?)")
            params += [like] * 3
        if category:
            where.append("category = ?")
            params.append(category)
        where_sql = f"WHERE {' AND '.join(where)}" if where else ""
        with self.connect() as conn:
            rows = conn.execute(
                f"SELECT * FROM articles {where_sql} ORDER BY updated_at DESC, id DESC",
                params).fetchall()
        return [dict(r) for r in rows]

    def get_article(self, article_id: int) -> dict:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM articles WHERE id = ?", (article_id,)).fetchone()
        if row is None:
            raise NotFound(f"Article {article_id} not found")
        return dict(row)

    def create_article(self, data: dict) -> dict:
        clean = validate_article(data)
        with self.connect() as conn:
            cur = conn.execute(
                "INSERT INTO articles (title, category, tags, body) VALUES (?, ?, ?, ?)",
                (clean["title"], clean["category"], clean["tags"], clean["body"]))
            new_id = cur.lastrowid
        return self.get_article(new_id)

    def update_article(self, article_id: int, data: dict) -> dict:
        self.get_article(article_id)
        clean = validate_article(data)
        with self.connect() as conn:
            conn.execute(
                "UPDATE articles SET title = ?, category = ?, tags = ?, body = ?,"
                " updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                (clean["title"], clean["category"], clean["tags"], clean["body"], article_id))
        return self.get_article(article_id)

    def delete_article(self, article_id: int):
        with self.connect() as conn:
            cur = conn.execute("DELETE FROM articles WHERE id = ?", (article_id,))
        if cur.rowcount == 0:
            raise NotFound(f"Article {article_id} not found")

    # ------------------------------------------------------------- saved BDAI scripts

    def list_scripts(self, user_id: int) -> list:
        with self.connect() as conn:
            rows = conn.execute("SELECT id, name, source, updated_at FROM bdai_scripts"
                                " WHERE user_id = ? ORDER BY name COLLATE NOCASE", (user_id,)).fetchall()
        return [dict(r) for r in rows]

    def save_script(self, user_id: int, data: dict) -> dict:
        """Save a script under a name, replacing one of yours with the same name."""
        name = " ".join(str(data.get("name") or "").split())
        source = data.get("source")
        if not name:
            raise ValidationError("Give the script a name")
        if len(name) > SCRIPT_NAME_MAX:
            raise ValidationError(f"Script names can be at most {SCRIPT_NAME_MAX} characters")
        if not isinstance(source, str):
            raise ValidationError("'source' must be text")
        if len(source) > SCRIPT_SOURCE_MAX:
            raise ValidationError(f"Scripts can be at most {SCRIPT_SOURCE_MAX:,} characters")
        with self.connect() as conn:
            exists = conn.execute("SELECT 1 FROM bdai_scripts WHERE user_id = ? AND name = ?",
                                  (user_id, name)).fetchone()
            if exists:
                conn.execute("UPDATE bdai_scripts SET source = ?, updated_at = CURRENT_TIMESTAMP"
                             " WHERE user_id = ? AND name = ?", (source, user_id, name))
            else:
                count = conn.execute("SELECT COUNT(*) FROM bdai_scripts WHERE user_id = ?",
                                     (user_id,)).fetchone()[0]
                if count >= SCRIPTS_PER_USER:
                    raise ValidationError(f"You can keep at most {SCRIPTS_PER_USER} scripts; delete one first")
                conn.execute("INSERT INTO bdai_scripts (user_id, name, source) VALUES (?, ?, ?)",
                             (user_id, name, source))
            row = conn.execute("SELECT id, name, source, updated_at FROM bdai_scripts"
                               " WHERE user_id = ? AND name = ?", (user_id, name)).fetchone()
        return dict(row)

    def delete_script(self, user_id: int, script_id: int) -> dict:
        with self.connect() as conn:
            row = conn.execute("SELECT id, name FROM bdai_scripts WHERE id = ? AND user_id = ?",
                               (script_id, user_id)).fetchone()
            if row is None:                 # someone else's script is "not found" too
                raise NotFound(f"Script {script_id} not found")
            conn.execute("DELETE FROM bdai_scripts WHERE id = ?", (script_id,))
        return dict(row)

    def count_articles(self) -> int:
        with self.connect() as conn:
            return conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]

    # ------------------------------------------------------------------ SQL console

    def run_readonly_query(self, sql: str) -> dict:
        """Run a SELECT typed by the user, with no way to change the data.

        Three guards: the connection is opened read-only, an authorizer only
        allows reading, and a progress handler stops runaway queries.
        """
        sql = (sql or "").strip()
        if not sql:
            raise ValidationError("Type a SQL query first")
        if len(sql) > 5000:
            raise ValidationError("Query is too long (5000 characters max)")

        allowed = {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION}
        # Allow WITH RECURSIVE; the progress handler stops one that runs away.
        if hasattr(sqlite3, "SQLITE_RECURSIVE"):
            allowed.add(sqlite3.SQLITE_RECURSIVE)

        def authorizer(action, arg1, *_):
            if action == sqlite3.SQLITE_READ and str(arg1).lower() in PRIVATE_TABLES:
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK if action in allowed else sqlite3.SQLITE_DENY

        steps = {"n": 0}

        def progress():
            steps["n"] += 1
            return 1 if steps["n"] > 2000 else 0  # non-zero aborts the query

        conn = sqlite3.connect(f"{self.path.resolve().as_uri()}?mode=ro", uri=True)
        try:
            conn.set_authorizer(authorizer)
            conn.set_progress_handler(progress, 1000)
            try:
                cur = conn.execute(sql)
                rows = cur.fetchmany(QUERY_ROW_LIMIT + 1)
            except (sqlite3.Warning, sqlite3.ProgrammingError):
                raise ValidationError("Run one statement at a time") from None
            except sqlite3.OperationalError as exc:
                message = str(exc)
                if "interrupted" in message:
                    message = "Query took too long and was stopped"
                elif "prohibited" in message or "access to" in message:
                    message = "The users and sessions tables are private"
                elif "not authorized" in message:
                    message = "Only SELECT queries are allowed in the console"
                raise ValidationError(message) from None
            except sqlite3.DatabaseError as exc:
                raise ValidationError(str(exc)) from None
            columns = [d[0] for d in cur.description] if cur.description else []
        finally:
            conn.close()
        truncated = len(rows) > QUERY_ROW_LIMIT
        return {"columns": columns, "rows": [list(r) for r in rows[:QUERY_ROW_LIMIT]],
                "truncated": truncated}

    def table_info(self) -> list:
        """Describe the tables so the SQL console can show what to query."""
        with self.connect() as conn:
            tables = [r[0] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
                " AND name NOT LIKE 'sqlite_%' ORDER BY name") if r[0] not in PRIVATE_TABLES]
            return [{"table": t, "columns": [
                {"name": c["name"], "type": c["type"]}
                for c in conn.execute(f"PRAGMA table_info({t})")]} for t in tables]
