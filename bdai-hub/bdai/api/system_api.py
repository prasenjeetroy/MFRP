"""
bdai.api.system_api -- Dashboard, server monitor, API explorer, lessons, admin.
"""

from __future__ import annotations

import os
import platform
import re
import sys
import threading
import time

from .. import __version__
from ..web import HTTPError, Response

LESSON_SLUG = re.compile(r"^[a-z0-9-]+$")


def _lessons(directory: str) -> list[dict]:
    out = []
    for fname in sorted(os.listdir(directory)):
        if not fname.endswith(".md"):
            continue
        with open(os.path.join(directory, fname), encoding="utf-8") as f:
            text = f.read()
        title = next((ln[2:].strip() for ln in text.splitlines() if ln.startswith("# ")), fname)
        summary = next((ln.strip("> ").strip() for ln in text.splitlines() if ln.startswith(">")), "")
        words = len(text.split())
        out.append({"slug": fname[:-3], "title": title, "summary": summary,
                    "minutes": max(3, round(words / 180)), "words": words})
    return out


def register(app, ctx):
    db = ctx.db

    @app.get("/api/system/health", summary="Liveness check used by monitors (no login needed)")
    def health(req):
        return {"status": "ok", "version": __version__, "time": time.time()}

    @app.get("/api/dashboard", auth=True, summary="Everything the home screen needs in one call")
    def dashboard(req):
        uid = req.user["id"]
        lessons = _lessons(ctx.lessons_dir)
        done = {r["slug"] for r in db.query("SELECT slug FROM lesson_progress WHERE user_id = ?",
                                            (uid,))}
        return {
            "user": {"display_name": req.user["display_name"], "role": req.user["role"]},
            "counts": {
                "notes": db.scalar("SELECT COUNT(*) FROM notes WHERE user_id = ?", (uid,)),
                "open_tasks": db.scalar("SELECT COUNT(*) FROM tasks WHERE user_id = ? "
                                        "AND status != 'done'", (uid,)),
                "models": db.scalar("SELECT COUNT(*) FROM models WHERE user_id = ?", (uid,)),
                "scripts": db.scalar("SELECT COUNT(*) FROM scripts WHERE user_id = ?", (uid,)),
                "lessons_done": len(done), "lessons_total": len(lessons),
            },
            "next_lesson": next(({"slug": l["slug"], "title": l["title"]} for l in lessons
                                 if l["slug"] not in done), None),
            "activity": db.query("SELECT kind, detail, created_at FROM activity WHERE user_id = ? "
                                 "ORDER BY created_at DESC LIMIT 8", (uid,)),
        }

    @app.get("/api/system/stats", auth=True, summary="Server metrics: uptime, traffic, database")
    def stats(req):
        s = app.stats
        try:
            import resource
            usage = resource.getrusage(resource.RUSAGE_SELF)
            # ru_maxrss is KiB on Linux, bytes on macOS
            rss_mb = usage.ru_maxrss / (1024 * 1024 if sys.platform == "darwin" else 1024)
            cpu = usage.ru_utime + usage.ru_stime
        except ImportError:                       # Windows
            rss_mb, cpu = None, time.process_time()
        top_routes = sorted(s["by_route"].items(), key=lambda kv: -kv[1])[:10]
        return {
            "version": __version__, "uptime": time.time() - s["started"],
            "requests": s["requests"], "errors": s["errors"],
            "by_status": {str(k): v for k, v in sorted(s["by_status"].items())},
            "top_routes": [{"route": k, "count": v} for k, v in top_routes],
            "python": sys.version.split()[0], "platform": platform.platform(terse=True),
            "threads": threading.active_count(), "memory_mb": rss_mb, "cpu_seconds": cpu,
            "load": os.getloadavg() if hasattr(os, "getloadavg") else None,
            "db": db.table_counts(), "db_path": os.path.basename(db.path),
        }

    @app.get("/api/system/routes", auth=True, summary="Every API route (powers the API Explorer)")
    def routes(req):
        seen = []
        for r in app.routes:
            doc = r.meta.get("summary") or (r.handler.__doc__ or "").strip().split("\n")[0]
            seen.append({"method": r.method, "path": r.pattern, "summary": doc,
                         "auth": bool(r.meta.get("auth")), "admin": bool(r.meta.get("admin")),
                         "module": r.handler.__module__.split(".")[-1]})
        return {"routes": seen}

    @app.get("/api/system/activity", auth=True, summary="Your recent activity log")
    def activity(req):
        limit = min(int(req.query.get("limit", 50)), 200)
        return {"activity": db.query("SELECT kind, detail, created_at FROM activity "
                                     "WHERE user_id = ? ORDER BY created_at DESC LIMIT ?",
                                     (req.user["id"], limit))}

    # ----------------------------------------------------------------- lessons
    @app.get("/api/lessons", auth=True, summary="The Academy curriculum with your progress")
    def lessons(req):
        done = {r["slug"]: r["completed_at"] for r in db.query(
            "SELECT slug, completed_at FROM lesson_progress WHERE user_id = ?", (req.user["id"],))}
        items = _lessons(ctx.lessons_dir)
        for item in items:
            item["completed_at"] = done.get(item["slug"])
        return {"lessons": items}

    @app.get("/api/lessons/<slug:slug>", auth=True, summary="One lesson as Markdown")
    def lesson(req, slug):
        path = os.path.join(ctx.lessons_dir, slug + ".md")
        if not LESSON_SLUG.match(slug) or not os.path.isfile(path):
            raise HTTPError(404, "Lesson not found")
        with open(path, encoding="utf-8") as f:
            return Response(f.read(), 200, "text/markdown; charset=utf-8")

    @app.post("/api/lessons/<slug:slug>/complete", auth=True, summary="Mark a lesson complete")
    def complete(req, slug):
        if not os.path.isfile(os.path.join(ctx.lessons_dir, slug + ".md")):
            raise HTTPError(404, "Lesson not found")
        db.execute("INSERT OR REPLACE INTO lesson_progress (user_id, slug, completed_at) "
                   "VALUES (?, ?, ?)", (req.user["id"], slug, time.time()))
        db.log(req.user["id"], "learn", f"Completed lesson '{slug}'")
        return {"ok": True}

    @app.delete("/api/lessons/<slug:slug>/complete", auth=True, summary="Un-mark a lesson")
    def uncomplete(req, slug):
        db.execute("DELETE FROM lesson_progress WHERE user_id = ? AND slug = ?",
                   (req.user["id"], slug))
        return {"ok": True}

    # ----------------------------------------------------------------- admin
    @app.get("/api/admin/users", auth=True, admin=True, summary="All users (admin only)")
    def admin_users(req):
        return {"users": db.query(
            "SELECT u.id, u.username, u.display_name, u.role, u.created_at, u.last_login, "
            "(SELECT COUNT(*) FROM sessions s WHERE s.user_id = u.id) AS sessions, "
            "(SELECT COUNT(*) FROM models m WHERE m.user_id = u.id) AS models "
            "FROM users u ORDER BY u.created_at")}

    @app.put("/api/admin/users/<int:user_id>/role", auth=True, admin=True,
             summary="Promote/demote a user (admin only)")
    def set_role(req, user_id):
        role = req.json_object().get("role")
        if role not in ("user", "admin"):
            raise HTTPError(400, "role must be 'user' or 'admin'")
        if user_id == req.user["id"] and role != "admin":
            raise HTTPError(400, "You can't demote yourself (someone must stay admin)")
        if not db.execute("UPDATE users SET role = ? WHERE id = ?", (role, user_id)):
            raise HTTPError(404, "User not found")
        db.log(req.user["id"], "admin", f"Set user #{user_id} role to {role}")
        return {"ok": True}
