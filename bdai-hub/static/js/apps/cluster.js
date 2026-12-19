/**
 * apps/cluster.js -- Cluster Lab: unsupervised learning with k-means.
 *
 * No labels are used for training.  If the dataset HAS labels (iris, blobs)
 * we compare afterwards: do the discovered clusters match the real groups?
 */

import { api } from "../core/api.js";
import { h, mount as fill, fmt, toast, busy, field, segmented } from "../core/dom.js";
import { icon } from "../core/icons.js";
import { BarChart, LineChart, ScatterChart, legend } from "../core/charts.js";

export function mount(root) {
  const s = { dataset: "blobs", k: 3, scale: false, centers: 4, view: "clusters" };
  const out = h("div", { class: "stack" });
  const kOut = h("span", { class: "range-value" }, s.k);
  const kRange = h("input", { type: "range", class: "range", min: 1, max: 10, value: s.k,
    onInput: () => { s.k = +kRange.value; kOut.textContent = s.k; }, onChange: run });
  const blobOut = h("span", { class: "range-value" }, s.centers);
  const blobRange = h("input", { type: "range", class: "range", min: 2, max: 8, value: s.centers,
    onInput: () => { s.centers = +blobRange.value; blobOut.textContent = s.centers; }, onChange: run });
  const scaleBox = h("input", { type: "checkbox", onChange: () => { s.scale = scaleBox.checked; run(); } });
  const runBtn = h("button", { class: "btn primary block", onClick: () => busy(runBtn, run) }, icon("cluster"), "Run k-means");
  let last = null;

  root.append(
    h("div", { class: "page-head" }, h("div", {}, h("h1", {}, "Cluster Lab"),
      h("p", { class: "sub" }, "k-means groups points around k centres without ever seeing a label. Use the elbow curve and silhouette score to choose k."))),
    h("div", { class: "split" },
      h("section", { class: "card sticky" },
        field("Dataset", segmented([["blobs", "Blobs"], ["iris", "Iris (4-D)"], ["moons", "Moons"], ["circles", "Circles"]], s.dataset,
          (v) => { s.dataset = v; run(); })),
        field("Blob centres (blobs only)", blobRange, null, blobOut),
        field("k — number of clusters", kRange, null, kOut),
        h("label", { class: "check", style: { marginBottom: "14px" } }, scaleBox, "Standardise features first"),
        runBtn,
        h("div", { class: "section-label", style: { marginTop: "20px" } }, "How k-means works"),
        h("ol", { class: "small muted", style: { paddingLeft: "18px", margin: 0 } },
          h("li", {}, "Place k centres (k-means++ spreads them out)."),
          h("li", {}, "Assign every point to its nearest centre."),
          h("li", {}, "Move each centre to the mean of its points."),
          h("li", {}, "Repeat until centres stop moving.")),
        h("p", { class: "tiny faint", style: { marginTop: "10px" } }, "Try moons/circles: k-means assumes round clusters, so it fails on curved shapes — a great lesson in an algorithm's assumptions.")),
      out));

  async function run() {
    try {
      const opts = s.dataset === "blobs" ? { centers: s.centers, n_samples: 300 } : {};
      last = await api.post("/api/ml/cluster", { dataset: s.dataset, k: s.k, scale: s.scale, dataset_options: opts });
      render(last);
    } catch (err) {
      toast(err.message, "error");
    }
  }

  function render(r) {
    const viz = h("div", { class: "viz-box" });
    const legendHost = h("div");
    const elbowEl = h("div"), histEl = h("div"), sizesEl = h("div");
    const draw = () => {
      const byCluster = s.view === "clusters";
      const pts = r.points.map((p) => [p[0], p[1], byCluster ? p[2] : p[3]]);
      const names = byCluster ? r.sizes.map((_, i) => `cluster ${i}`) : [...new Set(r.points.map((p) => p[3]))].sort().map((g) => `true class ${g}`);
      new ScatterChart(viz, { points: pts, centers: byCluster ? r.centers : null, groupNames: names, xLabel: r.axes[0], yLabel: r.axes[1] });
      fill(legendHost, legend(names));
    };
    const sil = r.silhouette;
    fill(out,
      h("section", { class: "card glow" }, h("div", { class: "metric-row" },
        [["Inertia", fmt.num(r.inertia, 2), "lower = tighter clusters"],
          ["Silhouette", sil === null ? "–" : fmt.num(sil), "−1 … 1, higher is better"],
          ["Iterations", r.iterations, "until convergence"],
          ["Match with labels", r.agreement === null ? "–" : fmt.pct(r.agreement), "majority-label purity"]]
          .map(([l, v, hint]) => h("div", { class: "metric", title: hint }, h("div", { class: "label" }, l), h("div", { class: "value" }, v), h("div", { class: "tiny faint" }, hint))))),
      h("div", { class: "grid grid-2" },
        h("section", { class: "card" },
          h("div", { class: "card-head" }, h("h3", {}, r.axes[0] === "PC1" ? "Clusters (PCA projection)" : "Clusters"),
            segmented([["clusters", "Found clusters"], ["truth", "True labels"]], s.view, (v) => { s.view = v; draw(); })),
          viz, legendHost,
          h("p", { class: "tiny faint", style: { marginTop: "6px" } }, "Numbered rings are the cluster centres (centroids).")),
        h("div", { class: "stack" },
          h("section", { class: "card" }, h("div", { class: "card-head" }, h("h3", {}, "Elbow curve"), h("span", { class: "hint" }, "inertia vs k")), elbowEl,
            h("p", { class: "tiny faint" }, "Inertia always falls as k grows. Pick the k where the curve bends — adding clusters after that buys little.")),
          h("section", { class: "card" }, h("div", { class: "card-head" }, h("h3", {}, "Inertia per iteration")), histEl),
          h("section", { class: "card" }, h("div", { class: "card-head" }, h("h3", {}, "Cluster sizes")), sizesEl))));
    draw();
    new LineChart(elbowEl, { series: { inertia: r.elbow.map((e) => e.inertia) }, x: r.elbow.map((e) => e.k), xLabel: "k", yLabel: "inertia", height: 200 });
    new LineChart(histEl, { series: { inertia: r.history }, x: r.history.map((_, i) => i + 1), xLabel: "iteration", height: 160 });
    new BarChart(sizesEl, { labels: r.sizes.map((_, i) => `cluster ${i}`), values: r.sizes, height: 170, format: (v) => `${v} points` });
  }

  run();
}
