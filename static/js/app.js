// =========================================================================
// MFRP Web Lab - frontend logic.
// Each page has a load function. They talk to the Python API with fetch().
// =========================================================================

import { BdaiError, runBdai } from "./bdai-script.js";
import { renderChart, redrawCharts } from "./charts.js";

// ------------------------------------------------------------------ helpers

const $ = (selector, root = document) => root.querySelector(selector);
const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];

async function api(path, { method = "GET", body } = {}) {
  const headers = {};
  if (body !== undefined) headers["Content-Type"] = "application/json";
  // Changes carry the session's CSRF token: proof the request came from this page.
  if (method !== "GET" && app.csrf) headers["X-CSRF-Token"] = app.csrf;
  const response = await fetch(path, {
    method, headers, credentials: "same-origin",
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const data = await response.json().catch(() => ({}));
  if (response.status === 401 && data.auth === "required" && app.user) {
    // The session ended (timed out, or signed out elsewhere): ask to sign in again.
    showAuth({ setup_required: false }, "Your session ended. Please sign in again.");
  }
  if (!response.ok) throw new Error(data.error || `Request failed (${response.status})`);
  return data;
}

/** Build an element. Text is always set with textContent, so user data can't inject HTML. */
function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (key === "class") node.className = value;
    else if (key === "text") node.textContent = value;
    else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else if (key === "style") node.style.cssText = value;
    else node.setAttribute(key, value);
  }
  for (const child of children.flat()) {
    if (child === null || child === undefined || child === false) continue;
    node.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return node;
}

let toastTimer;
function toast(message, isError = false) {
  const box = $("#toast");
  box.textContent = `${isError ? "✕ Error: " : "✓ "}${message}`;
  box.classList.toggle("error", isError);
  box.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { box.hidden = true; }, isError ? 6000 : 3000);
}

/** Run an async action, disabling the button meanwhile and reporting errors. */
async function busy(button, action) {
  if (button) button.disabled = true;
  try {
    return await action();
  } catch (error) {
    toast(error.message, true);
  } finally {
    if (button) button.disabled = false;
  }
}

const num = (value, digits = 4) =>
  value === null || value === undefined ? "–"
    : Number(value).toLocaleString(undefined, { maximumFractionDigits: digits });
const money = (value) => num(value, 0);
const percent = (value, digits = 1) => `${(value * 100).toFixed(digits)}%`;
const debounce = (fn, ms = 250) => {
  let timer;
  return (...args) => { clearTimeout(timer); timer = setTimeout(() => fn(...args), ms); };
};

const fact = (label, value, wide = false) => el("div", { class: wide ? "fact wide" : "fact" },
  el("div", { class: "label", text: label }), el("div", { class: "value", text: value }));
const tile = (label, value, sub) => el("div", { class: "tile" },
  el("div", { class: "label", text: label }), el("div", { class: "value", text: value }),
  sub ? el("div", { class: "sub", text: sub }) : null);

/** Horizontal bars in HTML, good for long category names. Every bar is labelled. */
function hbars(container, items, format = num) {
  const max = Math.max(...items.map((i) => i.value), 0) || 1;
  container.replaceChildren(el("div", { class: "hbars" }, items.map((item) =>
    el("div", { class: "hbar", title: `${item.label}: ${format(item.value)}` },
      el("span", { class: "hbar-label", text: item.label }),
      el("span", { class: "hbar-track" },
        el("span", { class: "hbar-fill", style: `width:${(item.value / max) * 100}%` })),
      el("span", { class: "hbar-value", text: format(item.value) })))));
}

function dataTable(columns, rows, numeric = []) {
  return el("table", {},
    el("thead", {}, el("tr", {}, columns.map((c, i) =>
      el("th", { class: numeric[i] ? "num" : "", text: c })))),
    el("tbody", {}, rows.map((row) => el("tr", {}, row.map((cell, i) =>
      el("td", { class: numeric[i] ? "num" : "", text: cell === null ? "NULL" : cell }))))));
}

// ------------------------------------------------------------------ app state

const PROJECT_INFO = {
  Mathopea: { icon: "∑", page: "mathopea", text: "A BDAI studio. Math tools: function plotting, number theory and sequences." },
  Experimentium: { icon: "🧪", page: "experimentium", text: "Random experiments and simulations with live charts." },
  DatabellSoftwareLabs: { icon: "🗄️", page: "databell", text: "Employee database, SQL console and dataset analysis." },
  TechKnowledge: { icon: "📚", page: "knowledge", text: "A searchable knowledge base for the team." },
  TechEnhance: { icon: "🛠️", page: "enhance", text: "Developer tools: text, JSON, Base64, hashes, passwords." },
};
const app = { projects: Object.keys(PROJECT_INFO), loaded: new Set(), user: null, csrf: null, entered: false };

// ------------------------------------------------------------------ navigation & theme

const PAGES = {
  dashboard: loadDashboard,
  ask: initAsk,
  people: loadPeople,
  mathopea: initMathopea,
  studio: initStudio,
  experimentium: initExperimentium,
  databell: initDatabell,
  knowledge: initKnowledge,
  enhance: initEnhance,
  account: loadAccount,
  admin: loadAdmin,
};
const REFRESH_EVERY_VISIT = new Set(["dashboard", "account", "admin", "people"]);

function showPage() {
  if (!app.user) return;
  let name = location.hash.slice(1) in PAGES ? location.hash.slice(1) : "dashboard";
  if (name === "admin" && app.user.role !== "admin") name = "dashboard";
  $$("dialog[open]").forEach((dialog) => dialog.close());
  $$(".page").forEach((page) => { page.hidden = page.id !== `page-${name}`; });
  $$("[data-page]").forEach((link) => link.classList.toggle("active", link.dataset.page === name));
  // Some pages refresh every visit; the others set themselves up once.
  if (REFRESH_EVERY_VISIT.has(name) || !app.loaded.has(name)) {
    app.loaded.add(name);
    Promise.resolve(PAGES[name]()).catch((error) => toast(error.message, true));
  } else if (name === "knowledge") {
    loadArticles();
  }
  requestAnimationFrame(redrawCharts); // charts on a hidden page had no width
}

function setupTheme() {
  const buttons = [$("#theme-toggle"), $("#auth-theme")];
  const label = () => buttons.forEach((b) => { b.textContent = `Theme: ${localStorage.getItem("theme") || "auto"}`; });
  buttons.forEach((button) => button.addEventListener("click", () => {
    const order = ["auto", "light", "dark"];
    const next = order[(order.indexOf(localStorage.getItem("theme") || "auto") + 1) % order.length];
    if (next === "auto") {
      localStorage.removeItem("theme");
      delete document.documentElement.dataset.theme;
    } else {
      localStorage.setItem("theme", next);
      document.documentElement.dataset.theme = next;
    }
    label();
    redrawCharts();
  }));
  matchMedia("(prefers-color-scheme: dark)").addEventListener("change", redrawCharts);
  label();
}

// ================================================================== DASHBOARD

async function loadDashboard() {
  const data = await api("/api/overview");
  app.projects = data.projects;
  const e = data.employees;
  $("#dash-tiles").replaceChildren(
    tile("Employees", num(e.count), `${e.departments} departments`),
    tile("Average salary", money(e.avg_salary), `${money(e.min_salary)} – ${money(e.max_salary)}`),
    tile("Knowledge articles", num(data.articles), "in TechKnowledge"),
    tile("Projects", num(data.projects.length), "all in one app"),
  );

  const team = Object.fromEntries(data.by_project.map((p) => [p.project, p.count]));
  $("#dash-projects").replaceChildren(...data.projects.map((name) => {
    const info = PROJECT_INFO[name] || { icon: "•", page: "dashboard", text: "" };
    return el("a", { class: "card project-card", href: `#${info.page}` },
      el("span", { class: "icon", "aria-hidden": "true", text: info.icon }),
      el("h3", { text: name }),
      el("span", { class: "muted small", text: info.text }),
      el("span", { class: "meta", text: `${team[name] || 0} team members` }));
  }));

  hbars($("#dash-chart"), data.by_project.map((p) => ({ label: p.project, value: p.count })));

  $("#dash-articles").replaceChildren(...(data.recent_articles.length
    ? data.recent_articles.map((a) => el("p", {},
      el("a", { href: "#knowledge", onclick: () => { kb.selected = a.id; }, text: a.title }),
      el("br"), el("span", { class: "muted small", text: `${a.category} · ${a.updated_at.slice(0, 10)}` })))
    : [el("p", { class: "muted", text: "No articles yet." })]));
  renderTimeline($("#dash-activity"), data.activity, true);
  $("#dash-server").textContent = `Server: Python ${data.server.python} · ${data.server.time.replace("T", " ")}`;
}

// ================================================================== MATHOPEA

function initMathopea() {
  const plotForm = $("#plot-form");
  const examples = ["sin(x) * x", "x^3 - 4*x", "exp(-x^2 / 2)", "tan(x)", "1 / x", "sqrt(x)", "log(x)", "abs(sin(x)) * 3"];
  $("#plot-examples").replaceChildren(...examples.map((expr) => el("button", {
    type: "button", class: "chip", text: expr,
    onclick: () => { plotForm.expr.value = expr; plotForm.requestSubmit(); },
  })));

  plotForm.addEventListener("submit", (event) => {
    event.preventDefault();
    busy(plotForm.querySelector("button"), async () => {
      const result = await api("/api/math/plot", { method: "POST", body: {
        expr: plotForm.expr.value, xmin: plotForm.xmin.value, xmax: plotForm.xmax.value, points: 600,
      } });
      renderChart($("#plot-chart"), {
        type: "line", xLabel: "x", yLabel: "f(x)", height: 320,
        ariaLabel: `Graph of f(x) = ${result.expr}`,
        series: [{ name: `f(x) = ${result.expr}`, slot: 1, data: result.xs.map((x, i) => ({ x, y: result.ys[i] })) }],
      });
      const roots = result.roots.length
        ? result.roots.slice(0, 8).map((r) => num(r, 4)).join(", ") + (result.roots.length > 8 ? " …" : "")
        : "none in range";
      $("#plot-facts").replaceChildren(
        fact("Roots (f(x) = 0)", roots),
        fact("Lowest point", result.min ? `f(${num(result.min[0], 3)}) = ${num(result.min[1])}` : "–"),
        fact("Highest point", result.max ? `f(${num(result.max[0], 3)}) = ${num(result.max[1])}` : "–"),
        fact("Signed area under curve", result.area === null ? "–" : num(result.area)),
        fact("Undefined points", `${result.undefined_points} of ${result.xs.length}`),
      );
    });
  });

  const numberForm = $("#number-form");
  numberForm.addEventListener("submit", (event) => {
    event.preventDefault();
    busy(numberForm.querySelector("button"), async () => {
      const r = await api(`/api/math/number?n=${encodeURIComponent(numberForm.n.value)}`);
      $("#number-facts").replaceChildren(
        fact("Prime?", r.is_prime ? "Yes ✓" : "No"),
        fact("Prime factors", formatFactors(r.prime_factors)),
        fact("Number of divisors", num(r.divisor_count)),
        fact("Divisors", r.divisors.join(", ") + (r.divisor_count > r.divisors.length ? " …" : ""), true),
        fact("Perfect number?", r.is_perfect ? "Yes ✓" : "No"),
        fact("Perfect square?", r.is_square ? "Yes ✓" : "No"),
        fact("Digit sum", num(r.digit_sum)),
        fact("Binary", r.binary),
        fact("Hexadecimal", r.hex),
        fact("Roman numerals", r.roman || "only up to 3999"),
        fact("Collatz steps to 1", num(r.collatz_steps)),
      );
    });
  });

  const seqForm = $("#sequence-form");
  seqForm.addEventListener("submit", (event) => {
    event.preventDefault();
    busy(seqForm.querySelector("button"), () => runSequence(seqForm.kind.value, seqForm.n.value));
  });

  plotForm.requestSubmit();
  numberForm.requestSubmit();
  seqForm.requestSubmit();
}

function formatFactors(factors) {
  const sup = { 0: "⁰", 1: "¹", 2: "²", 3: "³", 4: "⁴", 5: "⁵", 6: "⁶", 7: "⁷", 8: "⁸", 9: "⁹" };
  const counts = new Map();
  for (const f of factors) counts.set(f, (counts.get(f) || 0) + 1);
  return [...counts].map(([p, k]) => (k > 1 ? p + String(k).replace(/\d/g, (d) => sup[d]) : String(p))).join(" × ");
}

async function runSequence(kind, n) {
  const out = $("#sequence-result");
  if (kind === "harmonic") {
    const r = await api(`/api/math/harmonic?n=${encodeURIComponent(n)}`);
    const exact = `${r.numerator}/${r.denominator}`;
    const chart = el("div");
    out.replaceChildren(
      el("div", { class: "facts" },
        fact(`H(${r.n})`, num(r.decimal, 10)),
        fact("ln(n) + γ", num(r.approximation, 10)),
        fact("Difference", num(r.decimal - r.approximation, 10)),
        fact("Exact fraction", exact.length > 60
          ? `${r.numerator.length}-digit numerator / ${r.denominator.length}-digit denominator` : exact, true)),
      chart);
    renderChart(chart, {
      type: "line", xLabel: "n", yLabel: "Value",
      series: [
        { name: "H(n)", slot: 1, data: r.sequence.map((p) => ({ x: p.k, y: p.value })) },
        { name: "ln(n) + γ", slot: 2, data: r.sequence.map((p) => ({ x: p.k, y: Math.log(p.k) + 0.5772156649015329 })) },
      ],
    });
  } else if (kind === "primes") {
    const r = await api(`/api/math/primes?limit=${encodeURIComponent(n)}`);
    out.replaceChildren(
      el("p", {}, `There are `, el("b", { text: num(r.count) }), ` primes up to ${num(Number(n))}.`,
        r.count > r.primes.length ? ` Showing the last ${r.primes.length}.` : ""),
      el("pre", { class: "output mono", text: r.primes.join(", ") }));
  } else {
    const r = await api(`/api/math/fibonacci?count=${encodeURIComponent(n)}`);
    out.replaceChildren(el("pre", { class: "output mono",
      text: r.sequence.map((v, i) => `F(${i}) = ${v}`).join("\n") }));
  }
}

// ================================================================== EXPERIMENTIUM

const EXPERIMENTS = {
  coins: { trials: 2000, extra: { key: "p_heads", label: "Chance of heads (0–1)", value: 0.5, step: "0.01", min: 0, max: 1 },
    help: "Flip a coin many times. The share of heads wanders at first, then settles near the true chance as the number of flips grows." },
  dice: { trials: 5000, extra: { key: "dice", label: "Number of dice (1–10)", value: 2, step: "1", min: 1, max: 10 },
    help: "Roll some dice and add them up. Compare what happened with the exact probabilities. More dice make a bell curve." },
  pi: { trials: 5000, extra: null,
    help: "Drop random points in a square. The share landing inside the quarter circle, times 4, gets close to π." },
  walk: { trials: 1000, extra: { key: "walkers", label: "Walkers (1–3)", value: 3, step: "1", min: 1, max: 3 },
    help: "Each walker steps +1 or −1 at random, like a coin flip. Typical distance from the start grows like √steps." },
};
let currentExperiment = "coins";

function initExperimentium() {
  const form = $("#experiment-form");
  $$("#experiment-tabs button").forEach((button) => button.addEventListener("click", () => {
    $$("#experiment-tabs button").forEach((b) => b.classList.toggle("active", b === button));
    selectExperiment(button.dataset.exp);
    form.requestSubmit();
  }));
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    busy(form.querySelector("button"), runExperiment);
  });
  selectExperiment("coins");
  form.requestSubmit();
}

function selectExperiment(kind) {
  currentExperiment = kind;
  const config = EXPERIMENTS[kind];
  const form = $("#experiment-form");
  $("#experiment-help").textContent = config.help;
  form.trials.value = config.trials;
  form.trials.max = kind === "walk" ? 20000 : 200000;
  $("#exp-extra-label").hidden = !config.extra;
  if (config.extra) {
    $("#exp-extra-text").textContent = config.extra.label;
    Object.assign(form.extra, { value: config.extra.value, step: config.extra.step, min: config.extra.min, max: config.extra.max });
  }
}

async function runExperiment() {
  const form = $("#experiment-form");
  const config = EXPERIMENTS[currentExperiment];
  const body = { trials: Number(form.trials.value), seed: form.seed.value === "" ? null : Number(form.seed.value) };
  if (config.extra) body[config.extra.key] = Number(form.extra.value);
  const r = await api(`/api/experiments/${currentExperiment}`, { method: "POST", body });
  const tiles = $("#experiment-tiles");
  const chart = $("#experiment-chart");
  const chart2 = $("#experiment-chart-2");
  chart.style.maxWidth = "";
  chart2.replaceChildren();

  if (currentExperiment === "coins") {
    tiles.replaceChildren(tile("Heads", num(r.heads)), tile("Tails", num(r.tails)),
      tile("Share of heads", percent(r.proportion, 2), `expected ${percent(r.expected)}`),
      tile("Longest streak", num(r.longest_streak), "same side in a row"));
    renderChart(chart, { type: "line", xLabel: "Number of flips", yLabel: "Share of heads", formatY: (v) => percent(v, 0),
      refLines: [{ y: r.expected, label: `expected ${percent(r.expected)}` }],
      series: [{ name: "Share of heads", slot: 1, data: r.series }] });
  } else if (currentExperiment === "dice") {
    const top = r.bars.reduce((a, b) => (b.count > a.count ? b : a));
    const error = r.bars.reduce((sum, b) => sum + Math.abs(b.observed - b.expected), 0) / 2;
    tiles.replaceChildren(tile("Rolls", num(r.trials)), tile("Most common total", top.total, `${num(top.count)} times`),
      tile("Difference from theory", percent(error, 2), "total variation distance"));
    renderChart(chart, { type: "bar", xLabel: `Total of ${r.dice} dice`, yLabel: "Share of rolls", formatY: (v) => percent(v, 1),
      series: [
        { name: "Observed", slot: 1, kind: "bar", data: r.bars.map((b) => ({ x: b.total, y: b.observed })) },
        { name: "Expected (exact)", slot: 2, kind: "line", data: r.bars.map((b) => ({ x: b.total, y: b.expected })) },
      ] });
  } else if (currentExperiment === "pi") {
    tiles.replaceChildren(tile("Estimate of π", num(r.estimate, 6)), tile("Error", num(Math.abs(r.estimate - Math.PI), 6), "distance from real π"),
      tile("Points inside", num(r.inside), `of ${num(r.trials)}`));
    chart.style.maxWidth = "420px";
    renderChart(chart, { type: "scatter", square: true, height: 380, xLabel: "x", yLabel: "y",
      ariaLabel: "Random points inside and outside the quarter circle",
      series: [
        { name: "Inside the circle", slot: 1, data: r.sample.filter((p) => p[2]).map(([x, y]) => ({ x, y })) },
        { name: "Outside", slot: 2, data: r.sample.filter((p) => !p[2]).map(([x, y]) => ({ x, y })) },
      ] });
    const caption = el("h3", { style: "margin-top:1rem", text: "Estimate as points are added" });
    const box = el("div");
    chart2.replaceChildren(caption, box);
    renderChart(box, { type: "line", xLabel: "Number of points", yLabel: "Estimate of π",
      refLines: [{ y: Math.PI, label: "π = 3.14159…" }],
      series: [{ name: "Estimate", slot: 1, data: r.series }] });
  } else {
    tiles.replaceChildren(...r.paths.map((p, i) => tile(`Walker ${i + 1} ends at`, num(p.final))),
      tile("Typical distance", `≈ ${num(r.expected_distance, 1)}`, "for this many steps"));
    renderChart(chart, { type: "line", xLabel: "Step", yLabel: "Position",
      refLines: [{ y: 0, label: "start" }],
      series: r.paths.map((p, i) => ({ name: `Walker ${i + 1}`, slot: i + 1, data: p.series })) });
  }
}

// ================================================================== DATABELLSOFTWARELABS

const EMP_COLUMNS = [
  ["id", "ID", true], ["first_name", "Name"], ["department", "Department"], ["role", "Role"], ["salary", "Salary", true], ["hire_date", "Hired"], ["project", "Project"],
];
const emp = { search: "", department: "", project: "", sort: "id", order: "asc", offset: 0, limit: 10, total: 0, editing: null };

function initDatabell() {
  $$("#databell-tabs button").forEach((button) => button.addEventListener("click", () => {
    $$("#databell-tabs button").forEach((b) => b.classList.toggle("active", b === button));
    $$("#page-databell [data-panel]").forEach((panel) => { panel.hidden = panel.dataset.panel !== button.dataset.tab; });
    redrawCharts();
  }));

  // Employees
  $("#emp-project").append(...app.projects.map((p) => el("option", { value: p, text: p })));
  $("#employee-project").append(...app.projects.map((p) => el("option", { value: p, text: p })));
  $("#emp-search").addEventListener("input", debounce((e) => { emp.search = e.target.value; emp.offset = 0; loadEmployees(); }));
  $("#emp-department").addEventListener("change", (e) => { emp.department = e.target.value; emp.offset = 0; loadEmployees(); });
  $("#emp-project").addEventListener("change", (e) => { emp.project = e.target.value; emp.offset = 0; loadEmployees(); });
  $("#emp-prev").addEventListener("click", () => { emp.offset = Math.max(0, emp.offset - emp.limit); loadEmployees(); });
  $("#emp-next").addEventListener("click", () => { emp.offset += emp.limit; loadEmployees(); });
  $("#emp-add").addEventListener("click", () => openEmployeeDialog(null));
  setupDialog("#employee-dialog");
  $("#employee-form").addEventListener("submit", saveEmployee);

  // SQL console
  const examples = {
    "All employees": "SELECT * FROM employees LIMIT 20;",
    "Top 5 salaries": "SELECT first_name || ' ' || last_name AS name, role, salary\nFROM employees\nORDER BY salary DESC\nLIMIT 5;",
    "Hires per year": "SELECT substr(hire_date, 1, 4) AS year, COUNT(*) AS hires\nFROM employees\nGROUP BY year\nORDER BY year;",
    "Team per project": "SELECT project, COUNT(*) AS people, ROUND(AVG(salary)) AS avg_salary\nFROM employees\nGROUP BY project\nORDER BY people DESC;",
    "Articles": "SELECT id, title, category, tags FROM articles ORDER BY id;",
  };
  $("#sql-examples").replaceChildren(...Object.entries(examples).map(([label, sql]) => el("button", {
    type: "button", class: "chip", text: label, onclick: () => { $("#sql-input").value = sql; runSql(); },
  })));
  $("#sql-run").addEventListener("click", runSql);
  $("#sql-input").addEventListener("keydown", (e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) runSql(); });

  // Data sets
  $("#ds-load").addEventListener("click", loadSampleDataset);
  $("#ds-analyse").addEventListener("click", () => analyseDataset());
  $("#ds-x").addEventListener("change", () => analyseDataset(true));
  $("#ds-y").addEventListener("change", () => analyseDataset(true));

  return Promise.all([loadEmployees(), loadEmployeeStats(), loadSchema(), loadDatasetList()]);
}

async function loadEmployees() {
  const params = new URLSearchParams({ search: emp.search, department: emp.department, project: emp.project,
    sort: emp.sort, order: emp.order, limit: emp.limit, offset: emp.offset });
  const data = await api(`/api/employees?${params}`);
  emp.total = data.total;

  $("#emp-head").replaceChildren(...EMP_COLUMNS.map(([key, label, numeric]) => {
    const arrow = emp.sort === key ? (emp.order === "asc" ? " ▲" : " ▼") : "";
    return el("th", { class: `sortable${numeric ? " num" : ""}`, text: label + arrow, title: `Sort by ${label}`,
      onclick: () => {
        emp.order = emp.sort === key && emp.order === "asc" ? "desc" : "asc";
        emp.sort = key;
        loadEmployees();
      } });
  }), el("th", { class: "requires-editor", text: "Actions" }));

  $("#emp-body").replaceChildren(...(data.items.length ? data.items.map((e) => el("tr", {},
    EMP_COLUMNS.map(([key, , numeric]) => key === "first_name"
      ? el("td", {}, el("b", { text: `${e.first_name} ${e.last_name}` }), el("br"),
        el("span", { class: "muted small", text: e.email }))
      : key === "role"
        ? el("td", {}, e.role, e.manager_name ? [el("br"), el("span", { class: "muted small", text: `Reports to ${e.manager_name}` })] : null)
        : el("td", { class: numeric ? "num" : "", text: key === "salary" ? money(e[key]) : e[key] || "–" })),
    el("td", { class: "actions requires-editor" },
      el("button", { type: "button", class: "small requires-editor", text: "Edit", onclick: () => openEmployeeDialog(e) }),
      el("button", { type: "button", class: "small danger requires-editor", text: "Delete", onclick: () => deleteEmployee(e) }))))
    : [el("tr", {}, el("td", { colspan: EMP_COLUMNS.length + 1, class: "muted", text: "No employees match." }))]));

  const first = data.total ? emp.offset + 1 : 0;
  $("#emp-count").textContent = `Showing ${first}–${emp.offset + data.items.length} of ${data.total}`;
  $("#emp-prev").disabled = emp.offset === 0;
  $("#emp-next").disabled = emp.offset + emp.limit >= data.total;
}

async function loadEmployeeStats() {
  const s = await api("/api/employees/stats");
  const sum = s.summary;
  $("#employee-tiles").replaceChildren(
    tile("Employees", num(sum.count)), tile("Departments", num(sum.departments)),
    tile("Average salary", money(sum.avg_salary)),
    tile("Salary range", sum.count ? `${money(sum.min_salary)} – ${money(sum.max_salary)}` : "–"));
  const select = $("#emp-department");
  const current = select.value;
  select.replaceChildren(el("option", { value: "", text: "All" }),
    ...s.departments.map((d) => el("option", { value: d, text: d })));
  select.value = s.departments.includes(current) ? current : "";
  $("#department-options").replaceChildren(...s.departments.map((d) => el("option", { value: d })));
  hbars($("#emp-dept-chart"), s.by_department.map((d) => ({ label: d.department, value: d.count })));
  hbars($("#emp-salary-chart"), [...s.by_department].sort((a, b) => b.avg_salary - a.avg_salary)
    .map((d) => ({ label: d.department, value: d.avg_salary })), money);
}

function setupDialog(selector) {
  const dialog = $(selector);
  $$("[data-close]", dialog).forEach((b) => b.addEventListener("click", () => dialog.close()));
}

async function fillManagerSelect(employee) {
  const names = await api("/api/employees/names");
  const select = $("#employee-manager");
  select.replaceChildren(el("option", { value: "", text: "No manager (top level)" }),
    ...names.filter((n) => !employee || n.id !== employee.id)
      .map((n) => el("option", { value: n.id, text: `${n.name} – ${n.role}` })));
  select.value = employee && employee.manager_id ? String(employee.manager_id) : "";
}

async function openEmployeeDialog(employee) {
  emp.editing = employee;
  const form = $("#employee-form");
  form.reset();
  $("#employee-error").hidden = true;
  $("#employee-dialog-title").textContent = employee ? `Edit ${employee.first_name} ${employee.last_name}` : "Add employee";
  if (employee) {
    for (const key of ["first_name", "last_name", "email", "department", "role", "salary", "hire_date", "project"]) {
      form.elements[key].value = employee[key];
    }
  } else {
    form.hire_date.value = new Date().toISOString().slice(0, 10);
  }
  try {
    await fillManagerSelect(employee);
  } catch (error) {
    toast(error.message, true);
    return;
  }
  $("#employee-dialog").showModal();
}

async function saveEmployee(event) {
  event.preventDefault();
  const form = event.target;
  const body = Object.fromEntries(new FormData(form));
  const errorBox = $("#employee-error");
  try {
    if (emp.editing) await api(`/api/employees/${emp.editing.id}`, { method: "PUT", body });
    else await api("/api/employees", { method: "POST", body });
    $("#employee-dialog").close();
    toast(emp.editing ? "Employee updated" : "Employee added");
    await Promise.all([loadEmployees(), loadEmployeeStats()]);
  } catch (error) {
    errorBox.textContent = error.message;
    errorBox.hidden = false;
  }
}

async function deleteEmployee(employee) {
  if (!confirm(`Delete ${employee.first_name} ${employee.last_name}? This cannot be undone.`)) return;
  await busy(null, async () => {
    await api(`/api/employees/${employee.id}`, { method: "DELETE" });
    toast("Employee deleted");
    if (emp.offset >= emp.total - 1) emp.offset = Math.max(0, emp.offset - emp.limit);
    await Promise.all([loadEmployees(), loadEmployeeStats()]);
  });
}

async function runSql() {
  const status = $("#sql-status");
  const out = $("#sql-result");
  await busy($("#sql-run"), async () => {
    const started = performance.now();
    try {
      const r = await api("/api/sql", { method: "POST", body: { sql: $("#sql-input").value } });
      const ms = Math.round(performance.now() - started);
      status.textContent = `${r.rows.length} row${r.rows.length === 1 ? "" : "s"} in ${ms} ms${r.truncated ? " (only the first 500 are shown)" : ""}`;
      const numeric = r.columns.map((_, i) => r.rows.length > 0 && r.rows.every((row) => row[i] === null || typeof row[i] === "number"));
      out.replaceChildren(el("div", { class: "table-wrap", style: "margin-top:0.6rem" }, dataTable(r.columns, r.rows, numeric)));
    } catch (error) {
      status.textContent = "";
      out.replaceChildren(el("p", { class: "badge bad", style: "margin-top:0.6rem", text: `✕ ${error.message}` }));
    }
  });
}

async function loadSchema() {
  const { tables } = await api("/api/sql/tables");
  $("#sql-schema").replaceChildren(...tables.map((t) => el("div", {},
    el("h3", { class: "mono", text: t.table }),
    el("div", { class: "table-wrap" }, dataTable(["Column", "Type"], t.columns.map((c) => [c.name, c.type]))))));
}

async function loadDatasetList() {
  const { samples } = await api("/api/datasets");
  $("#ds-sample").append(...samples.map((s) => el("option", { value: s.id, text: s.title })));
  $("#ds-sample").value = samples[0].id;
  await loadSampleDataset(); // start with an example so the panel is not empty
}

async function loadSampleDataset() {
  const id = $("#ds-sample").value;
  if (!id) { $("#ds-input").focus(); return; }
  await busy($("#ds-load"), async () => {
    const { csv } = await api(`/api/datasets/${id}`);
    $("#ds-input").value = csv;
    await analyseDataset();
  });
}

async function analyseDataset(keepAxes = false) {
  const status = $("#ds-status");
  await busy($("#ds-analyse"), async () => {
    const body = { csv: $("#ds-input").value };
    if (keepAxes) { body.x = $("#ds-x").value; body.y = $("#ds-y").value; }
    const r = await api("/api/datasets/analyse", { method: "POST", body });
    status.textContent = `${num(r.rows)} rows · ${r.header.length} columns · ${r.numeric_columns.length} numeric`;
    $("#ds-results").hidden = false;

    const rows = r.columns.map((c) => c.type === "number"
      ? [c.name, "number", c.count, c.missing, num(c.mean), num(c.median), num(c.stdev), num(c.min), num(c.max)]
      : [c.name, "text", c.count, c.missing, `${c.unique} unique`, `most common: ${c.top[0] ? c.top[0].value : "–"}`, "", "", ""]);
    $("#ds-columns").replaceChildren(dataTable(
      ["Column", "Type", "Count", "Missing", "Mean", "Median", "Std dev", "Min", "Max"], rows,
      [false, false, true, true, true, true, true, true, true]));

    for (const id of ["#ds-x", "#ds-y"]) {
      $(id).replaceChildren(...r.numeric_columns.map((c) => el("option", { value: c, text: c })));
    }
    const fit = r.regression;
    if (fit) {
      $("#ds-x").value = fit.x;
      $("#ds-y").value = fit.y;
      const sign = fit.intercept < 0 ? "−" : "+";
      $("#ds-equation").replaceChildren(
        el("b", { class: "mono", text: `${fit.y} = ${num(fit.slope)} × ${fit.x} ${sign} ${num(Math.abs(fit.intercept))}` }),
        el("br"),
        el("span", { class: "muted small", text: fit.r === null ? "" :
          `r = ${num(fit.r, 3)} · R² = ${num(fit.r_squared, 3)} (the line explains ${percent(fit.r_squared, 0)} of the variation)` }));
      renderChart($("#ds-chart"), { type: "scatter", xLabel: fit.x, yLabel: fit.y,
        fit: { slope: fit.slope, intercept: fit.intercept, slot: 2, name: "Best-fit line" },
        series: [{ name: "Rows", slot: 1, data: fit.points }] });
    } else {
      $("#ds-equation").textContent = "Needs at least two numeric columns.";
      $("#ds-chart").replaceChildren();
    }
    renderCorrelation(r.correlation);
  });
}

function renderCorrelation({ columns, matrix }) {
  if (columns.length < 2) {
    $("#ds-corr").replaceChildren(el("p", { class: "muted", style: "padding:0.6rem", text: "Needs at least two numeric columns." }));
    return;
  }
  const style = getComputedStyle(document.documentElement);
  const hex = (name) => style.getPropertyValue(name).trim();
  const rgb = (h) => [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16));
  const mid = rgb(hex("--diverge-mid"));
  const pos = rgb(hex("--diverge-pos"));
  const neg = rgb(hex("--diverge-neg"));
  const cellStyle = (r) => {
    if (r === null) return "";
    const end = r >= 0 ? pos : neg;
    const t = Math.min(1, Math.abs(r));
    const c = mid.map((m, i) => Math.round(m + (end[i] - m) * t));
    const luminance = (0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]) / 255;
    return `background:rgb(${c.join(",")});color:${luminance > 0.55 ? "#191919" : "#ffffff"}`;
  };
  $("#ds-corr").replaceChildren(el("table", {},
    el("thead", {}, el("tr", {}, el("th"), columns.map((c) => el("th", { class: "num", text: c })))),
    el("tbody", {}, matrix.map((row, i) => el("tr", {}, el("th", { text: columns[i] }),
      row.map((r, j) => el("td", { class: "num", style: cellStyle(r),
        title: `${columns[i]} vs ${columns[j]}: ${r === null ? "not defined" : num(r, 3)}`,
        text: r === null ? "–" : num(r, 2) })))))));
}

// ================================================================== TECHKNOWLEDGE

const kb = { search: "", category: "", selected: null, items: [], editing: null };

function initKnowledge() {
  $("#kb-search").addEventListener("input", debounce((e) => { kb.search = e.target.value; loadArticles(); }));
  $("#kb-category").addEventListener("change", (e) => { kb.category = e.target.value; loadArticles(); });
  $("#kb-new").addEventListener("click", () => openArticleDialog(null));
  setupDialog("#article-dialog");
  $("#article-form").addEventListener("submit", saveArticle);
  return loadArticles(true);
}

async function loadArticles(first = false) {
  const params = new URLSearchParams({ search: kb.search, category: kb.category });
  const data = await api(`/api/articles?${params}`);
  kb.items = data.items;
  if (first) {
    $("#kb-category").append(...data.categories.map((c) => el("option", { value: c, text: c })));
    $("#article-category").replaceChildren(...data.categories.map((c) => el("option", { value: c, text: c })));
  }
  if (!kb.items.some((a) => a.id === kb.selected)) kb.selected = kb.items[0] ? kb.items[0].id : null;
  renderArticleList();
  renderArticle();
}

function renderArticleList() {
  $("#kb-list").replaceChildren(...(kb.items.length ? kb.items.map((a) => el("button", {
    type: "button", class: `article-item${a.id === kb.selected ? " active" : ""}`,
    onclick: () => { kb.selected = a.id; renderArticleList(); renderArticle(); },
  }, el("span", { class: "title", text: a.title }),
     el("span", { class: "meta", text: `${a.category} · ${a.updated_at.slice(0, 10)}` })))
    : [el("p", { class: "muted", text: "No articles found." })]));
}

function renderArticle() {
  const reader = $("#kb-reader");
  const a = kb.items.find((item) => item.id === kb.selected);
  if (!a) { reader.replaceChildren(el("p", { class: "muted", text: "Choose an article to read it." })); return; }
  reader.replaceChildren(
    el("div", { class: "card-header" },
      el("h2", { text: a.title }),
      el("span", { class: "requires-editor" },
        el("button", { type: "button", class: "small", text: "Edit", onclick: () => openArticleDialog(a) }), " ",
        el("button", { type: "button", class: "small danger", text: "Delete", onclick: () => deleteArticle(a) }))),
    el("div", { class: "tags" },
      el("span", { class: "badge", text: a.category }),
      a.tags ? a.tags.split(", ").map((t) => el("span", { class: "tag", text: `#${t}` })) : null),
    el("div", { class: "article-body", text: a.body }),
    el("p", { class: "muted small", style: "margin-top:1rem",
      text: `Created ${a.created_at} · updated ${a.updated_at} (UTC)` }));
}

function openArticleDialog(article) {
  kb.editing = article;
  const form = $("#article-form");
  form.reset();
  $("#article-error").hidden = true;
  $("#article-dialog-title").textContent = article ? "Edit article" : "New article";
  if (article) for (const key of ["title", "category", "tags", "body"]) form.elements[key].value = article[key];
  else if (kb.category) form.category.value = kb.category;
  $("#article-dialog").showModal();
}

async function saveArticle(event) {
  event.preventDefault();
  const body = Object.fromEntries(new FormData(event.target));
  try {
    const saved = kb.editing
      ? await api(`/api/articles/${kb.editing.id}`, { method: "PUT", body })
      : await api("/api/articles", { method: "POST", body });
    $("#article-dialog").close();
    toast(kb.editing ? "Article updated" : "Article published");
    kb.selected = saved.id;
    await loadArticles();
  } catch (error) {
    $("#article-error").textContent = error.message;
    $("#article-error").hidden = false;
  }
}

async function deleteArticle(article) {
  if (!confirm(`Delete "${article.title}"? This cannot be undone.`)) return;
  await busy(null, async () => {
    await api(`/api/articles/${article.id}`, { method: "DELETE" });
    toast("Article deleted");
    kb.selected = null;
    await loadArticles();
  });
}

// ================================================================== TECHENHANCE

const TOOLS = [
  ["stats", "Text stats"], ["case:upper", "UPPERCASE"], ["case:lower", "lowercase"], ["case:title", "Title Case"],
  ["case:snake", "snake_case"], ["case:kebab", "kebab-case"], ["case:camel", "camelCase"], ["case:pascal", "PascalCase"],
  ["json_pretty", "Format JSON"], ["json_minify", "Minify JSON"], ["base64_encode", "Base64 encode"],
  ["base64_decode", "Base64 decode"], ["hash", "Hashes (MD5/SHA)"],
];

function initEnhance() {
  $("#tool-buttons").replaceChildren(...TOOLS.map(([id, label]) => el("button", {
    type: "button", class: "chip", text: label, onclick: (e) => runTool(id, label, e.currentTarget),
  })));
  $("#tool-copy").addEventListener("click", () => copyText($("#tool-output").textContent));

  const form = $("#password-form");
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    busy(form.querySelector("button"), async () => {
      const r = await api("/api/tools/password", { method: "POST",
        body: { length: Number(form.length.value), symbols: form.symbols.checked, count: 5 } });
      const strength = r.entropy_bits >= 100 ? ["Very strong", "good"] : r.entropy_bits >= 70 ? ["Strong", "good"] : ["Fair", "bad"];
      $("#password-result").replaceChildren(
        el("p", {}, el("span", { class: `badge ${strength[1]}`, text: `${strength[1] === "good" ? "✓" : "!"} ${strength[0]}` }),
          el("span", { class: "muted small", text: ` about ${r.entropy_bits} bits of randomness` })),
        ...r.passwords.map((p) => el("div", { class: "row", style: "margin-bottom:0.4rem;flex-wrap:nowrap" },
          el("code", { class: "output", style: "flex:1;padding:0.35rem 0.5rem", text: p }),
          el("button", { type: "button", class: "small", text: "Copy", onclick: () => copyText(p) }))));
    });
  });
  form.requestSubmit();
}

async function runTool(id, label, button) {
  const [action, option] = id.split(":");
  await busy(button, async () => {
    const r = await api("/api/tools/text", { method: "POST", body: { action, option, text: $("#tool-input").value } });
    let text = r.output;
    if (r.stats) {
      const s = r.stats;
      text = [`Characters: ${num(s.characters)} (${num(s.characters_no_spaces)} without spaces)`,
        `Words: ${num(s.words)}`, `Sentences: ${num(s.sentences)}`, `Lines: ${num(s.lines)}`,
        `Reading time: about ${s.reading_time_minutes} min`, "",
        "Most used words:", ...s.top_words.map((w) => `  ${w.word} × ${w.count}`)].join("\n");
    } else if (r.hashes) {
      text = Object.entries(r.hashes).map(([name, h]) => `${name.toUpperCase().padEnd(7)} ${h}`).join("\n");
    }
    $("#tool-output-title").textContent = `Output: ${label}`;
    $("#tool-output").textContent = text;
  });
}

async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text);
    toast("Copied to clipboard");
  } catch {
    toast("Could not copy. Select the text and copy it by hand.", true);
  }
}

// ================================================================== ASK YOUR DATA

const ASK_EXAMPLES = [
  "Which department has the highest average salary?",
  "How many people did we hire each year?",
  "Who are the three longest-serving employees?",
  "What is the total payroll per project?",
  "Who manages the biggest team, counting everyone below them?",
  "Which knowledge-base articles are about SQL?",
];
const ask = { available: false, busy: false, history: [] };

async function initAsk() {
  $("#ask-examples").replaceChildren(...ASK_EXAMPLES.map((question) => el("button", {
    type: "button", class: "chip plain", text: question,
    onclick: () => { $("#ask-input").value = question; askQuestion(); },
  })));
  $("#ask-form").addEventListener("submit", (event) => { event.preventDefault(); askQuestion(); });
  $("#ask-input").addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !event.shiftKey) { event.preventDefault(); askQuestion(); }
  });
  showAskStatus(await api("/api/ask/status"));
}

function showAskStatus(status) {
  ask.available = status.available;
  $("#ask-setup").hidden = status.available;
  $("#ask-setup-reason").textContent = status.reason;
  $("#ask-input").disabled = !status.available;
  $("#ask-button").disabled = !status.available || ask.busy;
  $$("#ask-examples button, #ask-history button").forEach((b) => { b.disabled = !status.available; });
}

async function askQuestion() {
  const question = $("#ask-input").value.trim();
  if (!question || !ask.available || ask.busy) return;
  ask.busy = true;
  $("#ask-button").disabled = true;
  const out = $("#ask-output");
  out.replaceChildren(el("div", { class: "card ask-answer", "aria-live": "polite" },
    el("p", { class: "question", text: `You asked: ${question}` }),
    el("div", { class: "thinking" }, el("span", { class: "spinner" }),
      "Claude is exploring the data. This usually takes a few seconds…")));
  try {
    renderAnswer(await api("/api/ask", { method: "POST", body: { question } }));
    rememberQuestion(question);
  } catch (error) {
    out.replaceChildren(el("div", { class: "card ask-answer" },
      el("p", { class: "question", text: `You asked: ${question}` }),
      el("p", { class: "badge bad", text: `✕ ${error.message}` })));
    api("/api/ask/status").then(showAskStatus).catch(() => {});
  } finally {
    ask.busy = false;
    $("#ask-button").disabled = !ask.available;
  }
}

function renderAnswer(r) {
  const card = el("div", { class: "card ask-answer" },
    el("p", { class: "question", text: `You asked: ${r.question}` }),
    el("p", { class: "answer-text", text: r.answer }));
  const chartBox = r.chart ? el("div", { style: "margin-bottom:0.9rem" }) : null;
  if (chartBox) card.append(chartBox);

  if (r.result) {
    const { columns, rows, truncated } = r.result;
    const numeric = columns.map((_, i) => rows.length > 0 && rows.every((row) => row[i] === null || typeof row[i] === "number"));
    const shown = rows.map((row) => row.map((cell, i) => (numeric[i] && cell !== null ? num(cell, 2) : cell)));
    card.append(el("div", { class: "table-wrap" }, dataTable(columns, shown, numeric)),
      el("p", { class: "muted small", text: `${rows.length} row${rows.length === 1 ? "" : "s"}${truncated ? " (first 500 shown)" : ""}` }));
  }
  if (r.sql_error) card.append(el("p", { class: "badge bad", text: `The final query failed: ${r.sql_error}` }));

  const work = el("details", {},
    el("summary", { text: `How Claude got there: ${r.steps.length} quer${r.steps.length === 1 ? "y" : "ies"} run` }),
    r.steps.map((step, i) => el("div", { class: step.error ? "ask-step error" : "ask-step" },
      el("div", { class: "muted small", text: `Query ${i + 1}: ${step.error ? `error – ${step.error}` : `${step.rows} row${step.rows === 1 ? "" : "s"}`}` }),
      el("pre", { class: "output mono", text: step.sql }))));
  if (r.sql) {
    work.append(el("div", { class: "row", style: "margin-top:0.6rem" },
      el("button", { type: "button", class: "small", text: "Open the final query in the SQL console", onclick: () => openInConsole(r.sql) })));
  }
  card.append(work, el("p", { class: "muted small", style: "margin:0.8rem 0 0", text: `Answered by ${r.model}. Numbers in the table and chart come straight from the database.` }));
  $("#ask-output").replaceChildren(card);
  if (chartBox) drawAnswerChart(chartBox, r);
}

function drawAnswerChart(box, r) {
  const { columns, rows } = r.result;
  const xi = columns.indexOf(r.chart.x);
  const yi = columns.indexOf(r.chart.y);
  const points = rows.filter((row) => row[yi] !== null).map((row) => ({ x: row[xi], y: row[yi] }));
  const numericX = points.every((p) => p.x !== null && p.x !== "" && Number.isFinite(Number(p.x)));
  if (r.chart.type === "line" && numericX && points.length > 1) {
    renderChart(box, { type: "line", xLabel: r.chart.x, yLabel: r.chart.y, formatX: (v) => String(Math.round(v * 100) / 100),
      series: [{ name: r.chart.y, slot: 1, data: points.map((p) => ({ x: Number(p.x), y: p.y })) }] });
  } else {
    hbars(box, points.slice(0, 30).map((p) => ({ label: String(p.x ?? "NULL"), value: p.y })), (v) => num(v, 2));
    if (points.length > 30) box.append(el("p", { class: "muted small", text: `Chart shows the first 30 of ${points.length} rows.` }));
  }
}

function rememberQuestion(question) {
  ask.history = [question, ...ask.history.filter((q) => q !== question)].slice(0, 8);
  $("#ask-history-card").hidden = false;
  $("#ask-history").replaceChildren(...ask.history.map((q) => el("button", {
    type: "button", class: "chip plain", text: q, onclick: () => { $("#ask-input").value = q; askQuestion(); },
  })));
}

function openInConsole(sql) {
  location.hash = "#databell";
  showPage();
  $('#databell-tabs [data-tab="sql"]').click();
  $("#sql-input").value = sql;
  runSql();
}

// ================================================================== PEOPLE ANALYTICS

const people = { ready: false, group: "department", counts: {}, departments: [] };
const compact = (v) => (Math.abs(v) >= 1e6 ? `${num(v / 1e6, 2)}M` : Math.abs(v) >= 1e3 ? `${num(v / 1e3, 0)}k` : num(v, 0));
const initials = (name) => name.split(/\s+/).map((w) => w[0]).join("").slice(0, 2).toUpperCase();

function setupPeople() {
  $$("#people-tabs button").forEach((button) => button.addEventListener("click", () => {
    $$("#people-tabs button").forEach((b) => b.classList.toggle("active", b === button));
    $$("#page-people [data-panel]").forEach((panel) => { panel.hidden = panel.dataset.panel !== button.dataset.tab; });
    redrawCharts();
  }));
  $("#org-expand").addEventListener("click", () => $$("#org-tree details").forEach((d) => { d.open = true; }));
  $("#org-collapse").addEventListener("click", () => $$("#org-tree details").forEach((d) => {
    d.open = d.parentElement.parentElement.parentElement.id === "org-tree"; // keep the top level open
  }));
  $("#bands-group").addEventListener("change", (event) => { people.group = event.target.value; loadBands(); });

  const replan = debounce(runPlan, 200);
  $("#plan-form").addEventListener("input", () => {
    $("#plan-raise-label").textContent = `${$("#plan-raise").value}%`;
    replan();
  });
  $("#plan-form").addEventListener("submit", (event) => event.preventDefault());
  $("#plan-add-dept").addEventListener("click", () => {
    const name = $("#plan-new-dept").value.trim();
    if (!name) return;
    if (!people.departments.includes(name)) {
      people.departments.push(name);
      $("#plan-rows").append(planRow(name, 0));
    }
    $("#plan-new-dept").value = "";
    $(`#plan-rows tr[data-dept="${CSS.escape(name)}"] input`).focus();
  });
  $("#plan-reset").addEventListener("click", () => {
    $("#plan-form").reset();
    $("#plan-raise-label").textContent = `${$("#plan-raise").value}%`;
    buildPlanRows(false);
    runPlan();
  });
}

async function loadPeople() {
  if (!people.ready) { setupPeople(); people.ready = true; }
  await Promise.all([loadOrg(), loadBands(), loadTrends(), loadPlanBase()]);
}

// ---- org chart

async function loadOrg() {
  const { tree, summary: s } = await api("/api/people/org");
  $("#org-tiles").replaceChildren(
    tile("People", num(s.people)), tile("Managers", num(s.managers), "people with direct reports"),
    tile("Average span", num(s.avg_span), "direct reports per manager"),
    tile("Widest span", num(s.max_span)), tile("Levels", num(s.levels), "from the top to the front line"));
  $("#org-tree").replaceChildren(tree.length ? el("ul", {}, tree.map(orgNode)) : el("p", { class: "muted", text: "No employees yet." }));
}

function orgNode(n) {
  const card = el("span", { class: "org-node", title: `${n.name} · ${n.role} · ${n.department} · ${money(n.salary)}` },
    el("span", { class: "toggle", "aria-hidden": "true" }),
    el("span", { class: "avatar", text: initials(n.name) }),
    el("span", { class: "who" }, el("b", { text: n.name }), el("span", { text: `${n.role} · ${n.department}` })),
    n.team_size ? el("span", { class: "team" },
      `${n.direct_reports} direct · team of ${n.team_size}`, el("br"), `team payroll ${money(n.team_payroll)}`) : null);
  if (!n.reports.length) return el("li", {}, card);
  return el("li", {}, el("details", { open: "" }, el("summary", {}, card), el("ul", {}, n.reports.map(orgNode))));
}

// ---- salary bands

async function loadBands() {
  const d = await api(`/api/people/bands?group_by=${encodeURIComponent(people.group)}`);
  const lo = d.overall.min;
  const span = d.overall.max - lo || 1;
  const at = (v) => `${((v - lo) / span) * 100}%`;
  const width = (a, b) => `${((b - a) / span) * 100}%`;
  const axis = () => el("div", { class: "band-axis" }, el("span"),
    el("div", { class: "ends" }, el("span", { text: money(lo) }), el("span", { text: money(d.overall.max) })),
    el("span", { style: "text-align:right", text: "Median" }));
  $("#bands-chart").replaceChildren(axis(), ...d.bands.map((b) => el("div", { class: "band-row" },
    el("div", { class: "band-name", title: b.group }, b.group, " ", el("small", { text: `(${b.count})` })),
    el("div", { class: "band-track" },
      el("span", { class: "band-range", style: `left:${at(b.min)};width:${width(b.min, b.max)}` }),
      el("span", { class: "band-iqr", style: `left:${at(b.q1)};width:${width(b.q1, b.q3)}`,
        title: `Middle half: ${money(b.q1)} – ${money(b.q3)}` }),
      el("span", { class: "band-median", title: `Median ${money(b.median)}`, style: `left:${at(b.median)}` }),
      b.members.map((m) => el("span", { class: `band-dot ${m.flag}`, style: `left:${at(m.salary)}`,
        title: `${m.name} (${m.role}): ${money(m.salary)}, ${m.compa_ratio}× the group median` }))),
    el("div", { class: "band-median-label", text: money(b.median) }))), axis());

  const t = d.thresholds;
  $("#bands-flag-help").textContent = `People paid under ${Math.round(t.low * 100)}% or over ${Math.round(t.high * 100)}% `
    + "of their group's median (the compa-ratio). Groups of one person are never flagged.";
  const medians = Object.fromEntries(d.bands.map((b) => [b.group, b.median]));
  $("#bands-flagged").replaceChildren(d.flagged.length
    ? el("div", { class: "table-wrap" }, dataTable(
      ["Name", "Group", "Role", "Salary", "Group median", "Compa-ratio", ""],
      d.flagged.map((m) => [m.name, m.group, m.role, money(m.salary), money(medians[m.group]), `${m.compa_ratio}×`,
        m.flag === "below" ? "▼ below band" : "▲ above band"]),
      [false, false, false, true, true, true, false]))
    : el("p", { class: "muted", text: "Everyone is inside their band." }));
}

// ---- hiring trends

async function loadTrends() {
  const t = await api("/api/people/trends");
  if (!t.by_year.length) {
    $("#trend-tiles").replaceChildren(tile("Employees", "0"));
    return;
  }
  const busiest = t.by_year.reduce((a, b) => (b.hires > a.hires ? b : a));
  $("#trend-tiles").replaceChildren(
    tile("Average tenure", `${t.tenure.average} yrs`), tile("Median tenure", `${t.tenure.median} yrs`),
    tile("Longest serving", `${t.tenure.longest} yrs`), tile("Newest joiner", `${t.tenure.newest} yrs ago`),
    tile("Busiest year", String(busiest.year), `${busiest.hires} hires`));
  renderChart($("#trend-hires"), { type: "bar", xLabel: "Year hired", yLabel: "Hires", integerY: true,
    series: [{ name: "Hires", slot: 1, data: t.by_year.map((y) => ({ x: String(y.year), y: y.hires })) }] });
  renderChart($("#trend-headcount"), { type: "line", xLabel: "Year", yLabel: "Headcount (current staff)", integerY: true,
    formatX: (v) => String(Math.round(v)),
    series: [{ name: "Headcount", slot: 1, data: t.by_year.map((y) => ({ x: y.year, y: y.headcount })) }] });
  const columns = ["Year", ...t.departments, "Total", "Their avg salary today"];
  $("#trend-table").replaceChildren(dataTable(columns,
    t.by_year.map((y) => [String(y.year), ...t.departments.map((d) => y.by_department[d] || "·"), y.hires,
      y.avg_salary_of_hires === null ? "–" : money(y.avg_salary_of_hires)]),
    columns.map((_, i) => i > 0)));
}

// ---- what-if planner

async function loadPlanBase() {
  const stats = await api("/api/employees/stats");
  people.counts = Object.fromEntries(stats.by_department.map((d) => [d.department, d.count]));
  const added = people.departments.filter((d) => !(d in people.counts));
  people.departments = [...Object.keys(people.counts).sort(), ...added];
  buildPlanRows(true);
  await runPlan();
}

function planRow(dept, count, values = {}) {
  const input = (name, attrs) => el("input", { type: "number", name, "aria-label": `${name} for ${dept}`, ...attrs });
  const row = el("tr", { "data-dept": dept },
    el("td", { text: dept }), el("td", { class: "num", text: String(count) }),
    el("td", { class: "num" }, input("hires", { min: 0, max: 1000, step: 1, placeholder: "0" })),
    el("td", { class: "num" }, input("salary", { min: 0, step: 1000 })),
    el("td", { class: "num" }, input("leaving", { min: 0, max: count, step: 1, placeholder: "0", ...(count ? {} : { disabled: "" }) })));
  for (const [name, value] of Object.entries(values)) row.querySelector(`[name="${name}"]`).value = value;
  return row;
}

/** Rebuild the department rows, keeping what was typed when keep is true. */
function buildPlanRows(keep) {
  const typed = {};
  if (keep) {
    $$("#plan-rows tr").forEach((tr) => {
      typed[tr.dataset.dept] = Object.fromEntries($$("input", tr).filter((i) => i.value !== "").map((i) => [i.name, i.value]));
    });
  } else {
    people.departments = people.departments.filter((d) => d in people.counts);
  }
  $("#plan-rows").replaceChildren(...people.departments.map((d) => planRow(d, people.counts[d] || 0, typed[d])));
}

function planScenario() {
  const hires = {};
  const departures = {};
  $$("#plan-rows tr").forEach((tr) => {
    const value = (name) => tr.querySelector(`[name="${name}"]`).value;
    if (Number(value("hires")) > 0) hires[tr.dataset.dept] = { count: Number(value("hires")), salary: value("salary") === "" ? null : Number(value("salary")) };
    if (Number(value("leaving")) > 0) departures[tr.dataset.dept] = Number(value("leaving"));
  });
  const budget = $("#plan-budget").value;
  return { raise_pct: Number($("#plan-raise").value), budget: budget === "" ? null : Number(budget), hires, departures };
}

async function runPlan() {
  let r;
  try {
    r = await api("/api/people/plan", { method: "POST", body: planScenario() });
  } catch (error) {
    $("#plan-budget-note").replaceChildren(el("p", { class: "plan-note bad", text: error.message }));
    return;
  }
  const t = r.totals;
  const sign = (v) => (v > 0 ? "+" : v < 0 ? "−" : "");
  $("#plan-tiles").replaceChildren(
    tile("Headcount", `${t.headcount} → ${t.new_headcount}`, t.new_headcount === t.headcount ? "no change" : `${sign(t.new_headcount - t.headcount)}${Math.abs(t.new_headcount - t.headcount)} people`),
    tile("Yearly payroll", money(t.new_payroll), `now ${money(t.payroll)}`),
    tile("Change", `${sign(t.change)}${money(Math.abs(t.change))}`, t.change_pct === null ? "" : `${sign(t.change_pct)}${Math.abs(t.change_pct)}%`),
    tile("Of which", `${money(t.cost_of_raise)} raises`, `${money(t.cost_of_hires)} new hires`));

  const b = r.budget;
  const note = !b ? el("p", { class: "plan-note", text: "Add a budget to see whether this plan fits." })
    : b.within ? el("p", { class: "plan-note good", text: `✓ Within budget, with ${money(b.headroom)} to spare (${b.used_pct}% used). `
      + `That is room for about ${b.hires_that_fit} more hire${b.hires_that_fit === 1 ? "" : "s"} at ${money(b.reference_salary)} each.` })
      : el("p", { class: "plan-note bad", text: `✕ Over budget by ${money(-b.headroom)} (${b.used_pct}% of the budget). `
        + `That is about ${b.cuts_needed} hire${b.cuts_needed === 1 ? "" : "s"} too many at ${money(b.reference_salary)} each, or try a smaller raise.` });
  $("#plan-budget-note").replaceChildren(note);

  renderChart($("#plan-chart"), { type: "bar", yLabel: "Yearly payroll", formatY: compact, height: 260,
    series: [
      { name: "Now", slot: 1, data: r.departments.map((d) => ({ x: d.department, y: d.payroll })) },
      { name: "Plan", slot: 2, data: r.departments.map((d) => ({ x: d.department, y: d.new_payroll })) },
    ] });

  $("#plan-result-table").replaceChildren(dataTable(
    ["Department", "Headcount", "Payroll now", "Payroll in plan", "Change", "Raise cost", "New hire salary"],
    r.departments.map((d) => [d.department, `${d.headcount} → ${d.new_headcount}`, money(d.payroll), money(d.new_payroll),
      `${sign(d.change)}${money(Math.abs(d.change))}`, money(d.cost_of_raise), d.hires ? money(d.hire_salary) : "–"]),
    [false, true, true, true, true, true, true]));

  // Show each department's default new-hire salary (its median) as a hint.
  for (const d of r.departments) {
    const field = $(`#plan-rows tr[data-dept="${CSS.escape(d.department)}"] [name="salary"]`);
    if (field) field.placeholder = d.hire_salary ? String(Math.round(d.hire_salary)) : "required";
  }
}

// ================================================================== DSL STUDIO

const BDAI_EXAMPLES = {
  "Countdown: delay, after and clr_scrn": `# A countdown that redraws the screen every second.
let n = 5
while n > 0 {
    clr_scrn
    print("Launching in", n, "...")
    -- delay time(1000)
    n -= 1
}
print("Lift-off!")

-- after time(2000) clr_scrn
# Clears the screen after 2 seconds, then carries on
print("The screen was cleared. Bye!")`,
  "Hello, BDAI": `# Lines starting with # are comments.
let name = "BDAI"
let year = 2026
print("Hello from", name, "in", year)

let languages = ["BDAI Script", "Python", "JavaScript"]
for lang in languages {
    print("-", lang, "has", len(lang), "letters")
}

if len(languages) > 2 {
    print("That's", len(languages), "languages!")
} else {
    print("Just a few languages.")
}`,
  "Groups (like classes)": `# A group bundles data (fields) and functions together, like a class.
group Account {
    let balance = 0

    define __constructor__(owner) {
        self.owner = owner
    }

    define deposit(amount) {
        self.balance += amount
        return self
    }

    define report() {
        print(self.owner, "has", self.balance)
    }
}

let a = Account("Bhavyam")
a.deposit(100).deposit(50)
a.report()

let b = Account("Mathopea")
b.report()
print(type(a), a)`,
  "Modules": `# A module keeps related code together under one name.
module geometry : start
    let pi = 3.14159

    define circle_area(r) {
        return round(pi * r * r, 2)
    }

    define square_area(side) {
        return side * side
    }
end

print("Circle:", geometry.circle_area(2))
print("Square:", geometry.square_area(3))

# 'use' brings everything from the module in by name
use geometry
print("Circle again:", circle_area(1), "with pi =", pi)`,
  "Loading bar": `# Draws a loading bar, then clears it.
for step in range(0, 11) {
    clr_scrn
    print("Loading [" + "#" * step + "." * (10 - step) + "]", step * 10, "%")
    -- delay time(300)
}
-- after time(1000) clr_scrn
print("Done loading.")`,
  "Blinking dots": `# -- blink shows each part on the same line, waiting after each one.
print("Thinking")
-- blink "." after time(1000/3), "." after time(1000/3), "." after time (1000/3), clr_scrn, loop() while times <= 10
# . then 1/3 s, . then 1/3 s, . then 1/3 s, clear the screen: 10 times

# times is the round number, so it can count too
-- blink t"{times} " after time(200), loop() while times <= 5
print("")

# clr_scrn as the very last parameter: clear once, after the whole animation
-- blink "Loading" after time(300), "." after time(300), "." after time(300), loop() while times <= 2, clr_scrn
print("Done!")`,
  "Functions & errors": `# define, short functions (==>), one-line if, and catching errors.
define greet(param1, param2) {
    return t"{param1}, {param2}"
}
print(greet("Hello", "UFGHSJ-JHDJDJJ"))

operate = (a, b, op) ==> a + b if op == "+" else a - b if op == "-" else a * b if op == "*" else a / b
*{{if ZeroDivisionError print("Cannot divide by zero")}}* if op == "/" else a ** b
*{{if Error(a == 0 and b < 0) print("Invalid operation")}}* if op == "^" else None
print(operate(2, 3, "+"), operate(2, 3, "^"), operate(7, 2, "/"))
operate(1, 0, "/")
operate(0, -1, "^")

# Type the answers in the box on the screen (try 0 for the second one)
num1 = ? "Enter a number: " input_type = float
num2 = ? "Enter another number: " input_type = float
print(num1 / num2) *{{if ZeroDivisionError print("Can't divide by zero")}}*

# Custom errors: Error("text") is caught when print would show that text
a = "Hello"
b = ", Hi"
print(t"{a}, {b}") *{{if Error("Hello, , Hi") print("Double commas")}}*`,
};

const BDAI_GUIDE = [
  { title: "-- blink part, part, ..., loop() while ...", isNew: true,
    text: "Shows each part on the same line; \"text\" after time(ms) waits after showing it, and clr_scrn clears the screen. loop() while condition runs the parts again while it's true; times is the round number (1, 2, 3, ...), so while times <= 10 means 10 rounds. A clr_scrn after loop() clears the screen once, when the whole animation is over.",
    code: "-- blink \".\" after time(1000/3), \".\" after time(1000/3), \".\" after time (1000/3), clr_scrn, loop() while times <= 10\n# . then 1/3 s, . then 1/3 s, . then 1/3 s, clear: 10 times\n\n-- blink \"Loading\" after time(300), \".\" after time(300), loop() while times <= 3, clr_scrn\n# clr_scrn last: clears once the animation is done" },
  { title: "define name(a, b) { ... }", isNew: true, text: "Makes a function (BDAI Script has no fn: define does it all). Works inside a group too.",
    code: "define greet(first, second) {\n    return t\"{first}, {second}\"\n}\nprint(greet(\"Hello\", \"Mathopea\"))" },
  { title: "import name", isNew: true,
    text: "Use the functions of a script you saved with Save as… (My scripts). import name gives you name.function(); from name import a, b brings names in directly, and from name import * brings in everything. Case, spaces and dashes in the name don't matter; for a name with spaces you can also write import \"My maths\" as m.",
    code: "# saved as \"My maths\":  define sq(n) { return n * n }\nimport my_maths\nprint(my_maths.sq(4))\nfrom my_maths import sq\nprint(sq(5))\nimport \"My maths\" as m\nprint(m.sq(6))" },
  { title: "(a, b) ==> expression", isNew: true, text: "A short function that gives back one expression. One parameter needs no brackets: n ==> n * n.",
    code: "add = (a, b) ==> a + b\nsquare = n ==> n * n\nprint(add(2, 3), square(4))" },
  { title: "value if condition else other", isNew: true, text: "A one-line if, as in Python. Chain them: a if c1 else b if c2 else c.",
    code: "age = 15\nprint(\"adult\" if age >= 18 else \"teen\" if age >= 13 else \"child\")" },
  { title: "expr *{{if ErrorType handler}}*", isNew: true,
    text: "Catches an error: if expr fails with that error, the handler runs instead and the script carries on. Error handlers always go inside *{{ }}*. Error catches every type; err holds the message. Types: ZeroDivisionError, IndexError, KeyError, NameError, AttributeError, ValueError, TypeError, EOFError.",
    code: "print(10 / 0) *{{if ZeroDivisionError print(\"Can't divide by zero\")}}*\nitems = [1, 2]\nitems[5] *{{if IndexError print(t\"Oops: {err}\")}}*\nx = 1 / 0 *{{if Error 0}}*   # x is 0" },
  { title: "Error(condition) and Error(value)", isNew: true,
    text: "Error(true or false) is a check made first: when it's true the handler runs instead of the expression. Error(value) runs the handler if the expression gives that value, or if a print would show exactly that text (which is then not printed).",
    code: "a = 0\nb = -1\na ** b *{{if Error(a == 0 and b < 0) print(\"Invalid operation\")}}*\nprint(\"Hello, , Hi\") *{{if Error(\"Hello, , Hi\") print(\"Double commas\")}}*" },
  { title: "t\"text {value}\"", isNew: true, text: "A template string, like Python's f\"\". Format specs work: {x:.2f}, {x:>6}, {n:,}. {{ and }} are plain braces.",
    code: "name = \"Bhavyam\"\nprice = 4.5\nprint(t\"{name} paid {price:.2f}\")" },
  { title: "? \"prompt\" input_type = int", isNew: true, text: "Asks a question and waits: type the answer in the box on the screen and press Enter. input_type can be str (the default), int, float, number or bool (yes/no). input(\"prompt\") works too.",
    code: "age = ? \"How old are you? \" input_type = int\nprint(t\"Next year you'll be {age + 1}\")" },
  { title: "list.insert(index, value)", isNew: true, text: "Puts a value at a position, as in Python: the index comes first. None, True and False also work, like none, true and false.",
    code: "items = [1, 2, 3]\nitems.insert(1, 25)\nprint(items)   # [1, 25, 2, 3]" },
  { title: "-- after time(ms) ...", text: "Waits, then does one thing (a statement or a { block }), then carries on.",
    code: "-- after time(5000) clr_scrn\n# clears the screen after 5 seconds\n\n-- after time(1000) print(\"hi\")" },
  { title: "-- delay time(ms)", text: "Waits that many milliseconds before the next line. The longest wait is 10 minutes; Stop ends it early.",
    code: "print(\"Ready\")\n-- delay time(20000)\nprint(\"20 seconds later\")" },
  { title: "clr_scrn", text: "Clears the screen. Works on its own line or after a wait.",
    code: "print(\"gone soon\")\nclr_scrn" },
  { title: "group (like a class)", text: "Fields with let, functions with define, and __constructor__ runs when you make one. Inside, self is the object.",
    code: "group Point {\n    let x = 0\n    define __constructor__(x) {\n        self.x = x\n    }\n    define show() { print(\"x =\", self.x) }\n}\nlet p = Point(3)\np.show()" },
  { title: "module name : start ... end", text: "Groups code under a name. Use name.thing, or 'use name' to bring it all in.",
    code: "module tools : start\n    define double(n) { return n * 2 }\nend\nprint(tools.double(4))\nuse tools\nprint(double(5))" },
  { title: "Variables and printing", text: "let makes a variable; = changes it. print shows values separated by spaces.",
    code: "let name = \"BDAI\"\nlet n = 2\nn += 1\nprint(\"Hi\", name, n * 10)" },
  { title: "Choices and loops", text: "if / elif / else, while, and for ... in. break and continue work in loops.",
    code: "for i in range(1, 4) {\n    if i == 2 { continue }\n    print(i)\n}\nwhile false { }" },
  { title: "Functions", text: "define name(params) { return value }. Functions can also be values: define(x) { ... }.",
    code: "define add(a, b) {\n    return a + b\n}\nlet twice = define(x) { return x * 2 }\nprint(add(1, 2), twice(5))" },
  { title: "Lists and dicts", text: "Lists: push, pop, sort, join, contains. Dicts: d[\"key\"], d.key, keys(d).",
    code: "let items = [3, 1, 2]\nitems.push(4)\nprint(items.sort(), items[0], len(items))\nlet ages = {\"ana\": 30, bo: 25}\nprint(ages.bo, \"ana\" in ages)" },
  { title: "Built-in functions", text: "print, input, len, range, str, num, int, round, abs, sqrt, floor, ceil, min, max, random, type, now, keys. Text: upper, lower, trim, split, replace, contains.",
    code: "print(round(sqrt(2), 3), random(1, 6))\nprint(\"Mathopea\".upper(), str(42) + \"!\")" },
];

const PY_EXAMPLES = {
  "Hello and input()": `# Python 3 runs right here in your browser.
name = input("What's your name? ")
print(f"Hello, {name}!")

squares = [n * n for n in range(1, 11)]
print("Squares:", squares)
print("Sum:", sum(squares))`,
  "Primes and Fibonacci": `def primes(limit):
    sieve = [True] * (limit + 1)
    sieve[0:2] = [False, False]
    for n in range(2, int(limit ** 0.5) + 1):
        if sieve[n]:
            sieve[n * n::n] = [False] * len(sieve[n * n::n])
    return [n for n, is_prime in enumerate(sieve) if is_prime]

def fibonacci(count):
    a, b = 0, 1
    for _ in range(count):
        yield a
        a, b = b, a + b

print("Primes under 50:", primes(50))
print("Fibonacci:", list(fibonacci(15)))`,
  "Classes and errors": `class Employee:
    def __init__(self, name, salary):
        self.name = name
        self.salary = salary

    def raise_pay(self, percent):
        self.salary *= 1 + percent / 100
        return self

team = [Employee("Aarav", 72000), Employee("Priya", 81000)]
for person in team:
    person.raise_pay(5)
    print(f"{person.name}: {person.salary:,.0f}")

# Errors point at the line:
print(team[5].name)`,
};

const WEB_EXAMPLES = {
  "Click counter": {
    html: `<main class="card">
  <h1>Hello from BDAI</h1>
  <p>You clicked <b id="count">0</b> times.</p>
  <button id="btn">Click me</button>
</main>`,
    css: `body {
  font-family: system-ui, sans-serif;
  display: grid;
  place-items: center;
  min-height: 90vh;
  background: linear-gradient(135deg, #e8f1fc, #fdf0e6);
}
.card {
  background: white;
  padding: 2rem 2.5rem;
  border-radius: 16px;
  box-shadow: 0 10px 30px rgba(0, 0, 0, 0.1);
  text-align: center;
}
button {
  font: inherit;
  padding: 0.6rem 1.2rem;
  border: none;
  border-radius: 8px;
  background: #1b64be;
  color: white;
  cursor: pointer;
}`,
    js: `let count = 0;
document.getElementById("btn").addEventListener("click", () => {
  count += 1;
  document.getElementById("count").textContent = count;
  console.log("Clicked", count, "times");
});`,
  },
  "Clock": {
    html: `<div id="clock">--:--:--</div>
<p>The time updates every second.</p>`,
    css: `body {
  font-family: ui-monospace, monospace;
  text-align: center;
  padding-top: 3rem;
  background: #0f1720;
  color: #e6edf3;
}
#clock {
  font-size: 4rem;
  letter-spacing: 0.1em;
}`,
    js: `const clock = document.getElementById("clock");
function tick() {
  clock.textContent = new Date().toLocaleTimeString();
}
tick();
setInterval(tick, 1000);
console.info("Clock started");`,
  },
};

const JS_EXAMPLES = {
  "Basics and await": `// console.log prints below. Top-level await works.
const fruits = ["mango", "apple", "kiwi"];
console.log("Sorted:", [...fruits].sort());
console.log("Lengths:", fruits.map((f) => f.length));

const sleep = (ms) => new Promise((done) => setTimeout(done, ms));
for (let i = 3; i > 0; i--) {
  console.log(i);
  await sleep(500);
}
console.log("Done!");`,
  "Classes and JSON": `class Studio {
  constructor(name, parent) {
    this.name = name;
    this.parent = parent;
  }
  describe() {
    return \`\${this.name} is a studio of \${this.parent}\`;
  }
}

const studios = [new Studio("Mathopea", "BDAI"), new Studio("DSL Studio", "BDAI")];
studios.forEach((s) => console.log(s.describe()));
console.log(JSON.stringify(studios, null, 2));
console.warn("Warnings look like this");`,
  "Endless loop (press Stop)": `// This never ends on its own. It runs in a worker, so the page stays
// responsive: press Stop to end it.
let n = 0;
while (true) {
  n++;
  if (n % 50_000_000 === 0) console.log("Still counting:", n);
}`,
};

const studio = { ready: false, editors: {}, sandboxes: new Map() };

/** A textarea with line numbers, Tab to indent, auto-indent, Ctrl+Enter to run and saving. */
function codeEditor(textarea, key, onRun) {
  const gutter = textarea.previousElementSibling;
  const storageKey = () => `mfrp-studio:${app.user ? app.user.username : "guest"}:${key}`;
  let errorLine = null;
  let lines = 0;
  let escaped = false;

  const renderGutter = (force = false) => {
    const count = textarea.value.split("\n").length;
    if (!force && count === lines) return;
    lines = count;
    gutter.replaceChildren(...Array.from({ length: count }, (_, i) =>
      el("span", { class: i + 1 === errorLine ? "err" : "", text: `${i + 1}\n` })));
    gutter.scrollTop = textarea.scrollTop;
  };
  const save = debounce(() => {
    try { localStorage.setItem(storageKey(), textarea.value); } catch { /* storage full or blocked */ }
  }, 400);
  const insert = (text) => {
    // execCommand keeps the browser's undo history; setRangeText is the fallback.
    if (!document.execCommand("insertText", false, text)) {
      textarea.setRangeText(text, textarea.selectionStart, textarea.selectionEnd, "end");
      textarea.dispatchEvent(new Event("input"));
    }
  };

  textarea.addEventListener("input", () => {
    if (errorLine !== null) { errorLine = null; renderGutter(true); } else renderGutter();
    save();
  });
  textarea.addEventListener("scroll", () => { gutter.scrollTop = textarea.scrollTop; });
  textarea.addEventListener("keydown", (event) => {
    const plain = !event.ctrlKey && !event.metaKey && !event.altKey;
    if (event.key === "Escape") { escaped = true; return; }
    if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) {
      event.preventDefault();
      if (onRun) onRun();
    } else if (event.key === "Tab" && plain && !event.shiftKey && !escaped) {
      event.preventDefault();
      insert("    ");
    } else if (event.key === "Enter" && plain && !event.shiftKey) {
      const before = textarea.value.slice(0, textarea.selectionStart);
      const current = before.slice(before.lastIndexOf("\n") + 1);
      let indent = /^[ \t]*/.exec(current)[0];
      if (/[{:[(]\s*$/.test(current)) indent += "    ";
      event.preventDefault();
      insert(`\n${indent}`);
    }
    escaped = false;
  });

  return {
    textarea,
    get value() { return textarea.value; },
    set value(text) {
      textarea.value = text;
      errorLine = null;
      renderGutter(true);
      save();
    },
    load(fallback) {
      let saved = null;
      try { saved = localStorage.getItem(storageKey()); } catch { /* ignore */ }
      textarea.value = saved ?? fallback;
      renderGutter(true);
    },
    markError(line) {
      errorLine = line;
      renderGutter(true);
      if (!line) return;
      const all = textarea.value.split("\n");
      const start = all.slice(0, line - 1).reduce((sum, l) => sum + l.length + 1, 0);
      textarea.setSelectionRange(start, start + (all[line - 1] || "").length);
      const lineHeight = parseFloat(getComputedStyle(textarea).lineHeight) || 20;
      textarea.scrollTop = Math.max(0, (line - 4) * lineHeight);
    },
    clearError() {
      if (errorLine !== null) { errorLine = null; renderGutter(true); }
    },
  };
}

/** An output panel: lines of text, optionally coloured. */
function outputScreen(pre) {
  return {
    write(text, kind = "") {
      const last = pre.lastChild;               // after same-line text, start a new line
      if (last && !last.textContent.endsWith("\n") && !last.classList?.contains("ask")) pre.append("\n");
      pre.append(kind ? el("span", { class: kind, text: `${text}\n` }) : document.createTextNode(`${text}\n`));
      while (pre.childNodes.length > 5000) pre.firstChild.remove();
      pre.scrollTop = pre.scrollHeight;
    },
    // Text that stays on the current line (BDAI's -- blink).
    append(text) {
      const last = pre.lastChild;
      if (last && last.nodeType === Node.TEXT_NODE) last.appendData(text);
      else pre.append(document.createTextNode(text));
      pre.scrollTop = pre.scrollHeight;
    },
    clear() { pre.replaceChildren(); },
    // Show `prompt` with an answer box at the bottom of the screen; resolves
    // with the typed text when Enter is pressed, or null if cancel() is called.
    ask(prompt) {
      let finish;
      const answer = new Promise((resolve) => { finish = resolve; });
      const field = el("input", { type: "text", "aria-label": prompt.trim() || "Your answer", autocomplete: "off", spellcheck: "false" });
      const row = el("span", { class: "ask" }, prompt, field);
      const done = (value) => { row.remove(); finish(value); };
      field.addEventListener("keydown", (event) => {
        if (event.key === "Enter") { event.preventDefault(); done(field.value); }
      });
      pre.append(row);
      pre.scrollTop = pre.scrollHeight;
      field.focus();
      return { answer, cancel: () => done(null) };
    },
  };
}

function setRunStatus(selector, text, kind = "") {
  const box = $(selector);
  box.textContent = text;
  box.className = `run-status ${kind}`;
}

function examplePicker(select, examples, onPick) {
  select.replaceChildren(el("option", { value: "", text: "Choose…" }),
    ...Object.keys(examples).map((name) => el("option", { value: name, text: name })));
  select.addEventListener("change", () => {
    const name = select.value;
    select.value = "";
    if (name && confirm(`Replace your code with the "${name}" example?`)) onPick(examples[name]);
  });
}

function initStudio() {
  $$("#studio-tabs button").forEach((button) => button.addEventListener("click", () => {
    $$("#studio-tabs button").forEach((b) => b.classList.toggle("active", b === button));
    $$("#page-studio [data-panel]").forEach((panel) => { panel.hidden = panel.dataset.panel !== button.dataset.tab; });
  }));

  // Messages from sandboxed frames (they have the opaque origin "null").
  window.addEventListener("message", (event) => {
    if (event.origin !== "null") return;
    const handler = studio.sandboxes.get(event.source);
    if (handler) handler(event.data || {});
  });

  setupBdai();
  setupPython();
  setupWeb();
  setupJs();
}

// ---- BDAI Script

const bdaiRun = { running: false, stop: false, wake: null };
// "My scripts": the BDAI scripts saved to your account. `import name` loads one.
const bdaiSaved = { items: [], current: null };

/** How import matches a saved name: case, spaces, dashes and underscores don't matter. */
const importKey = (name) => name.trim().toLowerCase().replace(/\.bdai$/, "").replace(/[\s_-]+/g, "_");

async function refreshBdaiScripts() {
  try {
    bdaiSaved.items = (await api("/api/bdai/scripts")).items;
  } catch {
    return;                                   // signed out, or offline: keep what we have
  }
  if (!bdaiSaved.items.some((s) => s.name === bdaiSaved.current)) bdaiSaved.current = null;
  const select = $("#bdai-scripts");
  select.replaceChildren(
    el("option", { value: "", text: bdaiSaved.items.length ? "Open…" : "(none saved yet)" }),
    ...bdaiSaved.items.map((s) => el("option", { value: s.name, text: s.name })));
  $("#bdai-delete").disabled = !bdaiSaved.current;
  $("#bdai-current").textContent = bdaiSaved.current
    ? `Open: "${bdaiSaved.current}" (Save as… keeps changes).` : "";
}

/** An importer over My scripts, for runBdai: an exact name wins, then a loose match. */
function bdaiImporter(items) {
  return async (name) => {
    const found = items.find((s) => s.name === name) || items.find((s) => importKey(s.name) === importKey(name));
    return found ? { name: found.name, source: found.source } : null;
  };
}

function setupBdai() {
  const editor = codeEditor($("#bdai-code"), "bdai", runBdaiProgram);
  studio.editors.bdai = editor;
  editor.load(Object.values(BDAI_EXAMPLES)[0]);
  examplePicker($("#bdai-examples"), BDAI_EXAMPLES, (code) => { editor.value = code; });
  $("#bdai-run").addEventListener("click", runBdaiProgram);
  $("#bdai-stop").addEventListener("click", () => { bdaiRun.stop = true; if (bdaiRun.wake) bdaiRun.wake(); });
  $("#bdai-clear").addEventListener("click", () => outputScreen($("#bdai-screen")).clear());
  const scripts = $("#bdai-scripts");
  scripts.addEventListener("focus", refreshBdaiScripts);
  scripts.addEventListener("change", () => {
    const saved = bdaiSaved.items.find((s) => s.name === scripts.value);
    scripts.value = "";
    if (saved && confirm(`Replace your code with your saved script "${saved.name}"?`)) {
      editor.value = saved.source;
      bdaiSaved.current = saved.name;
      refreshBdaiScripts();
    }
  });
  $("#bdai-save").addEventListener("click", async () => {
    const name = prompt("Save this script as (other scripts can then use import with this name):",
      bdaiSaved.current || "");
    if (name === null || !name.trim()) return;
    const existing = bdaiSaved.items.find((s) => s.name === name.trim().replace(/\s+/g, " "));
    if (existing && existing.name !== bdaiSaved.current && !confirm(`Replace your saved script "${existing.name}"?`)) return;
    try {
      const saved = await api("/api/bdai/scripts", { method: "POST", body: { name, source: editor.value } });
      bdaiSaved.current = saved.name;
      setRunStatus("#bdai-status", `Saved as "${saved.name}"`, "done");
    } catch (error) {
      setRunStatus("#bdai-status", error.message, "error");
    }
    refreshBdaiScripts();
  });
  $("#bdai-delete").addEventListener("click", async () => {
    const saved = bdaiSaved.items.find((s) => s.name === bdaiSaved.current);
    if (!saved || !confirm(`Delete your saved script "${saved.name}"? The code in the editor stays.`)) return;
    try {
      await api(`/api/bdai/scripts/${saved.id}`, { method: "DELETE" });
      bdaiSaved.current = null;
      setRunStatus("#bdai-status", `Deleted "${saved.name}"`);
    } catch (error) {
      setRunStatus("#bdai-status", error.message, "error");
    }
    refreshBdaiScripts();
  });
  refreshBdaiScripts();
  $("#bdai-guide-body").replaceChildren(...BDAI_GUIDE.map((item) => el("div", { class: item.isNew ? "guide-item new" : "guide-item" },
    el("h3", {}, el("code", { text: item.title }), item.isNew ? el("span", { class: "badge good", text: "new" }) : null),
    el("p", { text: item.text }),
    el("pre", { text: item.code }))));
}

async function runBdaiProgram() {
  if (bdaiRun.running) return;
  const editor = studio.editors.bdai;
  const out = outputScreen($("#bdai-screen"));
  out.clear();
  editor.clearError();
  Object.assign(bdaiRun, { running: true, stop: false, wake: null });
  $("#bdai-run").disabled = true;
  $("#bdai-stop").disabled = false;
  setRunStatus("#bdai-status", "Running…", "running");
  const started = performance.now();
  let countdown = null;
  try {
    // import loads your saved scripts: fetch them fresh, so a script saved a moment ago counts.
    let importer;
    if (/\bimport\b/.test(editor.value)) {
      const items = await api("/api/bdai/scripts").then((r) => r.items, () => bdaiSaved.items);
      importer = bdaiImporter(items);
    }
    const result = await runBdai(editor.value, {
      importer,
      print: (text) => out.write(text),
      append: (text) => out.append(text),
      clear: () => out.clear(),
      stopped: () => bdaiRun.stop,
      sleep: (ms) => new Promise((resolve) => {
        const timer = setTimeout(resolve, ms);
        bdaiRun.wake = () => { clearTimeout(timer); resolve(); };
      }),
      input: (prompt) => {
        const question = out.ask(prompt);
        bdaiRun.wake = question.cancel;          // Stop ends the question too
        setRunStatus("#bdai-status", "Waiting for your answer (press Enter)…", "running");
        return question.answer.then((answer) => {
          bdaiRun.wake = null;
          setRunStatus("#bdai-status", "Running…", "running");
          return answer;
        });
      },
      onWait: (ms) => {
        clearInterval(countdown);
        if (!ms) { setRunStatus("#bdai-status", "Running…", "running"); return; }
        const until = Date.now() + ms;
        const show = () => setRunStatus("#bdai-status",
          `Waiting ${Math.max(0, (until - Date.now()) / 1000).toFixed(1)} s…`, "running");
        show();
        countdown = setInterval(show, 100);
      },
    });
    const seconds = ((performance.now() - started) / 1000).toFixed(2);
    if (result.stopped) setRunStatus("#bdai-status", "Stopped");
    else setRunStatus("#bdai-status", `Finished in ${seconds} s`, "done");
  } catch (error) {
    if (error instanceof BdaiError) {
      // e.g. "ZeroDivisionError on line 3: Division by zero"
      out.write(`${error.type} on line ${error.line}: ${error.message}`, "err");
      setRunStatus("#bdai-status", `${error.type} on line ${error.line}`, "error");
      editor.markError(error.line);
    } else {
      out.write(`Something went wrong inside BDAI Script: ${error.message}`, "err");
      setRunStatus("#bdai-status", "Error", "error");
    }
  } finally {
    clearInterval(countdown);
    bdaiRun.running = false;
    bdaiRun.wake = null;
    $("#bdai-run").disabled = false;
    $("#bdai-stop").disabled = true;
  }
}

// ---- Python (Pyodide in a worker)

const pyRun = { worker: null, busy: false, ready: false, started: 0 };

function setupPython() {
  const editor = codeEditor($("#py-code"), "python", runPython);
  studio.editors.python = editor;
  editor.load(Object.values(PY_EXAMPLES)[0]);
  const stdin = $("#py-stdin");
  try { stdin.value = localStorage.getItem(`mfrp-studio:${app.user.username}:python-stdin`) ?? "Bhavyam"; } catch { stdin.value = "Bhavyam"; }
  stdin.addEventListener("input", debounce(() => {
    try { localStorage.setItem(`mfrp-studio:${app.user.username}:python-stdin`, stdin.value); } catch { /* ignore */ }
  }, 400));
  examplePicker($("#py-examples"), PY_EXAMPLES, (code) => { editor.value = code; });
  $("#py-run").addEventListener("click", runPython);
  $("#py-stop").addEventListener("click", () => stopPython("Stopped. Python starts again on the next run."));
  $("#py-clear").addEventListener("click", () => outputScreen($("#py-screen")).clear());
}

function pythonWorker() {
  if (pyRun.worker) return pyRun.worker;
  const worker = new Worker("js/python-worker.js", { type: "module" });
  worker.onmessage = (event) => onPythonMessage(event.data || {});
  worker.onerror = (event) => {
    if (event.preventDefault) event.preventDefault();
    stopPython(`The Python worker could not start${event.message ? `: ${event.message}` : ""}.`, true);
  };
  pyRun.worker = worker;
  pyRun.ready = false;
  return worker;
}

function finishPython(text, kind) {
  pyRun.busy = false;
  $("#py-run").disabled = false;
  $("#py-stop").disabled = true;
  setRunStatus("#py-status", text, kind);
}

function stopPython(note, isError = false) {
  if (pyRun.worker) pyRun.worker.terminate();
  pyRun.worker = null;
  pyRun.ready = false;
  outputScreen($("#py-screen")).write(note, isError ? "err" : "note");
  finishPython(isError ? "Error" : "Stopped", isError ? "error" : "");
}

function onPythonMessage(message) {
  const out = outputScreen($("#py-screen"));
  switch (message.type) {
    case "status": setRunStatus("#py-status", message.text, "running"); break;
    case "ready":
      pyRun.ready = true;
      if (pyRun.busy) setRunStatus("#py-status", "Running…", "running");
      break;
    case "out": out.write(message.text); break;
    case "err": out.write(message.text, "err"); break;
    case "done": finishPython(`Finished in ${(message.ms / 1000).toFixed(2)} s`, "done"); break;
    case "error":
      out.write(message.text, "err");
      if (message.line) studio.editors.python.markError(message.line);
      finishPython(message.line ? `Error on line ${message.line}` : "Error", "error");
      break;
    case "fatal":
      out.write(`Couldn't load Python: ${message.text}`, "err");
      out.write("The Python playground downloads Python from cdn.jsdelivr.net the first time, so it needs an internet connection.", "note");
      if (pyRun.worker) pyRun.worker.terminate();
      pyRun.worker = null;
      finishPython("Couldn't load Python", "error");
      break;
    default: break;
  }
}

function runPython() {
  if (pyRun.busy) return;
  const editor = studio.editors.python;
  editor.clearError();
  outputScreen($("#py-screen")).clear();
  pyRun.busy = true;
  $("#py-run").disabled = true;
  $("#py-stop").disabled = false;
  const worker = pythonWorker();
  setRunStatus("#py-status", pyRun.ready ? "Running…" : "Loading Python…", "running");
  worker.postMessage({ code: editor.value, stdin: $("#py-stdin").value });
}

// ---- sandboxed frames for HTML/CSS/JS and JavaScript

/** Load sandbox.html in a fresh sandboxed iframe, send it the code, and pass its messages on. */
function openSandbox(host, payload, onMessage, title) {
  const frame = el("iframe", { sandbox: "allow-scripts allow-modals", src: "sandbox.html", title });
  host.replaceChildren(frame);
  const win = frame.contentWindow;
  // The frame's origin is opaque, so "*" is the only possible target. It only ever receives this code.
  studio.sandboxes.set(win, (data) => (data.type === "ready" ? win.postMessage(payload, "*") : onMessage(data)));
  return { close() { studio.sandboxes.delete(win); frame.remove(); } };
}

const webRun = { sandbox: null };

function setupWeb() {
  const files = ["html", "css", "js"];
  const example = Object.values(WEB_EXAMPLES)[0];
  const editors = Object.fromEntries(files.map((f) => {
    const editor = codeEditor($(`#web-${f}`), `web-${f}`, runWeb);
    editor.load(example[f]);
    return [f, editor];
  }));
  studio.editors.web = editors;
  $$("#web-tabs button").forEach((button) => button.addEventListener("click", () => {
    $$("#web-tabs button").forEach((b) => b.classList.toggle("active", b === button));
    $$("[data-file-panel]").forEach((panel) => { panel.hidden = panel.dataset.filePanel !== button.dataset.file; });
  }));
  examplePicker($("#web-examples"), WEB_EXAMPLES, (chosen) => {
    files.forEach((f) => { editors[f].value = chosen[f]; });
    runWeb();
  });
  const live = debounce(() => { if ($("#web-auto").checked) runWeb(); }, 700);
  files.forEach((f) => editors[f].textarea.addEventListener("input", live));
  $("#web-run").addEventListener("click", runWeb);
  $("#web-clear").addEventListener("click", () => outputScreen($("#web-console")).clear());
  // Show the preview the first time the tab is opened.
  $('#studio-tabs [data-tab="web"]').addEventListener("click", () => { if (!webRun.sandbox) runWeb(); });
}

function runWeb() {
  const editors = studio.editors.web;
  const out = outputScreen($("#web-console"));
  out.clear();
  editors.js.clearError();
  if (webRun.sandbox) webRun.sandbox.close();
  webRun.sandbox = openSandbox($("#web-preview"),
    { mode: "web", html: editors.html.value, css: editors.css.value, js: editors.js.value },
    (message) => {
      if (message.type === "console") out.write(message.text, { error: "err", warn: "warn", info: "info" }[message.level] || "");
      else if (message.type === "error") {
        out.write(message.line ? `JS line ${message.line}: ${message.text}` : message.text, "err");
        if (message.line) editors.js.markError(message.line);
      }
    }, "Preview of your page");
}

const jsRun = { sandbox: null };

function setupJs() {
  const editor = codeEditor($("#js-code"), "javascript", runJs);
  studio.editors.js = editor;
  editor.load(Object.values(JS_EXAMPLES)[0]);
  examplePicker($("#js-examples"), JS_EXAMPLES, (code) => { editor.value = code; });
  $("#js-run").addEventListener("click", runJs);
  $("#js-stop").addEventListener("click", () => {
    if (jsRun.sandbox) jsRun.sandbox.close();
    jsRun.sandbox = null;
    outputScreen($("#js-screen")).write("Stopped.", "note");
    setRunStatus("#js-status", "Stopped");
    $("#js-stop").disabled = true;
    $("#js-run").disabled = false;
  });
  $("#js-clear").addEventListener("click", () => outputScreen($("#js-screen")).clear());
}

function runJs() {
  const editor = studio.editors.js;
  const out = outputScreen($("#js-screen"));
  out.clear();
  editor.clearError();
  if (jsRun.sandbox) jsRun.sandbox.close();
  $("#js-stop").disabled = false;
  setRunStatus("#js-status", "Running…", "running");
  jsRun.sandbox = openSandbox($("#sandbox-host"), { mode: "js", js: editor.value }, (message) => {
    if (message.type === "console") out.write(message.text, { error: "err", warn: "warn", info: "info" }[message.level] || "");
    else if (message.type === "done") {
      // Timers the code started may still print; Stop ends them.
      setRunStatus("#js-status", `Finished in ${(message.ms / 1000).toFixed(2)} s`, "done");
    } else if (message.type === "error") {
      out.write(message.line ? `Line ${message.line}: ${message.text}` : message.text, "err");
      if (message.line) editor.markError(message.line);
      setRunStatus("#js-status", message.line ? `Error on line ${message.line}` : "Error", "error");
    }
  }, "JavaScript runner");
}

// ================================================================== SIGN-IN

/** Show the first-run setup form or the sign-in form, instead of the app. */
function showAuth(state, message = "") {
  app.user = null;
  app.csrf = null;
  delete document.body.dataset.role;
  $$("dialog[open]").forEach((dialog) => dialog.close());
  $("#app-shell").hidden = true;
  $("#auth-screen").hidden = false;
  const form = state.setup_required ? $("#setup-form") : $("#login-form");
  $("#setup-form").hidden = form.id !== "setup-form";
  $("#login-form").hidden = form.id !== "login-form";
  const error = $(".form-error", form);
  error.textContent = message;
  error.hidden = !message;
  form.querySelector("input").focus();
}

/** Signed in: remember who, adapt the UI to their role, and open the app. */
function enterApp(state) {
  if (app.entered) {
    // Signing in again in an open tab: start clean, so nothing from before lingers.
    location.reload();
    return;
  }
  app.entered = true;
  app.user = state.user;
  app.csrf = state.csrf;
  app.roles = state.roles;
  document.body.dataset.role = state.user.role;
  const initials = state.user.display_name.split(/\s+/).map((w) => w[0]).join("").slice(0, 2).toUpperCase();
  $("#user-avatar").textContent = initials || "?";
  $("#user-name").textContent = state.user.display_name;
  $("#user-role").textContent = state.user.role;
  $("#auth-screen").hidden = true;
  $("#app-shell").hidden = false;
  showPage();
}

function setupAuthForms() {
  const submit = (form, handler) => form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const error = $(".form-error", form);
    error.hidden = true;
    const button = form.querySelector("button[type=submit]");
    button.disabled = true;
    try {
      await handler(Object.fromEntries(new FormData(form)));
    } catch (e) {
      error.textContent = e.message;
      error.hidden = false;
    } finally {
      button.disabled = false;
    }
  });

  submit($("#setup-form"), async (data) => {
    if (data.password !== data.password2) throw new Error("The two passwords don't match");
    enterApp(await api("/api/auth/setup", { method: "POST", body: data }));
  });
  submit($("#login-form"), async (data) => {
    const state = await api("/api/auth/login", { method: "POST", body: data });
    $("#login-form").reset();
    enterApp(state);
  });
  $("#logout").addEventListener("click", async () => {
    await api("/api/auth/logout", { method: "POST", body: {} }).catch(() => {});
    location.hash = "";
    location.reload();
  });
}

// ================================================================== ACTIVITY

/** Activity timestamps are UTC from SQLite ("2026-12-07 10:15:06"). */
function parseUtc(text) {
  return new Date(`${text.replace(" ", "T")}Z`);
}

function relativeTime(text) {
  if (!text) return "never";
  const date = parseUtc(text);
  const seconds = (Date.now() - date.getTime()) / 1000;
  if (seconds < 45) return "just now";
  if (seconds < 3600) return `${Math.round(seconds / 60)} min ago`;
  if (seconds < 86400) return `${Math.round(seconds / 3600)} h ago`;
  if (seconds < 7 * 86400) return `${Math.round(seconds / 86400)} d ago`;
  return date.toLocaleDateString();
}

function renderTimeline(list, items, showWho) {
  list.replaceChildren(...(items.length ? items.map((item) => el("li", {},
    el("span", { class: "when", title: `${item.created_at} UTC`, text: relativeTime(item.created_at) }),
    el("span", { class: "what" },
      showWho ? el("b", { text: item.username }) : null, showWho ? " " : null,
      item.action.charAt(0).toLowerCase() + item.action.slice(1),
      item.details ? el("span", { class: "muted", text: ` · ${item.details}` }) : null)))
    : [el("li", { class: "muted", text: "Nothing yet." })]));
}

// ================================================================== ACCOUNT

async function loadAccount() {
  const data = await api("/api/account");
  const u = data.user;
  $("#account-facts").replaceChildren(
    fact("Name", u.display_name), fact("Username", u.username), fact("Role", u.role),
    fact("Member since", parseUtc(u.created_at).toLocaleDateString()),
    fact("Last sign-in", relativeTime(u.last_login)));
  const help = (app.roles || []).find((r) => r.role === u.role);
  $("#account-role-help").textContent = help ? `As ${u.role === "admin" ? "an" : "a"} ${u.role}: ${help.help.toLowerCase()}.` : "";
  $("#account-sessions").textContent = data.sessions === 1
    ? "You are signed in on this device only."
    : `You are signed in on ${data.sessions} devices or browsers, including this one.`;
  $("#logout-others").disabled = data.sessions <= 1;
  renderTimeline($("#account-activity"), data.activity, false);
}

// ================================================================== ADMIN

const admin = { editing: null };

async function loadAdmin() {
  const [{ users }, { items }] = await Promise.all([
    api("/api/users"),
    api(`/api/activity?limit=200`),
  ]);
  const active = users.filter((u) => u.active);
  $("#admin-tiles").replaceChildren(
    tile("Users", num(users.length), `${active.length} active`),
    tile("Admins", num(active.filter((u) => u.role === "admin").length)),
    tile("Editors", num(active.filter((u) => u.role === "editor").length)),
    tile("Viewers", num(active.filter((u) => u.role === "viewer").length)));

  $("#users-body").replaceChildren(...users.map((u) => {
    const self = u.id === app.user.id;
    const roleSelect = el("select", { "aria-label": `Role for ${u.username}` },
      ...["viewer", "editor", "admin"].map((r) => el("option", { value: r, text: r })));
    roleSelect.value = u.role;
    roleSelect.disabled = self;
    roleSelect.addEventListener("change", () => updateUser(u, { role: roleSelect.value }));
    return el("tr", {},
      el("td", {}, el("b", { text: u.display_name }), self ? el("span", { class: "muted", text: " (you)" }) : null,
        el("br"), el("span", { class: "muted small", text: `@${u.username}` })),
      el("td", {}, roleSelect),
      el("td", {}, el("span", { class: `badge ${u.active ? "good" : "bad"}`,
        text: u.active ? "✓ Active" : "✕ Deactivated" })),
      el("td", { title: u.last_login ? `${u.last_login} UTC` : "", text: relativeTime(u.last_login) }),
      el("td", { text: parseUtc(u.created_at).toLocaleDateString() }),
      el("td", { class: "actions" },
        el("button", { type: "button", class: "small", text: "Edit", onclick: () => openUserDialog(u) }),
        self ? null : el("button", { type: "button", class: "small", text: u.active ? "Deactivate" : "Activate",
          onclick: () => updateUser(u, { active: !u.active }) }),
        self ? null : el("button", { type: "button", class: "small danger", text: "Delete", onclick: () => deleteUser(u) })));
  }));

  $("#role-help").replaceChildren(...(app.roles || []).map((r) =>
    el("li", {}, el("b", { text: r.role }), `: ${r.help}.`)));

  const showSecurity = $("#activity-security").checked;
  const rows = items.filter((i) => showSecurity || !["Signed in", "Signed out", "Failed sign-in"].includes(i.action));
  $("#activity-body").replaceChildren(...(rows.length ? rows.map((i) => el("tr", {},
    el("td", { text: i.created_at }),
    el("td", { text: i.username }),
    el("td", {}, i.action === "Failed sign-in" ? el("span", { class: "badge bad", text: "! Failed sign-in" }) : i.action),
    el("td", { class: "muted", text: i.details })))
    : [el("tr", {}, el("td", { colspan: 4, class: "muted", text: "No activity yet." }))]));
}

async function updateUser(user, changes) {
  await busy(null, async () => {
    try {
      await api(`/api/users/${user.id}`, { method: "PUT", body: changes });
      toast(`Updated ${user.username}`);
    } finally {
      await loadAdmin(); // also puts a refused change back on screen
    }
  });
}

async function deleteUser(user) {
  if (!confirm(`Delete the account "${user.username}"? Their past activity stays in the log.`)) return;
  await busy(null, async () => {
    await api(`/api/users/${user.id}`, { method: "DELETE" });
    toast(`Deleted ${user.username}`);
    await loadAdmin();
  });
}

function openUserDialog(user) {
  admin.editing = user;
  const form = $("#user-form");
  form.reset();
  $(".form-error", form).hidden = true;
  $("#user-dialog-title").textContent = user ? `Edit ${user.username}` : "Add user";
  form.username.disabled = Boolean(user);
  form.password.required = !user;
  $("#user-password-label").textContent = user ? "New password (leave empty to keep the current one)" : "Temporary password";
  $("#user-password-hint").textContent = user
    ? "Setting a new password signs them out everywhere."
    : "Give this to the person privately. They can change it on their Account page.";
  if (user) {
    form.username.value = user.username;
    form.display_name.value = user.display_name;
    form.role.value = user.role;
  }
  form.role.disabled = Boolean(user) && user.id === app.user.id;
  $("#user-dialog").showModal();
}

function setupAccountAndAdmin() {
  // Account page
  const pwForm = $("#password-change-form");
  pwForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    const data = Object.fromEntries(new FormData(pwForm));
    const error = $(".form-error", pwForm);
    error.hidden = true;
    try {
      if (data.new_password !== data.new_password2) throw new Error("The two new passwords don't match");
      await api("/api/auth/password", { method: "POST", body: data });
      pwForm.reset();
      toast("Password changed. Other devices were signed out.");
      loadAccount();
    } catch (e) {
      error.textContent = e.message;
      error.hidden = false;
    }
  });
  $("#logout-others").addEventListener("click", () => busy($("#logout-others"), async () => {
    const r = await api("/api/auth/logout-others", { method: "POST", body: {} });
    toast(`Signed out ${r.signed_out} other session${r.signed_out === 1 ? "" : "s"}`);
    await loadAccount();
  }));

  // Admin page
  setupDialog("#user-dialog");
  $("#user-add").addEventListener("click", () => openUserDialog(null));
  $("#activity-security").addEventListener("change", loadAdmin);
  $("#user-generate").addEventListener("click", () => busy($("#user-generate"), async () => {
    const r = await api("/api/tools/password", { method: "POST", body: { length: 16, symbols: false, count: 1 } });
    $("#user-form").password.value = r.passwords[0];
  }));
  $("#user-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const form = event.target;
    const data = Object.fromEntries(new FormData(form));
    if (!data.password) delete data.password;
    const error = $(".form-error", form);
    try {
      if (admin.editing) {
        delete data.username;
        if (admin.editing.id === app.user.id) delete data.role;
        await api(`/api/users/${admin.editing.id}`, { method: "PUT", body: data });
        toast(`Updated ${admin.editing.username}`);
      } else {
        await api("/api/users", { method: "POST", body: data });
        toast(`Added ${data.username}`);
      }
      $("#user-dialog").close();
      await loadAdmin();
    } catch (e) {
      error.textContent = e.message;
      error.hidden = false;
    }
  });
}

// ------------------------------------------------------------------ start

setupTheme();
setupAuthForms();
setupAccountAndAdmin();
window.addEventListener("hashchange", showPage);
window.addEventListener("resize", debounce(redrawCharts, 150));
api("/api/auth/status")
  .then((state) => (state.user ? enterApp(state) : showAuth(state)))
  .catch((error) => {
    document.body.textContent = `Could not reach the server: ${error.message}`;
  });
