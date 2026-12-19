/**
 * core/dom.js -- Tiny helpers for building the UI without a framework.
 *
 * h("button", { class: "btn", onClick: save }, "Save")
 *   is our hand-rolled version of React's createElement / JSX:
 *   <button className="btn" onClick={save}>Save</button>
 *
 * SECURITY NOTE: children strings become TEXT nodes, never HTML.  That means
 * user data (note titles, CSV cells...) can never inject <script> tags.
 * This is the #1 defence against XSS (cross-site scripting).
 */

import { icon } from "./icons.js";

/** Create an element.  props: class, style, dataset, on<Event>, any attribute. */
export function h(tag, props = {}, ...children) {
  const el = document.createElement(tag);
  for (const [key, value] of Object.entries(props || {})) {
    // false means "leave it out", except spellcheck, where false must reach the page
    if (value === undefined || value === null || (value === false && key !== "spellcheck")) continue;
    if (key === "class") el.className = value;
    else if (key === "style" && typeof value === "object") {
      for (const [prop, v] of Object.entries(value)) {
        if (prop.startsWith("--")) el.style.setProperty(prop, v); // CSS variables
        else el.style[prop] = v;
      }
    }
    else if (key === "dataset") Object.assign(el.dataset, value);
    else if (key.startsWith("on") && typeof value === "function") {
      el.addEventListener(key.slice(2).toLowerCase(), value);
    } else if (key === "html") {
      el.innerHTML = value; // ONLY for trusted, already-escaped markup
    } else if (key in el && typeof value !== "string") {
      el[key] = value; // properties like value, checked, disabled
    } else if (value === true) el.setAttribute(key, "");
    else el.setAttribute(key, value);
  }
  append(el, children);
  return el;
}

function append(el, children) {
  for (const child of children.flat(Infinity)) {
    if (child === null || child === undefined || child === false) continue;
    el.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
}

/** Replace all children of `el`. */
export function mount(el, ...children) {
  el.replaceChildren();
  append(el, children);
  return el;
}

export const $ = (sel, root = document) => root.querySelector(sel);
export const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];

/** Escape text for the rare places we must build HTML strings (markdown). */
export function escapeHtml(text) {
  return String(text)
    .replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;").replaceAll("'", "&#39;");
}

// ------------------------------------------------------------------ formatting
export const fmt = {
  num(v, digits = 3) {
    if (v === null || v === undefined || Number.isNaN(v)) return "–";
    if (Number.isInteger(v)) return v.toLocaleString();
    const a = Math.abs(v);
    if (a !== 0 && (a < 1e-3 || a >= 1e6)) return v.toExponential(2);
    return Number(v.toFixed(digits)).toLocaleString(undefined, { maximumFractionDigits: digits });
  },
  pct(v, digits = 1) {
    return v === null || v === undefined ? "–" : `${(v * 100).toFixed(digits)}%`;
  },
  ago(ts) {
    const s = Date.now() / 1000 - ts;
    if (s < 45) return "just now";
    if (s < 3600) return `${Math.round(s / 60)}m ago`;
    if (s < 86400) return `${Math.round(s / 3600)}h ago`;
    if (s < 86400 * 30) return `${Math.round(s / 86400)}d ago`;
    return new Date(ts * 1000).toLocaleDateString();
  },
  date(ts) {
    return new Date(ts * 1000).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
  },
  duration(sec) {
    const d = Math.floor(sec / 86400), hh = Math.floor((sec % 86400) / 3600);
    const m = Math.floor((sec % 3600) / 60), s = Math.floor(sec % 60);
    return d ? `${d}d ${hh}h` : hh ? `${hh}h ${m}m` : m ? `${m}m ${s}s` : `${s}s`;
  },
  bytes(mb) {
    return mb === null || mb === undefined ? "–" : mb > 1024 ? `${(mb / 1024).toFixed(2)} GB` : `${mb.toFixed(1)} MB`;
  },
};

// ------------------------------------------------------------------ toasts
export function toast(message, type = "info", ms = 3800) {
  const names = { info: "info", success: "check", error: "alert" };
  const el = h("div", { class: `toast ${type}` }, icon(names[type] || "info"), h("div", {}, message));
  document.getElementById("toasts").append(el);
  setTimeout(() => {
    el.classList.add("leaving");
    setTimeout(() => el.remove(), 300);
  }, ms);
}

// ------------------------------------------------------------------ modal
/** Show a modal; resolves with the value passed to close(). */
export function modal(build, { onClose } = {}) {
  return new Promise((resolve) => {
    const backdrop = h("div", { class: "modal-backdrop" });
    const box = h("div", { class: "modal", role: "dialog", "aria-modal": "true" });
    const close = (value) => {
      document.removeEventListener("keydown", onKey);
      backdrop.remove();
      onClose?.(value);
      resolve(value);
    };
    const onKey = (e) => e.key === "Escape" && close(null);
    document.addEventListener("keydown", onKey);
    backdrop.addEventListener("mousedown", (e) => e.target === backdrop && close(null));
    const content = build(close);
    if (content.classList?.contains("modal")) backdrop.append(content);
    else {
      box.append(content);
      backdrop.append(box);
    }
    document.body.append(backdrop);
    backdrop.querySelector("input, textarea, button")?.focus();
  });
}

export function confirmDialog(title, message, okLabel = "Delete") {
  return modal((close) =>
    h("div", {},
      h("h2", {}, title),
      h("p", { class: "muted" }, message),
      h("div", { class: "actions" },
        h("button", { class: "btn ghost", onClick: () => close(false) }, "Cancel"),
        h("button", { class: "btn danger", onClick: () => close(true) }, okLabel))));
}

// ------------------------------------------------------------------ small widgets
export function card(title, body, { actions, hint, cls = "" } = {}) {
  return h("section", { class: `card ${cls}` },
    title || actions ? h("div", { class: "card-head" },
      h("h3", {}, title),
      hint ? h("span", { class: "hint" }, hint) : null,
      actions || null) : null,
    body);
}

export function emptyState(iconName, text) {
  return h("div", { class: "empty" }, icon(iconName), h("div", {}, text));
}

export function spinner() {
  return h("div", { class: "row", style: { justifyContent: "center", padding: "30px" } }, h("div", { class: "spinner" }));
}

/** Labelled form field wrapper. */
export function field(label, control, help, extra) {
  return h("div", { class: "field" }, h("label", {}, label, extra || null), control, help ? h("div", { class: "help" }, help) : null);
}

export function segmented(options, value, onChange) {
  const wrap = h("div", { class: "segmented", role: "tablist" });
  const render = (current) => mount(wrap, options.map(([val, label]) =>
    h("button", {
      class: val === current ? "active" : "", type: "button", role: "tab",
      "aria-selected": String(val === current),
      onClick: () => { render(val); onChange(val); },
    }, label)));
  render(value);
  return wrap;
}

/** Simple data table from columns + rows (arrays). */
export function table(columns, rows, { numeric = [], caption } = {}) {
  return h("div", { class: "table-wrap" },
    h("table", { class: "table" },
      caption ? h("caption", {}, caption) : null,
      h("thead", {}, h("tr", {}, columns.map((c) => h("th", {}, c)))),
      h("tbody", {}, rows.map((r) => h("tr", {}, r.map((v, i) =>
        h("td", { class: numeric.includes(i) ? "num" : "" }, v)))))));
}

/** Debounce: wait until calls stop for `ms` before running fn. */
export function debounce(fn, ms = 300) {
  let t;
  return (...args) => {
    clearTimeout(t);
    t = setTimeout(() => fn(...args), ms);
  };
}

/** Busy state for a button while an async action runs. */
export async function busy(button, action) {
  button.classList.add("loading");
  button.disabled = true;
  try {
    return await action();
  } finally {
    button.classList.remove("loading");
    button.disabled = false;
  }
}
