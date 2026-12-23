"""
bdai.dsl.course -- the BDAI Course: an overview of BDAI Script, lesson by lesson,
read inside DSL Studio.

Each lesson is a Markdown file here, NN-slug.md, starting with a small header:

    ---
    title: First steps
    summary: One line for the lesson list.
    minutes: 8
    ---

Code fenced as ```bdai gets a "Try it" button in the studio.  Flags after
`bdai` say how the tests run it (tests/test_dsl.py runs every sample, so the
course can't drift away from the language):

    ```bdai                 must run without an error
    ```bdai error           must stop with an error (it shows one on purpose)
    ```bdai answers=Asha|12 typed answers for its ? questions, | between them
    ```bdai norun           shown but not run (it needs a saved script or the web)
"""

from __future__ import annotations

import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
_SAMPLE = re.compile(r"^```bdai([^\n]*)\n(.*?)^```", re.S | re.M)


def _header(text):
    """(fields, body) of a lesson file with a --- header."""
    if not text.startswith("---\n"):
        return {}, text
    end = text.index("\n---\n", 4)
    fields = {}
    for line in text[4:end].splitlines():
        key, _, value = line.partition(":")
        fields[key.strip()] = value.strip()
    return fields, text[end + 5:].lstrip("\n")


def lessons() -> list[dict]:
    """Every lesson, in order: {slug, number, title, summary, minutes, markdown}."""
    out = []
    for name in sorted(os.listdir(HERE)):
        if not re.match(r"^\d\d-[a-z0-9-]+\.md$", name):
            continue
        with open(os.path.join(HERE, name), encoding="utf-8") as f:
            fields, body = _header(f.read())
        out.append({"slug": name[:-3], "number": int(name[:2]), "title": fields.get("title", name[3:-3]),
                    "summary": fields.get("summary", ""), "minutes": int(fields.get("minutes", 10)),
                    "markdown": body})
    return out


def samples(markdown: str) -> list[dict]:
    """The ```bdai code samples of a lesson: {code, flags, answers}."""
    out = []
    for m in _SAMPLE.finditer(markdown):
        flags = m.group(1).split()
        answers = next((f[len("answers="):].replace("|", "\n") for f in flags if f.startswith("answers=")), None)
        out.append({"code": m.group(2), "flags": [f.split("=")[0] for f in flags], "answers": answers})
    return out
