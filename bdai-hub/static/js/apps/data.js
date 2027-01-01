/**
 * apps/data.js -- Data Explorer: load a CSV -> profile it -> train on it.
 *
 * Files are read IN THE BROWSER with the FileReader API, then the text is
 * sent to the server as JSON.  (For truly big files you would stream them
 * with multipart/form-data uploads -- a good extension exercise!)
 */

import { api } from "../core/api.js";
import { h, mount as fill, fmt, toast, busy, field, table } from "../core/dom.js";
import { icon } from "../core/icons.js";
import { Heatmap, Histogram, ScatterChart, legend, confusionMatrix } from "../core/charts.js";

const MAX_BYTES = 3 * 1024 * 1024;

export function mount(root) {
  let csv = null, name = null, profile = null;
  const body = h("div", { class: "stack" });
  const fileInput = h("input", { type: "file", accept: ".csv,.tsv,.txt,text/csv", hidden: true, onChange: () => readFile(fileInput.files[0]) });
  const drop = h("div", { class: "dropzone", tabindex: 0, role: "button",
    onClick: () => fileInput.click(),
    onKeydown: (e) => (e.key === "Enter" || e.key === " ") && fileInput.click(),
    onDragover: (e) => { e.preventDefault(); drop.classList.add("over"); },
    onDragleave: () => drop.classList.remove("over"),
    onDrop: (e) => { e.preventDefault(); drop.classList.remove("over"); readFile(e.dataTransfer.files[0]); },
  }, icon("upload"), h("div", {}, h("b", {}, "Drop a CSV file here"), " or click to browse"),
    h("div", { class: "tiny faint", style: { marginTop: "6px" } }, "Up to 5,000 rows × 60 columns · comma, semicolon, tab or pipe separated"));
  const pasteArea = h("textarea", { class: "textarea mono", placeholder: "…or paste CSV text here", style: { minHeight: "90px" } });

  root.append(
    h("div", { class: "page-head" }, h("div", {}, h("h1", {}, "Data Explorer"),
      h("p", { class: "sub" }, "Every data project starts with EDA — exploratory data analysis. Load data, understand each column, spot correlations, then model it.")),
      h("div", { class: "actions" }, ["iris", "housing", "moons"].map((s) =>
        h("button", { class: "btn sm", onClick: () => loadSample(s) }, icon("download"), `${s}.csv`)))),
    h("section", { class: "card" }, h("div", { class: "grid grid-2" }, drop,
      h("div", {}, pasteArea, h("div", { class: "row", style: { marginTop: "8px", justifyContent: "flex-end" } },
        h("button", { class: "btn", onClick: () => pasteArea.value.trim() && analyze(pasteArea.value, "pasted.csv") }, icon("bolt"), "Analyze pasted text")))), fileInput),
    body);

  fill(body, h("div", { class: "callout info" }, icon("info"), h("div", {}, "No data yet. Load a sample (top right) to see what the profiler finds.")));

  function readFile(file) {
    if (!file) return;
    if (file.size > MAX_BYTES) return toast("File is larger than 3 MB — sample it first.", "error");
    const reader = new FileReader();
    reader.onload = () => analyze(String(reader.result), file.name);
    reader.onerror = () => toast("Could not read the file", "error");
    reader.readAsText(file);
  }

  async function loadSample(sample) {
    try {
      const r = await api.get(`/api/data/sample/${sample}`);
      analyze(r.csv, r.name);
    } catch (err) { toast(err.message, "error"); }
  }

  async function analyze(text, filename) {
    fill(body, h("section", { class: "card" }, h("div", { class: "skeleton", style: { height: "260px" } })));
    try {
      profile = await api.post("/api/data/analyze", { csv: text, name: filename });
      csv = text;
      name = filename;
      render();
    } catch (err) {
      fill(body, h("div", { class: "callout bad" }, icon("alert"), err.message));
    }
  }

  function render() {
    const p = profile;
    const numeric = p.columns.filter((c) => c.type === "numeric");
    const heat = h("div", { class: "heatmap-wrap" });
    const trainHost = h("div");
    fill(body,
      h("section", { class: "card glow" },
        h("div", { class: "card-head" }, h("h3", {}, name), h("span", { class: "hint" }, `${p.rows.toLocaleString()} rows × ${p.columns.length} columns`)),
        h("div", { class: "metric-row" },
          [["Rows", p.rows.toLocaleString()], ["Columns", p.columns.length], ["Numeric", numeric.length],
            ["Categorical", p.columns.length - numeric.length], ["Missing cells", p.columns.reduce((a, c) => a + c.missing, 0)]]
            .map(([l, v]) => h("div", { class: "metric" }, h("div", { class: "label" }, l), h("div", { class: "value" }, v)))),
        p.insights.length ? h("div", { class: "stack", style: { marginTop: "14px", gap: "6px" } },
          p.insights.map((t) => h("div", { class: "callout info" }, icon("sparkle"), t))) : null),
      h("section", { class: "card" }, h("div", { class: "card-head" }, h("h3", {}, "Preview")),
        table(Object.keys(p.preview[0] || {}), p.preview.map((r) => Object.values(r)))),
      h("div", { class: "section-label" }, "Column profiles"),
      h("div", { class: "col-cards" }, p.columns.map(columnCard)),
      numeric.length >= 2 ? h("section", { class: "card" },
        h("div", { class: "card-head" }, h("h3", {}, "Correlation matrix"), h("span", { class: "hint" }, "Pearson r · blue = positive, red = negative")),
        h("div", { class: "grid grid-2" }, heat, h("div", { class: "small muted" },
          h("p", {}, "Correlation measures how two numeric columns move together, from −1 (perfect opposite) through 0 (unrelated) to +1 (perfect together)."),
          h("p", {}, "Strongly correlated features carry overlapping information. And remember: ", h("b", {}, "correlation is not causation"), " — ice-cream sales and sunburns correlate because of the sun.")))) : null,
      h("section", { class: "card" }, h("div", { class: "card-head" }, h("h3", {}, "Train a model on this data")), trainHost));
    if (numeric.length >= 2) new Heatmap(heat, { matrix: p.correlation.matrix, labels: p.correlation.names });
    renderTrainer(trainHost);
  }

  function columnCard(c) {
    const card = h("div", { class: "col-card" },
      h("h4", {}, h("span", { class: "mono" }, c.name), h("span", { class: `badge ${c.type === "numeric" ? "accent" : "violet"}` }, c.type)),
      h("div", { class: "kv" },
        h("div", {}, "count", h("b", {}, c.count)), h("div", {}, "missing", h("b", {}, c.missing)), h("div", {}, "unique", h("b", {}, c.unique)),
        c.type === "numeric" ? [
          h("div", {}, "mean", h("b", {}, fmt.num(c.mean))), h("div", {}, "std", h("b", {}, fmt.num(c.std))), h("div", {}, "median", h("b", {}, fmt.num(c.median))),
          h("div", {}, "min", h("b", {}, fmt.num(c.min))), h("div", {}, "q1–q3", h("b", {}, `${fmt.num(c.q1, 2)}–${fmt.num(c.q3, 2)}`)), h("div", {}, "max", h("b", {}, fmt.num(c.max))),
        ] : null));
    if (c.type === "numeric") {
      const hist = h("div");
      card.append(hist);
      requestAnimationFrame(() => new Histogram(hist, { edges: c.histogram.edges, counts: c.histogram.counts }));
    } else {
      const total = c.count || 1;
      card.append(h("div", {}, c.top.slice(0, 5).map((t) => h("div", { class: "bar-meter", style: { gridTemplateColumns: "90px 1fr 40px" } },
        h("span", { class: "small", style: { overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }, title: t.value }, t.value),
        h("div", { class: "track" }, h("div", { class: "fill", style: { width: `${(t.count / total) * 100}%` } })),
        h("span", { class: "v" }, t.count)))));
    }
    if (c.hint) card.append(h("div", { class: "hint" }, "💡 ", c.hint));
    return card;
  }

  function renderTrainer(host) {
    const cols = profile.columns.map((c) => c.name);
    const guess = profile.columns.find((c) => c.type === "categorical" && c.unique <= 20)?.name || cols[cols.length - 1];
    const targetSel = h("select", { class: "select" }, cols.map((c) => h("option", { value: c, selected: c === guess }, c)));
    const algoSel = h("select", { class: "select" },
      h("option", { value: "" }, "Auto (forest / linear regression)"),
      ["forest", "tree", "knn", "logistic", "naive_bayes", "mlp", "linear", "knn_regressor", "tree_regressor"].map((a) => h("option", { value: a }, a)));
    const saveBox = h("input", { type: "checkbox" });
    const out = h("div", { style: { marginTop: "14px" } });
    const btn = h("button", { class: "btn primary", onClick: () => busy(btn, async () => {
      try {
        const r = await api.post("/api/data/train", { csv, name, target: targetSel.value, algorithm: algoSel.value || null, save: saveBox.checked });
        showResult(out, r);
        if (saveBox.checked) toast("Model saved — find it in ML Lab", "success");
      } catch (err) { fill(out, h("div", { class: "callout bad" }, icon("alert"), err.message)); }
    }) }, icon("play"), "Train");
    fill(host, h("div", { class: "grid grid-3" }, field("Target column (what to predict)", targetSel), field("Algorithm", algoSel),
      h("div", { class: "field" }, h("label", {}, " "), h("div", { class: "row" }, btn, h("label", { class: "check" }, saveBox, "save model")))),
    h("p", { class: "tiny faint" }, "Numeric columns become features; rows with missing values are dropped; text targets become classes; numeric targets with many values mean regression."),
    out);
  }

  function showResult(out, r) {
    const m = r.metrics;
    const classif = r.task === "classification";
    const viz = h("div", { class: "viz-box" });
    fill(out,
      h("div", { class: "metric-row" }, (classif
        ? [["Task", "classification"], ["Accuracy", fmt.pct(m.accuracy)], ["F1", fmt.num(m.f1)], ["Features", r.features.length]]
        : [["Task", "regression"], ["R²", fmt.num(m.r2)], ["RMSE", fmt.num(m.rmse)], ["Features", r.features.length]])
        .map(([l, v]) => h("div", { class: "metric" }, h("div", { class: "label" }, l), h("div", { class: "value" }, v)))),
      h("div", { class: "callout info", style: { margin: "12px 0" } }, icon("info"), h("div", {}, `${r.label} · `, r.fit_verdict)),
      h("div", { class: "grid grid-2" },
        h("div", {}, viz, classif ? legend(r.classes) : null),
        classif ? confusionMatrix(r.confusion_matrix, r.classes) : h("p", { class: "muted small" }, "Points near the dashed diagonal are good predictions.")));
    if (r.viz.kind === "regression") new ScatterChart(viz, { points: r.viz.points.map((q) => [q[0], q[1], 0]), xLabel: "actual", yLabel: "predicted", diagonal: true, groupNames: ["row"] });
    else if (r.viz.kind === "boundary") new ScatterChart(viz, { points: r.viz.test, extraPoints: r.viz.train, boundary: r.viz.grid, groupNames: r.classes, xLabel: r.viz.x_label, yLabel: r.viz.y_label });
    else new ScatterChart(viz, { points: r.viz.points, groupNames: r.classes, xLabel: "PC1", yLabel: "PC2" });
  }
}
