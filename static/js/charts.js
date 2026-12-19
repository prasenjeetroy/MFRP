// =========================================================================
// A small chart library drawn on <canvas>: line, scatter and bar charts,
// with a hover tooltip and a "Data table" view under every chart.
//
// renderChart(container, {
//   type: "line" | "scatter" | "bar",
//   series: [{ name, slot: 1..3, data: [{x, y}], kind?: "line"|"points"|"bar" }],
//   xLabel, yLabel, height, refLines: [{ y, label }], fit: { slope, intercept, name },
//   formatX, formatY, square (equal x/y scale), integerY (whole-number y ticks only)
// })
// =========================================================================

const cssVar = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();

const defaultFormat = (v) => {
  if (typeof v !== "number") return String(v);
  if (Number.isInteger(v)) return v.toLocaleString();
  const abs = Math.abs(v);
  if (abs !== 0 && (abs < 0.001 || abs >= 1e6)) return v.toExponential(2);
  return v.toLocaleString(undefined, { maximumFractionDigits: 4 });
};

function niceTicks(min, max, count = 5) {
  if (!Number.isFinite(min) || !Number.isFinite(max)) return { min: 0, max: 1, ticks: [0, 1] };
  if (min === max) { min -= Math.abs(min) * 0.1 || 1; max += Math.abs(max) * 0.1 || 1; }
  const rough = (max - min) / count;
  const mag = 10 ** Math.floor(Math.log10(rough));
  const norm = rough / mag;
  const step = (norm < 1.5 ? 1 : norm < 3 ? 2 : norm < 7 ? 5 : 10) * mag;
  const lo = Math.floor(min / step) * step;
  const hi = Math.ceil(max / step) * step;
  const ticks = [];
  for (let t = lo; t <= hi + step / 2; t += step) ticks.push(Math.abs(t) < step / 1e6 ? 0 : t);
  return { min: lo, max: hi, ticks };
}

export function renderChart(container, config) {
  container.classList.add("chart");
  container.innerHTML = "";

  if (config.series.length > 1 || config.fit) {
    const legend = document.createElement("div");
    legend.className = "chart-legend";
    const items = config.series.map((s) => [s.name, s.slot]);
    if (config.fit) items.push([config.fit.name || "Best-fit line", config.fit.slot || 2]);
    for (const [name, slot] of items) {
      const span = document.createElement("span");
      const swatch = document.createElement("i");
      swatch.style.background = `var(--series-${slot})`;
      span.append(swatch, document.createTextNode(name));
      legend.append(span);
    }
    container.append(legend);
  }

  const canvas = document.createElement("canvas");
  canvas.setAttribute("role", "img");
  canvas.setAttribute("aria-label", config.ariaLabel || `${config.yLabel || "Chart"} by ${config.xLabel || "x"}`);
  const tip = document.createElement("div");
  tip.className = "chart-tip";
  tip.hidden = true;
  container.append(canvas, tip, buildTable(config));

  const state = { config, canvas, tip, container, hover: null };
  container._chart = state;
  canvas.addEventListener("mousemove", (e) => { state.hover = { x: e.offsetX, y: e.offsetY }; draw(state); });
  canvas.addEventListener("mouseleave", () => { state.hover = null; tip.hidden = true; draw(state); });
  draw(state);
}

/** Redraw every chart, e.g. after the theme changes or the window resizes. */
export function redrawCharts() {
  document.querySelectorAll(".chart").forEach((el) => el._chart && draw(el._chart));
}

function buildTable(config) {
  const details = document.createElement("details");
  const summary = document.createElement("summary");
  summary.textContent = "Data table";
  details.append(summary);
  details.addEventListener("toggle", () => {
    if (!details.open || details.querySelector("table")) return;
    const fx = config.formatX || defaultFormat;
    const fy = config.formatY || defaultFormat;
    const xs = [];
    const seen = new Set();
    for (const s of config.series) for (const d of s.data) if (!seen.has(d.x)) { seen.add(d.x); xs.push(d.x); }
    const limit = 200;
    const lookups = config.series.map((s) => new Map(s.data.map((d) => [d.x, d.y])));
    const wrap = document.createElement("div");
    wrap.className = "table-wrap";
    const table = document.createElement("table");
    const head = table.createTHead().insertRow();
    for (const label of [config.xLabel || "x", ...config.series.map((s) => s.name)]) {
      const th = document.createElement("th");
      th.textContent = label;
      head.append(th);
    }
    const body = table.createTBody();
    if (config.type === "scatter") {
      // Scatter points can share an x, so list them row by row.
      for (const s of config.series) for (const d of s.data.slice(0, limit)) {
        const row = body.insertRow();
        row.insertCell().textContent = fx(d.x);
        config.series.forEach((other) => { row.insertCell().textContent = other === s ? fy(d.y) : ""; });
      }
    } else {
      for (const x of xs.slice(0, limit)) {
        const row = body.insertRow();
        row.insertCell().textContent = fx(x);
        for (const map of lookups) {
          const y = map.get(x);
          const cell = row.insertCell();
          cell.className = "num";
          cell.textContent = y === null || y === undefined ? "–" : fy(y);
        }
      }
    }
    wrap.append(table);
    details.append(wrap);
    const total = config.type === "scatter" ? config.series.reduce((n, s) => n + s.data.length, 0) : xs.length;
    if (total > limit) {
      const note = document.createElement("p");
      note.className = "muted small";
      note.textContent = `Showing the first ${limit} of ${total.toLocaleString()} rows.`;
      details.append(note);
    }
  });
  return details;
}

function draw(state) {
  const { config, canvas, tip, container, hover } = state;
  const width = container.clientWidth || 600;
  const height = config.height || 280;
  const dpr = window.devicePixelRatio || 1;
  canvas.width = Math.round(width * dpr);
  canvas.height = Math.round(height * dpr);
  canvas.style.height = `${height}px`;
  const ctx = canvas.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, width, height);

  const colors = {
    text: cssVar("--text-secondary"),
    grid: cssVar("--grid"),
    surface: cssVar("--surface-1"),
    series: (slot) => cssVar(`--series-${slot}`),
  };
  const fx = config.formatX || defaultFormat;
  const fy = config.formatY || defaultFormat;
  const isBar = config.type === "bar";
  const pad = { left: 60, right: 18, top: 10, bottom: config.xLabel ? 44 : 28 };
  const plotW = width - pad.left - pad.right;
  const plotH = height - pad.top - pad.bottom;

  // ---- scales
  const allY = [];
  const allX = [];
  for (const s of config.series) for (const d of s.data) {
    if (d.y !== null && Number.isFinite(d.y)) allY.push(d.y);
    if (!isBar) allX.push(d.x);
  }
  for (const r of config.refLines || []) allY.push(r.y);
  let yMin = allY.length ? Math.min(...allY) : 0;
  let yMax = allY.length ? Math.max(...allY) : 1;
  if (isBar) yMin = Math.min(0, yMin);
  let xMin = allX.length ? Math.min(...allX) : 0;
  let xMax = allX.length ? Math.max(...allX) : 1;
  if (config.square) {
    xMin = yMin = Math.min(xMin, yMin);
    xMax = yMax = Math.max(xMax, yMax);
  }
  const yt = niceTicks(yMin, yMax);
  if (config.integerY) yt.ticks = yt.ticks.filter((t) => Number.isInteger(t)); // counts: no 0.5 ticks
  const xt = isBar ? null : niceTicks(xMin, xMax, Math.max(2, Math.floor(plotW / 90)));
  if (config.square) { xt.min = yt.min; xt.max = yt.max; xt.ticks = yt.ticks; }
  else if (xt && config.type === "line" && xMax > xMin) {
    // Line charts span exactly the data, with ticks only inside it.
    const eps = (xMax - xMin) * 1e-9;
    xt.ticks = xt.ticks.filter((t) => t >= xMin - eps && t <= xMax + eps);
    xt.min = xMin;
    xt.max = xMax;
  }

  const categories = isBar ? config.series[0].data.map((d) => d.x) : [];
  const band = isBar ? plotW / Math.max(1, categories.length) : 0;
  const sy = (y) => pad.top + plotH - ((y - yt.min) / (yt.max - yt.min)) * plotH;
  const sx = isBar
    ? (x) => pad.left + band * (categories.indexOf(x) + 0.5)
    : (x) => pad.left + ((x - xt.min) / (xt.max - xt.min)) * plotW;

  // ---- grid and axes (recessive)
  ctx.font = "12px system-ui, sans-serif";
  ctx.fillStyle = colors.text;
  ctx.strokeStyle = colors.grid;
  ctx.lineWidth = 1;
  ctx.textAlign = "right";
  ctx.textBaseline = "middle";
  for (const t of yt.ticks) {
    const y = Math.round(sy(t)) + 0.5;
    ctx.beginPath(); ctx.moveTo(pad.left, y); ctx.lineTo(pad.left + plotW, y); ctx.stroke();
    ctx.fillText(fy(t), pad.left - 8, y);
  }
  ctx.textAlign = "center";
  ctx.textBaseline = "top";
  if (isBar) {
    const every = Math.ceil(categories.length / Math.max(1, Math.floor(plotW / 50)));
    categories.forEach((c, i) => { if (i % every === 0) ctx.fillText(fx(c), sx(c), pad.top + plotH + 6); });
  } else {
    for (const t of xt.ticks) ctx.fillText(fx(t), sx(t), pad.top + plotH + 6);
  }
  if (config.xLabel) ctx.fillText(config.xLabel, pad.left + plotW / 2, height - 18);
  if (config.yLabel) {
    ctx.save();
    ctx.translate(12, pad.top + plotH / 2);
    ctx.rotate(-Math.PI / 2);
    ctx.textBaseline = "middle";
    ctx.fillText(config.yLabel, 0, 0);
    ctx.restore();
  }

  ctx.save();
  ctx.beginPath();
  ctx.rect(pad.left, pad.top - 2, plotW, plotH + 4);
  ctx.clip();

  // ---- reference lines (dashed, neutral)
  for (const r of config.refLines || []) {
    ctx.save();
    ctx.setLineDash([5, 4]);
    ctx.strokeStyle = colors.text;
    const y = sy(r.y);
    ctx.beginPath(); ctx.moveTo(pad.left, y); ctx.lineTo(pad.left + plotW, y); ctx.stroke();
    ctx.restore();
    if (r.label) {
      ctx.textAlign = "right"; ctx.textBaseline = "bottom";
      const w = ctx.measureText(r.label).width;
      ctx.fillStyle = colors.surface;
      ctx.fillRect(pad.left + plotW - w - 8, y - 18, w + 8, 15);
      ctx.fillStyle = colors.text;
      ctx.fillText(r.label, pad.left + plotW - 4, y - 3);
    }
  }

  // ---- bars
  const barSeries = config.series.filter((s) => (s.kind || config.type) === "bar");
  if (barSeries.length) {
    const gap = 2;
    const inner = Math.min(band * 0.8, 48);
    const each = (inner - gap * (barSeries.length - 1)) / barSeries.length;
    barSeries.forEach((s, si) => {
      ctx.fillStyle = colors.series(s.slot);
      for (const d of s.data) {
        const x0 = sx(d.x) - inner / 2 + si * (each + gap);
        const yTop = sy(Math.max(0, d.y));
        const h = Math.abs(sy(d.y) - sy(0));
        ctx.beginPath();
        if (ctx.roundRect) ctx.roundRect(x0, yTop, each, Math.max(h, 1), [Math.min(4, each / 2), Math.min(4, each / 2), 0, 0]);
        else ctx.rect(x0, yTop, each, Math.max(h, 1));
        ctx.fill();
      }
    });
  }

  // ---- best-fit line
  if (config.fit) {
    ctx.strokeStyle = colors.series(config.fit.slot || 2);
    ctx.lineWidth = 2;
    ctx.beginPath();
    ctx.moveTo(sx(xt.min), sy(config.fit.intercept + config.fit.slope * xt.min));
    ctx.lineTo(sx(xt.max), sy(config.fit.intercept + config.fit.slope * xt.max));
    ctx.stroke();
  }

  // ---- lines (gaps where y is null, e.g. 1/x at x = 0)
  for (const s of config.series.filter((s) => (s.kind || config.type) === "line")) {
    ctx.strokeStyle = colors.series(s.slot);
    ctx.lineWidth = 2;
    ctx.lineJoin = "round";
    ctx.beginPath();
    let pen = false;
    let prev = null;
    for (const d of s.data) {
      if (d.y === null || !Number.isFinite(d.y)) { pen = false; prev = null; continue; }
      const px = sx(d.x), py = sy(d.y);
      // Break the line at huge jumps such as tan(x) near pi/2.
      if (pen && prev && Math.abs(py - prev) > plotH * 3) pen = false;
      if (pen) ctx.lineTo(px, py); else ctx.moveTo(px, py);
      pen = true;
      prev = py;
    }
    ctx.stroke();
  }

  // ---- points
  for (const s of config.series.filter((s) => (s.kind || config.type) === "points" || config.type === "scatter" && !s.kind)) {
    const dense = s.data.length > 300;
    const r = dense ? 2.5 : 4;
    ctx.fillStyle = colors.series(s.slot);
    ctx.strokeStyle = colors.surface;
    ctx.lineWidth = 2;
    for (const d of s.data) {
      if (d.y === null) continue;
      ctx.beginPath();
      ctx.arc(sx(d.x), sy(d.y), r, 0, Math.PI * 2);
      if (!dense) ctx.stroke(); // surface ring so overlapping points stay readable
      ctx.fill();
    }
  }
  ctx.restore();

  // ---- hover layer
  if (!hover || hover.x < pad.left || hover.x > pad.left + plotW) { tip.hidden = true; return; }
  const rows = [];
  let title = "";
  let anchor = null;

  if (isBar) {
    const i = Math.floor((hover.x - pad.left) / band);
    if (i < 0 || i >= categories.length) { tip.hidden = true; return; }
    const cat = categories[i];
    ctx.fillStyle = colors.grid;
    ctx.globalAlpha = 0.5;
    ctx.fillRect(pad.left + band * i, pad.top, band, plotH);
    ctx.globalAlpha = 1;
    title = `${config.xLabel || ""} ${fx(cat)}`.trim();
    for (const s of config.series) {
      const d = s.data.find((p) => p.x === cat);
      if (d) rows.push([s, d.y]);
    }
    anchor = { x: sx(cat), y: hover.y };
  } else if (config.type === "scatter") {
    let best = null;
    for (const s of config.series) for (const d of s.data) {
      const dist = Math.hypot(sx(d.x) - hover.x, sy(d.y) - hover.y);
      if (dist < 16 && (!best || dist < best.dist)) best = { s, d, dist };
    }
    if (!best) { tip.hidden = true; return; }
    ctx.strokeStyle = colors.series(best.s.slot);
    ctx.lineWidth = 2;
    ctx.beginPath(); ctx.arc(sx(best.d.x), sy(best.d.y), 7, 0, Math.PI * 2); ctx.stroke();
    title = best.d.label || `${config.xLabel || "x"}: ${fx(best.d.x)}`;
    rows.push([best.s, best.d.y]);
    anchor = { x: sx(best.d.x), y: sy(best.d.y) };
  } else {
    const xVal = xt.min + ((hover.x - pad.left) / plotW) * (xt.max - xt.min);
    let snapX = null;
    for (const s of config.series) {
      const d = nearest(s.data, xVal);
      if (!d) continue;
      if (snapX === null) snapX = d.x;
      rows.push([s, d.y]);
      if (d.y !== null) {
        ctx.fillStyle = colors.series(s.slot);
        ctx.strokeStyle = colors.surface;
        ctx.lineWidth = 2;
        ctx.beginPath(); ctx.arc(sx(d.x), sy(d.y), 5, 0, Math.PI * 2); ctx.stroke(); ctx.fill();
      }
    }
    if (snapX === null) { tip.hidden = true; return; }
    ctx.strokeStyle = colors.text;
    ctx.lineWidth = 1;
    ctx.globalAlpha = 0.5;
    ctx.beginPath(); ctx.moveTo(sx(snapX), pad.top); ctx.lineTo(sx(snapX), pad.top + plotH); ctx.stroke();
    ctx.globalAlpha = 1;
    title = `${config.xLabel || "x"}: ${fx(snapX)}`;
    anchor = { x: sx(snapX), y: hover.y };
  }

  tip.replaceChildren();
  const head = document.createElement("div");
  head.className = "muted";
  head.textContent = title;
  tip.append(head);
  for (const [s, y] of rows) {
    const row = document.createElement("div");
    row.className = "tip-row";
    const dot = document.createElement("i");
    dot.style.background = colors.series(s.slot);
    const value = document.createElement("b");
    value.textContent = y === null ? "undefined" : fy(y);
    row.append(dot, document.createTextNode(`${s.name}: `), value);
    tip.append(row);
  }
  tip.hidden = false;
  const offsetTop = canvas.offsetTop;
  const left = anchor.x + 14 + tip.offsetWidth > width ? anchor.x - tip.offsetWidth - 14 : anchor.x + 14;
  tip.style.left = `${Math.max(0, left)}px`;
  tip.style.top = `${offsetTop + Math.max(0, Math.min(anchor.y - 20, height - tip.offsetHeight))}px`;
}

function nearest(data, x) {
  if (!data.length) return null;
  let lo = 0, hi = data.length - 1;
  while (hi - lo > 1) {
    const mid = (lo + hi) >> 1;
    if (data[mid].x < x) lo = mid; else hi = mid;
  }
  return Math.abs(data[lo].x - x) <= Math.abs(data[hi].x - x) ? data[lo] : data[hi];
}
