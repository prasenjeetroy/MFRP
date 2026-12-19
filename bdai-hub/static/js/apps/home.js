/**
 * apps/home.js -- The App Hub: greeting, your stats, every app as a tile.
 */

import { api } from "../core/api.js";
import { h, mount as fill, fmt } from "../core/dom.js";
import { icon } from "../core/icons.js";

function greeting() {
  const hr = new Date().getHours();
  return hr < 5 ? "Burning the midnight oil" : hr < 12 ? "Good morning" : hr < 18 ? "Good afternoon" : "Good evening";
}

const KIND_ICON = { auth: "user", security: "shield", ml: "flask", dsl: "code", data: "table", tasks: "check", learn: "book", admin: "server" };

export async function mount(root, ctx) {
  const stats = h("div", { class: "hero-stats" }, [1, 2, 3, 4].map(() => h("div", { class: "card stat" }, h("div", { class: "skeleton", style: { height: "48px" } }))));
  const nextLesson = h("div");
  const activity = h("div");

  root.append(
    h("div", { class: "hero" },
      h("section", { class: "card glow hero-main" },
        h("div", { class: "greet" }, `> ${greeting().toUpperCase()}`),
        h("h1", {}, ctx.user.display_name, " 👋"),
        h("p", { class: "muted" }, "Pick an app below, or press ", h("kbd", {}, "Ctrl"), " + ", h("kbd", {}, "K"), " to jump anywhere. Every screen is powered by Python code you can read in ", h("code", { class: "inline" }, "bdai/"), "."),
        nextLesson),
      stats),
    h("div", { class: "row between", style: { margin: "26px 0 12px" } },
      h("h2", { style: { margin: 0, fontSize: "1.15rem" } }, "Apps"),
      h("span", { class: "faint small" }, `${ctx.apps.length} apps · one server`)),
    h("div", { class: "app-grid" }, ctx.apps.map((app) =>
      h("a", { class: "app-tile", href: `#${app.path}`, style: { "--tile-color": app.color, "--tile-glow": app.color + "55" } },
        h("div", { class: "row between" }, h("div", { class: "app-icon" }, icon(app.icon)), icon("arrowRight", 16)),
        h("h3", {}, app.title),
        h("p", {}, app.desc),
        h("div", { class: "tag" }, `#${app.tag}`)))),
    h("div", { class: "grid grid-2", style: { marginTop: "var(--gap)" } },
      h("section", { class: "card" }, h("div", { class: "card-head" }, h("h3", {}, "Recent activity"), h("a", { class: "small", href: "#/profile" }, "View all")), activity),
      h("section", { class: "card" }, h("div", { class: "card-head" }, h("h3", {}, "Your learning path")), learningPath())));

  try {
    const d = await api.get("/api/dashboard");
    const c = d.counts;
    const tile = (label, value, sub) => h("div", { class: "card stat" }, h("div", { class: "label" }, label), h("div", { class: "value" }, value), h("div", { class: "delta" }, sub));
    fill(stats,
      tile("Lessons", `${c.lessons_done}/${c.lessons_total}`, h("div", { class: "progress", style: { marginTop: "8px" } }, h("div", { style: { width: `${(c.lessons_done / Math.max(1, c.lessons_total)) * 100}%` } }))),
      tile("Saved models", c.models, "trained in ML Lab"),
      tile("Open tasks", c.open_tasks, `${c.notes} notes`),
      tile("DSL scripts", c.scripts, "saved programs"));
    if (d.next_lesson) {
      fill(nextLesson, h("a", { class: "btn primary", href: `#/learn/${d.next_lesson.slug}` }, icon("book"), "Continue: ", d.next_lesson.title));
    } else {
      fill(nextLesson, h("span", { class: "badge good" }, icon("check"), "All lessons complete — amazing!"));
    }
    fill(activity, d.activity.length
      ? h("ul", { class: "timeline" }, d.activity.map((a) => h("li", {},
        h("span", { class: "when" }, fmt.ago(a.created_at)),
        h("span", { class: "row", style: { gap: "8px", flexWrap: "nowrap" } }, icon(KIND_ICON[a.kind] || "info", 14), a.detail))))
      : h("div", { class: "empty" }, "Nothing yet — go train a model!"));
  } catch (err) {
    fill(stats, h("div", { class: "callout bad" }, icon("alert"), err.message));
  }
}

function learningPath() {
  const steps = [
    ["Python functions & the server", "#/learn/02-python-functions", "Read how every endpoint is just a function."],
    ["Train your first classifier", "#/ml", "k-NN on Iris → then try a decision tree."],
    ["See a neural net learn", "#/neural", "Spiral dataset, 2 hidden layers, watch the frames."],
    ["Profile your own data", "#/data", "Load a CSV, read the correlation heatmap."],
    ["Write a pipeline in BDAI Script", "#/dsl", "dataset |> shuffle |> split |> train."],
  ];
  return h("ol", { class: "timeline", style: { listStyle: "none" } }, steps.map(([title, href, text], i) =>
    h("li", {}, h("span", { class: "when mono" }, `step ${i + 1}`),
      h("span", {}, h("a", { href }, title), h("div", { class: "tiny muted" }, text)))));
}
