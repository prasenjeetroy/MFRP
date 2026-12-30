"""
python3 -m bdai.dsl -- Run BDAI Script from the terminal.

    python3 -m bdai.dsl examples/01-hello.bdai     # run a file
    python3 -m bdai.dsl -e 'print(2 ** 10)'        # run a one-liner
    python3 -m bdai.dsl                            # interactive REPL
    python3 -m bdai.dsl --tokens file.bdai         # show the lexer's output
    python3 -m bdai.dsl --ast file.bdai            # show the parser's output
    python3 -m bdai.dsl --fast file.bdai           # don't pause for -- delay / -- after

`import tools` loads tools.bdai from the script's folder (or, for -e and the
REPL, the current folder): the terminal's version of DSL Studio's saved scripts.
What `store -> { ... }` keeps is in .bdai_store.json in that folder too; a
`store { ... }` lasts as long as the REPL (a file run starts afresh each time).

The web DSL Studio draws tables and charts graphically.  Here they are
rendered as plain text: tables get aligned columns, line charts become a
sparkline and bar charts become rows of block characters.  Waits really
pause here (Ctrl+C stops), and clr_scrn clears the terminal.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time

from . import ast as A
from . import storage
from .interpreter import Interpreter, import_key
from .lexer import tokenize
from .parser import parse

SPARKS = "▁▂▃▄▅▆▇█"


def sparkline(values: list[float], width: int = 60) -> str:
    if not values:
        return ""
    if len(values) > width:                      # downsample long series
        step = len(values) / width
        values = [values[int(i * step)] for i in range(width)]
    lo, hi = min(values), max(values)
    span = (hi - lo) or 1.0
    return "".join(SPARKS[int((v - lo) / span * (len(SPARKS) - 1))] for v in values)


def render_table(item: dict) -> str:
    columns = [str(c) for c in item.get("columns", [])]
    rows = [[_cell(v) for v in row] for row in item.get("rows", [])]
    widths = [max([len(c)] + [len(r[i]) for r in rows if i < len(r)]) for i, c in enumerate(columns)]
    line = "  ".join(c.ljust(w) for c, w in zip(columns, widths))
    out = [item.get("title", ""), line, "  ".join("-" * w for w in widths)] if item.get("title") else [line]
    out += ["  ".join(v.rjust(w) if _is_num(v) else v.ljust(w) for v, w in zip(r, widths)) for r in rows]
    return "\n".join(out)


def _cell(v) -> str:
    if isinstance(v, float):
        return f"{v:.4g}"
    return str(v)


def _is_num(text: str) -> bool:
    try:
        float(text)
        return True
    except ValueError:
        return False


def render_chart(spec: dict) -> str:
    kind, title = spec.get("kind"), spec.get("title") or spec.get("kind", "chart")
    lines = [f"[{kind} chart] {title}"]
    if kind == "line":
        for name, values in (spec.get("series") or {}).items():
            vals = [float(v) for v in values]
            lines.append(f"  {name}: {sparkline(vals)}  ({vals[0]:.4g} → {vals[-1]:.4g})")
    elif kind == "plot":
        xs = spec.get("x") or [0]
        for name, values in (spec.get("series") or {}).items():
            vals = [float(v) for v in values if v is not None]
            gaps = len(values) - len(vals)
            lines.append(f"  {name}(x), x from {xs[0]:.4g} to {xs[-1]:.4g}: {sparkline(vals)}"
                         + (f"  ({gaps} points with no value)" if gaps else ""))
        lines.append("  (open DSL Studio to see the graph)")
    elif kind == "surface":
        xs, ys = spec.get("x") or [0], spec.get("y") or [0]
        zs = [v for row in spec.get("z") or [] for v in row if v is not None]
        lines.append(f"  z = f(x, y) for x {xs[0]:.4g} to {xs[-1]:.4g}, y {ys[0]:.4g} to {ys[-1]:.4g}: "
                     f"z from {min(zs):.4g} to {max(zs):.4g}  (open DSL Studio to see it in 3D)")
    elif kind == "field3d":
        lines.append(f"  a vector field: {len(spec['arrows'])} arrows (open DSL Studio to see it)")
    elif kind == "line3d":
        for name, pts in (spec.get("curves") or {}).items():
            known = [p for p in pts if p]
            lines.append(f"  {name}: a 3D line of {len(known)} points (open DSL Studio to see it)")
    elif kind == "points3d":
        lines.append(f"  {len(spec.get('points', []))} points in 3D (open DSL Studio to see them)")
    elif kind == "bar":
        labels, values = spec.get("labels", []), [float(v) for v in spec.get("values", [])]
        top = max([abs(v) for v in values] or [1]) or 1
        pad = max([len(str(l)) for l in labels] or [0])
        for label, v in zip(labels, values):
            lines.append(f"  {str(label).ljust(pad)} {'█' * max(1, round(abs(v) / top * 40))} {v:.4g}")
    else:
        lines.append(f"  {len(spec.get('points', []))} points (open DSL Studio to see the plot)")
    return "\n".join(lines)


def render(item: dict) -> str:
    kind = item.get("type")
    if kind == "table":
        return render_table(item)
    if kind == "chart":
        return render_chart(item.get("spec", {}))
    if kind == "html":
        return f"(html() made a web page of {len(item.get('html', '')):,} characters: run it in DSL Studio to see it)"
    if kind == "math" and any("sol_line" in p for p in item.get("parts", [])):
        return render_boxed_steps(item["parts"])
    if kind == "math" and any(p.get("boxed") for p in item.get("parts", [])):
        return render_boxed(item["parts"])
    return item.get("text", "")


def render_boxed_steps(parts) -> str:
    """inline sol @{algebra.steps(...)}: a step a line, the last one (the answer) in a box."""
    out = []
    for p in parts:
        if "sol_line" not in p:
            out.append(p.get("text", "").strip())
            continue
        lines = ["".join(piece.get("text", "") for piece in line).strip() for line in p["lines"]]
        out += lines[:p["sol_line"]]
        out.append(render_boxed([{"text": lines[p["sol_line"]], "boxed": True}]))
        out += lines[p["sol_line"] + 1:]
    return "\n".join(line for line in out if line)


def render_boxed(parts) -> str:
    """inline sol x = 2 in a terminal: the solution in a box drawn with lines."""
    top, middle, bottom = [], [], []
    for p in parts:
        text = p.get("text", "").strip()
        if p.get("boxed"):
            top.append("╭" + "─" * (len(text) + 2) + "╮")      # rounded corners
            middle.append(f"│ {text} │")
            bottom.append("╰" + "─" * (len(text) + 2) + "╯")
        else:
            top.append(" " * len(text))
            middle.append(text)
            bottom.append(" " * len(text))
    return "\n".join(" ".join(row).rstrip() for row in (top, middle, bottom))


_line_open = False      # did an animation leave the terminal line open?


def end_line():
    """Finish a line an animation left open, before anything else is written."""
    global _line_open
    if _line_open:
        print(flush=True)
        _line_open = False


def show(item: dict, pause: bool = True):
    global _line_open
    kind = item.get("type")
    if kind == "wait":
        if pause:
            sys.stdout.flush()
            time.sleep(item["ms"] / 1000)
        return
    if kind == "text" and item.get("inline"):
        print(item.get("text", ""), end="", flush=True)     # an animation: same line
        _line_open = True
        return
    end_line()
    if kind == "clear":
        if sys.stdout.isatty():
            print("\033[2J\033[H", end="", flush=True)    # ANSI: clear screen, cursor home
        else:
            print("--- screen cleared ---")
    elif item.get("level") == "warn" and sys.stdout.isatty():
        print(f"\033[33m{render(item)}\033[0m")           # ANSI: yellow
    elif item.get("level") == "error" and sys.stdout.isatty():
        print(f"\033[31m{render(item)}\033[0m")           # ANSI: red (err(true, ...))
    else:
        print(render(item))


STORE_FILE = ".bdai_store.json"


def load_store(folder: str) -> dict:
    """What store -> { ... } kept in this folder."""
    try:
        with open(os.path.join(folder or ".", STORE_FILE), encoding="utf-8") as f:
            return storage.clean({"forever": json.load(f)})["forever"]
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as exc:
        print(f"(ignoring {STORE_FILE}: {exc})", file=sys.stderr)
        return {}


def save_store(folder: str, forever: dict):
    path = os.path.join(folder or ".", STORE_FILE)
    if forever:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(forever, f)
    elif os.path.exists(path):              # remove / reset() forgot it all
        os.remove(path)


def run_source(interp: Interpreter, source: str, show_result: bool = False,
               pause: bool = True, folder: str = ".") -> bool:
    interp.output = []
    forever = load_store(folder)
    interp.saved = {**interp.saved, "forever": forever}
    shown = 0

    def show_pending():
        nonlocal shown
        for item in interp.output[shown:]:
            show(item, pause)
        shown = len(interp.output)

    def ask(prompt: str) -> str:
        # `? "Your name: "` in a terminal: show what came before, then really ask.
        show_pending()
        end_line()
        return input(prompt)

    interp.on_input = ask
    try:
        result = interp.run(source)
        show_pending()
        end_line()
        if result["store"] is not None and result["store"]["forever"] != forever:
            save_store(folder, result["store"]["forever"])
    except KeyboardInterrupt:
        end_line()
        print("\nStopped.", file=sys.stderr)
        return False
    if result["ok"] and show_result and result["result"] is not None and not result["output"]:
        print(result["result"])
    if result.get("terminated"):
        print(f"(stopped by -> terminate on line {result['terminated']['line']})", file=sys.stderr)
    if not result["ok"]:
        print(result["error"]["pretty"], file=sys.stderr)
    return result["ok"]


def folder_importer(folder: str):
    """`import tools` in the terminal: tools.bdai in `folder` (case, spaces and
    dashes in the file name don't matter, as with saved scripts)."""
    def importer(name: str):
        try:
            files = sorted(f for f in os.listdir(folder or ".") if f.endswith(".bdai"))
        except OSError:
            return None
        for f in files:
            if f[:-5] == name or import_key(f) == import_key(name):
                with open(os.path.join(folder or ".", f), encoding="utf-8") as fh:
                    return f[:-5], fh.read()
        return None
    return importer


def repl():
    interp = Interpreter(max_seconds=30)
    interp.http.allow_private = True        # your own computer: localhost is fine
    interp.importer = folder_importer(".")
    print("BDAI Script REPL -- type help() for built-ins, exit or Ctrl+D to quit.")
    buffer = []
    while True:
        try:
            line = input("... " if buffer else ">>> ")
        except (EOFError, KeyboardInterrupt):
            print()
            return
        if not buffer and line.strip() in ("exit", "quit"):
            return
        buffer.append(line)
        source = "\n".join(buffer)
        # Keep reading while brackets are still open (a multi-line block).
        if sum(source.count(o) - source.count(c) for o, c in ("{}", "()", "[]")) > 0:
            continue
        buffer = []
        if source.strip():
            run_source(interp, source, show_result=True)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="python3 -m bdai.dsl", description="Run BDAI Script programs.")
    p.add_argument("file", nargs="?", help="a .bdai file (omit for the REPL)")
    p.add_argument("-e", "--execute", help="run this source text instead of a file")
    p.add_argument("--tokens", action="store_true", help="print the tokens and exit")
    p.add_argument("--ast", action="store_true", help="print the syntax tree and exit")
    p.add_argument("--timeout", type=float, default=30.0, help="time limit in seconds (default 30)")
    p.add_argument("--fast", action="store_true", help="don't pause for -- delay / -- after waits")
    args = p.parse_args(argv)

    if args.execute is not None:
        source = args.execute
    elif args.file:
        with open(args.file, encoding="utf-8") as f:
            source = f.read()
    else:
        repl()
        return 0

    if args.tokens:
        for t in tokenize(source):
            print(f"{t.line:>4}:{t.col:<3} {t.type:<8} {t.value!r}")
        return 0
    if args.ast:
        print(A.dump(parse(source)))
        return 0
    interp = Interpreter(max_seconds=args.timeout)
    interp.http.allow_private = True        # your own computer: localhost is fine
    interp.importer = folder_importer(os.path.dirname(args.file) if args.execute is None else ".")
    folder = os.path.dirname(args.file) if args.execute is None else "."
    return 0 if run_source(interp, source, pause=not args.fast, folder=folder) else 1


if __name__ == "__main__":
    sys.exit(main())
