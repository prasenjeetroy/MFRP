/**
 * apps/brain.js -- Data Brain: a table goes in, plain-English answers come out.
 *
 * Two small neural networks run on the server:
 *   1. the COLUMN model reads every column and decides what it means
 *      (money, date, person name, place, yes/no...),
 *   2. the QUESTION model reads your question and decides what it asks
 *      (an average, a trend, a ranking...).
 * Ordinary code then computes the answer, so the numbers are exact.
 *
 * The page shows its working: how sure each model was, which words it
 * matched to which columns, and the pandas code that gives the same result.
 * If a model guessed wrong you can correct it: click a column's meaning to
 * change it, or pick another reading of your question.
 */

import { api } from "../core/api.js";
import { h, mount as fill, fmt, toast, busy, table } from "../core/dom.js";
import { icon } from "../core/icons.js";
import { BarChart, Histogram, LineChart, ScatterChart } from "../core/charts.js";

const MAX_BYTES = 3 * 1024 * 1024;
const KIND_BADGE = { numeric: "accent", group: "violet", time: "warn", label: "", text: "good" };

export function mount(root) {
  const state = { csv: null, name: null, info: null, types: {}, answers: null };
  const body = h("div", { class: "stack" });
  const fileInput = h("input", { type: "file", accept: ".csv,.tsv,.txt,text/csv", hidden: true, onChange: () => readFile(fileInput.files[0]) });
  const drop = h("div", { class: "dropzone", tabindex: 0, role: "button", style: { padding: "18px" },
    onClick: () => fileInput.click(),
    onKeydown: (e) => (e.key === "Enter" || e.key === " ") && fileInput.click(),
    onDragover: (e) => { e.preventDefault(); drop.classList.add("over"); },
    onDragleave: () => drop.classList.remove("over"),
    onDrop: (e) => { e.preventDefault(); drop.classList.remove("over"); readFile(e.dataTransfer.files[0]); },
  }, icon("upload"), h("div", {}, h("b", {}, "Drop your own CSV"), " or click to browse"),
    h("div", { class: "tiny faint", style: { marginTop: "4px" } }, "Up to 5,000 rows × 60 columns. Your file is read, never stored."));

  root.append(
    h("div", { class: "page-head" }, h("div", {}, h("h1", {}, "Data Brain"),
      h("p", { class: "sub" }, "Give it a table, ask it questions in plain English. Two small neural networks work out what your columns mean and what you're asking; ordinary code computes the exact answer.")),
      h("div", { class: "actions" }, ["employees", "sales", "students"].map((s) =>
        h("button", { class: "btn sm", onClick: () => loadSample(s) }, icon("table"), s)))),
    h("section", { class: "card" }, drop, fileInput),
    body);

  fill(body, h("div", { class: "callout info" }, icon("brain"), h("div", {},
    "Pick a sample table above (employees, sales or students) or drop in your own CSV. ",
    "Then ask things like ", h("i", {}, "“average salary by department”"), ", ", h("i", {}, "“who earns the most?”"),
    " or ", h("i", {}, "“how did revenue change over time?”"), ".")));
  modelCard(root);

  function readFile(file) {
    if (!file) return;
    if (file.size > MAX_BYTES) return toast("File is larger than 3 MB — sample it first.", "error");
    const reader = new FileReader();
    reader.onload = () => understand(String(reader.result), file.name, {});
    reader.onerror = () => toast("Could not read the file", "error");
    reader.readAsText(file);
  }

  async function loadSample(name) {
    try {
      const r = await api.get(`/api/brain/sample/${name}`);
      understand(r.csv, r.name, {});
    } catch (err) { toast(err.message, "error"); }
  }

  async function understand(csv, name, types) {
    if (!state.info || state.name !== name) fill(body, h("section", { class: "card" }, h("div", { class: "skeleton", style: { height: "220px" } })));
    try {
      const info = await api.post("/api/brain/understand", { csv, name, types });
      // keep earlier answers when only a column meaning changed
      if (state.name !== name || state.csv !== csv || !state.answers) state.answers = h("div", { class: "stack" });
      Object.assign(state, { csv, name, info, types });
      render();
    } catch (err) {
      fill(body, h("div", { class: "callout bad" }, icon("alert"), err.message));
    }
  }

  // ---------------------------------------------------------------- layout
  function render() {
    const info = state.info;
    const input = h("input", { class: "input", placeholder: `Ask about your ${info.entities}…`, maxlength: 300,
      "aria-label": "Your question", style: { fontSize: "1.05rem", padding: "12px 14px" },
      onKeydown: (e) => { if (e.key === "Enter") askBtn.click(); } });
    const answers = state.answers;
    const askBtn = h("button", { class: "btn primary", onClick: () => busy(askBtn, () => ask(input.value, answers)) }, icon("sparkle"), "Ask");
    const chips = h("div", { class: "row", style: { flexWrap: "wrap", gap: "6px", marginTop: "10px" } },
      info.suggestions.map((q) => h("button", { class: "btn sm ghost", onClick: () => { input.value = q; askBtn.click(); } }, q)));

    fill(body,
      h("section", { class: "card glow" },
        h("div", { class: "card-head" }, h("h3", {}, "Ask a question"), h("span", { class: "hint" }, state.name)),
        h("div", { class: "row", style: { gap: "8px" } }, h("div", { class: "grow" }, input), askBtn),
        chips),
      answers,
      h("section", { class: "card" },
        h("div", { class: "card-head" }, h("h3", {}, "What I understood"), h("span", { class: "hint" }, `${info.rows.toLocaleString()} ${info.entities} · ${info.columns.length} columns`)),
        h("p", { style: { marginTop: 0 } }, info.summary),
        h("p", { class: "tiny faint" }, "Each card is the column model's guess. Wrong? Change the meaning and every answer follows your choice."),
        h("div", { class: "col-cards" }, info.columns.map(columnCard))),
      info.insights.length ? h("section", { class: "card" },
        h("div", { class: "card-head" }, h("h3", {}, "Worth knowing"), h("span", { class: "hint" }, "found without being asked")),
        h("div", { class: "stack", style: { gap: "6px" } }, info.insights.map((t) => h("div", { class: "callout info" }, icon("sparkle"), t)))) : null,
      h("section", { class: "card" }, h("div", { class: "card-head" }, h("h3", {}, "Preview")),
        table(info.preview.columns, info.preview.rows)));
    input.focus();
  }

  function columnCard(c) {
    const select = h("select", { class: "select", style: { padding: "3px 28px 3px 8px", fontSize: "0.78rem", width: "auto", maxWidth: "70%" }, "aria-label": `Meaning of ${c.name}`,
      onChange: () => understand(state.csv, state.name, { ...state.types, [c.name]: select.value }) },
      state.info.types.map((t) => h("option", { value: t.type, selected: t.type === c.type }, t.label)));
    const conf = c.set_by_user ? "set by you" : `${Math.round(c.confidence * 100)}% sure`;
    const alts = c.alternatives.filter((a) => a.type !== c.type && a.p >= 0.05);
    return h("div", { class: "col-card" },
      h("h4", {}, h("span", { class: "mono", style: { overflow: "hidden", textOverflow: "ellipsis" } }, c.name),
        h("span", { class: `badge ${KIND_BADGE[c.kind] || ""}` }, c.kind)),
      h("div", { class: "row between", style: { margin: "6px 0" } }, select,
        h("span", { class: `tiny ${c.confidence < 0.6 && !c.set_by_user ? "" : "faint"}`, style: c.confidence < 0.6 && !c.set_by_user ? { color: "var(--warn)" } : {} }, conf)),
      h("div", { class: "bar-meter", style: { gridTemplateColumns: "1fr" } },
        h("div", { class: "track" }, h("div", { class: "fill", style: { width: `${c.confidence * 100}%` } }))),
      h("div", { class: "tiny muted", style: { marginTop: "6px", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }, title: c.examples.join(" · ") },
        c.examples.join(" · ")),
      alts.length && !c.set_by_user ? h("div", { class: "tiny faint", style: { marginTop: "4px" } },
        "or maybe: ", alts.map((a) => `${a.label} ${Math.round(a.p * 100)}%`).join(", ")) : null,
      c.overruled ? h("div", { class: "hint" }, "The values ruled out the model's first guess.") : null,
      c.missing ? h("div", { class: "tiny faint", style: { marginTop: "4px" } }, `${c.missing} missing`) : null);
  }

  // ---------------------------------------------------------------- asking
  async function ask(question, host, intent = null) {
    question = question.trim();
    if (!question) return;
    try {
      const r = await api.post("/api/brain/ask", { csv: state.csv, name: state.name, question, types: state.types, intent });
      host.prepend(answerCard(question, r, host));
    } catch (err) {
      host.prepend(h("div", { class: "callout bad" }, icon("alert"), err.message));
    }
  }

  function answerCard(question, r, host) {
    const u = r.understanding;
    const viz = r.chart ? h("div", { class: "viz-box" }) : null;
    const codeBox = r.code ? h("details", {}, h("summary", { class: "small muted", style: { cursor: "pointer" } }, "Show the pandas code for this answer"),
      h("pre", { class: "mono small", style: { whiteSpace: "pre-wrap", background: "var(--panel-2)", padding: "10px", borderRadius: "8px", marginTop: "8px" } }, r.code)) : null;
    const rows = r.table ? r.table.rows : [];
    const long = rows.length > 12;
    const tbl = r.table ? (long
      ? h("details", { style: { marginTop: viz ? "10px" : 0 } }, h("summary", { class: "small muted", style: { cursor: "pointer" } }, `Show the table (${rows.length} rows)`), table(r.table.columns, rows))
      : table(r.table.columns, rows)) : null;
    const side = viz && tbl && !long;
    const card = h("section", { class: "card" },
      h("div", { class: "card-head" }, h("h3", { style: { fontWeight: 500 } }, "“", question, "”"),
        h("button", { class: "icon-btn", title: "Remove", "aria-label": "Remove answer", onClick: () => card.remove() }, icon("x"))),
      h("div", { class: `callout ${r.failed ? "warn" : "good"}`, style: { fontSize: "1rem" } }, icon(r.failed ? "alert" : "check"),
        h("div", {}, r.answer, r.value && !r.failed ? h("div", { class: "tiny faint", style: { marginTop: "4px" } }, `${r.matched_rows.toLocaleString()} rows used`) : null)),
      r.bullets.length ? h("ul", { class: "small", style: { margin: "10px 0 0", paddingLeft: "20px" } }, r.bullets.map((b) => h("li", {}, b))) : null,
      r.notes.map((n) => h("div", { class: "tiny muted", style: { marginTop: "6px" } }, icon("info", 12), " ", n)),
      viz || tbl ? h("div", { class: side ? "grid grid-2" : "", style: { marginTop: "12px" } }, viz, tbl) : null,
      h("div", { style: { marginTop: "12px" } }, understood(question, u, host)),
      codeBox);
    if (viz) requestAnimationFrame(() => drawChart(viz, r.chart));
    return card;
  }

  function understood(question, u, host) {
    const chips = u.mentions.map((m) => {
      const label = m.kind === "number" ? `number ${m.value}` : m.kind === "entity" ? `${m.value} → each row` :
        m.kind === "value" ? `“${m.value}” in ${m.column}` : m.kind === "who" ? `who → ${m.column}` :
        m.kind === "implicit" ? `“${m.value}” → ${m.column}` : `${m.column}`;
      return h("span", { class: "token-chip tiny", style: { marginRight: "4px" } }, h("small", {}, m.kind), label);
    });
    const others = u.alternatives.filter((a) => a.intent !== u.intent).slice(0, 2);
    return h("details", { open: u.unsure || undefined },
      h("summary", { class: "small muted", style: { cursor: "pointer" } },
        "How I understood it: ", h("b", {}, u.intent_label.toLowerCase()), ` (${Math.round(u.confidence * 100)}% sure${u.forced ? ", chosen by you" : ""})`),
      h("div", { class: "stack", style: { gap: "8px", marginTop: "8px" } },
        u.unsure ? h("div", { class: "callout warn tiny" }, icon("alert"), "I'm not sure I understood. Did you mean one of the options below?") : null,
        h("div", { class: "tiny" }, h("span", { class: "faint" }, "What the question model read: "), h("code", { class: "inline" }, u.delexicalised)),
        chips.length ? h("div", {}, chips) : h("div", { class: "tiny faint" }, "No column names matched. Using your words as they are, plus the main columns."),
        u.alternatives.map((a) => h("div", { class: "bar-meter", style: { gridTemplateColumns: "150px 1fr 44px" } },
          h("span", { class: "tiny" }, a.label), h("div", { class: "track" }, h("div", { class: "fill", style: { width: `${a.p * 100}%` } })),
          h("span", { class: "v tiny" }, `${Math.round(a.p * 100)}%`))),
        others.length ? h("div", { class: "row", style: { gap: "6px", flexWrap: "wrap" } }, h("span", { class: "tiny faint" }, "Meant something else?"),
          others.map((a) => h("button", { class: "btn sm", onClick: (e) => busy(e.currentTarget, () => ask(question, host, a.intent)) }, a.label))) : null));
  }

  function drawChart(el, c) {
    const valueFmt = c.format === "share" ? (v) => fmt.pct(v, 0) : (v) => fmt.num(v, 2);
    if (c.type === "bar") new BarChart(el, { labels: c.labels.map(String), values: c.values, height: 260, format: valueFmt });
    else if (c.type === "line") new LineChart(el, { series: c.series, xLabels: c.labels, height: 260, format: valueFmt });
    else if (c.type === "histogram") new Histogram(el, { edges: c.edges, counts: c.counts, height: 240, label: c.label });
    else if (c.type === "scatter") new ScatterChart(el, { points: c.points, xLabel: c.xLabel, yLabel: c.yLabel, groupNames: ["row"] });
  }
}

// ------------------------------------------------------------------ model card
async function modelCard(root) {
  let cards;
  try { cards = await api.get("/api/brain/model"); } catch (err) {
    root.append(h("div", { class: "callout warn" }, icon("alert"), err.message));
    return;
  }
  const one = (title, c, what) => {
    const lossEl = h("div");
    const el = h("div", { class: "col-card" },
      h("h4", {}, title, h("span", { class: "badge accent" }, `${c.parameters.toLocaleString()} weights`)),
      h("p", { class: "small muted", style: { margin: "4px 0 10px" } }, c.task, ". ", what),
      h("div", { class: "kv" },
        h("div", {}, "layers", h("b", {}, c.architecture.join(" → "))),
        h("div", {}, "trained on", h("b", {}, `${c.training_examples.toLocaleString()} examples`)),
        h("div", {}, "training time", h("b", {}, `${c.training_seconds}s`))),
      h("div", { class: "metric-row", style: { margin: "10px 0" } },
        [["Generated test set", c.accuracy.generated_test, c.eval_sizes.generated_test],
          ["Hand-written examples", c.accuracy.handwritten, c.eval_sizes.handwritten],
          ...(c.accuracy.final_handwritten !== undefined ? [["Final unseen set", c.accuracy.final_handwritten, c.eval_sizes.final_handwritten]] : [])]
          .map(([l, v, n]) => h("div", { class: "metric" }, h("div", { class: "label" }, `${l} (${n})`), h("div", { class: "value" }, fmt.pct(v, 0))))),
      h("div", { class: "tiny muted" }, `Naive Bayes baseline on the hand-written examples: ${fmt.pct(c.baseline_naive_bayes_handwritten, 0)}`),
      lossEl,
      c.mistakes.length ? h("details", { style: { marginTop: "8px" } }, h("summary", { class: "tiny muted", style: { cursor: "pointer" } }, `Its ${c.mistakes.length} mistakes on hand-written examples`),
        h("ul", { class: "tiny", style: { paddingLeft: "18px" } }, c.mistakes.map((m) =>
          h("li", {}, `${m.header || m.question} — expected ${m.expected}, said ${m.predicted}`)))) : null);
    requestAnimationFrame(() => new LineChart(lossEl, { series: { "training loss": c.loss_history }, xLabel: "epoch", height: 120 }));
    return el;
  };
  root.append(h("section", { class: "card" },
    h("details", {},
      h("summary", { style: { cursor: "pointer" } }, h("b", {}, "Model cards"), h("span", { class: "muted small" }, " · how big the models are, what they learned from, and how well they do")),
      h("p", { class: "small muted" }, "Both models learned from synthetic examples written by a generator (bdai/brain/columns.py and questions.py). The generated test set only shows they learned the generator; the hand-written examples, in wordings and formats the generator never makes, are the honest score. Retrain with ", h("code", { class: "inline" }, "python3 -m bdai.brain.train"), "."),
      h("div", { class: "grid grid-2" },
        one("Column model", cards.columns, "Input: about 40 value statistics plus the header's words."),
        one("Question model", cards.questions, "Input: the question's words and word pairs, with column names replaced by placeholders.")))));
}
