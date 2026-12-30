"""
bdai.api.dsl_api -- Run BDAI Script, check it as you type, inspect its tokens/AST, save scripts.
"""

from __future__ import annotations

import json
import time

from ..dsl import EXAMPLES, DSLError, Interpreter, importer_for, parse, tokenize
from ..dsl.course import lessons as course_lessons
from ..dsl import ast as dsl_ast
from ..dsl.builtins import catalog
from ..dsl.lint import check
from ..dsl import storage
from ..web import HTTPError
from .training import heavy_job

MAX_SOURCE = 20_000
MAX_STDIN = 20_000
MAX_ANSWERS = 500         # answers typed in the console for one run
MAX_ANSWER = 2_000        # characters in one answer


def _source(req) -> str:
    src = req.json_object().get("source", "")
    if not isinstance(src, str):
        raise HTTPError(400, "'source' must be a string")
    if len(src) > MAX_SOURCE:
        raise HTTPError(400, f"Script too long (max {MAX_SOURCE:,} characters)")
    return src


def register(app, ctx):
    db = ctx.db

    def saved_scripts(user_id) -> dict[str, str]:
        """{name: source} of the user's saved scripts: what `import` can load."""
        return {r["name"]: r["source"] for r in
                db.query("SELECT name, source FROM scripts WHERE user_id = ?", (user_id,))}

    @app.post("/api/dsl/run", auth=True, summary="Run a BDAI Script program (sandboxed)")
    def run(req):
        source = _source(req)
        body = req.json_object()
        interp = Interpreter(max_seconds=ctx.dsl_timeout)
        interp.http.enabled = ctx.dsl_web               # public addresses only (see dsl/http.py)
        if "answers" in body:
            # DSL Studio's console: the answers typed so far.  When the script
            # asks for one more, it stops and the result's "input" holds the
            # prompt; the page asks in the console and runs it again.
            stdin = body["answers"]
            if (not isinstance(stdin, list) or len(stdin) > MAX_ANSWERS
                    or not all(isinstance(a, str) and len(a) <= MAX_ANSWER for a in stdin)):
                raise HTTPError(400, f"'answers' must be a list of at most {MAX_ANSWERS} texts "
                                     f"of at most {MAX_ANSWER:,} characters")
            interp.ask = True
        else:
            stdin = body.get("stdin", "")                # all the answers up front, one per line
            if not isinstance(stdin, str) or len(stdin) > MAX_STDIN:
                raise HTTPError(400, f"'stdin' must be text of at most {MAX_STDIN:,} characters")
        if "import" in source:                          # import loads the user's own scripts
            interp.importer = importer_for(saved_scripts(req.user["id"]))
        seed = body.get("seed")                         # a replay: the same random numbers
        if seed is not None and (not isinstance(seed, int) or isinstance(seed, bool) or not 0 <= seed < 2 ** 63):
            raise HTTPError(400, "'seed' must be a whole number, 0 or more")
        # store { ... } keeps values between runs: the page sends back what its
        # last run kept (gone when it is refreshed); store -> { ... } is kept here.
        try:
            page = storage.clean({"page": body.get("store") or {}})["page"]
        except ValueError as exc:
            raise HTTPError(400, str(exc)) from None
        row = db.one("SELECT data FROM dsl_store WHERE user_id = ?", (req.user["id"],))
        forever = json.loads(row["data"]) if row else {}
        interp.saved = {"page": page, "forever": forever}
        with heavy_job():
            result = interp.run(source, stdin, seed)
        store = result.pop("store")
        if store is not None:
            if store["forever"] != forever:
                if store["forever"]:
                    db.execute("INSERT INTO dsl_store (user_id, data, updated_at) VALUES (?, ?, ?) "
                               "ON CONFLICT(user_id) DO UPDATE SET data = excluded.data, "
                               "updated_at = excluded.updated_at",
                               (req.user["id"], json.dumps(store["forever"]), time.time()))
                else:
                    db.execute("DELETE FROM dsl_store WHERE user_id = ?", (req.user["id"],))
            result["store"] = {"page": store["page"], "forever": sorted(store["forever"])}
        if not (result["input"] and stdin):             # one entry per run, not one per answer
            db.log(req.user["id"], "dsl",
                   f"Ran script ({len(source.splitlines())} lines): "
                   + ("asked for input" if result["input"] else "ok" if result["ok"] else result["error"]["kind"]))
        return result

    @app.post("/api/dsl/check", auth=True,
              summary="Find syntax errors and unknown names without running the script")
    def check_source(req):
        # Only parses: nothing runs, so it is cheap and safe to call as you type.
        source = _source(req)
        importer = importer_for(saved_scripts(req.user["id"])) if "import" in source else None
        return {"problems": check(source, importer)}

    @app.post("/api/dsl/inspect", auth=True,
              summary="Show the lexer tokens and parser AST for a program (for learning)")
    def inspect(req):
        source = _source(req)
        try:
            tokens = tokenize(source)
            tree = parse(source)
        except DSLError as exc:
            return {"ok": False, "error": {**exc.to_dict(), "pretty": exc.format_with_source(source)}}
        return {"ok": True,
                "tokens": [{"type": t.type, "value": t.value, "line": t.line, "col": t.col}
                           for t in tokens[:2000]],
                "ast": dsl_ast.dump(tree.body)[:60_000]}

    @app.get("/api/dsl/examples", auth=True, summary="Example programs")
    def examples(req):
        return {"examples": [{"id": k, **v} for k, v in EXAMPLES.items()]}

    @app.get("/api/dsl/course", auth=True, summary="The BDAI Course: BDAI Script lesson by lesson")
    def course(req):
        return {"lessons": course_lessons()}

    @app.get("/api/dsl/builtins", auth=True, summary="Documentation for every built-in function")
    def builtins(req):
        return {"builtins": catalog()}

    @app.get("/api/dsl/scripts", auth=True, summary="Your saved scripts")
    def list_scripts(req):
        return {"scripts": db.query("SELECT id, name, source, updated_at FROM scripts "
                                    "WHERE user_id = ? ORDER BY updated_at DESC", (req.user["id"],))}

    @app.post("/api/dsl/scripts", auth=True, summary="Save (create or overwrite) a script by name")
    def save_script(req):
        body = req.json_object()
        name = str(body.get("name", "")).strip()[:60]
        if not name:
            raise HTTPError(400, "Script name is required")
        source = _source(req)
        now = time.time()
        with db.transaction() as conn:
            conn.execute("INSERT INTO scripts (user_id, name, source, updated_at) VALUES (?, ?, ?, ?)"
                         " ON CONFLICT(user_id, name) DO UPDATE SET source = excluded.source, "
                         "updated_at = excluded.updated_at", (req.user["id"], name, source, now))
        row = db.one("SELECT id, name, source, updated_at FROM scripts WHERE user_id = ? AND name = ?",
                     (req.user["id"], name))
        db.log(req.user["id"], "dsl", f"Saved script '{name}'")
        return {"script": row}

    @app.put("/api/dsl/scripts/<int:script_id>", auth=True, summary="Rename a saved script")
    def rename_script(req, script_id):
        body = req.json_object()
        name = str(body.get("name", "")).strip()[:60]
        if not name:
            raise HTTPError(400, "Script name is required")
        if not db.one("SELECT id FROM scripts WHERE id = ? AND user_id = ?", (script_id, req.user["id"])):
            raise HTTPError(404, "Script not found")
        if db.one("SELECT id FROM scripts WHERE user_id = ? AND name = ? AND id != ?",
                  (req.user["id"], name, script_id)):
            raise HTTPError(409, f"You already have a script called '{name}'")
        db.execute("UPDATE scripts SET name = ?, updated_at = ? WHERE id = ? AND user_id = ?",
                   (name, time.time(), script_id, req.user["id"]))
        return {"script": db.one("SELECT id, name, source, updated_at FROM scripts WHERE id = ?", (script_id,))}

    @app.delete("/api/dsl/scripts/<int:script_id>", auth=True, summary="Delete a saved script")
    def delete_script(req, script_id):
        n = db.execute("DELETE FROM scripts WHERE id = ? AND user_id = ?", (script_id, req.user["id"]))
        if not n:
            raise HTTPError(404, "Script not found")
        return {"ok": True}
