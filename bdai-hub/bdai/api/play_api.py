"""
bdai.api.play_api -- Code Playground: save and load your Python, web and JavaScript code.

The code itself never runs on the server.  Python runs in the browser
(Pyodide, in js/python-worker.js), JavaScript in js/js-worker.js, and a web
page in a sandboxed frame (play-frame.html).  The server only stores what
you save, so it follows you to any device you log in on.

A snippet is {lang, name, files}: files maps a file name to its text, e.g.
{"main.py": ...} or {"index.html": ..., "style.css": ..., "script.js": ...}.
"""

from __future__ import annotations

import json
import time

from ..web import HTTPError

LANGS = {                       # the files each kind of snippet holds
    "python": ("main.py",),
    "web": ("index.html", "style.css", "script.js"),
    "js": ("main.js",),
}
MAX_BYTES = 200_000             # all of a snippet's files together
MAX_SNIPPETS = 200              # per user


def _lang(value) -> str:
    if value not in LANGS:
        raise HTTPError(400, f"'lang' must be one of: {', '.join(LANGS)}")
    return value


def _files(lang: str, value) -> dict:
    if not isinstance(value, dict) or not value:
        raise HTTPError(400, "'files' must be an object of file name -> text")
    unknown = set(value) - set(LANGS[lang])
    if unknown:
        raise HTTPError(400, f"A {lang} snippet has the files {', '.join(LANGS[lang])}, "
                             f"not {', '.join(sorted(unknown))}")
    if not all(isinstance(v, str) for v in value.values()):
        raise HTTPError(400, "Every file must be text")
    if sum(len(v.encode()) for v in value.values()) > MAX_BYTES:
        raise HTTPError(400, f"Too much code (max {MAX_BYTES // 1000} KB)")
    return {name: value.get(name, "") for name in LANGS[lang]}


def _row(row: dict) -> dict:
    return {**row, "files": json.loads(row["files"])}


def register(app, ctx):
    db = ctx.db

    @app.get("/api/play/snippets", auth=True, summary="Your saved Code Playground snippets")
    def list_snippets(req):
        lang = req.query.get("lang")
        if lang:
            rows = db.query("SELECT id, lang, name, files, updated_at FROM snippets "
                            "WHERE user_id = ? AND lang = ? ORDER BY updated_at DESC",
                            (req.user["id"], _lang(lang)))
        else:
            rows = db.query("SELECT id, lang, name, files, updated_at FROM snippets "
                            "WHERE user_id = ? ORDER BY updated_at DESC", (req.user["id"],))
        return {"snippets": [_row(r) for r in rows]}

    @app.post("/api/play/snippets", auth=True,
              summary="Save (create or overwrite by name) a Code Playground snippet")
    def save_snippet(req):
        body = req.json_object()
        lang = _lang(body.get("lang"))
        name = str(body.get("name", "")).strip()[:60]
        if not name:
            raise HTTPError(400, "A name is required")
        files = _files(lang, body.get("files"))
        uid = req.user["id"]
        exists = db.scalar("SELECT 1 FROM snippets WHERE user_id = ? AND lang = ? AND name = ?",
                           (uid, lang, name))
        if not exists and db.scalar("SELECT COUNT(*) FROM snippets WHERE user_id = ?",
                                    (uid,)) >= MAX_SNIPPETS:
            raise HTTPError(400, f"You can keep up to {MAX_SNIPPETS} snippets; delete some first")
        with db.transaction() as conn:
            conn.execute("INSERT INTO snippets (user_id, lang, name, files, updated_at) "
                         "VALUES (?, ?, ?, ?, ?) ON CONFLICT(user_id, lang, name) DO UPDATE "
                         "SET files = excluded.files, updated_at = excluded.updated_at",
                         (uid, lang, name, json.dumps(files), time.time()))
        row = db.one("SELECT id, lang, name, files, updated_at FROM snippets "
                     "WHERE user_id = ? AND lang = ? AND name = ?", (uid, lang, name))
        db.log(uid, "play", f"Saved {lang} code '{name}'")
        return {"snippet": _row(row)}

    @app.delete("/api/play/snippets/<int:snippet_id>", auth=True, summary="Delete a saved snippet")
    def delete_snippet(req, snippet_id):
        n = db.execute("DELETE FROM snippets WHERE id = ? AND user_id = ?",
                       (snippet_id, req.user["id"]))
        if not n:
            raise HTTPError(404, "Snippet not found")
        return {"ok": True}
