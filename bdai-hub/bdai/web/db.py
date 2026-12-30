"""
bdai.web.db -- SQLite persistence with migrations.

SQLite is a full SQL database stored in a single file, and it ships with
Python (`import sqlite3`).  Perfect for learning and for small apps --
and the SQL you write here works almost unchanged on PostgreSQL/MySQL.

Concepts on show:
  * PARAMETERISED QUERIES:  db.query("... WHERE id = ?", (user_id,))
    NEVER build SQL with f-strings from user input -- that is how
    "SQL injection" attacks happen.  The `?` placeholder makes the driver
    escape values safely.
  * MIGRATIONS: an ordered list of schema changes.  The database remembers
    which ones already ran (in `schema_version`), so upgrading an existing
    database is automatic and repeatable.
  * THREAD SAFETY: our server handles requests on many threads; a lock
    makes sure only one thread uses the connection at a time.
"""

from __future__ import annotations

import os
import sqlite3
import threading
import time
from contextlib import contextmanager

MIGRATIONS = [
    # 1: users & sessions -- the login system
    """
    CREATE TABLE users (
        id            INTEGER PRIMARY KEY AUTOINCREMENT,
        username      TEXT NOT NULL UNIQUE COLLATE NOCASE,
        display_name  TEXT NOT NULL,
        password_hash TEXT NOT NULL,
        role          TEXT NOT NULL DEFAULT 'user',
        created_at    REAL NOT NULL,
        last_login    REAL
    );
    CREATE TABLE sessions (
        token_hash  TEXT PRIMARY KEY,
        user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        created_at  REAL NOT NULL,
        expires_at  REAL NOT NULL,
        user_agent  TEXT,
        ip          TEXT
    );
    CREATE INDEX idx_sessions_user ON sessions(user_id);
    """,
    # 2: productivity apps
    """
    CREATE TABLE notes (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        title       TEXT NOT NULL,
        body        TEXT NOT NULL DEFAULT '',
        pinned      INTEGER NOT NULL DEFAULT 0,
        tags        TEXT NOT NULL DEFAULT '',
        created_at  REAL NOT NULL,
        updated_at  REAL NOT NULL
    );
    CREATE TABLE tasks (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        title       TEXT NOT NULL,
        status      TEXT NOT NULL DEFAULT 'todo',
        priority    INTEGER NOT NULL DEFAULT 2,
        due         TEXT,
        created_at  REAL NOT NULL,
        updated_at  REAL NOT NULL
    );
    CREATE INDEX idx_notes_user ON notes(user_id);
    CREATE INDEX idx_tasks_user ON tasks(user_id);
    """,
    # 3: AI artefacts -- trained models and saved DSL scripts
    """
    CREATE TABLE models (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        name        TEXT NOT NULL,
        algorithm   TEXT NOT NULL,
        dataset     TEXT NOT NULL,
        task        TEXT NOT NULL,
        metrics     TEXT NOT NULL,
        params      TEXT NOT NULL,
        blob        TEXT NOT NULL,
        created_at  REAL NOT NULL
    );
    CREATE TABLE scripts (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        name        TEXT NOT NULL,
        source      TEXT NOT NULL,
        updated_at  REAL NOT NULL,
        UNIQUE(user_id, name)
    );
    """,
    # 4: activity log + learning progress
    """
    CREATE TABLE activity (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id     INTEGER REFERENCES users(id) ON DELETE CASCADE,
        kind        TEXT NOT NULL,
        detail      TEXT NOT NULL DEFAULT '',
        created_at  REAL NOT NULL
    );
    CREATE INDEX idx_activity_user ON activity(user_id, created_at);
    CREATE TABLE lesson_progress (
        user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        slug        TEXT NOT NULL,
        completed_at REAL NOT NULL,
        PRIMARY KEY (user_id, slug)
    );
    """,
    # 5: Code Playground -- saved Python, web (HTML + CSS + JS) and JavaScript code
    """
    CREATE TABLE snippets (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        lang        TEXT NOT NULL,
        name        TEXT NOT NULL,
        files       TEXT NOT NULL,
        updated_at  REAL NOT NULL,
        UNIQUE(user_id, lang, name)
    );
    """,
    # 6: BDAI Script's store -> { ... }: values kept between runs, for good
    """
    CREATE TABLE dsl_store (
        user_id     INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
        data        TEXT NOT NULL,
        updated_at  REAL NOT NULL
    );
    """,
]


class Database:
    def __init__(self, path: str):
        self.path = path
        if path != ":memory:":
            os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row          # rows behave like dicts
        self.conn.execute("PRAGMA foreign_keys = ON")
        if path != ":memory:":
            self.conn.execute("PRAGMA journal_mode = WAL")   # better concurrency
        self.lock = threading.RLock()
        self.listeners: list = []                    # called after every write (see on_change)
        self.migrate()

    # -- schema -------------------------------------------------------------
    def migrate(self) -> int:
        with self.lock:
            self.conn.execute("CREATE TABLE IF NOT EXISTS schema_version (version INTEGER)")
            row = self.conn.execute("SELECT MAX(version) AS v FROM schema_version").fetchone()
            current = row["v"] or 0
            for version, sql in enumerate(MIGRATIONS, start=1):
                if version > current:
                    with self.conn:                  # one transaction per migration
                        self.conn.executescript(sql)
                        self.conn.execute("INSERT INTO schema_version VALUES (?)", (version,))
            return len(MIGRATIONS)

    # -- queries ------------------------------------------------------------
    def query(self, sql: str, params=()) -> list[dict]:
        """SELECT many rows -> list of dicts."""
        with self.lock:
            return [dict(r) for r in self.conn.execute(sql, params).fetchall()]

    def one(self, sql: str, params=()) -> dict | None:
        """SELECT a single row -> dict or None."""
        with self.lock:
            row = self.conn.execute(sql, params).fetchone()
            return dict(row) if row else None

    def scalar(self, sql: str, params=()):
        with self.lock:
            row = self.conn.execute(sql, params).fetchone()
            return row[0] if row else None

    def execute(self, sql: str, params=()) -> int:
        """INSERT/UPDATE/DELETE in its own transaction -> lastrowid (or rowcount)."""
        with self.lock, self.conn:
            cur = self.conn.execute(sql, params)
            result = cur.lastrowid if sql.lstrip().upper().startswith("INSERT") else cur.rowcount
        self._changed()
        return result

    @contextmanager
    def transaction(self):
        """Group several statements: all succeed or none do (atomicity)."""
        with self.lock, self.conn:
            yield self.conn
        self._changed()

    # -- change notifications -----------------------------------------------
    def on_change(self, callback):
        """Call `callback()` after every committed write (the backup uses this)."""
        self.listeners.append(callback)

    def _changed(self):
        for callback in self.listeners:
            callback()

    def log(self, user_id, kind: str, detail: str = ""):
        self.execute("INSERT INTO activity (user_id, kind, detail, created_at) VALUES (?, ?, ?, ?)",
                     (user_id, kind, detail[:300], time.time()))

    def table_counts(self) -> dict:
        tables = ["users", "sessions", "notes", "tasks", "models", "scripts", "snippets", "activity"]
        return {t: self.scalar(f"SELECT COUNT(*) FROM {t}") for t in tables}  # names are constants

    def close(self):
        with self.lock:
            self.conn.close()
