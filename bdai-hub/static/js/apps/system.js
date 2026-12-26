/**
 * apps/system.js -- System Monitor: the server's vital signs.
 *
 * Polls /api/system/stats every 5 seconds (simple "polling"; WebSockets or
 * Server-Sent Events would PUSH updates instead -- a good next step).
 * Returning a cleanup function stops the timer when you leave the app.
 */

import { api } from "../core/api.js";
import { h, mount as fill, fmt } from "../core/dom.js";
import { icon } from "../core/icons.js";
import { BarChart, LineChart } from "../core/charts.js";

export function mount(root) {
  const tiles = h("div", { class: "grid grid-4" });
  const trafficEl = h("div"), statusEl = h("div"), routesHost = h("div"), dbHost = h("div"), infoHost = h("div");
  const history = { requests: [] };
  let lastRequests = null, trafficChart = null;

  root.append(
    h("div", { class: "page-head" }, h("div", {}, h("h1", {}, "System Monitor"),
      h("p", { class: "sub" }, "Live metrics from the running Python process. Every number here is collected by the framework's request pipeline in bdai/web/framework.py.")),
      h("span", { class: "badge good" }, icon("refresh", 12), "auto-refresh 5s")),
    tiles,
    h("div", { class: "grid grid-2", style: { marginTop: "var(--gap)" } },
      h("section", { class: "card" }, h("div", { class: "card-head" }, h("h3", {}, "Requests per interval")), trafficEl),
      h("section", { class: "card" }, h("div", { class: "card-head" }, h("h3", {}, "Responses by status code")), statusEl)),
    h("div", { class: "grid grid-3", style: { marginTop: "var(--gap)" } },
      h("section", { class: "card", style: { gridColumn: "span 2" } }, h("div", { class: "card-head" }, h("h3", {}, "Busiest routes")), routesHost),
      h("div", { class: "stack" },
        h("section", { class: "card" }, h("div", { class: "card-head" }, h("h3", { class: "card-title-icon" }, icon("database"), "Database rows")), dbHost),
        h("section", { class: "card" }, h("div", { class: "card-head" }, h("h3", { class: "card-title-icon" }, icon("cpu"), "Runtime")), infoHost))));

  async function refresh() {
    let s;
    try { s = await api.get("/api/system/stats"); } catch { return; }
    if (lastRequests !== null) {
      history.requests.push(s.requests - lastRequests - 1); // minus our own poll
      if (history.requests.length > 40) history.requests.shift();
    }
    lastRequests = s.requests;
    const tile = (label, value, sub, ic) => h("div", { class: "card stat" },
      h("div", { class: "row between" }, h("div", { class: "label" }, label), icon(ic, 16)), h("div", { class: "value" }, value), h("div", { class: "delta" }, sub));
    const errRate = s.requests ? (s.by_status["500"] || 0) / s.requests : 0;
    fill(tiles,
      tile("Uptime", fmt.duration(s.uptime), `v${s.version}`, "server"),
      tile("Requests", s.requests.toLocaleString(), `${s.errors} server errors (${fmt.pct(errRate, 2)})`, "bolt"),
      tile("Memory (peak RSS)", fmt.bytes(s.memory_mb), `${s.threads} threads`, "cpu"),
      tile("CPU time", `${fmt.num(s.cpu_seconds, 1)} s`, s.load ? `load ${s.load.map((l) => l.toFixed(2)).join(" / ")}` : "", "chart"));

    if (history.requests.length > 1) {
      if (!trafficChart) trafficChart = new LineChart(trafficEl, { series: { requests: history.requests }, xLabel: "5-second interval", yLabel: "requests", height: 220, yMin: 0 });
      else { trafficChart.series = [["requests", history.requests]]; trafficChart.draw(); }
    } else fill(trafficEl, h("div", { class: "empty" }, "Collecting samples…"));

    const codes = Object.keys(s.by_status);
    const statusColor = (c) => (c.startsWith("2") ? "#0aac23" : c.startsWith("3") ? "#338ced" : c.startsWith("4") ? "#fbb315" : "#dc3c3d");
    new BarChart(statusEl, { labels: codes.map((c) => `HTTP ${c}`), values: codes.map((c) => s.by_status[c]), colors: codes.map(statusColor), height: 220, format: (v) => `${v} responses` });

    const max = Math.max(1, ...s.top_routes.map((r) => r.count));
    fill(routesHost, s.top_routes.map((r) => {
      const [m, p] = r.route.split(" ");
      return h("div", { class: "bar-meter", style: { gridTemplateColumns: "minmax(0, 320px) 1fr 50px" } },
        h("span", { class: "row", style: { flexWrap: "nowrap", minWidth: 0 } }, h("span", { class: `method ${m}` }, m), h("span", { class: "mono tiny", style: { overflow: "hidden", textOverflow: "ellipsis" } }, p)),
        h("div", { class: "track" }, h("div", { class: "fill", style: { width: `${(r.count / max) * 100}%` } })),
        h("span", { class: "v" }, r.count));
    }));
    fill(dbHost, h("ul", { class: "timeline" }, Object.entries(s.db).map(([t, n]) => h("li", {}, h("span", { class: "when mono" }, t), h("span", { class: "mono" }, n.toLocaleString())))),
      h("div", { class: "tiny faint", style: { marginTop: "8px" } }, `SQLite file: ${s.db_path}`));
    fill(infoHost, h("ul", { class: "timeline" },
      [["Python", s.python], ["Platform", s.platform], ["Threads", s.threads]].map(([k, v]) => h("li", {}, h("span", { class: "when" }, k), h("span", { class: "small" }, v)))));
  }

  refresh();
  const timer = setInterval(refresh, 5000);
  return () => clearInterval(timer);
}
