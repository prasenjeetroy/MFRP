/**
 * apps/ml.js -- ML Lab: pick a dataset + algorithm, tune, train, inspect.
 *
 * The parameter controls are GENERATED from the server's algorithm
 * catalogue (GET /api/ml/algorithms): add an algorithm in Python and its
 * sliders appear here automatically.  That's "data-driven UI".
 */

import { api } from "../core/api.js";
import { h, mount as fill, fmt, toast, busy, field, table, confirmDialog, emptyState } from "../core/dom.js";
import { icon } from "../core/icons.js";
import { BarChart, LineChart, ScatterChart, legend, confusionMatrix } from "../core/charts.js";

const SYNTHETIC = ["blobs", "moons", "circles", "spiral", "xor", "housing", "linear"];

export async function mount(root) {
  const [{ algorithms }, { datasets }] = await Promise.all([api.get("/api/ml/algorithms"), api.get("/api/ml/datasets")]);
  const s = { algorithm: "knn", dataset: "moons", params: {}, testSize: 0.25, scale: true, nSamples: 200, noise: 0.2 };
  const algo = () => algorithms.find((a) => a.name === s.algorithm);
  const ds = () => datasets.find((d) => d.name === s.dataset);
  const bigNoise = () => ["housing", "linear"].includes(s.dataset);

  const controls = h("div");
  const results = h("div", { class: "stack" });
  const saved = h("div");

  root.append(
    h("div", { class: "page-head" },
      h("div", {}, h("h1", {}, "ML Lab"),
        h("p", { class: "sub" }, "Supervised learning, end to end: split the data, scale it, fit a model, and judge it on examples it has never seen."))),
    h("div", { class: "split" },
      h("div", { class: "stack sticky" }, h("section", { class: "card" }, controls), h("section", { class: "card" }, h("div", { class: "card-head" }, h("h3", {}, "Saved models")), saved)),
      results));

  // ---------------------------------------------------------------- controls
  function paramControl(name, spec) {
    const value = s.params[name] ?? spec.default;
    if (spec.type === "choice") {
      const sel = h("select", { class: "select", onChange: () => { s.params[name] = sel.value; } },
        spec.choices.map((c) => h("option", { value: c, selected: c === value }, c)));
      return field(name, sel);
    }
    if (spec.type === "layers") {
      const inp = h("input", { class: "input mono", value: value.join(", "), onChange: () => {
        s.params[name] = inp.value.split(",").map((v) => parseInt(v, 10)).filter((v) => v > 0);
      } });
      return field(name, inp, "Neurons per hidden layer, e.g. 16, 8");
    }
    const isLog = spec.type === "float" && spec.max / Math.max(spec.min, 1e-6) > 1000;
    const out = h("span", { class: "range-value" }, fmt.num(value, 4));
    // log-scale slider for learning rates: equal slider steps = equal multiplicative steps
    const toSlider = (v) => (isLog ? Math.log10(Math.max(v, spec.min || 1e-6)) : v);
    const fromSlider = (v) => (isLog ? +(10 ** v).toPrecision(2) : spec.type === "int" ? Math.round(v) : +(+v).toFixed(3));
    const lo = isLog ? Math.log10(spec.min || 1e-6) : spec.min, hi = isLog ? Math.log10(spec.max) : spec.max;
    const range = h("input", {
      type: "range", class: "range", min: lo, max: hi, step: spec.type === "int" ? 1 : (hi - lo) / 200, value: toSlider(value),
      onInput: () => { s.params[name] = fromSlider(range.value); out.textContent = fmt.num(s.params[name], 4); },
    });
    return field(name, range, null, out);
  }

  function renderControls() {
    const current = algo();
    const compatible = datasets.filter((d) => d.task === current.task);
    if (!compatible.some((d) => d.name === s.dataset)) s.dataset = compatible[0].name;
    const algoSel = h("select", { class: "select", onChange: () => { s.algorithm = algoSel.value; s.params = {}; renderControls(); preview(); } },
      ["classification", "regression"].map((task) => h("optgroup", { label: task },
        algorithms.filter((a) => a.task === task).map((a) => h("option", { value: a.name, selected: a.name === s.algorithm }, a.label)))));
    const dsSel = h("select", { class: "select", onChange: () => {
      s.dataset = dsSel.value;
      s.noise = bigNoise() ? 10 : 0.2; // regression generators use noise in target units
      renderControls(); preview();
    } },
      compatible.map((d) => h("option", { value: d.name, selected: d.name === s.dataset }, `${d.name} (${d.samples} × ${d.features.length})`)));
    const synth = SYNTHETIC.includes(s.dataset);
    const nRange = h("input", { type: "range", class: "range", min: 50, max: 800, step: 10, value: s.nSamples,
      onInput: () => { s.nSamples = +nRange.value; nOut.textContent = s.nSamples; }, onChange: preview });
    const nOut = h("span", { class: "range-value" }, s.nSamples);
    const noiseRange = h("input", { type: "range", class: "range", min: 0, max: bigNoise() ? 40 : 0.6, step: bigNoise() ? 1 : 0.01, value: s.noise,
      onInput: () => { s.noise = +noiseRange.value; noiseOut.textContent = s.noise; }, onChange: preview });
    const noiseOut = h("span", { class: "range-value" }, s.noise);
    const testRange = h("input", { type: "range", class: "range", min: 0.1, max: 0.5, step: 0.05, value: s.testSize,
      onInput: () => { s.testSize = +testRange.value; testOut.textContent = fmt.pct(s.testSize, 0); } });
    const testOut = h("span", { class: "range-value" }, fmt.pct(s.testSize, 0));
    const scaleBox = h("input", { type: "checkbox", checked: s.scale, onChange: () => { s.scale = scaleBox.checked; } });
    const saveBox = h("input", { type: "checkbox" });
    const trainBtn = h("button", { class: "btn primary block", onClick: () => busy(trainBtn, () => train(saveBox.checked)) }, icon("play"), "Train model");

    fill(controls,
      h("div", { class: "section-label" }, "1 · Algorithm"),
      field("Model", algoSel),
      h("div", { class: "algo-explain" }, current.explain),
      h("div", { class: "section-label" }, "2 · Data"),
      field("Dataset", dsSel, ds()?.description),
      synth ? [field("Samples", nRange, null, nOut), field("Noise", noiseRange, null, noiseOut)] : null,
      field("Test split", testRange, "Held-out data the model never trains on", testOut),
      h("label", { class: "check", style: { marginBottom: "10px" } }, scaleBox, "Standardise features (fit on train only)"),
      h("div", { class: "section-label" }, "3 · Hyper-parameters"),
      h("div", { class: "param-grid" }, Object.entries(current.params).map(([n, spec]) => paramControl(n, spec))),
      h("label", { class: "check", style: { margin: "4px 0 14px" } }, saveBox, "Save model after training"),
      trainBtn);
  }

  // ---------------------------------------------------------------- preview
  function datasetOpts() {
    if (!SYNTHETIC.includes(s.dataset)) return {};
    return { n_samples: s.nSamples, noise: s.noise };
  }

  async function preview() {
    fill(results, h("section", { class: "card" }, h("div", { class: "skeleton", style: { height: "320px" } })));
    try {
      const q = new URLSearchParams(datasetOpts()).toString();
      const d = await api.get(`/api/ml/datasets/${s.dataset}${q ? "?" + q : ""}`);
      const sc = h("div", { class: "viz-box" });
      const classif = d.summary.task === "classification";
      fill(results,
        h("section", { class: "card" },
          h("div", { class: "card-head" }, h("h3", {}, `Dataset: ${d.summary.name}`),
            h("span", { class: "badge violet" }, d.summary.task)),
          h("p", { class: "muted small" }, d.summary.description),
          h("div", { class: "grid grid-2" },
            h("div", {}, sc, classif ? legend(d.target_names) : null,
              h("div", { class: "tiny faint", style: { marginTop: "6px" } }, d.scatter.axes[0] === "PC1"
                ? "4-D data flattened to 2-D with PCA (see Cluster Lab)." : "Each dot is one sample.")),
            h("div", { class: "stack" },
              classif ? h("div", {}, Object.entries(d.summary.classes).map(([k, v]) =>
                h("div", { class: "bar-meter" }, h("span", {}, k), h("div", { class: "track" }, h("div", { class: "fill", style: { width: `${(v / d.summary.samples) * 100}%` } })), h("span", { class: "v" }, v)))) : null,
              table(d.preview.columns, d.preview.rows.map((r) => d.preview.columns.map((c) => r[c])))))),
        h("div", { class: "callout info" }, icon("info"), h("div", {}, "Pick an algorithm and press ", h("b", {}, "Train model"), ". Try a linear model on moons, then k-NN — see how the boundary changes.")));
      new ScatterChart(sc, { points: d.scatter.points, groupNames: d.target_names, xLabel: d.scatter.axes[0], yLabel: d.scatter.axes[1] });
    } catch (err) {
      fill(results, h("div", { class: "callout bad" }, icon("alert"), err.message));
    }
  }

  // ---------------------------------------------------------------- train
  async function train(save) {
    try {
      const r = await api.post("/api/ml/train", {
        algorithm: s.algorithm, dataset: s.dataset, dataset_options: datasetOpts(),
        params: s.params, test_size: s.testSize, scale: s.scale, save,
      });
      renderResult(r);
      if (save) { toast("Model saved", "success"); loadSaved(); }
    } catch (err) {
      toast(err.message, "error");
    }
  }

  function renderResult(r) {
    const m = r.metrics;
    const classif = r.task === "classification";
    const tiles = classif
      ? [["Test accuracy", fmt.pct(m.accuracy)], ["Train accuracy", fmt.pct(r.train_accuracy)], ["F1 (macro)", fmt.num(m.f1)], ["Precision", fmt.num(m.precision)], ["Recall", fmt.num(m.recall)]]
      : [["R² (test)", fmt.num(m.r2)], ["R² (train)", fmt.num(r.train_r2)], ["RMSE", fmt.num(m.rmse)], ["MAE", fmt.num(m.mae)]];
    const verdictType = r.fit_verdict.startsWith("Good") ? "good" : "warn";
    const viz = h("div", { class: "viz-box" });
    const vizNote = h("div", { class: "tiny faint", style: { marginTop: "6px" } });
    const tabs = buildTabs(r);

    fill(results,
      h("section", { class: "card glow" },
        h("div", { class: "card-head" },
          h("h3", {}, `${r.label} on ${r.dataset}`),
          h("span", { class: "hint" }, `${r.n_train} train / ${r.n_test} test · ${r.train_ms} ms`)),
        h("div", { class: "metric-row" }, tiles.map(([l, v]) => h("div", { class: "metric" }, h("div", { class: "label" }, l), h("div", { class: "value" }, v)))),
        h("div", { class: `callout ${verdictType} verdict` }, icon(verdictType === "good" ? "check" : "alert"), h("div", {}, r.fit_verdict))),
      h("div", { class: "grid grid-2" },
        h("section", { class: "card" }, h("div", { class: "card-head" }, h("h3", {}, vizTitle(r.viz.kind))), viz,
          classif ? legend(r.classes) : null, vizNote),
        h("section", { class: "card" }, tabs)));

    if (r.viz.kind === "boundary") {
      new ScatterChart(viz, { points: r.viz.test, extraPoints: r.viz.train, boundary: r.viz.grid, groupNames: r.classes, xLabel: r.viz.x_label, yLabel: r.viz.y_label });
      vizNote.textContent = "Shaded regions = what the model predicts everywhere. Hollow markers = training data, filled = test data, ✗ = test mistakes. Darker shade = more confident.";
    } else if (r.viz.kind === "pca") {
      new ScatterChart(viz, { points: r.viz.points, groupNames: r.classes, xLabel: "PC1", yLabel: "PC2" });
      vizNote.textContent = `Test set projected onto 2 principal components (${fmt.pct(r.viz.explained[0] + r.viz.explained[1])} of variance). ✗ = misclassified.`;
    } else {
      new ScatterChart(viz, { points: r.viz.points.map((p) => [p[0], p[1], 0]), xLabel: "actual", yLabel: "predicted", diagonal: true, groupNames: ["house"] });
      vizNote.textContent = "Perfect predictions would sit on the dashed diagonal.";
    }
  }

  function vizTitle(kind) {
    return { boundary: "Decision boundary", pca: "Predictions (PCA view)", regression: "Predicted vs actual" }[kind];
  }

  function buildTabs(r) {
    const body = h("div");
    const tabs = [];
    if (r.confusion_matrix) tabs.push(["Confusion", () => h("div", {}, confusionMatrix(r.confusion_matrix, r.classes),
      h("p", { class: "tiny faint", style: { marginTop: "10px" } }, "Diagonal = correct. Off-diagonal cells show WHICH classes get confused."))]);
    if (r.loss_history && r.loss_history.length > 1) tabs.push(["Loss curve", () => {
      const el = h("div");
      setTimeout(() => new LineChart(el, { series: { loss: r.loss_history }, xLabel: "epoch (sampled)", yLabel: "loss" }));
      return h("div", {}, el, h("p", { class: "tiny faint" }, "Gradient descent pushes the loss down each epoch. A flat line early means the learning rate may be too small; jumps mean too large."));
    }]);
    if (r.importances) tabs.push(["Importance", () => {
      const el = h("div");
      setTimeout(() => new BarChart(el, { labels: Object.keys(r.importances), values: Object.values(r.importances), format: (v) => fmt.pct(v) }));
      return h("div", {}, el, h("p", { class: "tiny faint" }, "How much each feature reduced impurity across all tree splits."));
    }]);
    if (r.rules) tabs.push(["Rules", () => h("pre", { class: "code rules" }, r.rules)]);
    if (r.equation) tabs.push(["Equation", () => h("div", {},
      h("pre", { class: "code" }, "y = " + Object.entries(r.equation.coef).map(([f, w]) => `${w >= 0 ? "" : "-"}${Math.abs(w).toFixed(3)}·${f}`).join("\n  + ") + `\n  + ${r.equation.intercept.toFixed(3)}`),
      r.equation.note ? h("p", { class: "tiny faint" }, r.equation.note) : null)]);
    if (r.per_class) tabs.push(["Per class", () => table(["class", "precision", "recall", "f1", "support"],
      Object.entries(r.per_class).map(([k, v]) => [k, fmt.num(v.precision), fmt.num(v.recall), fmt.num(v.f1), v.support]), { numeric: [1, 2, 3, 4] })]);
    tabs.push(["Params", () => h("pre", { class: "code" }, JSON.stringify(r.params, null, 2))]);
    const bar = h("div", { class: "tabs", role: "tablist" });
    const select = (i) => {
      [...bar.children].forEach((b, j) => b.classList.toggle("active", i === j));
      fill(body, tabs[i][1]());
    };
    tabs.forEach(([label], i) => bar.append(h("button", { onClick: () => select(i) }, label)));
    select(0);
    return h("div", {}, bar, body);
  }

  // ---------------------------------------------------------------- saved models
  async function loadSaved() {
    try {
      const { models } = await api.get("/api/ml/models");
      fill(saved, models.length ? models.map((m) => {
        const score = m.metrics.accuracy ?? m.metrics.r2;
        return h("div", { class: "saved-model" },
          h("div", {}, h("div", { class: "small" }, m.name),
            h("div", { class: "tiny faint" }, `${m.task === "classification" ? "acc" : "R²"} ${fmt.num(score)} · ${fmt.ago(m.created_at)}`)),
          h("div", { class: "row", style: { gap: "4px" } },
            h("button", { class: "btn sm", title: "Predict", onClick: () => predictDialog(m) }, icon("wand")),
            h("button", { class: "btn sm danger", title: "Delete", onClick: async () => {
              if (await confirmDialog("Delete model?", `"${m.name}" will be removed.`)) {
                await api.del(`/api/ml/models/${m.id}`);
                loadSaved();
              }
            } }, icon("trash"))));
      }) : emptyState("flask", "Tick “Save model” before training to keep it here."));
    } catch (err) {
      fill(saved, h("div", { class: "callout bad" }, err.message));
    }
  }

  async function predictDialog(m) {
    const { model } = await api.get(`/api/ml/models/${m.id}`);
    const { modal } = await import("../core/dom.js");
    modal((close) => {
      const inputs = model.features.map((f) => h("input", { class: "input", type: "number", step: "any", placeholder: f, value: "0" }));
      const out = h("div", { style: { marginTop: "12px" } });
      const btn = h("button", { class: "btn primary", onClick: () => busy(btn, async () => {
        try {
          const r = await api.post(`/api/ml/models/${m.id}/predict`, { rows: [inputs.map((i) => +i.value)] });
          const label = r.labels ? r.labels[0] : fmt.num(r.predictions[0]);
          fill(out, h("div", { class: "callout good" }, icon("sparkle"), h("div", {}, "Prediction: ", h("b", {}, String(label)),
            r.probabilities ? h("div", { class: "tiny muted" }, model.classes.map((c, i) => `${c}: ${fmt.pct(r.probabilities[0][i])}`).join(" · ")) : null)));
        } catch (err) { fill(out, h("div", { class: "callout bad" }, err.message)); }
      }) }, icon("wand"), "Predict");
      return h("div", {},
        h("h2", {}, `Predict with “${model.name}”`),
        h("p", { class: "muted small" }, "Enter raw feature values — the saved scaler is applied automatically, just like in production."),
        h("div", { class: "grid grid-2" }, model.features.map((f, i) => field(f, inputs[i]))),
        out,
        h("div", { class: "actions" }, h("button", { class: "btn ghost", onClick: () => close() }, "Close"), btn));
    });
  }

  renderControls();
  preview();
  loadSaved();
}
