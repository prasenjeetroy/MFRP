/**
 * apps/dsl.js -- DSL Studio: an IDE for BDAI Script.
 *
 * The editor is the classic "transparent textarea over a highlighted <pre>"
 * trick: you type into a real <textarea> (so undo, selection, IME and
 * accessibility all just work) whose text is invisible, while a <pre> behind
 * it shows the same text with syntax colours.  We keep their scroll in sync.
 *
 * Scripts run on the server, which sends back the whole output at once.
 * `-- delay time(ms)` and `clr_scrn` arrive as "wait" and "clear" items, and
 * play() shows the output in real time: it pauses for each wait and empties
 * the screen for each clear.  Stop, or running again, ends the playback.
 */

import { api } from "../core/api.js";
import { h, mount as fill, fmt, toast, busy, table, confirmDialog, modal, field } from "../core/dom.js";
import { icon } from "../core/icons.js";
import { highlight } from "../core/highlight.js";
import { BarChart, LineChart, ScatterChart, legend } from "../core/charts.js";

const DRAFT_KEY = "dsl:draft";

export async function mount(root) {
  const [{ examples }, { builtins }] = await Promise.all([api.get("/api/dsl/examples"), api.get("/api/dsl/builtins")]);
  const pending = sessionStorage.getItem("dsl:pending");
  sessionStorage.removeItem("dsl:pending");
  let source = pending || localStorage.getItem(DRAFT_KEY) || examples[0].source;
  let currentName = null;

  // ---------------------------------------------------------------- editor
  const textarea = h("textarea", { spellcheck: false, autocapitalize: "off", autocomplete: "off", "aria-label": "BDAI Script source code" });
  const pre = h("pre", { "aria-hidden": "true" });
  const gutter = h("div", { class: "gutter" });
  const layers = h("div", { class: "layers" }, pre, textarea);
  const editor = h("div", { class: "editor" }, gutter, layers);
  let errorLine = null;

  function sync() {
    source = textarea.value;
    pre.innerHTML = highlight(source, "bdai") + "\n";
    const n = source.split("\n").length;
    fill(gutter, Array.from({ length: n }, (_, i) => h("div", { class: i + 1 === errorLine ? "err" : "" }, i + 1)));
    textarea.style.height = "auto";
    textarea.style.height = `${Math.max(textarea.scrollHeight, layers.clientHeight)}px`;
    textarea.style.width = "auto";
    textarea.style.width = `${Math.max(textarea.scrollWidth, layers.clientWidth)}px`;
    localStorage.setItem(DRAFT_KEY, source);
  }
  textarea.value = source;
  textarea.addEventListener("input", () => { errorLine = null; sync(); });
  layers.addEventListener("scroll", () => { gutter.scrollTop = layers.scrollTop; });
  textarea.addEventListener("keydown", (e) => {
    if (e.key === "Tab") { // insert two spaces instead of leaving the editor
      e.preventDefault();
      const { selectionStart: a, selectionEnd: b } = textarea;
      textarea.setRangeText("  ", a, b, "end");
      sync();
    } else if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) {
      e.preventDefault();
      runBtn.click();
    } else if (e.key === "Enter") { // keep indentation, add a level after "{"
      e.preventDefault();
      const a = textarea.selectionStart;
      const lineStart = textarea.value.lastIndexOf("\n", a - 1) + 1;
      const indent = textarea.value.slice(lineStart, a).match(/^\s*/)[0];
      const extra = textarea.value[a - 1] === "{" ? "  " : "";
      textarea.setRangeText("\n" + indent + extra, a, textarea.selectionEnd, "end");
      sync();
    }
  });

  // ---------------------------------------------------------------- console
  const consoleBody = h("div", { class: "console-body" });
  const consoleMeta = h("div", { class: "console-meta" }, "Ctrl+Enter to run");
  const tabsHost = h("div", { class: "tabs" });
  let mode = "output";

  let playback = 0;   // the output being played back; bumping it ends that playback
  const runBtn = h("button", { class: "btn primary", onClick: () => busy(runBtn, run) }, icon("play"), "Run");
  const stopBtn = h("button", { class: "btn", hidden: true, title: "Stop the waits and the rest of the output",
    onClick: () => { stopPlayback(); fill(consoleMeta, h("span", {}, "■ stopped")); } }, icon("x"), "Stop");
  const inspectBtn = h("button", { class: "btn", onClick: () => busy(inspectBtn, inspect), title: "Show tokens & syntax tree" }, icon("layers"), "Inspect");
  const saveBtn = h("button", { class: "btn", onClick: save }, icon("save"), "Save");
  const exampleSel = h("select", { class: "select", style: { width: "auto" }, onChange: () => {
    const ex = examples.find((x) => x.id === exampleSel.value);
    if (ex) { textarea.value = ex.source; currentName = null; sync(); run(); }
    exampleSel.value = "";
  } }, h("option", { value: "" }, "Load example…"), examples.map((ex) => h("option", { value: ex.id }, ex.title)));

  const scriptsHost = h("div", { class: "list" });

  root.append(
    h("div", { class: "page-head" }, h("div", {}, h("h1", {}, "DSL Studio"),
      h("p", { class: "sub" }, "BDAI Script is a tiny language made for data pipelines. Your code is tokenised, parsed into a tree and interpreted by Python in a sandbox (step, time and recursion limits)."))),
    h("div", { class: "studio" },
      h("div", { class: "side" },
        h("section", { class: "card" }, h("div", { class: "card-head" }, h("h3", {}, "My scripts")), scriptsHost),
        h("section", { class: "card" }, h("div", { class: "card-head" }, h("h3", {}, "Built-ins"), h("span", { class: "hint" }, builtins.length)),
          builtinPanel(builtins)),
        h("section", { class: "card small muted" }, h("div", { class: "card-head" }, h("h3", {}, "Cheat sheet")),
          h("pre", { class: "code", style: { fontSize: "0.72rem" }, html: highlight(CHEAT, "bdai") }))),
      h("section", { class: "card flush editor-wrap" },
        h("div", { class: "editor-toolbar" }, runBtn, stopBtn, inspectBtn, saveBtn, h("div", { class: "grow" }), exampleSel),
        editor),
      h("section", { class: "card flush console" },
        h("div", { style: { padding: "0 12px" } }, tabsHost),
        consoleBody, consoleMeta)));

  function setTabs() {
    fill(tabsHost, [["output", "Output"], ["tokens", "Tokens"], ["ast", "Syntax tree"]].map(([id, label]) =>
      h("button", { class: mode === id ? "active" : "", onClick: () => { mode = id; setTabs(); if (id === "output") run(); else inspect(); } }, label)));
  }

  // ---------------------------------------------------------------- actions
  async function run() {
    mode = "output";
    setTabs();
    const id = stopPlayback();
    try {
      const r = await api.post("/api/dsl/run", { source });
      if (id !== playback) return;
      errorLine = r.error?.line ?? null;
      sync();
      play(r, id);    // not awaited: Run stays usable while the output plays
    } catch (err) {
      if (id === playback) fill(consoleBody, h("div", { class: "console-line err" }, err.message));
    }
  }

  function stopPlayback() {
    stopBtn.hidden = true;
    return ++playback;
  }

  async function play(r, id) {
    fill(consoleBody);
    stopBtn.hidden = !r.output.some((item) => item.type === "wait");
    for (const item of r.output) {
      if (item.type === "clear") fill(consoleBody);
      else if (item.type === "wait") {
        if (!(await countdown(item.ms, id))) return;
      } else {
        consoleBody.append(renderItem(item));
        consoleBody.scrollTop = consoleBody.scrollHeight;
      }
    }
    stopBtn.hidden = true;
    if (r.error) consoleBody.append(h("div", { class: "console-line err" }, r.error.pretty));
    if (!r.error && !r.output.some((item) => item.type !== "wait" && item.type !== "clear")) {
      consoleBody.append(h("div", { class: "faint small" }, "(no output — use print(...))"));
    }
    const waited = r.output.reduce((total, item) => total + (item.type === "wait" ? item.ms : 0), 0);
    fill(consoleMeta, h("span", {}, r.ok ? "✓ finished" : "✗ error"), h("span", {}, `${r.steps.toLocaleString()} steps`), h("span", {}, `${r.ms} ms`),
      waited ? h("span", {}, `⏳ ${fmtSeconds(waited)} of waits`) : null,
      r.result && r.ok ? h("span", { class: "mono" }, `→ ${r.result.slice(0, 60)}`) : null);
  }

  // Wait `ms`, showing a countdown.  Resolves false if the playback was stopped.
  function countdown(ms, id) {
    const end = performance.now() + ms;
    return new Promise((resolve) => {
      const tick = () => {
        if (id !== playback) return resolve(false);
        const left = end - performance.now();
        if (left <= 0) return resolve(true);
        fill(consoleMeta, h("span", {}, `⏳ waiting ${fmtSeconds(left)}…`));
        setTimeout(tick, Math.min(100, left));
      };
      tick();
    });
  }

  async function inspect() {
    if (mode === "output") mode = "tokens";
    stopPlayback();
    setTabs();
    const r = await api.post("/api/dsl/inspect", { source });
    if (!r.ok) return fill(consoleBody, h("div", { class: "console-line err" }, r.error.pretty));
    if (mode === "tokens") {
      fill(consoleBody, h("p", { class: "small muted" }, `The lexer turned your ${source.length} characters into ${r.tokens.length} tokens:`),
        h("div", { class: "tokens" }, r.tokens.map((t) => h("span", { class: "token-chip", title: `line ${t.line}, col ${t.col}` },
          h("small", {}, t.type), t.type === "NEWLINE" ? "⏎" : t.type === "EOF" ? "∎" : JSON.stringify(t.value)))));
    } else {
      fill(consoleBody, h("p", { class: "small muted" }, "The parser built this Abstract Syntax Tree. The interpreter walks it top to bottom:"),
        h("pre", { class: "code", style: { fontSize: "0.75rem" } }, r.ast));
    }
  }

  async function save() {
    const name = await modal((close) => {
      const input = h("input", { class: "input", value: currentName || "", placeholder: "my_pipeline" });
      return h("form", { onSubmit: (e) => { e.preventDefault(); close(input.value.trim()); } },
        h("h2", {}, "Save script"), field("Name", input),
        h("div", { class: "actions" }, h("button", { type: "button", class: "btn ghost", onClick: () => close(null) }, "Cancel"),
          h("button", { class: "btn primary" }, "Save")));
    });
    if (!name) return;
    try {
      await api.post("/api/dsl/scripts", { name, source });
      currentName = name;
      toast(`Saved “${name}”`, "success");
      loadScripts();
    } catch (err) { toast(err.message, "error"); }
  }

  async function loadScripts() {
    const { scripts } = await api.get("/api/dsl/scripts");
    fill(scriptsHost, scripts.length ? scripts.map((sc) => h("div", { class: `list-item ${sc.name === currentName ? "active" : ""}`,
      onClick: () => { textarea.value = sc.source; currentName = sc.name; sync(); loadScripts(); } },
      icon("code", 16), h("div", { class: "grow" }, h("div", { class: "small" }, sc.name), h("div", { class: "meta" }, fmt.ago(sc.updated_at))),
      h("button", { class: "btn ghost sm", title: "Delete", onClick: async (e) => {
        e.stopPropagation();
        if (await confirmDialog("Delete script?", `“${sc.name}” will be removed.`)) { await api.del(`/api/dsl/scripts/${sc.id}`); loadScripts(); }
      } }, icon("trash"))))
      : h("div", { class: "faint small" }, "Saved scripts appear here."));
  }

  setTabs();
  sync();
  loadScripts();
  run();
  return () => { playback += 1; };   // leaving the page ends any playback
}

function fmtSeconds(ms) {
  return `${(ms / 1000).toFixed(ms < 10_000 ? 1 : 0)} s`;
}

// ------------------------------------------------------------------ output items
function renderItem(item) {
  if (item.type === "text") return h("div", { class: "console-line" }, item.text);
  if (item.type === "code") return h("pre", { class: "code", style: { fontSize: "0.75rem" } }, item.text);
  if (item.type === "table") return h("div", {}, item.title ? h("div", { class: "chart-title" }, item.title) : null, table(item.columns, item.rows));
  if (item.type === "chart") {
    const spec = item.spec;
    const el = h("div");
    const wrap = h("div", {}, spec.title ? h("div", { class: "chart-title" }, spec.title) : null, el);
    requestAnimationFrame(() => {
      if (spec.kind === "line") new LineChart(el, { series: spec.series, height: 200 });
      else if (spec.kind === "bar") new BarChart(el, { labels: spec.labels, values: spec.values, height: 210 });
      else if (spec.kind === "scatter") {
        el.style.maxWidth = "420px";
        new ScatterChart(el, { points: spec.points.map((p, i) => [p[0], p[1], spec.groups[i] ?? 0]), groupNames: spec.group_names, xLabel: spec.x_label, yLabel: spec.y_label });
        const groups = spec.group_names || [...new Set(spec.groups)].sort((a, b) => a - b).map((g) => `group ${g}`);
        if (groups.length > 1) wrap.append(legend(groups));
      }
    });
    return wrap;
  }
  return h("div", { class: "console-line" }, JSON.stringify(item));
}

function builtinPanel(builtins) {
  const search = h("input", { class: "input", placeholder: "Search functions…", style: { marginBottom: "8px" } });
  const list = h("div", { class: "builtin-list" });
  const render = () => {
    const q = search.value.toLowerCase();
    fill(list, builtins.filter((b) => !q || b.name.includes(q) || b.doc.toLowerCase().includes(q)).map((b) =>
      h("details", {}, h("summary", {}, b.name, " ", h("span", { class: "faint" }, b.category)), h("p", {}, b.doc))));
  };
  search.addEventListener("input", render);
  render();
  return h("div", {}, search, list);
}

const CHEAT = `let x = 10          # variable
x += 1              # update
fn add(a, b) {      # function
  return a + b
}
let sq = fn(n) => n * n
if x > 5 { } elif x { } else { }
for i in range(3) { print(i) }
while x > 0 { x -= 1 }
let d = {k: 5}      # dict: d.k
let l = [1, 2, 3]   # list: l[0]
l |> map(sq)        # pipe = map(l, sq)
-- delay time(2000)  # wait 2 s
-- after time(5000) clr_scrn
group Point {       # like a class
  let x = 0
  fn __constructor__(x) { self.x = x }
}
module tools : start
  fn twice(n) { return n * 2 }
end                 # tools.twice(4), use tools`;
