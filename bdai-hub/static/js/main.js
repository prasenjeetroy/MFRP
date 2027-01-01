/**
 * main.js -- The app shell: boots the landscape, checks the login session,
 * routes between apps, and provides the command palette & user menu.
 *
 * Each app lives in js/apps/<name>.js and exports
 *     export function mount(root, ctx) { ...; return cleanupFn? }
 * Apps are loaded LAZILY with dynamic import(), so the browser only
 * downloads the code for the app you actually open (code splitting).
 */

import { api, onUnauthorized } from "./core/api.js";
import { h, mount, toast, modal, $ } from "./core/dom.js";
import { icon } from "./core/icons.js";
import { startLandscape } from "./core/landscape.js";
import { setupHoliday } from "./core/holiday.js";
import { THEMES, chosenTheme, setTheme } from "./core/theme.js";
import { Router } from "./core/router.js";

export const APPS = [
  { id: "ml", path: "/ml", title: "ML Lab", icon: "flask", color: "#22d3ee", tag: "supervised learning",
    desc: "Train 10 algorithms on real & synthetic data. See decision boundaries, metrics and over-fitting live." },
  { id: "neural", path: "/neural", title: "Neural Playground", icon: "network", color: "#a78bfa", tag: "deep learning",
    desc: "Design a neural network layer by layer and watch it learn to bend its boundary around spirals." },
  { id: "cluster", path: "/cluster", title: "Cluster Lab", icon: "cluster", color: "#f472b6", tag: "unsupervised",
    desc: "k-means, the elbow method, silhouette scores and PCA projections of high-dimensional data." },
  { id: "dsl", path: "/dsl", title: "DSL Studio", icon: "code", color: "#fbbf24", tag: "BDAI Script",
    desc: "Write data pipelines in our own programming language, learn it with the built-in BDAI Course, and peek at its tokens and syntax tree." },
  { id: "play", path: "/play", title: "Code Playground", icon: "terminal", color: "#a3e635", tag: "Python · web · JS",
    desc: "Write and run Python, HTML + CSS + JS with a live preview, or plain JavaScript. input() asks in the console." },
  { id: "data", path: "/data", title: "Data Explorer", icon: "table", color: "#34d399", tag: "big data",
    desc: "Drop in any CSV: auto-profiling, histograms, correlation heatmap, then train a model on it." },
  { id: "brain", path: "/brain", title: "Data Brain", icon: "brain", color: "#2dd4bf", tag: "ask your data",
    desc: "Ask questions about any table in plain English. Two neural networks read your columns and your question." },
  { id: "text", path: "/text", title: "Text AI", icon: "chat", color: "#fb923c", tag: "NLP",
    desc: "Sentiment analysis with Naive Bayes, tokenisation, and the evidence behind every prediction." },
  { id: "learn", path: "/learn", title: "Academy", icon: "book", color: "#60a5fa", tag: "13 lessons",
    desc: "Python functions, HTTP, login security, full-stack, ML maths, neural nets, language design." },
  { id: "notes", path: "/notes", title: "Notes", icon: "note", color: "#e879f9", tag: "markdown",
    desc: "A markdown notebook for what you learn, with live preview, tags, pins and search." },
  { id: "tasks", path: "/tasks", title: "Tasks", icon: "checklist", color: "#4ade80", tag: "kanban",
    desc: "A drag-and-drop kanban board to plan your learning roadmap." },
  { id: "api", path: "/api", title: "API Explorer", icon: "api", color: "#38bdf8", tag: "REST",
    desc: "Every endpoint of this server, documented, with a built-in request console." },
  { id: "system", path: "/system", title: "System Monitor", icon: "server", color: "#f87171", tag: "devops",
    desc: "Uptime, request traffic, status codes, memory and database stats of the running server." },
  { id: "profile", path: "/profile", title: "Account & Security", icon: "shield", color: "#c084fc", tag: "auth",
    desc: "Profile, password, active sessions, activity log, and the admin user list." },
];

const state = { user: null, cleanup: null, booted: false };
export const ctx = {
  get user() { return state.user; },
  setUser(u) { state.user = u; renderUserChip(); },
  go: (path) => router.go(path),
  apps: APPS,
};

const router = new Router();
const view = document.getElementById("view");

// ------------------------------------------------------------------ rendering
async function show(loader, params = {}, crumbs = []) {
  if (state.cleanup) { try { state.cleanup(); } catch (e) { console.error(e); } }
  state.cleanup = null;
  document.body.classList.toggle("in-app", crumbs.length > 0);
  renderCrumbs(crumbs);
  view.replaceChildren(h("div", { class: "boot" }, h("div", { class: "boot-ring" })));
  try {
    const module = await loader();
    const root = h("div", { class: "page" });
    view.replaceChildren(root);
    state.cleanup = (await module.mount(root, { ...ctx, params })) || null;
    view.focus({ preventScroll: true });
    window.scrollTo(0, 0);
  } catch (err) {
    console.error(err);
    mount(view, h("div", { class: "page" }, h("div", { class: "callout bad" }, icon("alert"),
      h("div", {}, h("b", {}, "This app failed to load. "), String(err.message || err)))));
  }
}

function renderCrumbs(crumbs) {
  const el = document.getElementById("crumbs");
  mount(el, crumbs.length ? [h("a", { href: "#/" }, "Hub"), ...crumbs.flatMap((c, i) => [
    h("span", { class: "sep" }, "/"),
    i === crumbs.length - 1 || !c.href ? h("span", { class: "current" }, c.label) : h("a", { href: c.href }, c.label),
  ])] : []);
}

function renderUserChip() {
  const chip = document.getElementById("user-chip");
  const top = document.getElementById("topbar");
  if (!state.user) { top.hidden = true; return; }
  top.hidden = false;
  const name = state.user.display_name || state.user.username;
  mount(chip, h("span", { class: "avatar" }, name.slice(0, 1).toUpperCase()), h("span", { class: "name small" }, name));
}

// ------------------------------------------------------------------ user menu
function openUserMenu() {
  const chip = document.getElementById("user-chip");
  const r = chip.getBoundingClientRect();
  const close = () => { menu.remove(); document.removeEventListener("mousedown", outside); };
  const outside = (e) => { if (!menu.contains(e.target) && e.target !== chip) close(); };
  const item = (ic, label, fn) => h("button", { onClick: () => { close(); fn(); } }, icon(ic), label);
  const menu = h("div", { class: "menu", role: "menu", style: { top: `${r.bottom + 8}px`, right: `${window.innerWidth - r.right}px` } },
    h("div", { class: "menu-head" },
      h("div", {}, h("b", {}, state.user.display_name)),
      h("div", { class: "tiny muted" }, "@", state.user.username, " · ", state.user.role)),
    item("home", "App Hub", () => router.go("/")),
    item("shield", "Account & security", () => router.go("/profile")),
    item("command", "Quick launch (Ctrl+K)", openPalette),
    h("div", { class: "menu-section", role: "group", "aria-label": "Theme" },
      h("div", { class: "menu-label" }, "Theme"),
      THEMES.map((t) => h("button", {
        class: `theme-opt ${chosenTheme() === t.id ? "active" : ""}`, role: "menuitemradio",
        "aria-checked": String(chosenTheme() === t.id), title: t.hint,
        onClick: () => { setTheme(t.id); close(); },
      }, h("span", { class: "swatch", style: { background: `linear-gradient(135deg, ${t.colors[0]} 50%, ${t.colors[1]} 50%)` } }),
      h("span", { class: "grow" }, t.label), chosenTheme() === t.id ? icon("check") : null))),
    item("logout", "Log out", logout));
  document.body.append(menu);
  setTimeout(() => document.addEventListener("mousedown", outside));
}

export async function logout() {
  try { await api.post("/api/auth/logout"); } catch { /* ignore */ }
  ctx.setUser(null);
  toast("Logged out. See you soon!", "success");
  router.go("/login");
}

// ------------------------------------------------------------------ command palette
function openPalette() {
  if (!state.user || document.querySelector(".palette")) return;
  modal((close) => {
    let active = 0, matches = [];
    const input = h("input", { class: "input", placeholder: "Jump to an app or lesson…", "aria-label": "Search apps" });
    const results = h("div", { class: "results" });
    const entries = [{ id: "home", path: "/", title: "App Hub", icon: "home", color: "#22d3ee", desc: "Home screen" }, ...APPS];
    const render = () => {
      const q = input.value.trim().toLowerCase();
      matches = entries.filter((a) => !q || `${a.title} ${a.desc} ${a.tag || ""}`.toLowerCase().includes(q));
      active = Math.min(active, Math.max(0, matches.length - 1));
      mount(results, matches.length ? matches.map((a, i) => h("div", {
        class: `result ${i === active ? "active" : ""}`, style: { "--tile-color": a.color },
        onClick: () => { close(); router.go(a.path); },
      }, h("div", { class: "app-icon" }, icon(a.icon)),
        h("div", { class: "grow" }, h("div", {}, a.title), h("div", { class: "tiny muted" }, a.desc))))
        : h("div", { class: "empty" }, "No matching apps"));
    };
    input.addEventListener("input", () => { active = 0; render(); });
    const reveal = () => results.querySelector(".result.active")?.scrollIntoView({ block: "nearest" });
    input.addEventListener("keydown", (e) => {     // the chosen row is scrolled into view when it leaves it
      if (e.key === "ArrowDown") { active = Math.min(active + 1, matches.length - 1); render(); reveal(); e.preventDefault(); }
      if (e.key === "ArrowUp") { active = Math.max(active - 1, 0); render(); reveal(); e.preventDefault(); }
      if (e.key === "Enter" && matches[active]) { close(); router.go(matches[active].path); }
    });
    render();
    return h("div", { class: "modal palette" }, input, results,
      h("div", { class: "row tiny muted", style: { padding: "8px 14px", borderTop: "1px solid var(--line)" } },
        h("kbd", {}, "↑↓"), "navigate", h("kbd", {}, "Enter"), "open", h("kbd", {}, "Esc"), "close"));
  });
}

// ------------------------------------------------------------------ routes
const appRoute = (id, crumbsFn) => (params) => {
  const app = APPS.find((a) => a.id === id);
  return show(() => import(`./apps/${id}.js`), params, crumbsFn ? crumbsFn(params, app) : [{ label: app.title }]);
};

router.before = (path) => {
  if (!state.user && path !== "/login") { router.go("/login"); return false; }
  if (state.user && path === "/login") { router.go("/"); return false; }
  return true;
};
router
  .on("/login", () => show(() => import("./apps/auth.js")))
  .on("/", () => show(() => import("./apps/home.js")))
  .on("/learn/:slug", appRoute("learn", (p) => [{ label: "Academy", href: "#/learn" }, { label: p.slug.replace(/^\d+-/, "").replace(/-/g, " ") }]));
for (const app of APPS) router.on(app.path, appRoute(app.id));
router.notFound = (path) => {
  renderCrumbs([{ label: "Not found" }]);
  mount(view, h("div", { class: "page" }, h("div", { class: "card center", style: { padding: "60px" } },
    h("h1", {}, "404"), h("p", { class: "muted" }, `Nothing lives at ${path}.`),
    h("a", { class: "btn primary", href: "#/" }, "Back to the hub"))));
};

// ------------------------------------------------------------------ server heartbeat
async function heartbeat() {
  const pill = document.getElementById("server-status");
  try {
    await api.get("/api/system/health");
    pill.classList.remove("offline");
    pill.lastChild.textContent = "online";
  } catch {
    pill.classList.add("offline");
    pill.lastChild.textContent = "offline";
  }
}

// ------------------------------------------------------------------ boot
async function boot() {
  setupHoliday(document.querySelector(".topbar-right"));   // New Year: before the landscape's first frame
  startLandscape(document.getElementById("landscape"));
  $("#palette-btn").append(icon("command"));
  $("#palette-btn").addEventListener("click", openPalette);
  $("#user-chip").addEventListener("click", openUserMenu);
  document.addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { e.preventDefault(); openPalette(); }
  });
  onUnauthorized(() => {
    if (!state.user) return;
    ctx.setUser(null);
    toast("Your session expired. Please log in again.", "error");
    router.go("/login");
  });
  // Clicking "Run in DSL Studio" under a lesson code block
  document.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-run]");
    if (!btn) return;
    sessionStorage.setItem("dsl:pending", decodeURIComponent(btn.dataset.run));
    router.go("/dsl");
  });
  try {
    const { user } = await api.get("/api/auth/me");
    ctx.setUser(user);
  } catch (err) {
    toast(err.message, "error");
  }
  setInterval(heartbeat, 30000);
  router.resolve();
}

boot();
