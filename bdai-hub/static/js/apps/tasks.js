/**
 * apps/tasks.js -- A kanban board with native HTML5 drag & drop.
 *
 * Drag & drop in 4 events:  dragstart (remember what's dragged) ->
 * dragover (preventDefault = "dropping is allowed here") -> drop (update
 * state + tell the server) -> dragend (clean up styling).
 *
 * "Optimistic UI": we move the card immediately and roll back if the
 * server says no -- the app feels instant even on a slow network.
 */

import { api } from "../core/api.js";
import { h, mount as fill, toast, field } from "../core/dom.js";
import { icon } from "../core/icons.js";

const COLUMNS = [["todo", "To do", "checklist"], ["doing", "In progress", "bolt"], ["done", "Done", "check"]];
const PRIORITY = { 1: "High", 2: "Medium", 3: "Low" };

export async function mount(root) {
  let tasks = [];
  const board = h("div", { class: "kanban" });
  const title = h("input", { class: "input", placeholder: "What do you want to learn or build next?", required: true });
  const prio = h("select", { class: "select" }, Object.entries(PRIORITY).map(([v, l]) => h("option", { value: v, selected: v === "2" }, `${l} priority`)));
  const due = h("input", { class: "input", type: "date" });

  root.append(
    h("div", { class: "page-head" }, h("div", {}, h("h1", {}, "Tasks"), h("p", { class: "sub" }, "Plan your learning roadmap. Drag cards between columns."))),
    h("section", { class: "card", style: { marginBottom: "var(--gap)" } },
      h("form", { class: "grid", style: { gridTemplateColumns: "minmax(0, 3fr) minmax(0, 1fr) minmax(0, 1fr) auto", alignItems: "end" }, onSubmit: add },
        field("New task", title), field("Priority", prio), field("Due date", due),
        h("div", { class: "field" }, h("button", { class: "btn primary" }, icon("plus"), "Add")))),
    board);

  async function load() {
    tasks = (await api.get("/api/tasks")).tasks;
    render();
  }

  async function add(e) {
    e.preventDefault();
    if (!title.value.trim()) return title.focus();
    try {
      await api.post("/api/tasks", { title: title.value.trim(), priority: +prio.value, due: due.value || null });
      title.value = "";
      due.value = "";
      load();
    } catch (err) { toast(err.message, "error"); }
  }

  async function update(task, changes) {
    const before = { ...task };
    Object.assign(task, changes);
    render(); // optimistic
    try {
      await api.put(`/api/tasks/${task.id}`, changes);
      if (changes.status === "done") toast("Nice work! ✔", "success", 2000);
    } catch (err) {
      Object.assign(task, before);
      render();
      toast(err.message, "error");
    }
  }

  function render() {
    const today = new Date().toISOString().slice(0, 10);
    fill(board, COLUMNS.map(([status, label, ic]) => {
      const items = tasks.filter((t) => t.status === status);
      const col = h("section", { class: "card kanban-col", dataset: { status } },
        h("div", { class: "card-head" }, h("h3", { class: "card-title-icon" }, icon(ic), label), h("span", { class: "count" }, items.length)),
        items.map((t) => h("div", {
          class: `task-card ${t.status === "done" ? "done" : ""}`, draggable: "true",
          onDragstart: (e) => { e.dataTransfer.setData("text/plain", String(t.id)); e.currentTarget.classList.add("dragging"); },
          onDragend: (e) => e.currentTarget.classList.remove("dragging"),
        },
          h("span", { class: `prio p${t.priority}`, title: `${PRIORITY[t.priority]} priority` }),
          h("div", {}, h("div", { class: "title" }, t.title),
            h("div", { class: "meta" },
              h("span", { class: "badge" }, PRIORITY[t.priority]),
              t.due ? h("span", { class: `badge ${t.due < today && t.status !== "done" ? "bad" : ""}` }, t.due < today && t.status !== "done" ? "overdue " : "due ", t.due) : null)),
          h("div", { class: "row", style: { gap: "2px", flexWrap: "nowrap" } },
            t.status !== "done" ? h("button", { class: "btn ghost sm", title: "Mark done", onClick: () => update(t, { status: "done" }) }, icon("check")) : null,
            h("button", { class: "btn ghost sm", title: "Delete", onClick: async () => {
              tasks = tasks.filter((x) => x.id !== t.id);
              render();
              try { await api.del(`/api/tasks/${t.id}`); } catch (err) { toast(err.message, "error"); load(); }
            } }, icon("trash"))))),
        items.length ? null : h("div", { class: "faint small center", style: { padding: "24px" } }, "Drop tasks here"));
      col.addEventListener("dragover", (e) => { e.preventDefault(); col.classList.add("drop"); });
      col.addEventListener("dragleave", () => col.classList.remove("drop"));
      col.addEventListener("drop", (e) => {
        e.preventDefault();
        col.classList.remove("drop");
        const task = tasks.find((t) => String(t.id) === e.dataTransfer.getData("text/plain"));
        if (task && task.status !== status) update(task, { status });
      });
      return col;
    }));
  }

  await load();
}
