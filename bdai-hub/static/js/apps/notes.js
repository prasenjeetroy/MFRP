/**
 * apps/notes.js -- A markdown notebook (classic CRUD against /api/notes).
 *
 * Autosave pattern: edits are debounced, so we send ONE request after you
 * pause typing instead of one per keystroke.  The status label shows
 * "Saving…" / "Saved" -- small touches like this make apps feel solid.
 */

import { api } from "../core/api.js";
import { h, mount as fill, fmt, toast, debounce, confirmDialog, emptyState, segmented } from "../core/dom.js";
import { icon } from "../core/icons.js";
import { renderMarkdown } from "../core/markdown.js";

export async function mount(root) {
  let notes = [], current = null, view = "split";
  const listHost = h("div", { class: "list" });
  const editorHost = h("section", { class: "card note-editor" });
  const search = h("input", { class: "input", placeholder: "Search notes…", type: "search" });

  root.append(
    h("div", { class: "page-head" }, h("div", {}, h("h1", {}, "Notes"), h("p", { class: "sub" }, "Markdown notes with live preview. Write down what you learn — explaining it is the best test of understanding.")),
      h("div", { class: "actions" }, h("button", { class: "btn primary", onClick: create }, icon("plus"), "New note"))),
    h("div", { class: "notes-layout" },
      h("section", { class: "card", style: { padding: "12px" } }, search, h("div", { style: { height: "10px" } }), listHost),
      editorHost));

  search.addEventListener("input", debounce(load, 250));

  async function load() {
    const q = search.value.trim();
    notes = (await api.get(`/api/notes${q ? `?q=${encodeURIComponent(q)}` : ""}`)).notes;
    renderList();
    if (!current && notes.length) open(notes[0]);
    if (!notes.length && !current) fill(editorHost, emptyState("note", "No notes yet. Click “New note”."));
  }

  function renderList() {
    fill(listHost, notes.length ? notes.map((n) => h("div", {
      class: `list-item note-item ${current && current.id === n.id ? "active" : ""}`, onClick: () => open(n),
    }, h("div", { class: "grow" },
      h("h4", {}, n.pinned ? icon("pin", 13) : null, n.title),
      h("p", {}, n.body.replace(/[#*`>]/g, "").slice(0, 80) || "Empty note"),
      h("div", { class: "meta" }, fmt.ago(n.updated_at), n.tags ? ` · ${n.tags}` : ""))))
      : h("div", { class: "faint small center", style: { padding: "20px" } }, "Nothing found"));
  }

  async function create() {
    try {
      const { note } = await api.post("/api/notes", { title: "Untitled note", body: "# New note\n\nStart writing **markdown** here." });
      current = null;
      await load();
      open(note);
    } catch (err) { toast(err.message, "error"); }
  }

  function open(note) {
    current = { ...note };
    renderList();
    const status = h("span", { class: "tiny faint" }, "Saved");
    const title = h("input", { class: "title-input", value: note.title, "aria-label": "Title" });
    const tags = h("input", { class: "input", value: note.tags, placeholder: "tags, comma separated", style: { maxWidth: "260px" } });
    const body = h("textarea", { class: "textarea", "aria-label": "Note body (markdown)" });
    body.value = note.body;
    const preview = h("div", { class: "prose note-preview" });
    const pin = h("button", { class: `btn sm ${note.pinned ? "primary" : ""}`, title: "Pin to top", onClick: () => {
      current.pinned = current.pinned ? 0 : 1;
      pin.classList.toggle("primary", Boolean(current.pinned));
      save();
    } }, icon("pin"), "Pin");
    const grid = h("div", { class: "grid grid-2" });

    const paint = () => {
      preview.innerHTML = renderMarkdown(body.value).html; // markdown.js escapes all user HTML
      grid.className = view === "split" ? "grid grid-2" : "grid";
      fill(grid, view !== "preview" ? body : null, view !== "edit" ? preview : null);
    };
    const save = debounce(async () => {
      status.textContent = "Saving…";
      try {
        const { note: saved } = await api.put(`/api/notes/${current.id}`, { title: title.value.trim() || "Untitled", body: body.value, tags: tags.value, pinned: current.pinned });
        Object.assign(current, saved);
        const i = notes.findIndex((n) => n.id === saved.id);
        if (i >= 0) notes[i] = saved;
        renderList();
        status.textContent = `Saved ${new Date().toLocaleTimeString()}`;
      } catch (err) {
        status.textContent = "Not saved";
        toast(err.message, "error");
      }
    }, 600);
    [title, tags].forEach((el) => el.addEventListener("input", save));
    body.addEventListener("input", () => { paint(); save(); });

    fill(editorHost,
      h("div", { class: "row between", style: { marginBottom: "10px" } }, title),
      h("div", { class: "row between", style: { marginBottom: "12px" } },
        h("div", { class: "row" }, tags, pin, status),
        h("div", { class: "row" },
          segmented([["edit", "Edit"], ["split", "Split"], ["preview", "Preview"]], view, (v) => { view = v; paint(); }),
          h("button", { class: "btn sm danger", onClick: async () => {
            if (!(await confirmDialog("Delete note?", `“${current.title}” will be deleted permanently.`))) return;
            await api.del(`/api/notes/${current.id}`);
            current = null;
            toast("Note deleted");
            load();
          } }, icon("trash")))),
      grid);
    paint();
  }

  await load();
}
