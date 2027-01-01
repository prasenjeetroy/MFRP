/**
 * apps/neural.js -- Neural Network Playground.
 *
 * The server trains an MLP and sends back SNAPSHOTS of the decision boundary
 * taken during training, so we can replay learning like a flip-book.  The
 * network diagram draws every weight: blue = positive, red = negative,
 * thickness = magnitude.
 */

import { api } from "../core/api.js";
import { h, mount as fill, fmt, toast, busy, field, segmented } from "../core/dom.js";
import { icon } from "../core/icons.js";
import { LineChart, ScatterChart, legend } from "../core/charts.js";

export function mount(root) {
  const s = { dataset: "spiral", layers: [12, 12], activation: "tanh", lr: 0.05, epochs: 150, noise: 0.15, n: 210 };
  let timer = null;

  const layerHost = h("div", { class: "layer-editor" });
  const output = h("div", { class: "stack" });

  function renderLayers() {
    fill(layerHost,
      h("span", { class: "badge" }, "in: 2"),
      s.layers.map((n, i) => h("span", { class: "layer-chip" },
        h("button", { title: "fewer neurons", onClick: () => { s.layers[i] = Math.max(1, n - 2); renderLayers(); } }, "−"),
        String(n),
        h("button", { title: "more neurons", onClick: () => { s.layers[i] = Math.min(32, n + 2); renderLayers(); } }, "+"),
        h("button", { title: "remove layer", onClick: () => { s.layers.splice(i, 1); renderLayers(); } }, "×"))),
      s.layers.length < 4 ? h("button", { class: "btn sm", onClick: () => { s.layers.push(8); renderLayers(); } }, icon("plus"), "layer") : null,
      h("span", { class: "badge" }, "out: softmax"));
  }

  const slider = (key, min, max, step, label, fmtFn = (v) => v) => {
    const out = h("span", { class: "range-value" }, fmtFn(s[key]));
    const r = h("input", { type: "range", class: "range", min, max, step, value: s[key],
      onInput: () => { s[key] = +r.value; out.textContent = fmtFn(s[key]); } });
    return field(label, r, null, out);
  };
  const lrOut = h("span", { class: "range-value" }, s.lr);
  const lrRange = h("input", { type: "range", class: "range", min: -3, max: 0, step: 0.05, value: Math.log10(s.lr),
    onInput: () => { s.lr = +(10 ** +lrRange.value).toPrecision(2); lrOut.textContent = s.lr; } });
  const trainBtn = h("button", { class: "btn primary block", onClick: () => busy(trainBtn, train) }, icon("play"), "Train network");

  root.append(
    h("div", { class: "page-head" }, h("div", {}, h("h1", {}, "Neural Playground"),
      h("p", { class: "sub" }, "A linear model can only draw straight lines. Hidden layers with non-linear activations let a network bend space. Build one and watch it learn."))),
    h("div", { class: "split" },
      h("section", { class: "card sticky" },
        h("div", { class: "section-label" }, "Data"),
        segmented([["spiral", "Spiral"], ["moons", "Moons"], ["circles", "Circles"], ["xor", "XOR"], ["blobs", "Blobs"]], s.dataset, (v) => { s.dataset = v; }),
        h("div", { style: { height: "12px" } }),
        slider("n", 60, 400, 10, "Samples"),
        slider("noise", 0, 0.5, 0.01, "Noise"),
        h("div", { class: "section-label" }, "Architecture"),
        layerHost,
        h("div", { style: { height: "12px" } }),
        field("Activation", segmented([["tanh", "tanh"], ["relu", "ReLU"], ["sigmoid", "sigmoid"]], s.activation, (v) => { s.activation = v; })),
        h("div", { class: "section-label" }, "Training"),
        field("Learning rate (log scale)", lrRange, null, lrOut),
        slider("epochs", 10, 400, 10, "Epochs"),
        trainBtn,
        h("p", { class: "tiny faint", style: { marginTop: "10px" } }, "Tip: try a network with NO hidden layers on the spiral — it's just logistic regression and fails. Add layers and it succeeds.")),
      output));

  fill(output, h("div", { class: "card" }, h("div", { class: "empty" }, icon("network"), "Configure a network and press Train. Training runs on the Python server — pure Python, no NumPy.")));
  renderLayers();

  async function train() {
    clearInterval(timer);
    try {
      const r = await api.post("/api/ml/playground", {
        dataset: s.dataset, n_samples: s.n, noise: s.noise, hidden_layers: s.layers,
        activation: s.activation, learning_rate: s.lr, epochs: s.epochs,
      });
      render(r);
    } catch (err) {
      toast(err.message, "error");
    }
  }

  function render(r) {
    const vizEl = h("div", { class: "viz-box" });
    const lossEl = h("div");
    const netEl = h("canvas", { class: "net-diagram" });
    const frameLabel = h("span", { class: "mono small" });
    const scrub = h("input", { type: "range", class: "range grow", min: 0, max: r.frames.length - 1, value: r.frames.length - 1 });
    const play = h("button", { class: "btn sm" }, icon("play"), "Replay");
    const names = [...new Set(r.points.map((p) => p[2]))].sort().map((g) => `class ${g}`);
    const accType = r.accuracy > 0.9 ? "good" : r.accuracy > 0.7 ? "warn" : "bad";

    fill(output,
      h("section", { class: "card glow" },
        h("div", { class: "metric-row" },
          [["Accuracy", fmt.pct(r.accuracy)], ["Final loss", fmt.num(r.loss_history.at(-1), 4)], ["Parameters", r.n_params], ["Train time", `${r.ms} ms`]]
            .map(([l, v]) => h("div", { class: "metric" }, h("div", { class: "label" }, l), h("div", { class: "value" }, v)))),
        h("div", { class: `callout ${accType}`, style: { marginTop: "12px" } }, icon(accType === "good" ? "check" : "alert"),
          h("div", {}, accType === "good" ? "The network found a boundary that separates the classes." :
            accType === "warn" ? "Partly there. More epochs, more neurons, or a different learning rate may help." :
              "The network is stuck. A linear-ish model can't solve this — add hidden layers or raise the learning rate."))),
      h("div", { class: "grid grid-2" },
        h("section", { class: "card" }, h("div", { class: "card-head" }, h("h3", {}, "Decision boundary over time"), frameLabel), vizEl, legend(names),
          h("div", { class: "frame-scrubber" }, play, scrub)),
        h("div", { class: "stack" },
          h("section", { class: "card" }, h("div", { class: "card-head" }, h("h3", {}, "Network"), h("span", { class: "hint" }, r.architecture.join(" → "))), netEl,
            h("div", { class: "legend" }, h("span", {}, h("i", { style: { background: "#338ced" } }), "positive weight"), h("span", {}, h("i", { style: { background: "#eb6263" } }), "negative weight"))),
          h("section", { class: "card" }, h("div", { class: "card-head" }, h("h3", {}, "Training loss (cross-entropy)")), lossEl))));

    let chart = null;
    const showFrame = (i) => {
      const f = r.frames[i];
      frameLabel.textContent = `epoch ${f.epoch} · acc ${fmt.pct(f.accuracy)}`;
      if (!chart) chart = new ScatterChart(vizEl, { points: r.points, boundary: f.grid, groupNames: names, xLabel: "x1", yLabel: "x2" });
      else { chart.boundary = f.grid; chart.draw(); }
    };
    scrub.addEventListener("input", () => { clearInterval(timer); showFrame(+scrub.value); });
    play.addEventListener("click", () => {
      clearInterval(timer);
      let i = 0;
      timer = setInterval(() => {
        scrub.value = i;
        showFrame(i++);
        if (i >= r.frames.length) clearInterval(timer);
      }, 450);
    });
    showFrame(r.frames.length - 1);
    new LineChart(lossEl, { series: { loss: r.loss_history }, xLabel: "epoch", yLabel: "loss", height: 200 });
    requestAnimationFrame(() => drawNetwork(netEl, r.architecture, r.weights));
  }

  return () => clearInterval(timer);
}

/** Draw neurons as circles and every weight as a line. */
function drawNetwork(canvas, sizes, weights) {
  const rect = canvas.getBoundingClientRect();
  const dpr = window.devicePixelRatio || 1;
  canvas.width = rect.width * dpr;
  canvas.height = rect.height * dpr;
  const c = canvas.getContext("2d");
  c.scale(dpr, dpr);
  const W = rect.width, H = rect.height, padX = 30, padY = 16;
  const pos = sizes.map((n, L) => {
    const x = padX + (L * (W - 2 * padX)) / (sizes.length - 1);
    const shown = Math.min(n, 16);
    return Array.from({ length: shown }, (_, i) => [x, padY + ((i + 0.5) * (H - 2 * padY)) / shown]);
  });
  const maxW = Math.max(...weights.flat(2).map(Math.abs), 1e-9);
  weights.forEach((W_, L) => {
    W_.forEach((row, j) => row.forEach((w, i) => {
      if (j >= pos[L + 1].length || i >= pos[L].length) return;
      const [x1, y1] = pos[L][i], [x2, y2] = pos[L + 1][j];
      const t = Math.abs(w) / maxW;
      c.strokeStyle = w >= 0 ? `rgba(51,140,237,${0.15 + 0.75 * t})` : `rgba(235,98,99,${0.15 + 0.75 * t})`;
      c.lineWidth = 0.4 + 2.6 * t;
      c.beginPath(); c.moveTo(x1, y1); c.lineTo(x2, y2); c.stroke();
    }));
  });
  pos.forEach((layer, L) => layer.forEach(([x, y]) => {
    c.beginPath();
    c.arc(x, y, 5, 0, Math.PI * 2);
    c.fillStyle = L === 0 || L === pos.length - 1 ? "#a78bfa" : "#22d3ee";
    c.fill();
    c.lineWidth = 2;
    c.strokeStyle = "#0f1630";
    c.stroke();
  }));
}
