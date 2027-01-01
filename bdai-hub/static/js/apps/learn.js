/**
 * apps/learn.js -- The Academy: lesson list + lesson reader.
 *
 * Lessons are plain Markdown files in /lessons on the server.  Add a file
 * called 13-my-topic.md and it appears here automatically.  Python examples
 * fenced as ```python run get a "Run Python" button (see core/pyrunner.js).
 */

import { api } from "../core/api.js";
import { h, mount as fill, toast, fmt } from "../core/dom.js";
import { icon } from "../core/icons.js";
import { renderMarkdown } from "../core/markdown.js";
import { wirePythonBlocks } from "../core/pyrunner.js";

export async function mount(root, ctx) {
  const { lessons } = await api.get("/api/lessons");
  if (ctx.params.slug) return reader(root, ctx, lessons);

  const done = lessons.filter((l) => l.completed_at).length;
  const minutes = lessons.reduce((a, l) => a + l.minutes, 0);
  root.append(
    h("div", { class: "page-head" },
      h("div", {}, h("h1", {}, "Academy"),
        h("p", { class: "sub" }, "A guided path through this very codebase: from Python functions to the HTTP server, login security, the frontend, machine learning maths, neural networks and language design.")),
      h("div", { style: { minWidth: "240px" } },
        h("div", { class: "row between small" }, h("span", {}, `${done} of ${lessons.length} complete`), h("span", { class: "faint" }, `~${Math.round(minutes / 60 * 10) / 10} h total`)),
        h("div", { class: "progress", style: { marginTop: "6px" } }, h("div", { style: { width: `${(done / lessons.length) * 100}%` } })))),
    h("div", { class: "lesson-list" }, lessons.map((l, i) =>
      h("a", { class: `lesson ${l.completed_at ? "done" : ""}`, href: `#/learn/${l.slug}` },
        h("div", { class: "lesson-num" }, l.completed_at ? icon("check", 18) : String(i + 1).padStart(2, "0")),
        h("div", {}, h("h3", {}, l.title), h("p", {}, l.summary)),
        h("span", { class: "badge" }, `${l.minutes} min`)))));
}

async function reader(root, ctx, lessons) {
  const idx = lessons.findIndex((l) => l.slug === ctx.params.slug);
  if (idx < 0) {
    root.append(h("div", { class: "callout bad" }, icon("alert"), "Lesson not found."));
    return;
  }
  const lesson = lessons[idx];
  const md = await api.get(`/api/lessons/${lesson.slug}`);
  const { html, headings } = renderMarkdown(md, { pythonRun: true });
  let completed = Boolean(lesson.completed_at);

  const article = h("article", { class: "prose", html });
  const doneBtn = h("button", { class: "btn primary" });
  const paintDone = () => fill(doneBtn, icon(completed ? "check" : "book"), completed ? "Completed" : "Mark as complete");
  paintDone();
  doneBtn.addEventListener("click", async () => {
    try {
      if (completed) await api.del(`/api/lessons/${lesson.slug}/complete`);
      else await api.post(`/api/lessons/${lesson.slug}/complete`);
      completed = !completed;
      paintDone();
      if (completed) toast("Lesson complete! 🎉", "success");
    } catch (err) { toast(err.message, "error"); }
  });

  const prev = lessons[idx - 1], next = lessons[idx + 1];
  const toc = h("nav", { class: "toc sticky" },
    h("div", { class: "section-label" }, `Lesson ${idx + 1} of ${lessons.length}`),
    headings.filter((x) => x.level > 1).map((x) => h("a", { href: `#/learn/${lesson.slug}`, class: `h${x.level}`, onClick: (e) => {
      e.preventDefault();
      document.getElementById(x.id)?.scrollIntoView({ behavior: "smooth" });
    } }, x.text)),
    h("div", { style: { marginTop: "16px" } }, h("a", { class: "small", href: "#/learn" }, "← All lessons")));

  root.append(h("div", { class: "lesson-layout" }, toc,
    h("div", {},
      h("div", { class: "row", style: { marginBottom: "10px" } }, h("span", { class: "badge accent" }, `${lesson.minutes} min read`),
        lesson.completed_at ? h("span", { class: "badge good" }, icon("check", 12), `done ${fmt.ago(lesson.completed_at)}`) : null),
      h("section", { class: "card", style: { padding: "32px clamp(18px, 4vw, 48px)" } }, article,
        h("hr"),
        h("div", { class: "row between" },
          prev ? h("a", { class: "btn", href: `#/learn/${prev.slug}` }, "← ", prev.title) : h("span"),
          doneBtn,
          next ? h("a", { class: "btn", href: `#/learn/${next.slug}` }, next.title, " →") : h("span"))))));
  return wirePythonBlocks(article);   // the router calls this when we leave the lesson
}
