"""
bdai.api.productivity_api -- Notes and Tasks: classic CRUD.

CRUD = Create, Read, Update, Delete -- the four things almost every app does,
mapped onto HTTP methods the REST way:

    POST   /api/notes        create      -> 201 Created
    GET    /api/notes        read (list)
    PUT    /api/notes/<id>   update
    DELETE /api/notes/<id>   delete

Note the `AND user_id = ?` in EVERY query: users must only ever see their
own rows.  Forgetting this check is a very common, very serious bug called
IDOR (Insecure Direct Object Reference).
"""

from __future__ import annotations

import re
import time

from ..web import HTTPError

TASK_STATUSES = ("todo", "doing", "done")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _text(value, field, max_len, required=False):
    value = str(value if value is not None else "").strip()
    if required and not value:
        raise HTTPError(400, f"{field} is required", {"field": field})
    if len(value) > max_len:
        raise HTTPError(400, f"{field} is too long (max {max_len})", {"field": field})
    return value


def register(app, ctx):
    db = ctx.db

    # ----------------------------------------------------------------- notes
    def get_note(user_id, note_id):
        row = db.one("SELECT * FROM notes WHERE id = ? AND user_id = ?", (note_id, user_id))
        if row is None:
            raise HTTPError(404, "Note not found")
        return row

    @app.get("/api/notes", auth=True, summary="List notes (?q= searches title, body and tags)")
    def list_notes(req):
        q = req.query.get("q", "").strip()
        sql = "SELECT * FROM notes WHERE user_id = ?"
        params: list = [req.user["id"]]
        if q:
            sql += " AND (title LIKE ? OR body LIKE ? OR tags LIKE ?)"
            like = f"%{q}%"
            params += [like, like, like]
        sql += " ORDER BY pinned DESC, updated_at DESC"
        return {"notes": db.query(sql, params)}

    @app.post("/api/notes", auth=True, summary="Create a note")
    def create_note(req):
        b = req.json_object()
        now = time.time()
        note_id = db.execute(
            "INSERT INTO notes (user_id, title, body, pinned, tags, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (req.user["id"], _text(b.get("title"), "title", 120, True),
             _text(b.get("body"), "body", 50_000), int(bool(b.get("pinned"))),
             _text(b.get("tags"), "tags", 200), now, now))
        return {"note": get_note(req.user["id"], note_id)}, 201

    @app.put("/api/notes/<int:note_id>", auth=True, summary="Update a note")
    def update_note(req, note_id):
        note = get_note(req.user["id"], note_id)
        b = req.json_object()
        db.execute("UPDATE notes SET title = ?, body = ?, pinned = ?, tags = ?, updated_at = ? "
                   "WHERE id = ? AND user_id = ?",
                   (_text(b.get("title", note["title"]), "title", 120, True),
                    _text(b.get("body", note["body"]), "body", 50_000),
                    int(bool(b.get("pinned", note["pinned"]))),
                    _text(b.get("tags", note["tags"]), "tags", 200),
                    time.time(), note_id, req.user["id"]))
        return {"note": get_note(req.user["id"], note_id)}

    @app.delete("/api/notes/<int:note_id>", auth=True, summary="Delete a note")
    def delete_note(req, note_id):
        get_note(req.user["id"], note_id)
        db.execute("DELETE FROM notes WHERE id = ? AND user_id = ?", (note_id, req.user["id"]))
        return {"ok": True}

    # ----------------------------------------------------------------- tasks
    def get_task(user_id, task_id):
        row = db.one("SELECT * FROM tasks WHERE id = ? AND user_id = ?", (task_id, user_id))
        if row is None:
            raise HTTPError(404, "Task not found")
        return row

    def clean_task(b, current=None):
        current = current or {}
        status = b.get("status", current.get("status", "todo"))
        if status not in TASK_STATUSES:
            raise HTTPError(400, f"status must be one of {', '.join(TASK_STATUSES)}")
        try:
            priority = int(b.get("priority", current.get("priority", 2)))
        except (TypeError, ValueError):
            raise HTTPError(400, "priority must be 1, 2 or 3") from None
        if priority not in (1, 2, 3):
            raise HTTPError(400, "priority must be 1 (high), 2 (medium) or 3 (low)")
        due = b.get("due", current.get("due")) or None
        if due is not None and not DATE_RE.match(str(due)):
            raise HTTPError(400, "due must be a date like 2026-12-31")
        title = _text(b.get("title", current.get("title")), "title", 200, True)
        return title, status, priority, due

    @app.get("/api/tasks", auth=True, summary="List tasks")
    def list_tasks(req):
        return {"tasks": db.query("SELECT * FROM tasks WHERE user_id = ? "
                                  "ORDER BY status = 'done', priority, due IS NULL, due, created_at",
                                  (req.user["id"],))}

    @app.post("/api/tasks", auth=True, summary="Create a task")
    def create_task(req):
        title, status, priority, due = clean_task(req.json_object())
        now = time.time()
        task_id = db.execute(
            "INSERT INTO tasks (user_id, title, status, priority, due, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)", (req.user["id"], title, status, priority, due, now, now))
        return {"task": get_task(req.user["id"], task_id)}, 201

    @app.put("/api/tasks/<int:task_id>", auth=True, summary="Update a task (e.g. move to done)")
    def update_task(req, task_id):
        current = get_task(req.user["id"], task_id)
        title, status, priority, due = clean_task(req.json_object(), current)
        db.execute("UPDATE tasks SET title = ?, status = ?, priority = ?, due = ?, updated_at = ? "
                   "WHERE id = ? AND user_id = ?",
                   (title, status, priority, due, time.time(), task_id, req.user["id"]))
        if status == "done" and current["status"] != "done":
            db.log(req.user["id"], "tasks", f"Completed '{title}'")
        return {"task": get_task(req.user["id"], task_id)}

    @app.delete("/api/tasks/<int:task_id>", auth=True, summary="Delete a task")
    def delete_task(req, task_id):
        get_task(req.user["id"], task_id)
        db.execute("DELETE FROM tasks WHERE id = ? AND user_id = ?", (task_id, req.user["id"]))
        return {"ok": True}
