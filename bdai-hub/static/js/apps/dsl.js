/**
 * apps/dsl.js -- DSL Studio: an IDE for BDAI Script.
 *
 * The editor is the classic "transparent textarea over a highlighted <pre>"
 * trick: you type into a real <textarea> (so undo, selection, IME and
 * accessibility all just work) whose text is invisible, while a <pre> behind
 * it shows the same text with syntax colours.  We keep their scroll in sync.
 *
 * Typing (, [, { or a quote adds its closing partner, typing the closer
 * steps over it, and Enter keeps the indentation (one level more after an
 * opening bracket or `start`).  Edits go through insertText() so Ctrl+Z
 * still undoes them.
 *
 * As you type, /api/dsl/check parses the script (without running it) and a
 * third, invisible layer under the text draws wavy lines: red under syntax
 * errors (and the error from the last Run), yellow under unknown names.  The
 * list under the editor says what is wrong; clicking a row jumps to it.  The
 * browser's own spelling and grammar checks are turned off for the code.
 * The line you are typing on is left alone: its problems, and syntax errors
 * (a half-typed line is rarely valid), show once you move to another line
 * (Enter, a click, the arrow keys) or press Run.
 *
 * Scripts run on the server, which sends back the whole output at once.
 * `?` asks in the console, like a terminal: the server stops at a
 * question it has no answer for and returns {input: {prompt}}; the prompt
 * appears at the end of the output with a caret, you type the answer there
 * and press Enter, and the script runs again with every answer so far.  The
 * lines already on screen stay; only what comes after the answer plays.
 * An animation's text arrives as "text" items marked inline, which join the line before.
 * `-- delay time(ms)` and `clr_scrn` arrive as "wait" and "clear" items, and
 * play() shows the output in real time: it pauses for each wait and empties
 * the screen for each clear.  Stop, or running again, ends the playback.
 */

import { api } from "../core/api.js";
import { h, mount as fill, fmt, toast, busy, table, confirmDialog, modal, field } from "../core/dom.js";
import { icon } from "../core/icons.js";
import { highlight } from "../core/highlight.js";
import { htmlFrame } from "../core/htmlframe.js";
import { BarChart, Graph3D, LineChart, ScatterChart, legend } from "../core/charts.js";
import { renderMarkdown } from "../core/markdown.js";

const DRAFT_KEY = "dsl:draft";
const COURSE_KEY = "dsl:course";      // {open, slug, done: [slug, ...]}
const PAIRS = { "(": ")", "[": "]", "{": "}", '"': '"', "'": "'" };
const CLOSERS = ")]}";
// What `store { ... }` kept in the last run.  It lives as long as the page:
// a refresh forgets it (store -> { ... } is kept on the server instead).
let pageStore = {};

export async function mount(root) {
  const [{ examples }, { builtins }, { lessons }] = await Promise.all([api.get("/api/dsl/examples"),
    api.get("/api/dsl/builtins"), api.get("/api/dsl/course")]);
  const pending = sessionStorage.getItem("dsl:pending");
  sessionStorage.removeItem("dsl:pending");
  let source = pending || localStorage.getItem(DRAFT_KEY) || examples[0].source;
  let currentName = null;

  // ---------------------------------------------------------------- editor
  // Code, not prose: no spelling, grammar or writing suggestions from the
  // browser (Edge's Microsoft Editor, Chrome) or from Grammarly.
  const textarea = h("textarea", { spellcheck: false, autocapitalize: "off", autocomplete: "off", autocorrect: "off",
    writingsuggestions: "false", "data-gramm": "false", "data-gramm_editor": "false", "data-enable-grammarly": "false",
    "aria-label": "BDAI Script source code" });
  const pre = h("pre", { "aria-hidden": "true" });
  const lintLayer = h("pre", { class: "lint", "aria-hidden": "true" });
  const gutter = h("div", { class: "gutter" });
  const layers = h("div", { class: "layers" }, pre, lintLayer, textarea);
  const editor = h("div", { class: "editor" }, gutter, layers);
  const problemsBar = h("div", { class: "problems", "aria-live": "polite" });
  let problems = [];        // from /api/dsl/check: {severity, kind, message, line, col, length}
  let runProblem = null;    // the error from the last Run, until the code changes
  let typingLine = null;    // the line being typed on: its problems wait until you leave it

  function sync() {
    source = textarea.value;
    pre.innerHTML = highlight(source, "bdai") + "\n";
    const visible = problems.filter((p) => typingLine === null
      || (p.line !== typingLine && p.severity !== "error"));     // a syntax error waits too
    const held = problems.length - visible.length;
    const shown = runProblem ? [runProblem, ...visible] : visible;
    const marks = markRanges(source, shown);
    lintLayer.innerHTML = lintHtml(source, marks);
    const byLine = new Map();
    for (const m of marks) if (!byLine.has(m.line) || m.severity === "error") byLine.set(m.line, m);
    const n = source.split("\n").length;
    fill(gutter, Array.from({ length: n }, (_, i) => {
      const m = byLine.get(i + 1);
      return h("div", { class: m ? (m.severity === "error" ? "err" : "warn") : "", title: m ? `${m.kind}: ${m.message}` : null }, i + 1);
    }));
    showProblems(marks, held);
    textarea.style.height = "auto";
    textarea.style.height = `${Math.max(textarea.scrollHeight, layers.clientHeight)}px`;
    textarea.style.width = "auto";
    textarea.style.width = `${Math.max(textarea.scrollWidth, layers.clientWidth)}px`;
    localStorage.setItem(DRAFT_KEY, source);
  }
  textarea.value = source;
  textarea.addEventListener("input", () => { typingLine = caretLine(); edited(); sync(); });
  // Leaving the line you typed on (Enter, a click, the arrow keys, another
  // field) shows what the check found there.
  const caretLine = () => textarea.value.slice(0, textarea.selectionStart).split("\n").length;
  function maybeLeftLine() {
    if (typingLine !== null && (document.activeElement !== textarea || caretLine() !== typingLine)) {
      typingLine = null;
      sync();
    }
  }
  textarea.addEventListener("keyup", maybeLeftLine);
  textarea.addEventListener("click", maybeLeftLine);
  textarea.addEventListener("blur", maybeLeftLine);

  // The code changed: old squiggles no longer line up, so drop them and
  // check again once typing pauses.  Answers that arrive late are ignored.
  let checkTimer = null, checkSeq = 0, checking = false;
  function edited() {
    runProblem = null;
    problems = [];
    checking = true;
    clearTimeout(checkTimer);
    checkTimer = setTimeout(checkNow, 450);
  }
  async function checkNow() {
    const seq = ++checkSeq;
    try {
      const r = await api.post("/api/dsl/check", { source: textarea.value });
      if (seq !== checkSeq || textarea.value !== source) return;
      problems = r.problems || [];
    } catch { /* a failed check just leaves no squiggles */ }
    if (seq !== checkSeq) return;
    checking = false;
    sync();
  }

  function showProblems(marks, held = 0) {
    if (!marks.length) {
      fill(problemsBar, checking ? h("span", { class: "faint" }, "Checking…")
        : held ? h("span", { class: "faint" }, `✎ Line ${typingLine} is checked when you move to another line`)
        : h("span", { class: "ok" }, "✓ No problems found"));
      return;
    }
    fill(problemsBar, marks.slice(0, 8).map((m) => h("button", {
      class: `problem ${m.severity}`, title: "Go to this line",
      onClick: () => { textarea.focus(); textarea.setSelectionRange(m.start, m.end); },
    }, h("b", {}, m.severity === "error" ? "✗ " : "⚠ "), `Line ${m.line}, col ${m.col} · ${m.kind}: ${m.message}`)),
    marks.length > 8 ? h("span", { class: "faint small" }, `…and ${marks.length - 8} more`) : null);
  }
  layers.addEventListener("scroll", () => { gutter.scrollTop = layers.scrollTop; });
  // Replace text a..b with `text` and put the cursor `caret` characters into it.
  // execCommand keeps the browser's undo history; setRangeText is the fallback.
  function insertText(text, a, b, caret = text.length) {
    textarea.focus();
    textarea.setSelectionRange(a, b);
    if (!document.execCommand?.("insertText", false, text)) textarea.setRangeText(text, a, b, "end");
    textarea.setSelectionRange(a + caret, a + caret);
    edited();
    sync();
  }

  textarea.addEventListener("keydown", (e) => {
    const { selectionStart: a, selectionEnd: b, value } = textarea;
    const lineStart = value.lastIndexOf("\n", a - 1) + 1;
    const before = value.slice(lineStart, a);          // this line, up to the cursor
    const indent = before.match(/^\s*/)[0];
    const prev = value[a - 1] ?? "", next = value[a] ?? "";
    if (e.ctrlKey || e.metaKey || e.altKey) {
      if (e.key === "Enter") { e.preventDefault(); runBtn.click(); }
      return;
    }
    if (e.key === "Tab") { // insert two spaces instead of leaving the editor
      e.preventDefault();
      insertText("  ", a, b);
    } else if (e.key === "Enter") {
      // keep the indentation; one level more after ( [ { or "module name : start"
      e.preventDefault();
      const opens = "([{".includes(prev) && prev !== "";
      const extra = opens || /(^|\s)start\s*$/.test(before) ? "  " : "";
      if (opens && next === PAIRS[prev] && a === b) {        // {|}  ->  {\n  |\n}
        insertText(`\n${indent}  \n${indent}`, a, b, indent.length + 3);
      } else {
        insertText(`\n${indent}${extra}`, a, b);
      }
    } else if (CLOSERS.includes(e.key) && a === b && next === e.key) {
      e.preventDefault();                                     // step over the closer
      textarea.setSelectionRange(a + 1, a + 1);
    } else if (e.key === "}" && a === b && /^\s+$/.test(before)) {
      e.preventDefault();                                     // "}" on an empty line: dedent
      insertText(`${indent.slice(0, -2)}}`, lineStart, a);
    } else if (PAIRS[e.key]) {
      const open = e.key, close = PAIRS[e.key];
      const quote = open === close;
      if (a !== b) {                                          // wrap the selection
        e.preventDefault();
        insertText(open + value.slice(a, b) + close, a, b, b - a + 1);
        textarea.setSelectionRange(a + 1, b + 1);
        return;
      }
      if (quote && next === open) {                           // step over a closing quote
        e.preventDefault();
        textarea.setSelectionRange(a + 1, a + 1);
        return;
      }
      const str = openString(before);
      if (open === "{" && str?.template && prev !== "\\") {   // t"{|}": a fill-in closes itself (not after \)
        e.preventDefault();
        insertText("{}", a, b, 1);
        return;
      }
      const inString = str !== null;
      const inComment = !inString && before.includes("#");
      const roomAfter = next === "" || /[\s)\]},;:]/.test(next);
      // don't pair the ' in don't, but do pair the " in t"..." (a template string)
      const quoteOk = !quote || !/[\w"'\\]/.test(prev) || /(^|\W)[tfrb]$/.test(before);
      if (inString || inComment || !roomAfter || !quoteOk) return;  // type it normally
      e.preventDefault();
      insertText(open + close, a, b, 1);
    } else if (e.key === "Backspace" && a === b && prev && PAIRS[prev] === next) {
      e.preventDefault();                                     // delete an empty pair: (|)
      insertText("", a - 1, a + 1, 0);
    }
  });

  // ---------------------------------------------------------------- console
  const consoleBody = h("div", { class: "console-body" });
  const consoleMeta = h("div", { class: "console-meta" }, "Ctrl+Enter to run");
  localStorage.removeItem("dsl:stdin");   // the old Input box's answers
  // Clicking the console puts the caret in the question it is asking, if any
  // (unless you were selecting text to copy).
  consoleBody.addEventListener("click", () => {
    const field = consoleBody.querySelector(".console-input:not(:disabled)");
    if (field && !String(getSelection())) field.focus({ preventScroll: true });
  });
  const tabsHost = h("div", { class: "tabs" });
  let mode = "output";

  let playback = 0;   // the output being played back; bumping it ends that playback
  const runBtn = h("button", { class: "btn primary", onClick: () => busy(runBtn, run) }, icon("play"), "Run");
  const stopBtn = h("button", { class: "btn", hidden: true, title: "Stop the waits and the rest of the output",
    onClick: () => { stopPlayback(); fill(consoleMeta, h("span", {}, "■ stopped")); } }, icon("x"), "Stop");
  const inspectBtn = h("button", { class: "btn", onClick: () => busy(inspectBtn, inspect), title: "Show tokens & syntax tree" }, icon("layers"), "Inspect");
  const saveBtn = h("button", { class: "btn", onClick: save }, icon("save"), "Save");
  const copyText = async (text, what) => {
    try { await navigator.clipboard.writeText(text); toast(`Copied the ${what}`, "success"); }
    catch { toast(`Couldn't copy the ${what}`, "error"); }
  };
  const copyCodeBtn = h("button", { class: "btn", title: "Copy the code in the editor",
    onClick: () => copyText(textarea.value, "code") }, icon("copy"), "Copy");
  const copyOutputBtn = h("button", { class: "btn ghost sm", title: "Copy what the console shows",
    onClick: () => copyText(consoleBody.innerText.trim(), "console output") }, icon("copy"), "Copy output");
  const exampleSel = h("select", { class: "select", style: { width: "auto" }, onChange: () => {
    const ex = examples.find((x) => x.id === exampleSel.value);
    if (ex) {
      textarea.value = ex.source;
      edited();
      currentName = null;
      sync();
      run();
    }
    exampleSel.value = "";
  } }, h("option", { value: "" }, "Load example…"), examples.map((ex) => h("option", { value: ex.id }, ex.title)));

  const scriptsHost = h("div", { class: "list" });

  // ---------------------------------------------------------------- course
  // The BDAI Course: lessons from /api/dsl/course, read beside the editor.
  // "Try it" under a code sample puts it in the editor and runs it here.
  let course = { open: false, slug: null, done: [] };
  try { course = { ...course, ...JSON.parse(localStorage.getItem(COURSE_KEY) || "{}") }; } catch { /* a fresh start */ }
  const saveCourse = () => localStorage.setItem(COURSE_KEY, JSON.stringify(course));
  const courseBody = h("div", { class: "course-body" });
  const courseHead = h("div", { class: "card-head course-head" });
  const courseFoot = h("div", { class: "course-foot" });
  const coursePanel = h("section", { class: "card flush course-panel" }, courseHead, courseBody, courseFoot);
  const courseBtn = h("button", { class: "btn", onClick: () => showCourse(!course.open) });
  courseBody.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-run]");
    if (!btn) return;
    e.stopPropagation();                // stay here: don't go to the studio from a lesson
    textarea.value = decodeURIComponent(btn.dataset.run);
    edited();
    currentName = null;
    sync();
    run();
    if (window.innerWidth <= 1200) editor.scrollIntoView({ behavior: "smooth", block: "start" });
  });

  function showCourse(open) {
    course.open = open;
    saveCourse();
    studio.classList.toggle("course-open", open);
    coursePanel.hidden = !open;
    side.hidden = open;
    fill(courseBtn, icon("book"), open ? "Close the course" : "BDAI Course");
    if (open) paintCourse();
  }

  function paintCourse() {
    const lesson = lessons.find((l) => l.slug === course.slug);
    const done = lessons.filter((l) => course.done.includes(l.slug)).length;
    const progress = h("div", { class: "course-progress", title: `${done} of ${lessons.length} lessons complete` },
      h("div", { class: "progress" }, h("div", { style: { width: `${(done / lessons.length) * 100}%` } })),
      h("span", { class: "faint small" }, `${done}/${lessons.length}`));
    courseBody.scrollTop = 0;
    if (!lesson) {                                       // the contents
      const minutes = lessons.reduce((a, l) => a + l.minutes, 0);
      fill(courseHead, h("h3", {}, "BDAI Course"), progress);
      fill(courseBody, h("div", { class: "course-intro" },
        h("p", {}, "An overview of BDAI Script, from your first print to calculus, 3D graphs and machine learning. Read a lesson here and press ", h("b", {}, "▶ Try it"), " under any code to run it in the editor."),
        h("p", { class: "faint small" }, `${lessons.length} lessons · about ${Math.round(minutes / 6) / 10} hours`)),
      h("div", { class: "course-list" }, lessons.map((l) => h("button", {
        class: `course-item ${course.done.includes(l.slug) ? "done" : ""}`, onClick: () => openLesson(l.slug) },
      h("span", { class: "course-num" }, course.done.includes(l.slug) ? icon("check", 16) : String(l.number).padStart(2, "0")),
      h("span", {}, h("b", {}, l.title), h("span", { class: "faint small" }, l.summary)),
      h("span", { class: "badge" }, `${l.minutes} min`)))));
      const next = lessons.find((l) => !course.done.includes(l.slug));
      fill(courseFoot, next ? h("button", { class: "btn primary", onClick: () => openLesson(next.slug) },
        course.done.length ? `Continue: ${next.title}` : "Start the course", icon("arrowRight")) : h("span", { class: "ok small" }, "✓ Course complete"));
      return;
    }
    const idx = lessons.indexOf(lesson);
    const isDone = course.done.includes(lesson.slug);
    fill(courseHead,
      h("button", { class: "btn sm ghost", title: "All lessons", onClick: () => openLesson(null) }, icon("arrowLeft"), "Contents"),
      h("span", { class: "faint small" }, `Lesson ${lesson.number} of ${lessons.length} · ${lesson.minutes} min`), progress);
    fill(courseBody, h("article", { class: "prose", html: renderMarkdown(lesson.markdown, { runLabel: "▶ Try it" }).html }));
    const prev = lessons[idx - 1], next = lessons[idx + 1];
    fill(courseFoot,
      h("button", { class: "btn sm", disabled: !prev, onClick: () => openLesson(prev.slug) }, icon("arrowLeft"), "Previous"),
      h("button", { class: `btn sm ${isDone ? "" : "primary"}`, onClick: () => {
        course.done = isDone ? course.done.filter((s) => s !== lesson.slug) : [...course.done, lesson.slug];
        saveCourse();
        if (!isDone && next) { toast(`Lesson ${lesson.number} complete!`, "success"); openLesson(next.slug); }
        else paintCourse();
      } }, icon(isDone ? "check" : "book"), isDone ? "Completed" : (next ? "Complete & next" : "Complete")),
      h("button", { class: "btn sm", disabled: !next, onClick: () => openLesson(next.slug) }, "Next", icon("arrowRight")));
  }

  function openLesson(slug) {
    course.slug = slug;
    saveCourse();
    paintCourse();
  }

  const side = h("div", { class: "side" },
        h("section", { class: "card" }, h("div", { class: "card-head" }, h("h3", {}, "My scripts")),
          h("div", { class: "file-bar" },
            h("button", { class: "btn sm", title: "Add the code in the editor as a new script", onClick: addScript },
              icon("plus"), "Add"),
            h("button", { class: "btn sm", title: "Start a new, empty file (clears the editor and the console)",
              onClick: newFile }, icon("filePlus"), "New file")),
          scriptsHost),
        h("section", { class: "card" }, h("div", { class: "card-head" }, h("h3", {}, "Built-ins"), h("span", { class: "hint" }, builtins.length)),
          builtinPanel(builtins)),
        h("section", { class: "card small muted" }, h("div", { class: "card-head" }, h("h3", {}, "Cheat sheet")),
          h("pre", { class: "code", style: { fontSize: "0.72rem" }, html: highlight(CHEAT, "bdai") })));
  const studio = h("div", { class: "studio" }, side, coursePanel,
      h("section", { class: "card flush editor-wrap" },
        h("div", { class: "editor-toolbar" }, runBtn, stopBtn, inspectBtn, saveBtn, copyCodeBtn, h("div", { class: "grow" }), exampleSel),
        editor, problemsBar),
      h("section", { class: "card flush console" },
        h("div", { class: "row", style: { padding: "0 12px", justifyContent: "space-between" } }, tabsHost, copyOutputBtn),
        consoleBody, consoleMeta));

  root.append(
    h("div", { class: "page-head" }, h("div", {}, h("h1", {}, "DSL Studio"),
      h("p", { class: "sub" }, "BDAI Script is a tiny language made for data pipelines. Your code is tokenised, parsed into a tree and interpreted by Python in a sandbox (step, time and recursion limits).")),
      courseBtn),
    studio);
  showCourse(course.open);

  function setTabs() {
    fill(tabsHost, [["output", "Output"], ["tokens", "Tokens"], ["ast", "Syntax tree"]].map(([id, label]) =>
      h("button", { class: mode === id ? "active" : "", onClick: () => { mode = id; setTabs(); if (id === "output") run(); else inspect(); } }, label)));
  }

  // ---------------------------------------------------------------- actions
  // The answers typed in the console during this run, and the output that was
  // on screen when the script asked for the next one.
  let answers = [];
  let onScreen = null;
  let seed = null;       // a new run, new random numbers; a replay after an answer keeps them

  async function run(answer) {
    const more = typeof answer === "string";   // an answer typed in the console: the same run goes on
    if (more) answers.push(answer);
    else { answers = []; onScreen = null; seed = null; }
    if (typingLine !== null) { typingLine = null; sync(); }   // Run shows every problem
    mode = "output";
    setTabs();
    const id = stopPlayback();
    try {
      const body = { source, answers, store: pageStore };
      if (seed !== null) body.seed = seed;
      const r = await api.post("/api/dsl/run", body);
      if (r.store) pageStore = r.store.page;    // kept even if this output is no longer wanted
      if (id !== playback) return;
      if (typeof r.seed === "number") seed = r.seed;
      runProblem = r.error ? { severity: "error", length: 0, ...r.error } : null;
      sync();
      play(r, id, more ? onScreen : null);    // not awaited: Run stays usable while the output plays
    } catch (err) {
      if (id === playback) fill(consoleBody, h("div", { class: "console-line err" }, err.message));
    }
  }

  function stopPlayback() {
    stopBtn.hidden = true;
    for (const field of consoleBody.querySelectorAll(".console-input")) field.disabled = true;
    return ++playback;
  }

  // Did this run print the same as the one before, up to where it asked?
  // It does unless the script reads clock() or the code was edited meanwhile.
  function sameStart(before, output) {
    if (!before || output.length <= before.length) return false;
    return before.every((item, i) => JSON.stringify(item) === JSON.stringify(output[i]));
  }

  async function play(r, id, before) {
    let start = 0;
    if (sameStart(before, r.output)) {
      start = before.length;                     // that part is on screen already
      consoleBody.querySelector(".console-line.ask")?.remove();
    } else fill(consoleBody);
    stopBtn.hidden = !r.output.slice(start).some((item) => item.type === "wait");
    for (const item of r.output.slice(start)) {
      if (item.type === "clear") fill(consoleBody);
      else if (item.type === "wait") {
        if (!(await countdown(item.ms, id))) return;
      } else if (item.inline && consoleBody.lastElementChild?.dataset.open) {
        consoleBody.lastElementChild.append(item.text);   // an animation: same line
        consoleBody.scrollTop = consoleBody.scrollHeight;
      } else {
        const node = renderItem(item);
        if (item.inline) node.dataset.open = "1";
        consoleBody.append(node);
        consoleBody.scrollTop = consoleBody.scrollHeight;
      }
    }
    stopBtn.hidden = true;
    if (r.input) return askInConsole(r, id);
    if (r.error) consoleBody.append(h("div", { class: "console-line err" }, r.error.pretty));
    if (!r.error && !r.output.some((item) => item.type !== "wait" && item.type !== "clear")) {
      consoleBody.append(h("div", { class: "faint small" }, "(no output — use print(...))"));
    }
    const waited = r.output.reduce((total, item) => total + (item.type === "wait" ? item.ms : 0), 0);
    fill(consoleMeta, h("span", {}, r.terminated ? `■ stopped by -> terminate (line ${r.terminated.line})` : r.ok ? "✓ finished" : "✗ error"), h("span", {}, `${r.steps.toLocaleString()} steps`), h("span", {}, `${r.ms} ms`),
      waited ? h("span", {}, `⏳ ${fmtSeconds(waited)} of waits`) : null,
      r.result && r.ok ? h("span", { class: "mono" }, `→ ${r.result.slice(0, 60)}`) : null);
  }

  // The script asked a question: show the prompt with a caret after it, as a
  // terminal does.  Enter sends the answer and the script runs on.
  function askInConsole(r, id) {
    const field = h("input", { class: "console-input", type: "text", spellcheck: false, autocomplete: "off",
      autocapitalize: "off", autocorrect: "off", enterkeyhint: "send", "data-gramm": "false",
      "aria-label": r.input.prompt.trim() || "Your answer" });
    field.addEventListener("keydown", (e) => {
      if (e.key !== "Enter" || e.isComposing || id !== playback) return;
      e.preventDefault();
      field.disabled = true;
      onScreen = r.output;
      run(field.value);
    });
    const line = h("div", { class: "console-line ask" }, h("span", {}, r.input.prompt), field);
    consoleBody.append(line);
    consoleBody.scrollTop = consoleBody.scrollHeight;
    field.focus({ preventScroll: true });
    stopBtn.hidden = false;
    fill(consoleMeta, h("span", { class: "asking" }, "⌨ waiting for your answer: type it in the console and press Enter"),
      answers.length ? h("span", {}, `${answers.length} answered`) : null);
  }

  // Wait `ms`, showing a countdown.  Resolves false if the playback was stopped.
  function countdown(ms, id) {
    const end = performance.now() + ms;
    return new Promise((resolve) => {
      const tick = () => {
        if (id !== playback) return resolve(false);
        const left = end - performance.now();
        if (left <= 0) return resolve(true);
        fill(consoleMeta, h("span", {}, `⏳ waiting ${fmtSeconds(left)}…`));
        setTimeout(tick, Math.min(100, left));
      };
      tick();
    });
  }

  async function inspect() {
    if (mode === "output") mode = "tokens";
    stopPlayback();
    setTabs();
    const r = await api.post("/api/dsl/inspect", { source });
    if (!r.ok) return fill(consoleBody, h("div", { class: "console-line err" }, r.error.pretty));
    if (mode === "tokens") {
      fill(consoleBody, h("p", { class: "small muted" }, `The lexer turned your ${source.length} characters into ${r.tokens.length} tokens:`),
        h("div", { class: "tokens" }, r.tokens.map((t) => h("span", { class: "token-chip", title: `line ${t.line}, col ${t.col}` },
          h("small", {}, t.type), t.type === "NEWLINE" ? "⏎" : t.type === "EOF" ? "∎" : JSON.stringify(t.value)))));
    } else {
      fill(consoleBody, h("p", { class: "small muted" }, "The parser built this Abstract Syntax Tree. The interpreter walks it top to bottom:"),
        h("pre", { class: "code", style: { fontSize: "0.75rem" } }, r.ast));
    }
  }

  const askName = (title, button, value = "") => modal((close) => {
    const input = h("input", { class: "input", value, placeholder: "my_pipeline" });
    setTimeout(() => input.select());
    return h("form", { onSubmit: (e) => { e.preventDefault(); close(input.value.trim()); } },
      h("h2", {}, title), field("Name", input),
      h("div", { class: "actions" }, h("button", { type: "button", class: "btn ghost", onClick: () => close(null) }, "Cancel"),
        h("button", { class: "btn primary" }, button)));
  });

  function newFile() {                      // a fresh, empty file: no code, nothing in the console
    stopPlayback();
    textarea.value = "";
    edited();
    currentName = null;
    sync();
    fill(consoleBody);
    fill(consoleMeta, "Ctrl+Enter to run");
    loadScripts();
    textarea.focus();
  }

  async function addScript() {               // the editor's code, as a new script
    const name = await askName("Add as a new script", "Add");
    if (!name) return;
    const { scripts } = await api.get("/api/dsl/scripts");
    if (scripts.some((sc) => sc.name === name)) return toast(`You already have a script called “${name}”`, "error");
    try {
      await api.post("/api/dsl/scripts", { name, source });
      currentName = name;
      toast(`Added “${name}”`, "success");
      loadScripts();
    } catch (err) { toast(err.message, "error"); }
  }

  function openScript(sc) {
    textarea.value = sc.source;
    edited();
    currentName = sc.name;
    sync();
    loadScripts();
  }

  async function renameScript(sc) {
    const name = await askName("Rename script", "Rename", sc.name);
    if (!name || name === sc.name) return;
    try {
      await api.put(`/api/dsl/scripts/${sc.id}`, { name });
      if (currentName === sc.name) currentName = name;
      toast(`Renamed to “${name}”`, "success");
      loadScripts();
    } catch (err) { toast(err.message, "error"); }
  }

  async function save() {
    const name = await askName("Save script", "Save", currentName || "");
    if (!name) return;
    try {
      await api.post("/api/dsl/scripts", { name, source });
      currentName = name;
      toast(`Saved “${name}”`, "success");
      loadScripts();
    } catch (err) { toast(err.message, "error"); }
  }

  async function loadScripts() {
    const { scripts } = await api.get("/api/dsl/scripts");
    fill(scriptsHost, scripts.length ? scripts.map((sc) => h("div", { class: `list-item ${sc.name === currentName ? "active" : ""}`,
      onClick: () => openScript(sc) },
      h("div", { class: "grow file-name" }, h("div", { class: "small" }, sc.name), h("div", { class: "meta" }, fmt.ago(sc.updated_at))),
      h("button", { class: "btn ghost sm file-act", title: "Edit: open it in the editor", onClick: (e) => { e.stopPropagation(); openScript(sc); } }, icon("edit", 14)),
      h("button", { class: "btn ghost sm file-act", title: "Rename", onClick: (e) => { e.stopPropagation(); renameScript(sc); } }, icon("note", 14)),
      h("button", { class: "btn ghost sm file-act", title: "Delete", onClick: async (e) => {
        e.stopPropagation();
        if (await confirmDialog("Delete script?", `“${sc.name}” will be removed.`)) { await api.del(`/api/dsl/scripts/${sc.id}`); loadScripts(); }
      } }, icon("trash", 14))))
      : h("div", { class: "faint small" }, "Saved scripts appear here."));
  }

  setTabs();
  sync();
  edited();     // check the script that is already in the editor
  loadScripts();
  run();
  return () => { playback += 1; };   // leaving the page ends any playback
}

// The quote character of a string still open at the end of `line`, or null.
function openQuote(line) {
  return openString(line)?.quote ?? null;
}

// The string still open at the end of `line`: {quote, template} (template: a
// t"..." string, whose {fill-ins} close themselves), or null.
function openString(line) {
  let open = null;
  for (let i = 0; i < line.length; i++) {
    const ch = line[i];
    if (open) {
      if (ch === "\\") i++;
      else if (ch === open.quote) open = null;
    } else if (ch === "#") {
      return null;
    } else if (ch === '"' || ch === "'") {
      open = { quote: ch, template: line[i - 1] === "t" && !/\w/.test(line[i - 2] || "") };
    }
  }
  return open;
}

// ------------------------------------------------------------------ squiggles
// Turn problems (1-based line/col) into character ranges of the source.  A
// problem with no length covers the word or symbol at its column, or the last
// character before it when it points past the end of a line ("missing ')'").
function markRanges(src, list) {
  const starts = [0];
  for (let i = 0; i < src.length; i++) if (src[i] === "\n") starts.push(i + 1);
  const marks = [];
  for (const p of list) {
    if (!p || !p.line) continue;
    const lineIdx = Math.min(p.line, starts.length) - 1;
    const lineEnd = lineIdx + 1 < starts.length ? starts[lineIdx + 1] - 1 : src.length;
    let start = Math.min(starts[lineIdx] + Math.max(p.col, 1) - 1, lineEnd);
    let length = p.length || (src.slice(start).match(/^(?:[A-Za-z_]\w*|\d[\w.]*|[^\s])/)?.[0].length ?? 0);
    if (!length || start >= lineEnd) {
      let j = Math.min(start, src.length) - 1;
      while (j >= 0 && /\s/.test(src[j])) j--;
      if (j < 0) continue;
      start = j;
      length = 1;
    }
    const line = src.slice(0, start).split("\n").length;
    marks.push({ ...p, line, start, end: start + length });
  }
  marks.sort((x, y) => x.start - y.start || (x.severity === "error" ? -1 : 1));
  return marks.filter((m, i) => i === 0 || m.start >= marks[i - 1].end);   // no overlaps
}

function escapeHtml(text) {
  return text.replace(/[&<>]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" })[c]);
}

// The same text as the editor, invisible, with the marked ranges underlined.
function lintHtml(src, marks) {
  let out = "", at = 0;
  for (const m of marks) {
    out += escapeHtml(src.slice(at, m.start));
    out += `<span class="squiggle ${m.severity === "error" ? "err" : "warn"}">${escapeHtml(src.slice(m.start, m.end))}</span>`;
    at = m.end;
  }
  return out + escapeHtml(src.slice(at)) + "\n";
}

function fmtSeconds(ms) {
  return `${(ms / 1000).toFixed(ms < 10_000 ? 1 : 0)} s`;
}

// ------------------------------------------------------------------ output items
// warn() lines are yellow; err(true, ...) lines are red (and the script goes on).
const TEXT_LEVEL = { warn: "warn", error: "stderr" };

function renderItem(item) {
  if (item.type === "text" && item.answer !== undefined) {   // a prompt and the answer typed after it
    const prompt = item.text.slice(0, item.text.length - item.answer.length);
    return h("div", { class: "console-line" }, prompt, h("span", { class: "typed" }, item.answer));
  }
  if (item.type === "text") return h("div", { class: `console-line ${TEXT_LEVEL[item.level] || ""}` }, item.text);
  if (item.type === "html") return htmlFrame(item.html, { height: item.height });
  if (item.type === "math") {          // inline ...: MathML made (and escaped) by the server
    return h("div", { class: "console-line math-line", title: item.text },
      item.parts.map((p) => (p.lines        // algebra.steps: a line per step; the words wrap
        ? h("div", { class: "math-steps" }, p.lines.map((line, i) => h("div",
            { class: i === p.sol_line ? "math-step math-sol-step" : "math-step" },   // algebra.steps in inline: the answer boxed
            line.map((q) => (q.mathml ? h("span", { class: "math-piece", html: q.mathml }) : q.text)))))
        : p.mathml ? h("span", { class: p.boxed ? "math math-sol" : "math", html: p.mathml })   // inline sol: boxed
        : h("span", {}, p.text))));
  }
  if (item.type === "code") return h("pre", { class: "code", style: { fontSize: "0.75rem" } }, item.text);
  if (item.type === "table") return h("div", {}, item.title ? h("div", { class: "chart-title" }, item.title) : null, table(item.columns, item.rows));
  if (item.type === "chart") {
    const spec = item.spec;
    const el = h("div");
    const wrap = h("div", {}, spec.title ? h("div", { class: "chart-title" }, spec.title) : null, el);
    requestAnimationFrame(() => {
      if (spec.kind === "line") new LineChart(el, { series: spec.series, height: 200 });
      else if (spec.kind === "plot") {          // plot(f, from, to): a graph with real x values
        const [yMin, yMax] = spec.y_range || [null, null];
        new LineChart(el, { series: spec.series, x: spec.x, breaks: spec.breaks, yMin, yMax, zeroLines: true,
          xLabel: spec.x_label, yLabel: spec.y_label, height: 260 });
        const names = Object.keys(spec.series);
        if (names.length > 1) wrap.append(legend(names, { shapes: false }));
      }
      else if (["surface", "points3d", "line3d", "field3d"].includes(spec.kind)) {   // plot3d(...)
        el.style.maxWidth = "560px";
        new Graph3D(el, { x: spec.x, y: spec.y, z: spec.z, points: spec.points, curves: spec.curves, t: spec.t,
          field: spec.kind === "field3d" ? { arrows: spec.arrows, ranges: spec.ranges, normalize: spec.normalize } : null,
          zRange: spec.z_range, labels: { x: spec.x_label, y: spec.y_label, z: spec.z_label } });
        const names = spec.curves ? Object.keys(spec.curves) : [];
        if (names.length > 1) wrap.append(legend(names, { shapes: false }));
      }
      else if (spec.kind === "bar") new BarChart(el, { labels: spec.labels, values: spec.values, height: 210 });
      else if (spec.kind === "scatter") {
        el.style.maxWidth = "420px";
        new ScatterChart(el, { points: spec.points.map((p, i) => [p[0], p[1], spec.groups[i] ?? 0]), groupNames: spec.group_names, xLabel: spec.x_label, yLabel: spec.y_label });
        const groups = spec.group_names || [...new Set(spec.groups)].sort((a, b) => a - b).map((g) => `group ${g}`);
        if (groups.length > 1) wrap.append(legend(groups));
      }
    });
    return wrap;
  }
  return h("div", { class: "console-line" }, JSON.stringify(item));
}

function builtinPanel(builtins) {
  const search = h("input", { class: "input", placeholder: "Search functions…", style: { marginBottom: "8px" } });
  const list = h("div", { class: "builtin-list" });
  const render = () => {
    const q = search.value.toLowerCase();
    fill(list, builtins.filter((b) => !q || b.name.includes(q) || b.doc.toLowerCase().includes(q)).map((b) =>
      h("details", {}, h("summary", {}, b.name, " ", h("span", { class: "faint" }, b.category)), h("p", {}, b.doc))));
  };
  search.addEventListener("input", render);
  render();
  return h("div", {}, search, list);
}

const CHEAT = `x = 10              # variable
x += 1              # update
const LIMIT = 3     # can't be changed
let y = 1           # only in this { block }
print(t"x is {x}, half {x / 2:.1f}")
age = ? "Age: " input_type = int
n = ? "Name: " *{{if Error(len(n) < 2) print("Too short")}}*
                    # a check on a question asks again
a = ? "Age: " input_type = int *{{if ValueError print("Number!")
    elif Error(a < 0) print("No") -> terminate}}*
                    # -> terminate: stop the script instead
define add(a, b) {      # function
  return a + b
}
define hi(name) {   # a function
  return t"Hi, {name}"
}
define add(a = 1, b = 1) { return a + b }
add(b = 5)          # default values; arguments by name
define total(xs: list *{{if ValueError print("A list!")}}*) { }
                    # a type (and checks) for a parameter
define f(p: list *{{if ValueError and p != "Hi" print("No")}}*) { }
                    # and ...: "Hi" is let through
sq = n ==> n * n    # short function
hi = n ==> print("Hi") | return n + 1   # | joins statements; then return gives the value
v = returned hi(2)  # 3: what it gives back, with nothing printed
g = s ==> print("Hi") || print("there") if s else print("empty")   # || groups for the if
op = (a, b) ==> a + b
big = "yes" if x > 5 else "no"
print(1 / x) *{{if ZeroDivisionError print(err)}}*
r = 1 / x *{{if Error print("oops")}}*
r = 1 / x *{ZeroDivisionError --> 0, Error --> -1}*   # short form
print(1/"a", 1/x) and*{TypeError --> 1, ZeroDivisionError --> 2}*  # every error (or*{ }*: the first)
define half(n { if FunctionReturnError 0 }) --> int { return n / 2 }  # half(3) is 0
if x > 5 { } elif x { } else { }
for i in range(3) { print(i) }
for k, v in d.items() { print(k, v) }
try { x = 1 / 0 } except ZeroDivisionError { print(err) }
try { } except ValueError as e { } finally { }
warn("Careful")     # yellow, carries on
err("Bad input")    # red, stops (try/except can catch it)
err(true, "Odd")    # red, but carries on
num(n"pi")          # 3.14159...; also n"e", n"tau"
num(n{name})        # the number name in a variable, e.g. a parameter
/# a long comment, over lines
   or inside one #/
s = '''a long string
over two lines'''
while x > 0 { x -= 1 }
loopbl(3) { print("hi") }   # 3 times; loopbl(3) ==> a | b on one line
loopbl(3) ==> print(blcntr) # blcntr counts the times: 1, 2, 3
d = {k: 5}          # dict: d.k, d.keys()
l = [1, 2, 3]       # list: l[0], l[-1], l[1:3]
l.send(4)           # add at the end
.insert(0, 25)      # same list: 25 at index 0
---                 # ends the "." chain
s = {1, 2, 3}       # set: + ! - <= <
[n * n for n in l if n > 1]
m(2 * 2) = row1: [1, 2] row2: [3, 4]
m @ m               # matrix product; m.T, m.det()
l |> map(sq)        # pipe = map(l, sq)
-- delay time(2000)  # wait 2 s
-- after time(5000) clr_scrn
-- after time(10) print("Hi"), after time(500) clr_scrn, loop() while times <= 3  # plays alongside
-- animate "." after time(300), "." after time(300), clr_scrn, loop() while times <= 5
-- animate "...".char() after time(300)          # one by one
-- animate "...".char() after time(300), clr_scrn, delay time(300), loop() while times <= 5
-- animate {                                     # each line: steps, with commas
  print("Hi"), delay time(2000)
  @loop() while times <= 3                       # the whole block again
}
dots = animate "...".char() after time(300)     # kept: dots.run() starts it
dots.wait()                                      # wait till it ends (starts it if needed)
-- animate "abc".char() after time([100, 500, 900])  # a wait each
load = n ==> animate { "." after time(100), loop() while times <= n }   # load(5) plays it
show = (n) ==> {    # a block after ==> (a new line after {)
  clr_scrn
  print(n)
}
interface Point {       # like a class
  x = 0
  @cstr(x) { self.x = x }      # @cstr is the constructor, __cstr__
  @show() { print(self.x) }    # methods use @ in an interface
}
interface Dog --> @cstr(n) ==> self.n = n; @bark() ==> print(t"{self.n}: woof")
interface Puppy(Dog) --> @bark() ==> print("yip") | super.bark()   # extends Dog
                    # one-line interface: @ is a method
interface Size { width = 1; height = 1 }   # no @cstr: Size(3, 4) or Size(height = 5) fills the fields
err_name BothNeg(a, b) { *{{if Error((a and b) < 0) print("Both negative")}}* }
(a and b) < 0       # both below 0; (a or b) < 0: either one
0 <= x <= 10        # chained, as in Python: 0 <= x and x <= 10
3 == "3"            # true: loose, as in JavaScript; 3 === "3" is false (strict)
d.indent(2)         # the dict one entry a line (still a dict); j.indent(2) for JSON
BothNeg(x, -2)      # runs the stored check: true if it fired
y = ? "N: " input_type = num *{{if BothNeg(y, x)}}*
z = 3 + 4i          # complex: i * i = -1; abs(z) is 5, conj(z), z.real
h = 3 + 4j          # hyperbolic: j * j = +1
d = 3 + 1@e         # dual: @e * @e = 0 (@e is epsilon)
sqrt(-4)            # 2i; also exp, log, sin, cos... of any of them
root(27, 3)         # 3: any root, root(x, n); root(-8, 3) is -2
inline sqrt(b ** 2 - 4 * a * c) / (2 * a)  # real maths: √ with a bar, a stacked fraction
inline x ** 2 + 1 = 0     # an equation;  inline sqrt(2) * pi =  works it out
inline 1 / 3 = \\\\         # \\\\ after a bare = is optional: "nothing more comes"
hello = self_str         # the name as a string: "hello"
store { runs = 0 }       # kept between runs (store -> { } keeps it for good)
runs += 1                # 1, then 2, 3, ... ; remove or reset() forgets it
once Intro ==> print("Hi")   # first run only (once Intro -> { } : only ever); remove Intro
print(stored())          # {runs: "page", Intro: "page"}: what is stored, and where
x = inline_var; r = 3 * x # a maths symbol: r is the formula 3x
c = inline_const          # a constant: algebra.solve("3x + c = 6") is ["-c/3 + 2"]
inline @{r in terms(x)} + 1 = 0   # @{...}: a value; "in terms(x)" multiplies out
inline [x + 2 * x]        # [ ]: simplified, 3x;  inline [@{eq}] for a variable's value
inline @{eq}              # like terms collected, y stays y;  inline _ @{eq}: as built
inline sol x = 4          # the answer in a solution box
inline @{algebra.steps("x + 2 = 4")}  # the working, its last line boxed (no sol needed)
inline @{trig.solve("2sin(x) = 1")}   # x = π/6, 5π/6 boxed (algebra/calc.solve too)
price.2f                  # 3.10: 2 decimals (.0f to .6f; .0f looks whole, stays a float)
inline "=>", @{algebra.steps("x + 2 = 4")}  # the working, typeset
plot((x) ==> x ** 2, -3, 3)     # the graph of a function
plot({sin: sin, cos: cos}, 0, 2 * pi, {title: "Waves"})
plot3d((x, y) ==> sin(x) * cos(y), -3, 3)   # 3D: drag to turn
plot3d((t) ==> [cos(t), sin(t), t / 5], 0, 6 * pi)  # a 3D line (a helix)
plot3d([[0, 0, 0], [1, 2, 3]])              # points in 3D; {line: true} joins them
plot3d((x, y, z) ==> [-y, x, 0], -2, 2)     # a vector field: an arrow at each point
f = (x) ==> piecewise { x < 0: -x, x < 2: x ** 2, else: 4 }
derivative((x) ==> x ** 2, 3)   # 6, exactly; derivative(f, x, 2): the 2nd
integral((x) ==> x ** 2, 0, 3)  # 9; ends can be inf: integral(f, 0, inf)
limit((x) ==> sin(x) / x, 0)    # 1; limit(f, 0, "right"), limit(f, inf)
solve((x) ==> x ** 2 - 2, 1)    # 1.414214 (from a guess); solve(cos, 0, 3)
gradient((x, y) ==> x * x * y, [3, 2])  # [12, 9]
sigma((k) ==> k ** 2, 1, 4)     # 30 (Σ); product((k) ==> k, 1, 5) is 120
asin acos atan atan2 sinh cosh asinh acosh atanh sec csc cot log2 log(x, b)
factorial gcd lcm comb perm is_prime primes factors divisors gamma erf
hypot degrees radians sign clamp linspace variance mode poly_roots
algebra.solve("3x**2 + 4x - 3 = 0")   # equations as text: 3x and 2(x+1) multiply
algebra.solve(["x + y = 3", "x - y = 1"])  # {x: 2, y: 1}
trig.solve("2sin(x) = 1")   # [π/6, 5π/6] in one turn;  calc.solve("exp(x) = 5")
y = calc.solve("y' = y", 0, 1)   # a differential equation: y(1) is 2.718282
eq = eqtn x + 1 + y = 0   # an equation value: as many = as you like
algebra.solve(eq, "x")    # ["-y - 1"]
print(algebra.steps("3x = 2"))  # the working, as text: x = 2/3
algebra.expand("(x + 1)**2"); algebra.factor("x**2 - 5x + 6")
html("<button onclick='this.textContent++'>0</button>")  # a live web page
r = requests.get(url, {params: {q: "cats"}})
r.status_code; r.json(); r.text   # also post/put/delete
module tools : start
  define twice(n) { return n * 2 }
end
tools.run()         # runs it; then tools.twice(4), use tools
from tools --> twice, self   # twice(4) without tools.; self keeps tools.other()
d = {"a": 1, c: 2, f = define() {}, (1,): "t",}   # commas needed; the last is optional
s = {price: 2, n: 3, total: this.price * this.n}  # this: the dict itself
random(1, 6)        # 1 to 6;  random(0, 2, "float", 2);  rdignum(10): ten digits
codes = rdignum(6) * 100            # 100 codes, all different;  (random(1, 6)) * 10 multiplies
rletter(); ritem(xs) * 3            # a random letter; 3 different items of xs
(rletter() * 20).join("-", 5)       # like "KQZAW-MBTRE-XJOLC-YPDHN"; .join("-"): between each
lcode("A"); lcode(1)                # 1; "A"  (letter <-> place in the alphabet)
r = @(2 * pi)       # prints 6.283185; inline @{r} shows 2π
undefined; NaN; 10%e100  # type(null) is null_type; NaN == NaN is false
d["a"]; d.c; d.f(); d[(1,)]   # quoted [], non-quoted .
t = (4,)            # a tuple; (4) is just 4
a, b = t + (5,)     # unpack: a = 4, b = 5
j = JSON {"a": 1}   # JSON: j.parse() gives a dict
d.dumps()           # a dict as JSON text
dict(a = 1)         # {"a": 1};  dict(nq a = 1) is {a: 1}
import maths        # a script you saved as "maths"
from maths import sq, op   # or: from maths import *
import "My maths" as mm    # a saved name with spaces`;
