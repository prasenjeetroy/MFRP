"""
bdai.api.brain_api -- Data Brain: understand a table, answer questions about it.

    POST /api/brain/understand   {csv, name, types?}            -> column meanings, insights, suggestions
    POST /api/brain/ask          {csv, name, question, types?}  -> answer, chart, table, code, how it understood
    GET  /api/brain/model                                       -> both model cards
    GET  /api/brain/sample/<name>                               -> a sample table as CSV

`types` ({column: meaning}) carries the person's corrections of the
column model, so a wrong guess can be fixed with one click.

The server keeps nothing between requests: the browser sends the CSV text
with every question (like Data Explorer does).  That keeps the server
STATELESS, so any number of copies of it can answer, and nobody's data is
left lying around in memory.
"""

from __future__ import annotations

from ..brain import samples
from ..brain.columns import TYPES
from ..brain.insights import describe_table, insights, suggestions
from ..brain.model import ModelMissing, get_brain
from ..brain.questions import INTENTS
from ..web import HTTPError
from .data_api import parse_csv

MAX_QUESTION = 300


def _brain():
    try:
        return get_brain()
    except ModelMissing as exc:
        raise HTTPError(503, str(exc)) from None


def _table(body):
    header, rows = parse_csv(body.get("csv"))
    name = str(body.get("name") or "data.csv")[:80]
    types = body.get("types") or {}
    if not isinstance(types, dict):
        raise HTTPError(400, "'types' must be an object: {column: meaning}")
    return _brain().understand(header, rows, name, {str(k): str(v) for k, v in types.items()})


def column_json(col) -> dict:
    present = col.present()
    return {"name": col.name, "type": col.type, "kind": col.kind, "label": col.label,
            "confidence": round(col.confidence, 3), "alternatives": col.alternatives,
            "overruled": getattr(col, "overruled", False), "set_by_user": getattr(col, "set_by_user", False),
            "examples": list(dict.fromkeys(v.strip() for v in present))[:4],
            "missing": len(col.raw) - len(present), "unique": len(set(present))}


def register(app, ctx):
    db = ctx.db

    @app.post("/api/brain/understand", auth=True,
              summary="Read a CSV: what each column means, key facts, example questions")
    def understand(req):
        body = req.json_object()
        table = _table(body)
        db.log(req.user["id"], "brain", f"Data Brain read '{table.name}' ({len(table.rows)} rows)")
        return {"name": table.name, "rows": len(table.rows), "entity": table.entity,
                "types": [{"type": k, "label": v["label"], "kind": v["kind"]} for k, v in TYPES.items()],
                "entities": table.entities, "summary": describe_table(table),
                "columns": [column_json(c) for c in table.columns],
                "insights": insights(table), "suggestions": suggestions(table),
                "preview": {"columns": table.header, "rows": table.rows[:8]}}

    @app.post("/api/brain/ask", auth=True,
              summary="Ask a question in plain English about a CSV. Optional 'intent' overrides the model")
    def ask(req):
        body = req.json_object()
        question = str(body.get("question") or "").strip()
        if not question:
            raise HTTPError(400, "Type a question")
        if len(question) > MAX_QUESTION:
            raise HTTPError(400, f"Keep questions under {MAX_QUESTION} characters")
        force = body.get("intent")
        if force is not None and force not in INTENTS:
            raise HTTPError(400, f"Unknown intent '{force}'")
        table = _table(body)
        reply = _brain().ask(table, question, force_intent=force)
        db.log(req.user["id"], "brain", f"Asked: {question[:80]}")
        return reply

    @app.get("/api/brain/model", auth=True, summary="Model cards: size, training data and test scores")
    def model_card(req):
        return _brain().cards()

    @app.get("/api/brain/samples", auth=True, summary="Sample tables to try")
    def sample_list(req):
        return {"samples": [{"name": k, "about": v["about"]} for k, v in samples.SAMPLES.items()]}

    @app.get("/api/brain/sample/<slug:name>", auth=True, summary="A sample table as CSV text")
    def sample(req, name):
        if name not in samples.SAMPLES:
            raise HTTPError(404, f"Unknown sample '{name}'")
        return {"name": f"{name}.csv", "csv": samples.as_csv(name)}
