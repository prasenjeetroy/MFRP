/**
 * core/charts.js -- A small canvas charting library.
 *
 * Why canvas?  Drawing thousands of points or a 48x48 decision-boundary grid
 * as DOM/SVG elements would be slow; canvas is a pixel buffer we paint with
 * JavaScript.  The price: we must handle hi-DPI screens, resizing and
 * hover hit-testing ourselves -- which is exactly what this file does.
 *
 * Design rules followed (from our data-viz checklist):
 *   - categorical colours come from a fixed, colour-blind-validated order
 *   - scatter groups ALSO get a distinct marker shape (never colour alone)
 *   - thin 2px lines, >= 8px markers with a surface-coloured ring
 *   - grid lines and axes are quiet; every chart has a hover tooltip
 *   - one y-axis per chart, always
 */

import { h, fmt } from "./dom.js";

export const SERIES = ["#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b", "#0aac23", "#9887ef", "#eb6263"];
const SURFACE = "#0f1630";
const TEXT = "#e8edff";
const TEXT_2 = "#9aa6c8";
const GRID = "rgba(130,160,255,0.10)";
const AXIS = "rgba(130,160,255,0.28)";
const FONT = '11px "Inter", "Segoe UI", system-ui, sans-serif';
export const SHAPES = ["circle", "square", "triangle", "diamond", "cross", "star", "circle", "square"];

export const color = (i) => SERIES[i % SERIES.length];

// ------------------------------------------------------------------ base
class Chart {
  constructor(container, { height = 300, aspect = null, padding = {} } = {}) {
    this.container = container;
    container.classList.add("chart");
    if (aspect) container.style.aspectRatio = aspect;
    else container.style.height = `${height}px`;
    this.canvas = h("canvas", { role: "img" });
    this.tooltip = h("div", { class: "chart-tooltip", hidden: true });
    container.replaceChildren(this.canvas, this.tooltip);
    this.ctx = this.canvas.getContext("2d");
    this.pad = { top: 14, right: 16, bottom: 34, left: 48, ...padding };
    this.basePadLeft = this.pad.left;
    this.observer = new ResizeObserver(() => this.resize());
    this.observer.observe(container);
    this.canvas.addEventListener("mousemove", (e) => this.handleHover(e));
    this.canvas.addEventListener("mouseleave", () => this.hideTip());
  }

  resize() {
    const rect = this.container.getBoundingClientRect();
    if (!rect.width || !rect.height) return;
    const dpr = window.devicePixelRatio || 1;
    this.w = rect.width;
    this.h = rect.height;
    this.canvas.width = Math.round(rect.width * dpr);
    this.canvas.height = Math.round(rect.height * dpr);
    this.ctx.setTransform(dpr, 0, 0, dpr, 0, 0); // draw in CSS pixels
    this.draw();
  }

  get plot() {
    const p = this.pad;
    return { x: p.left, y: p.top, w: this.w - p.left - p.right, h: this.h - p.top - p.bottom };
  }

  showTip(x, y, html) {
    this.tooltip.innerHTML = html; // callers pass escaped/numeric content only
    this.tooltip.hidden = false;
    this.tooltip.style.left = `${Math.min(Math.max(x, 60), this.w - 60)}px`;
    this.tooltip.style.top = `${Math.max(y, 40)}px`;
  }

  hideTip() {
    this.tooltip.hidden = true;
    if (this.hover !== undefined) {
      this.hover = undefined;
      this.draw();
    }
  }

  handleHover() {}
  draw() {}

  clear() {
    this.ctx.clearRect(0, 0, this.w, this.h);
  }

  // Widen the left padding so the widest y tick label (plus the rotated axis
  // title) never collides with the plot. Call before reading this.plot.
  fitY(min, max, yLabel, ticks = null) {
    const c = this.ctx;
    c.font = FONT;
    const widest = Math.max(0, ...(ticks || niceTicks(min, max, 5)).map((t) => c.measureText(fmt.num(t, 2)).width));
    this.pad.left = Math.max(this.basePadLeft, Math.ceil(widest + 14 + (yLabel ? 18 : 0)));
  }

  axes(xScale, yScale, { xLabel, yLabel, xTicks, yTicks, xFormat = (t) => fmt.num(t, 2) } = {}) {
    const c = this.ctx, p = this.plot;
    c.font = FONT;
    c.lineWidth = 1;
    // horizontal grid + y labels
    c.textAlign = "right";
    c.textBaseline = "middle";
    for (const t of yTicks || niceTicks(yScale.min, yScale.max, 5)) {
      const y = yScale(t);
      if (y < p.y - 1 || y > p.y + p.h + 1) continue;
      c.strokeStyle = GRID;
      c.beginPath(); c.moveTo(p.x, y); c.lineTo(p.x + p.w, y); c.stroke();
      c.fillStyle = TEXT_2;
      c.fillText(fmt.num(t, 2), p.x - 8, y);
    }
    // x labels
    c.textAlign = "center";
    c.textBaseline = "top";
    for (const t of xTicks || niceTicks(xScale.min, xScale.max, 6)) {
      const x = xScale(t);
      if (x < p.x - 1 || x > p.x + p.w + 1) continue;
      c.fillStyle = TEXT_2;
      c.fillText(xFormat(t), x, p.y + p.h + 7);
    }
    c.strokeStyle = AXIS;
    c.beginPath(); c.moveTo(p.x, p.y + p.h); c.lineTo(p.x + p.w, p.y + p.h); c.stroke();
    if (xLabel) {
      c.fillStyle = TEXT_2;
      c.fillText(xLabel, p.x + p.w / 2, p.y + p.h + 21);
    }
    if (yLabel) {
      c.save();
      c.translate(10, p.y + p.h / 2);
      c.rotate(-Math.PI / 2);
      c.textBaseline = "middle";
      c.fillStyle = TEXT_2;
      c.fillText(yLabel, 0, 0);
      c.restore();
    }
  }
}

// ------------------------------------------------------------------ scales
export function linearScale(min, max, a, b) {
  if (min === max) { min -= 1; max += 1; }
  const s = (v) => a + ((v - min) / (max - min)) * (b - a);
  s.invert = (px) => min + ((px - a) / (b - a)) * (max - min);
  s.min = min;
  s.max = max;
  return s;
}

/** "Nice" tick values (1, 2, 5 x 10^n steps) like every charting library uses. */
export function niceTicks(min, max, count = 5) {
  if (!Number.isFinite(min) || !Number.isFinite(max)) return [];
  if (min === max) return [min];
  const span = max - min;
  const raw = span / count;
  const mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => span / s <= count + 1) || 10 * mag;
  const ticks = [];
  for (let t = Math.ceil(min / step) * step; t <= max + step * 1e-9; t += step) ticks.push(+t.toFixed(10));
  return ticks;
}

function extent(values, padFrac = 0) {
  let lo = Infinity, hi = -Infinity;
  for (const v of values) if (Number.isFinite(v)) { if (v < lo) lo = v; if (v > hi) hi = v; }
  if (lo === Infinity) return [0, 1];
  const pad = (hi - lo) * padFrac || (padFrac ? 0.5 : 0);
  return [lo - pad, hi + pad];
}

// ------------------------------------------------------------------ markers
export function drawMarker(c, shape, x, y, r, fill, { ring = true, hollow = false } = {}) {
  c.beginPath();
  switch (shape) {
    case "square": c.rect(x - r * 0.88, y - r * 0.88, r * 1.76, r * 1.76); break;
    case "triangle": c.moveTo(x, y - r * 1.1); c.lineTo(x + r, y + r * 0.8); c.lineTo(x - r, y + r * 0.8); c.closePath(); break;
    case "diamond": c.moveTo(x, y - r * 1.2); c.lineTo(x + r * 1.1, y); c.lineTo(x, y + r * 1.2); c.lineTo(x - r * 1.1, y); c.closePath(); break;
    case "cross": {
      const k = r * 0.42;
      c.moveTo(x - k, y - r); c.lineTo(x + k, y - r); c.lineTo(x + k, y - k); c.lineTo(x + r, y - k); c.lineTo(x + r, y + k);
      c.lineTo(x + k, y + k); c.lineTo(x + k, y + r); c.lineTo(x - k, y + r); c.lineTo(x - k, y + k); c.lineTo(x - r, y + k);
      c.lineTo(x - r, y - k); c.lineTo(x - k, y - k); c.closePath(); break;
    }
    case "star":
      for (let i = 0; i < 10; i++) {
        const a = -Math.PI / 2 + (i * Math.PI) / 5, rr = i % 2 ? r * 0.5 : r * 1.15;
        c.lineTo(x + rr * Math.cos(a), y + rr * Math.sin(a));
      }
      c.closePath(); break;
    default: c.arc(x, y, r, 0, Math.PI * 2);
  }
  if (ring) {
    c.lineWidth = 2;
    c.strokeStyle = SURFACE;
    c.stroke();
  }
  if (hollow) {
    c.lineWidth = 2;
    c.strokeStyle = fill;
    c.stroke();
  } else {
    c.fillStyle = fill;
    c.fill();
  }
}

function hexToRgb(hex) {
  const n = parseInt(hex.slice(1), 16);
  return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
}

function esc(s) {
  return String(s).replace(/[&<>"']/g, (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[ch]);
}

// ------------------------------------------------------------------ line chart
export class LineChart extends Chart {
  /** series: { name: [y0, y1, ...] }  (x = index, or opts.x array).
   *  xLabels: optional text for each index, e.g. ["2024-01", "2024-02", ...].
   *  For graphs of functions (plot() in BDAI Script): a null y is a gap,
   *  breaks: { name: [i, ...] } leaves out the segment from point i to i + 1,
   *  yMax with yMin fixes the y range (the line is clipped to it), and
   *  zeroLines draws the x and y axes through 0. */
  constructor(container, { series, x = null, xLabels = null, xLabel, yLabel, height = 260, yMin = null, yMax = null,
    breaks = {}, zeroLines = false, format = (v) => (v == null ? "—" : fmt.num(v, 4)) }) {
    super(container, { height });
    this.series = Object.entries(series).filter(([, v]) => v && v.length);
    this.x = x;
    this.xLabels = xLabels;
    this.breaks = Object.fromEntries(Object.entries(breaks || {}).map(([k, v]) => [k, new Set(v)]));
    this.opts = { xLabel, yLabel, yMin, yMax, zeroLines, format };
    if (xLabels) {
      const n = xLabels.length, step = Math.max(1, Math.ceil(n / 6));
      this.opts.xTicks = [...Array(n).keys()].filter((i) => i % step === 0);
      this.opts.xFormat = (i) => xLabels[i] ?? "";
    }
    this.resize();
  }

  draw() {
    if (!this.w) return;
    this.clear();
    if (!this.series.length) return;
    const n = Math.max(...this.series.map(([, v]) => v.length));
    const xs = this.x || [...Array(n).keys()];
    let [y0, y1] = extent(this.series.flatMap(([, v]) => v), 0.06);
    if (this.opts.yMax != null) y1 = this.opts.yMax;
    this.fitY(this.opts.yMin ?? y0, y1, this.opts.yLabel);
    const c = this.ctx, p = this.plot;
    this.xs = linearScale(xs[0], xs[xs.length - 1], p.x, p.x + p.w);
    this.ys = linearScale(this.opts.yMin ?? y0, y1, p.y + p.h, p.y);
    this.axes(this.xs, this.ys, this.opts);
    if (this.opts.zeroLines) {                    // the axes through 0, when 0 is in view
      c.strokeStyle = AXIS;
      c.lineWidth = 1;
      const Y = this.ys(0), X = this.xs(0);
      if (Y >= p.y && Y <= p.y + p.h) { c.beginPath(); c.moveTo(p.x, Y); c.lineTo(p.x + p.w, Y); c.stroke(); }
      if (X >= p.x && X <= p.x + p.w) { c.beginPath(); c.moveTo(X, p.y); c.lineTo(X, p.y + p.h); c.stroke(); }
    }
    c.save();
    c.beginPath(); c.rect(p.x, p.y, p.w, p.h); c.clip();   // a fixed y range cuts off spikes
    this.series.forEach(([name, values], si) => {
      const breaks = this.breaks[name];
      c.strokeStyle = color(si);
      c.lineWidth = 2;
      c.lineJoin = "round";
      c.beginPath();
      let pen = false;                            // is the pen down (drawing)?
      values.forEach((v, i) => {
        if (v == null || !Number.isFinite(v)) { pen = false; return; }   // a gap
        const X = this.xs(xs[i]), Y = this.ys(v);
        pen ? c.lineTo(X, Y) : c.moveTo(X, Y);
        pen = !breaks?.has(i);                    // a break: don't join i to i + 1
      });
      c.stroke();
    });
    c.restore();
    this.series.forEach(([name, values], si) => {
      // direct label at the line end when there are few series
      if (this.series.length > 1 && this.series.length <= 4) {
        let last = values.length - 1;
        while (last > 0 && values[last] == null) last--;
        const ly = Math.min(Math.max(this.ys(values[last] ?? 0), p.y + 10), p.y + p.h);
        c.fillStyle = TEXT;
        c.font = FONT;
        c.textAlign = "right";
        c.fillText(name, this.xs(xs[last]) - 4, ly - 8);
      }
    });
    if (this.hover !== undefined) {
      const X = this.xs(xs[this.hover]);
      c.strokeStyle = AXIS;
      c.lineWidth = 1;
      c.beginPath(); c.moveTo(X, p.y); c.lineTo(X, p.y + p.h); c.stroke();
      this.series.forEach(([, v], si) => {
        const y = v[this.hover];
        if (y != null && Number.isFinite(y) && this.ys(y) >= p.y && this.ys(y) <= p.y + p.h) drawMarker(c, "circle", X, this.ys(y), 4, color(si));
      });
    }
  }

  handleHover(e) {
    if (!this.xs) return;
    const rect = this.canvas.getBoundingClientRect();
    const mx = e.clientX - rect.left;
    const n = Math.max(...this.series.map(([, v]) => v.length));
    const xs = this.x || [...Array(n).keys()];
    let best = 0;
    xs.forEach((xv, i) => { if (Math.abs(this.xs(xv) - mx) < Math.abs(this.xs(xs[best]) - mx)) best = i; });
    if (best !== this.hover) { this.hover = best; this.draw(); }
    const rows = this.series.map(([name, v], si) =>
      `<span style="color:${color(si)}">●</span> ${esc(name)}: <b>${esc(this.opts.format(v[best]))}</b>`).join("<br>");
    const head = this.xLabels ? esc(this.xLabels[best]) : `${esc(this.opts.xLabel || "x")} ${esc(fmt.num(xs[best]))}`;
    const tipY = Math.min(Math.max(this.ys(this.series[0][1][best] ?? 0), this.plot.y), this.plot.y + this.plot.h);
    this.showTip(this.xs(xs[best]), tipY, `${head}<br>${rows}`);
  }
}

// ------------------------------------------------------------------ 3D graph
// One blue, dark (low z) to light (high z): height is a magnitude, so a single
// hue ramp, with the low end receding into the dark surface.
const DEPTH_RAMP = ["#0e3d7e", "#0f4a96", "#1757ac", "#1b64be", "#2370cd", "#257de0", "#338ced",
  "#519ced", "#6aabf1", "#84b9f3", "#9dc8f7", "#b6d5f8", "#cce3fd"].map(hexToRgb);

function rampColor(t) {
  const u = Math.min(1, Math.max(0, t)) * (DEPTH_RAMP.length - 1);
  const i = Math.min(DEPTH_RAMP.length - 2, Math.floor(u)), f = u - i;
  const [a, b] = [DEPTH_RAMP[i], DEPTH_RAMP[i + 1]];
  return `rgb(${a.map((v, k) => Math.round(v + (b[k] - v) * f)).join(",")})`;
}

/** A 3D graph on a 2D canvas: a surface z = f(x, y) on a grid (z[j][i] is the
 *  value at x[i], y[j]; null is a hole), a cloud of [x, y, z] points, 3D
 *  lines (curves: { name: [[x, y, z] or null, ...] }, with t the parameter of
 *  each point), or a vector field (field: { arrows: [[x, y, z, u, v, w], ...],
 *  ranges: { x, y, z }, normalize }): an arrow at each point, coloured by its
 *  size, the longest as long as the grid spacing.  Drag to turn it, hover to read a point.  Faces and line
 *  pieces are drawn far to near (the painter's method).  One surface or line is
 *  coloured by height, with a colour bar as the key; several lines each get a
 *  series colour (and a legend, from the caller). */
export class Graph3D extends Chart {
  constructor(container, { x = null, y = null, z = null, points = null, curves = null, t = null,
    field = null, zRange = null, labels = {}, height = 360 }) {
    super(container, { height, padding: { left: 0, right: 0, top: 0, bottom: 0 } });
    this.field = field;
    this.grid = z ? { x, y, z } : null;
    this.curves = curves ? Object.entries(curves) : null;
    this.t = t;
    const cloud = points || (this.curves ? this.curves.flatMap(([, pts]) => pts.filter(Boolean)) : null);
    this.points = points;
    const widen = ([a, b]) => (a === b ? [a - 1, b + 1] : [a, b]);
    if (field) {
      this.range = { x: field.ranges.x, y: field.ranges.y, z: field.ranges.z };
      const sizes = field.arrows.map((a) => Math.hypot(a[3], a[4], a[5]));
      this.sizeRange = widen(extent(sizes));
      // the grid spacing, in the [-1, 1] cube: how long the longest arrow may be
      const n = Math.max(2, Math.round(Math.cbrt(field.arrows.length)));
      this.spacing = 2 / (n - 1);
    } else {
      const xs = cloud ? cloud.map((p) => p[0]) : x, ys = cloud ? cloud.map((p) => p[1]) : y;
      const zs = cloud ? cloud.map((p) => p[2]) : z.flat().filter((v) => v != null);
      this.range = { x: widen(extent(xs)), y: widen(extent(ys)), z: widen(zRange || extent(zs)) };
    }
    this.labels = { x: labels.x ?? "x", y: labels.y ?? "y", z: labels.z ?? "z" };
    this.yaw = -0.75;          // turn around the vertical axis
    this.pitch = 0.55;         // tilt: 0 looks from the side, pi / 2 from above
    this.canvas.style.cursor = "grab";
    this.canvas.style.touchAction = "none";
    this.canvas.addEventListener("pointerdown", (e) => {
      this.drag = { x: e.clientX, y: e.clientY, yaw: this.yaw, pitch: this.pitch };
      this.canvas.setPointerCapture(e.pointerId);
      this.canvas.style.cursor = "grabbing";
      this.tooltip.hidden = true;
    });
    this.canvas.addEventListener("pointermove", (e) => {
      if (!this.drag) return;
      this.yaw = this.drag.yaw + (e.clientX - this.drag.x) * 0.01;
      this.pitch = Math.min(1.5, Math.max(0.05, this.drag.pitch + (e.clientY - this.drag.y) * 0.01));
      this.draw();
    });
    const stop = () => { this.drag = null; this.canvas.style.cursor = "grab"; };
    this.canvas.addEventListener("pointerup", stop);
    this.canvas.addEventListener("pointercancel", stop);
    this.resize();
  }

  // data -> the cube [-1, 1]^3 (z squashed a little, so the box isn't too tall)
  norm(axis, v) {
    const [a, b] = this.range[axis];
    return ((v - a) / (b - a)) * 2 - 1;
  }

  project(nx, ny, nz) {
    const c = Math.cos(this.yaw), s = Math.sin(this.yaw), cp = Math.cos(this.pitch), sp = Math.sin(this.pitch);
    const x1 = nx * c - ny * s, y1 = nx * s + ny * c, z = nz * 0.75;
    return { X: this.cx + x1 * this.scale, Y: this.cy - (z * cp + y1 * sp) * this.scale, depth: y1 * cp - z * sp };
  }

  draw() {
    if (!this.w) return;
    this.clear();
    const c = this.ctx;
    this.cx = (this.w - 70) / 2;
    this.cy = this.h / 2 + 8;
    this.scale = Math.min(this.w - 70, this.h) * (this.field ? 0.27 : 0.3);   // arrows reach past the box
    this.drawBox();
    this.marks = [];
    if (this.grid) this.drawSurface();
    else if (this.curves) this.drawCurves();
    else if (this.field) this.drawField();
    else this.drawPoints();
    if (this.hover) {
      const m = this.hover;
      drawMarker(c, "circle", m.X, m.Y, 5, m.color
        || rampColor((m.z - this.range.z[0]) / (this.range.z[1] - this.range.z[0])));
    }
    if (this.field) this.drawColorBar(this.sizeRange, "size");
    else if (!this.curves || this.curves.length === 1) this.drawColorBar(this.range.z);
    c.font = FONT;
    c.fillStyle = TEXT_2;
    c.textAlign = "left";
    c.textBaseline = "bottom";
    c.fillText("drag to turn", 8, this.h - 6);
  }

  drawBox() {
    const c = this.ctx, P = (x, y, z) => this.project(x, y, z);
    c.lineWidth = 1;
    // the floor (z = -1), with a light grid
    c.strokeStyle = GRID;
    for (let k = -1; k <= 1.001; k += 0.5) {
      for (const [a, b] of [[P(k, -1, -1), P(k, 1, -1)], [P(-1, k, -1), P(1, k, -1)]]) {
        c.beginPath(); c.moveTo(a.X, a.Y); c.lineTo(b.X, b.Y); c.stroke();
      }
    }
    const corners = [[-1, -1], [1, -1], [1, 1], [-1, 1]];
    c.strokeStyle = AXIS;
    c.beginPath();
    corners.forEach(([x, y], i) => { const p = P(x, y, -1); i ? c.lineTo(p.X, p.Y) : c.moveTo(p.X, p.Y); });
    c.closePath(); c.stroke();
    // the z axis stands at the floor corner furthest left on screen
    const [zx, zy] = corners.reduce((best, k) => (P(k[0], k[1], -1).X < P(best[0], best[1], -1).X ? k : best));
    const z0 = P(zx, zy, -1), z1 = P(zx, zy, 1);
    c.beginPath(); c.moveTo(z0.X, z0.Y); c.lineTo(z1.X, z1.Y); c.stroke();
    c.font = FONT;
    c.fillStyle = TEXT_2;
    // tick labels: x and y along the floor edges nearest the viewer
    const near = (edges) => edges.reduce((a, b) => (P(...a.mid, -1).depth < P(...b.mid, -1).depth ? a : b));
    const xEdge = near([{ mid: [0, -1], y: -1 }, { mid: [0, 1], y: 1 }]);
    const yEdge = near([{ mid: [-1, 0], x: -1 }, { mid: [1, 0], x: 1 }]);
    const label = (p, text, out) => {
      const dx = p.X - this.cx, dy = p.Y - this.cy, len = Math.hypot(dx, dy) || 1;
      c.textAlign = dx > 4 ? "left" : dx < -4 ? "right" : "center";
      c.textBaseline = "middle";
      c.fillText(text, p.X + (dx / len) * out, p.Y + (dy / len) * out);
    };
    for (const t of niceTicks(...this.range.x, 4)) label(P(this.norm("x", t), xEdge.y * 1.08, -1), fmt.num(t, 2), 8);
    for (const t of niceTicks(...this.range.y, 4)) label(P(yEdge.x * 1.08, this.norm("y", t), -1), fmt.num(t, 2), 8);
    c.textAlign = "right";
    c.textBaseline = "middle";
    for (const t of niceTicks(...this.range.z, 4)) {
      const p = P(zx, zy, this.norm("z", t));
      c.fillText(fmt.num(t, 2), p.X - 6, p.Y);
    }
    c.fillStyle = TEXT;
    label(P(0, xEdge.y * 1.35, -1), this.labels.x, 14);
    label(P(yEdge.x * 1.35, 0, -1), this.labels.y, 14);
    c.textAlign = "center";
    c.textBaseline = "bottom";
    c.fillText(this.labels.z, z1.X, z1.Y - 6);
  }

  drawSurface() {
    const c = this.ctx, { x, y, z } = this.grid, [zLo, zHi] = this.range.z;
    const pts = z.map((row, j) => row.map((v, i) => (v == null ? null : {
      ...this.project(this.norm("x", x[i]), this.norm("y", y[j]), this.norm("z", Math.min(zHi, Math.max(zLo, v)))),
      x: x[i], y: y[j], z: v, inRange: v >= zLo && v <= zHi,
    })));
    const faces = [];
    for (let j = 0; j + 1 < pts.length; j++) {
      for (let i = 0; i + 1 < pts[j].length; i++) {
        const q = [pts[j][i], pts[j][i + 1], pts[j + 1][i + 1], pts[j + 1][i]];
        if (q.some((p) => !p || !p.inRange)) continue;       // a hole, or a spike cut off
        faces.push({ q, depth: (q[0].depth + q[1].depth + q[2].depth + q[3].depth) / 4,
          t: ((q[0].z + q[1].z + q[2].z + q[3].z) / 4 - zLo) / (zHi - zLo) });
      }
    }
    faces.sort((a, b) => b.depth - a.depth);                  // far first
    c.lineWidth = 0.6;
    c.strokeStyle = "rgba(6, 10, 28, 0.45)";                   // a fine mesh shows the shape
    for (const f of faces) {
      c.fillStyle = rampColor(f.t);
      c.beginPath();
      f.q.forEach((p, k) => (k ? c.lineTo(p.X, p.Y) : c.moveTo(p.X, p.Y)));
      c.closePath();
      c.fill();
      c.stroke();
    }
    this.marks = pts.flat().filter((p) => p && p.inRange);
  }

  drawPoints() {
    const c = this.ctx, [zLo, zHi] = this.range.z;
    const marks = this.points.map(([x, y, z]) => ({
      ...this.project(this.norm("x", x), this.norm("y", y), this.norm("z", z)), x, y, z }));
    marks.sort((a, b) => b.depth - a.depth);
    for (const m of marks) drawMarker(c, "circle", m.X, m.Y, 5, rampColor((m.z - zLo) / (zHi - zLo)));
    this.marks = marks;
  }

  drawCurves() {
    const c = this.ctx, [zLo, zHi] = this.range.z, several = this.curves.length > 1;
    const pieces = [];
    this.marks = [];
    this.curves.forEach(([name, pts], si) => {
      const proj = pts.map((p, i) => (p ? { ...this.project(this.norm("x", p[0]), this.norm("y", p[1]), this.norm("z", p[2])),
        x: p[0], y: p[1], z: p[2], t: this.t ? this.t[i] : null, name } : null));
      for (let i = 0; i + 1 < proj.length; i++) {
        const a = proj[i], b = proj[i + 1];
        if (a && b) pieces.push({ a, b, depth: (a.depth + b.depth) / 2,
          color: several ? color(si) : rampColor(((a.z + b.z) / 2 - zLo) / (zHi - zLo)) });
      }
      if (proj.length === 1 && proj[0]) drawMarker(c, "circle", proj[0].X, proj[0].Y, 4, several ? color(si) : rampColor(0.5));
      this.marks.push(...proj.filter(Boolean));
    });
    pieces.sort((p, q) => q.depth - p.depth);          // far first
    c.lineWidth = 2.5;
    c.lineCap = "round";
    for (const p of pieces) {
      c.strokeStyle = p.color;
      c.beginPath(); c.moveTo(p.a.X, p.a.Y); c.lineTo(p.b.X, p.b.Y); c.stroke();
    }
  }

  drawField() {
    const c = this.ctx, [sLo, sHi] = this.sizeRange, { arrows, normalize } = this.field;
    const k = { x: 2 / (this.range.x[1] - this.range.x[0]), y: 2 / (this.range.y[1] - this.range.y[0]),
      z: 2 / (this.range.z[1] - this.range.z[0]) };
    // each arrow in the cube's units; the longest is 0.85 of the grid spacing
    const dirs = arrows.map(([, , , u, v, w]) => [u * k.x, v * k.y, w * k.z]);
    const longest = Math.max(...dirs.map((d) => Math.hypot(...d)), 1e-300);
    const items = arrows.map(([x, y, z, u, v, w], i) => {
      const d = dirs[i], len = Math.hypot(...d);
      const f = (normalize ? (len ? 1 / len : 0) : 1 / longest) * this.spacing * 0.85;
      const nx = this.norm("x", x), ny = this.norm("y", y), nz = this.norm("z", z), h = f / 2;
      // centred on its point (so the outer arrows stay near the box)
      const a = this.project(nx - d[0] * h, ny - d[1] * h, nz - d[2] * h);
      const b = this.project(nx + d[0] * h, ny + d[1] * h, nz + d[2] * h);
      const size = Math.hypot(u, v, w);
      return { ...this.project(nx, ny, nz), tail: a, tip: b, x, y, z, u, v, w, size,
        color: rampColor((size - sLo) / (sHi - sLo)) };
    });
    items.sort((p, q) => q.depth - p.depth);                   // far first
    c.lineWidth = 1.8;
    c.lineCap = "round";
    for (const m of items) {
      const dx = m.tip.X - m.tail.X, dy = m.tip.Y - m.tail.Y, len = Math.hypot(dx, dy);
      c.strokeStyle = c.fillStyle = m.color;
      if (len < 1.5) {                                          // no length to show: a dot
        c.beginPath(); c.arc(m.X, m.Y, 1.6, 0, Math.PI * 2); c.fill();
        continue;
      }
      c.beginPath(); c.moveTo(m.tail.X, m.tail.Y); c.lineTo(m.tip.X, m.tip.Y); c.stroke();
      const head = Math.min(7, len * 0.4), ux = dx / len, uy = dy / len;
      c.beginPath();                                            // a filled arrowhead
      c.moveTo(m.tip.X, m.tip.Y);
      c.lineTo(m.tip.X - head * (ux * 0.9 - uy * 0.45), m.tip.Y - head * (uy * 0.9 + ux * 0.45));
      c.lineTo(m.tip.X - head * (ux * 0.9 + uy * 0.45), m.tip.Y - head * (uy * 0.9 - ux * 0.45));
      c.closePath(); c.fill();
    }
    this.marks = items;
  }

  drawColorBar([zLo, zHi], caption = null) {
    const c = this.ctx;
    const x = this.w - 52, top = this.cy - this.scale, bottom = this.cy + this.scale, bw = 10;
    const g = c.createLinearGradient(0, bottom, 0, top);
    DEPTH_RAMP.forEach((_, k) => g.addColorStop(k / (DEPTH_RAMP.length - 1), rampColor(k / (DEPTH_RAMP.length - 1))));
    c.fillStyle = g;
    c.beginPath(); c.roundRect(x, top, bw, bottom - top, 3); c.fill();
    c.font = FONT;
    c.fillStyle = TEXT_2;
    c.textAlign = "left";
    c.textBaseline = "middle";
    for (const t of niceTicks(zLo, zHi, 4)) {
      const yy = bottom - ((t - zLo) / (zHi - zLo)) * (bottom - top);
      if (yy >= top - 1 && yy <= bottom + 1) c.fillText(fmt.num(t, 2), x + bw + 5, yy);
    }
    if (caption) {
      c.textAlign = "center";
      c.textBaseline = "bottom";
      c.fillText(caption, x + bw / 2, top - 6);
    }
  }

  handleHover(e) {
    if (this.drag || !this.marks?.length) return;
    const r = this.canvas.getBoundingClientRect(), mx = e.clientX - r.left, my = e.clientY - r.top;
    let best = null, bestD = 14 * 14;
    for (const m of this.marks) {                               // nearest point on screen; the
      const d = (m.X - mx) ** 2 + (m.Y - my) ** 2;               // nearer one wins a tie
      if (d < bestD - 1 || (Math.abs(d - bestD) <= 1 && best && m.depth < best.depth)) { best = m; bestD = d; }
    }
    if (best !== this.hover) { this.hover = best; this.draw(); }
    if (!best) { this.tooltip.hidden = true; return; }
    const L = this.labels;
    if (this.field) {
      const n = (v) => esc(fmt.num(v));
      this.showTip(best.X, best.Y - 10, `at (${n(best.x)}, ${n(best.y)}, ${n(best.z)})<br>`
        + `arrow: <b>[${n(best.u)}, ${n(best.v)}, ${n(best.w)}]</b><br>size: <b>${n(best.size)}</b>`);
      return;
    }
    const head = (this.curves && this.curves.length > 1 ? `<b>${esc(best.name)}</b><br>` : "")
      + (best.t != null ? `t: <b>${esc(fmt.num(best.t))}</b><br>` : "");
    this.showTip(best.X, best.Y - 10, `${head}${esc(L.x)}: <b>${esc(fmt.num(best.x))}</b><br>${esc(L.y)}: <b>${esc(fmt.num(best.y))}</b><br>${esc(L.z)}: <b>${esc(fmt.num(best.z))}</b>`);
  }
}

// ------------------------------------------------------------------ bar chart
export class BarChart extends Chart {
  /** Vertical bars, 4px rounded data-end, 2px gap between neighbours. */
  constructor(container, { labels, values, height = 240, format = (v) => fmt.num(v, 3), colors = null, yMin = 0 }) {
    super(container, { height, padding: { bottom: 44 } });
    Object.assign(this, { labels, values, format, colors, yMin });
    this.resize();
  }

  draw() {
    if (!this.w) return;
    this.clear();
    const c = this.ctx, p = this.plot;
    const max = Math.max(...this.values, 0), min = Math.min(this.yMin, ...this.values);
    this.ys = linearScale(min, max * 1.08 || 1, p.y + p.h, p.y);
    const xs = linearScale(0, 1, p.x, p.x + p.w);
    this.axes(xs, this.ys, { xTicks: [] });
    const slot = p.w / this.values.length;
    const bw = Math.min(56, slot - 2);
    this.bars = this.values.map((v, i) => {
      const x = p.x + slot * i + (slot - bw) / 2;
      const y0 = this.ys(Math.max(0, min)), y1 = this.ys(v);
      const top = Math.min(y0, y1), hgt = Math.max(1, Math.abs(y0 - y1));
      c.fillStyle = this.colors ? this.colors[i] : color(0);
      c.globalAlpha = this.hover === undefined || this.hover === i ? 1 : 0.55;
      c.beginPath();
      c.roundRect(x, top, bw, hgt, v >= 0 ? [4, 4, 0, 0] : [0, 0, 4, 4]);
      c.fill();
      c.globalAlpha = 1;
      c.fillStyle = TEXT_2;
      c.font = FONT;
      c.textAlign = "center";
      c.textBaseline = "top";
      const fit = Math.max(3, Math.min(12, Math.floor(slot / 6.5)));   // ~6.5px per character
      const label = this.labels[i].length > fit ? this.labels[i].slice(0, fit - 1) + "…" : this.labels[i];
      c.fillText(label, x + bw / 2, p.y + p.h + 7);
      return { x, w: bw, top, hgt };
    });
  }

  handleHover(e) {
    const rect = this.canvas.getBoundingClientRect();
    const mx = e.clientX - rect.left;
    const i = this.bars?.findIndex((b) => mx >= b.x - 1 && mx <= b.x + b.w + 1);
    if (i === undefined || i < 0) return this.hideTip();
    if (i !== this.hover) { this.hover = i; this.draw(); }
    const b = this.bars[i];
    this.showTip(b.x + b.w / 2, b.top, `${esc(this.labels[i])}: <b>${esc(this.format(this.values[i]))}</b>`);
  }
}

// ------------------------------------------------------------------ scatter
export class ScatterChart extends Chart {
  /**
   * points: [[x, y, group, correct?], ...]
   * boundary: { resolution, bounds: [x0,x1,y0,y1], classes, confidence } -- painted behind
   * centers:  [[x, y], ...] drawn as large rings (k-means)
   */
  constructor(container, { points, groupNames = null, xLabel, yLabel, boundary = null, centers = null,
    aspect = "1 / 1", height, extraPoints = null, diagonal = false }) {
    super(container, aspect && !height ? { aspect } : { height: height || 360 });
    Object.assign(this, { points, groupNames, boundary, centers, extraPoints, diagonal });
    this.opts = { xLabel, yLabel };
    this.resize();
  }

  draw() {
    if (!this.w) return;
    this.clear();
    const all = [...this.points, ...(this.extraPoints || [])];
    let [x0, x1] = extent(all.map((q) => q[0]), 0.05);
    let [y0, y1] = extent(all.map((q) => q[1]), 0.05);
    if (this.boundary) [x0, x1, y0, y1] = this.boundary.bounds;
    if (this.diagonal) { x0 = y0 = Math.min(x0, y0); x1 = y1 = Math.max(x1, y1); }
    this.fitY(y0, y1, this.opts.yLabel);
    const c = this.ctx, p = this.plot;
    this.xs = linearScale(x0, x1, p.x, p.x + p.w);
    this.ys = linearScale(y0, y1, p.y + p.h, p.y);

    if (this.boundary) this.paintBoundary();
    this.axes(this.xs, this.ys, this.opts);
    if (this.diagonal) {
      c.setLineDash([5, 5]);
      c.strokeStyle = AXIS;
      c.beginPath(); c.moveTo(this.xs(x0), this.ys(y0)); c.lineTo(this.xs(x1), this.ys(y1)); c.stroke();
      c.setLineDash([]);
    }
    const drawSet = (set, hollow) => set.forEach((q) => {
      const g = q[2] ?? 0;
      const wrong = q.length > 3 && q[3] === 0;
      drawMarker(c, SHAPES[g % SHAPES.length], this.xs(q[0]), this.ys(q[1]), wrong ? 5.5 : 4.2, color(g), { hollow });
      if (wrong) { // misclassified: an X on top
        c.strokeStyle = TEXT; c.lineWidth = 1.6;
        const X = this.xs(q[0]), Y = this.ys(q[1]);
        c.beginPath(); c.moveTo(X - 4, Y - 4); c.lineTo(X + 4, Y + 4); c.moveTo(X + 4, Y - 4); c.lineTo(X - 4, Y + 4); c.stroke();
      }
    });
    drawSet(this.points, false);
    if (this.extraPoints) drawSet(this.extraPoints, true);
    (this.centers || []).forEach((ct, i) => {
      const X = this.xs(ct[0]), Y = this.ys(ct[1]);
      c.lineWidth = 3; c.strokeStyle = SURFACE;
      c.beginPath(); c.arc(X, Y, 11, 0, Math.PI * 2); c.stroke();
      c.lineWidth = 2; c.strokeStyle = TEXT;
      c.beginPath(); c.arc(X, Y, 11, 0, Math.PI * 2); c.stroke();
      c.fillStyle = TEXT; c.font = "bold 11px sans-serif"; c.textAlign = "center"; c.textBaseline = "middle";
      c.fillText(String(i), X, Y);
    });
    if (this.hover !== undefined) {
      const q = this.hoverPoint;
      c.strokeStyle = TEXT; c.lineWidth = 1.5;
      c.beginPath(); c.arc(this.xs(q[0]), this.ys(q[1]), 8, 0, Math.PI * 2); c.stroke();
    }
  }

  paintBoundary() {
    const { resolution: n, classes, confidence } = this.boundary;
    const p = this.plot;
    // paint the grid into an n x n image, then scale it up smoothly
    const img = new ImageData(n, n);
    for (let i = 0; i < n * n; i++) {
      const [r, g, b] = hexToRgb(color(classes[i]));
      const a = 40 + 120 * Math.max(0, (confidence[i] - 0.4) / 0.6);
      img.data.set([r, g, b, a], i * 4);
    }
    const off = document.createElement("canvas");
    off.width = off.height = n;
    off.getContext("2d").putImageData(img, 0, 0);
    this.ctx.save();
    this.ctx.imageSmoothingEnabled = true;
    this.ctx.drawImage(off, p.x, p.y, p.w, p.h);
    this.ctx.restore();
  }

  handleHover(e) {
    if (!this.xs) return;
    const rect = this.canvas.getBoundingClientRect();
    const mx = e.clientX - rect.left, my = e.clientY - rect.top;
    let best = null, bestD = 144; // 12px hit radius (bigger than the mark)
    for (const q of [...this.points, ...(this.extraPoints || [])]) {
      const d = (this.xs(q[0]) - mx) ** 2 + (this.ys(q[1]) - my) ** 2;
      if (d < bestD) { bestD = d; best = q; }
    }
    if (!best) return this.hideTip();
    this.hoverPoint = best;
    this.hover = 1;
    this.draw();
    const g = best[2] ?? 0;
    const name = this.groupNames ? this.groupNames[g] : `group ${g}`;
    const status = best.length > 3 ? (best[3] ? " · ✓ correct" : " · ✗ misclassified") : "";
    this.showTip(this.xs(best[0]), this.ys(best[1]),
      `<b>${esc(name)}</b>${status}<br>${esc(this.opts.xLabel || "x")}: ${fmt.num(best[0])} · ${esc(this.opts.yLabel || "y")}: ${fmt.num(best[1])}`);
  }
}

// ------------------------------------------------------------------ heatmap
export class Heatmap extends Chart {
  /** Diverging blue <-> red with a neutral gray midpoint (for correlations in [-1, 1]). */
  constructor(container, { matrix, labels, min = -1, max = 1 }) {
    super(container, { aspect: "1 / 1", padding: { left: 96, bottom: 90, top: 8, right: 8 } });
    Object.assign(this, { matrix, labels, min, max });
    this.resize();
  }

  cellColor(v) {
    const t = (v - this.min) / (this.max - this.min) * 2 - 1; // -1..1
    const mid = [56, 56, 56], neg = [235, 98, 99], pos = [51, 140, 237];
    const end = t >= 0 ? pos : neg, k = Math.min(1, Math.abs(t));
    return `rgb(${mid.map((m, i) => Math.round(m + (end[i] - m) * k)).join(",")})`;
  }

  draw() {
    if (!this.w) return;
    this.clear();
    const c = this.ctx, p = this.plot, n = this.labels.length;
    const size = Math.min(p.w, p.h) / n;
    this.cell = size;
    c.font = FONT;
    for (let i = 0; i < n; i++) {
      for (let j = 0; j < n; j++) {
        c.fillStyle = this.cellColor(this.matrix[i][j]);
        c.beginPath();
        c.roundRect(p.x + j * size + 1, p.y + i * size + 1, size - 2, size - 2, 3);
        c.fill();
        if (size > 34) {
          c.fillStyle = TEXT;
          c.textAlign = "center";
          c.textBaseline = "middle";
          c.fillText(this.matrix[i][j].toFixed(2), p.x + j * size + size / 2, p.y + i * size + size / 2);
        }
      }
      const lab = this.labels[i].length > 13 ? this.labels[i].slice(0, 12) + "…" : this.labels[i];
      c.fillStyle = TEXT_2;
      c.textAlign = "right";
      c.textBaseline = "middle";
      c.fillText(lab, p.x - 6, p.y + i * size + size / 2);
      c.save();
      c.translate(p.x + i * size + size / 2, p.y + n * size + 6);
      c.rotate(-Math.PI / 4);
      c.textAlign = "right";
      c.fillText(lab, 0, 0);
      c.restore();
    }
  }

  handleHover(e) {
    const rect = this.canvas.getBoundingClientRect();
    const p = this.plot;
    const j = Math.floor((e.clientX - rect.left - p.x) / this.cell);
    const i = Math.floor((e.clientY - rect.top - p.y) / this.cell);
    if (i < 0 || j < 0 || i >= this.labels.length || j >= this.labels.length) return this.hideTip();
    this.showTip(p.x + j * this.cell + this.cell / 2, p.y + i * this.cell,
      `${esc(this.labels[i])} × ${esc(this.labels[j])}<br>r = <b>${this.matrix[i][j].toFixed(3)}</b>`);
  }
}

// ------------------------------------------------------------------ histogram
export class Histogram extends Chart {
  constructor(container, { edges, counts, height = 120, label = "" }) {
    super(container, { height, padding: { left: 34, bottom: 24, top: 6, right: 6 } });
    Object.assign(this, { edges, counts, label });
    this.resize();
  }

  draw() {
    if (!this.w) return;
    this.clear();
    const c = this.ctx, p = this.plot;
    const max = Math.max(...this.counts, 1);
    this.xs = linearScale(this.edges[0], this.edges[this.edges.length - 1], p.x, p.x + p.w);
    this.ys = linearScale(0, max, p.y + p.h, p.y);
    this.axes(this.xs, this.ys, { xTicks: niceTicks(this.xs.min, this.xs.max, 3), yTicks: [0, max] });
    this.counts.forEach((cnt, i) => {
      const x = this.xs(this.edges[i]) + 1, x2 = this.xs(this.edges[i + 1]) - 1;
      c.fillStyle = color(0);
      c.globalAlpha = this.hover === undefined || this.hover === i ? 1 : 0.55;
      c.beginPath();
      c.roundRect(x, this.ys(cnt), Math.max(1, x2 - x), p.y + p.h - this.ys(cnt), [3, 3, 0, 0]);
      c.fill();
    });
    c.globalAlpha = 1;
  }

  handleHover(e) {
    const rect = this.canvas.getBoundingClientRect();
    const v = this.xs.invert(e.clientX - rect.left);
    const i = this.edges.findIndex((edge, k) => k < this.counts.length && v >= edge && v <= this.edges[k + 1]);
    if (i < 0) return this.hideTip();
    if (i !== this.hover) { this.hover = i; this.draw(); }
    this.showTip(this.xs((this.edges[i] + this.edges[i + 1]) / 2), this.ys(this.counts[i]),
      `${fmt.num(this.edges[i])} – ${fmt.num(this.edges[i + 1])}: <b>${this.counts[i]}</b>`);
  }
}

// ------------------------------------------------------------------ helpers
/** Legend with colour swatch + marker shape (so identity is never colour alone). */
export function legend(names, { shapes = true } = {}) {
  return h("div", { class: "legend" }, names.map((name, i) => {
    const sw = h("canvas", { width: 24, height: 24, style: { width: "12px", height: "12px" } });
    const c = sw.getContext("2d");
    drawMarker(c, shapes ? SHAPES[i % SHAPES.length] : "square", 12, 12, 8, color(i), { ring: false });
    return h("span", {}, sw, name);
  }));
}

/** Confusion matrix as an accessible HTML grid (sequential blue scale). */
export function confusionMatrix(matrix, labels) {
  const n = labels.length;
  const max = Math.max(...matrix.flat(), 1);
  const grid = h("div", { class: "confusion", style: { gridTemplateColumns: `90px repeat(${n}, minmax(0, 1fr))` } });
  grid.append(h("div", { class: "hdr" }, "true ↓ pred →"));
  labels.forEach((l) => grid.append(h("div", { class: "hdr", title: l }, l)));
  matrix.forEach((row, i) => {
    grid.append(h("div", { class: "hdr", style: { textAlign: "right" }, title: labels[i] }, labels[i]));
    row.forEach((v, j) => {
      const t = v / max;
      const bg = `rgba(51, 140, 237, ${0.08 + 0.8 * t})`;
      grid.append(h("div", {
        class: "cell", title: `true ${labels[i]}, predicted ${labels[j]}: ${v}`,
        style: { background: bg, color: t > 0.5 ? "#fff" : "#cfd8f5", outline: i === j ? "1px solid rgba(255,255,255,0.25)" : "none" },
      }, String(v)));
    });
  });
  return grid;
}
