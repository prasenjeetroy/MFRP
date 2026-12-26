/**
 * apps/play.js -- Code Playground: Python, HTML + CSS + JS, and JavaScript.
 *
 * Nothing you write here runs on the server.  Each tab runs code in your
 * browser, in a place where it can't hurt the page or your account:
 *
 *   Python      real Python 3 (Pyodide) in js/python-worker.js, a Web Worker
 *   JavaScript  js/js-worker.js, a Web Worker that may not use the network
 *   Web page    play-frame.html in an <iframe sandbox> with an opaque origin
 *
 * input() in Python and prompt()/input() in JavaScript ask in the console:
 * the worker posts the question and really stops (Atomics.wait) until you
 * type the answer and press Enter; the answer goes through a
 * SharedArrayBuffer.  Workers keep an endless loop off the page; Stop ends
 * them.
 *
 * What you type is kept in this browser as a draft.  Save stores it in your
 * account (/api/play/snippets), so it is there on any device you log in on.
 */

import { api } from "../core/api.js";
import { h, mount as fill, toast, confirmDialog, modal, field, fmt, debounce } from "../core/dom.js";
import { htmlFrame } from "../core/htmlframe.js";
import { icon } from "../core/icons.js";
import { codeEditor } from "../core/editor.js";

const ANSWER_BYTES = 64 * 1024;

const KINDS = {
  python: { tab: "🐍 Python", files: { "main.py": "python" } },
  web: { tab: "🌐 HTML + CSS + JS", files: { "index.html": "html", "style.css": "css", "script.js": "js" } },
  js: { tab: "⚡ JavaScript", files: { "main.js": "js" } },
};

// ------------------------------------------------------------------ examples
const EXAMPLES = {
  python: [
    { title: "Hello & input()", files: { "main.py": `# input() asks in the console: type your answer there and press Enter.
name = input("What's your name? ")
print(f"Hello, {name}!")

while True:
    text = input("How old are you? ")
    if text.isdigit():
        break
    print("Please type a whole number.")

age = int(text)
print(f"In 10 years you'll be {age + 10}.")
` } },
    { title: "Guess the number", files: { "main.py": `import random

secret = random.randint(1, 20)
print("I'm thinking of a number from 1 to 20. You have 5 tries.")

for tries in range(1, 6):
    try:
        guess = int(input(f"Guess #{tries}: "))
    except ValueError:
        print("That's not a number.")
        continue
    if guess == secret:
        print(f"Yes! It was {secret}. You got it in {tries}.")
        break
    print("Higher" if guess < secret else "Lower")
else:
    print(f"Out of tries. It was {secret}.")
` } },
    { title: "Lists, dicts & functions", files: { "main.py": `scores = {"Asha": [72, 95, 88], "Ben": [64, 70, 91], "Chen": [99, 85, 93]}

def average(xs):
    return sum(xs) / len(xs)

ranking = sorted(scores, key=lambda name: average(scores[name]), reverse=True)
for place, name in enumerate(ranking, start=1):
    print(f"{place}. {name:<5} {average(scores[name]):6.2f}")

best = {name: max(marks) for name, marks in scores.items()}
print("Best marks:", best)
` } },
    { title: "NumPy & pandas", files: { "main.py": `# The first run downloads NumPy and pandas (a few MB), then they are cached.
import numpy as np
import pandas as pd

rng = np.random.default_rng(7)
df = pd.DataFrame({
    "hours": rng.uniform(0, 10, 50).round(1),
    "group": rng.choice(["A", "B", "C"], 50),
})
df["score"] = (40 + 5 * df["hours"] + rng.normal(0, 6, 50)).round()

print(df.head())
print()
print(df.groupby("group")["score"].agg(["count", "mean", "max"]).round(1))
print()
print("Correlation of hours and score:", round(df["hours"].corr(df["score"]), 3))
` } },
    { title: "Graphs & web pages", files: { "main.py": `# matplotlib draws graphs: plt.show() puts the picture in the console.
# The first run downloads matplotlib (a few MB), then it is cached.
import numpy as np
import matplotlib.pyplot as plt

x = np.linspace(0, 2 * np.pi, 200)
plt.plot(x, np.sin(x), label="sin")
plt.plot(x, np.cos(x), label="cos")
plt.title("Waves")
plt.legend()
plt.show()

# 3D: a surface z = f(x, y)
X, Y = np.meshgrid(np.linspace(-3, 3, 40), np.linspace(-3, 3, 40))
ax = plt.figure().add_subplot(projection="3d")
ax.plot_surface(X, Y, np.sin(X) * np.cos(Y), cmap="Blues")
ax.set_title("sin(x) cos(y)")
plt.show()

# display(HTML(...)) shows a web page, and its JavaScript runs.
# (No import needed here; in a notebook: from IPython.display import HTML, display)
display(HTML("""
<button onclick="this.textContent = 'Clicked ' + (++window.n || (window.n = 1)) + ' times'">Click me</button>
"""))

# A pandas table shows as a table too.
import pandas as pd
display(pd.DataFrame({"x": [1, 2, 3], "x squared": [1, 4, 9]}))
` } },
  ],
  web: [
    { title: "Click counter", files: {
      "index.html": `<main class="card">
  <h1>Clicks: <span id="count">0</span></h1>
  <button id="add">Click me</button>
  <button id="reset" class="ghost">Reset</button>
</main>
`,
      "style.css": `body {
  font-family: system-ui, sans-serif;
  display: grid;
  place-items: center;
  min-height: 100vh;
  margin: 0;
  background: linear-gradient(135deg, #0f172a, #1e3a8a);
}
.card {
  background: white;
  padding: 2rem 3rem;
  border-radius: 16px;
  text-align: center;
  box-shadow: 0 20px 40px rgb(0 0 0 / 0.3);
}
button {
  font-size: 1rem;
  padding: 0.6rem 1.2rem;
  border: 0;
  border-radius: 8px;
  background: #2563eb;
  color: white;
  cursor: pointer;
}
button.ghost {
  background: #e2e8f0;
  color: #0f172a;
}
`,
      "script.js": `let count = 0;
const shown = document.querySelector("#count");

document.querySelector("#add").addEventListener("click", () => {
  count += 1;
  shown.textContent = count;
  console.log("count is now", count);
});

document.querySelector("#reset").addEventListener("click", () => {
  count = 0;
  shown.textContent = count;
  console.warn("reset!");
});
`,
    } },
    { title: "To-do list", files: {
      "index.html": `<h1>To do</h1>
<form id="form">
  <input id="text" placeholder="Something to do" autocomplete="off">
  <button>Add</button>
</form>
<ul id="list"></ul>
`,
      "style.css": `body { font-family: system-ui, sans-serif; max-width: 420px; margin: 2rem auto; }
form { display: flex; gap: 8px; }
input { flex: 1; padding: 8px; font-size: 1rem; }
li { padding: 6px 0; cursor: pointer; }
li.done { text-decoration: line-through; color: #999; }
`,
      "script.js": `const form = document.querySelector("#form");
const text = document.querySelector("#text");
const list = document.querySelector("#list");

form.addEventListener("submit", (event) => {
  event.preventDefault();          // stay on the page
  if (!text.value.trim()) return;
  const item = document.createElement("li");
  item.textContent = text.value;
  item.addEventListener("click", () => item.classList.toggle("done"));
  list.append(item);
  console.log("added:", text.value);
  text.value = "";
});
`,
    } },
    { title: "CSS animation", files: {
      "index.html": `<div class="scene">
  <div class="ball"></div>
  <p>Pure CSS: no JavaScript at all.</p>
</div>
`,
      "style.css": `body { margin: 0; background: #0b1020; color: #cbd5e1; font-family: system-ui, sans-serif; }
.scene { height: 100vh; display: grid; place-items: center; align-content: center; gap: 2rem; }
.ball {
  width: 80px;
  height: 80px;
  border-radius: 50%;
  background: radial-gradient(circle at 30% 30%, #fde68a, #f97316);
  animation: bounce 1s cubic-bezier(.5, 0, .5, 1) infinite alternate;
}
@keyframes bounce {
  from { transform: translateY(-80px); }
  to { transform: translateY(40px) scaleX(1.15) scaleY(0.85); }
}
`,
      "script.js": "",
    } },
  ],
  js: [
    { title: "Basics", files: { "main.js": `// console.log shows up in the console on the right.
const fruits = ["apple", "banana", "cherry"];
console.log("I have", fruits.length, "fruits:", fruits);

const lengths = fruits.map((f) => f.length);
console.log("lengths:", lengths);
console.log("long ones:", fruits.filter((f) => f.length > 5));

const person = { name: "Asha", age: 21, skills: ["JS", "Python"] };
console.log(person);
console.table([{ name: "Asha", age: 21 }, { name: "Ben", age: 25 }]);
console.warn("warnings are yellow");
console.error("errors are red");
` } },
    { title: "Ask with prompt()", files: { "main.js": `// prompt() asks in the console: type the answer there and press Enter.
const secret = Math.floor(Math.random() * 20) + 1;
console.log("I'm thinking of a number from 1 to 20.");

for (let tries = 1; tries <= 5; tries++) {
  const guess = Number(prompt(\`Guess #\${tries}: \`));
  if (Number.isNaN(guess)) {
    console.log("That's not a number.");
  } else if (guess === secret) {
    console.log(\`Yes! It was \${secret}.\`);
    break;
  } else {
    console.log(guess < secret ? "Higher" : "Lower");
  }
}
` } },
    { title: "async / await", files: { "main.js": `// Top-level await works here.
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

console.log("Counting down…");
for (let i = 3; i > 0; i--) {
  console.log(i);
  await sleep(500);
}
console.log("Lift off! 🚀");

const results = await Promise.all([sleep(300).then(() => "a"), sleep(100).then(() => "b")]);
console.log("Promise.all keeps the order:", results);
` } },
    { title: "Classes", files: { "main.js": `class Account {
  #balance = 0;              // a private field

  constructor(owner) {
    this.owner = owner;
  }

  deposit(amount) {
    if (amount <= 0) throw new RangeError("Deposit must be positive");
    this.#balance += amount;
    return this;
  }

  get balance() {
    return this.#balance;
  }
}

const acc = new Account("Asha").deposit(50).deposit(25);
console.log(\`\${acc.owner} has \${acc.balance}\`);

try {
  acc.deposit(-5);
} catch (error) {
  console.error(error.message);
}
` } },
  ],
};

const BLANK = {
  python: { "main.py": "" },
  web: { "index.html": "<h1>Hello!</h1>\n", "style.css": "body {\n  font-family: system-ui, sans-serif;\n}\n", "script.js": "" },
  js: { "main.js": "" },
};

// ------------------------------------------------------------------ helpers
// Memory shared with a worker, so it can sleep until an answer is written.
function answerChannel() {
  if (!self.crossOriginIsolated || typeof SharedArrayBuffer !== "function") return null;
  const buffer = new SharedArrayBuffer(8 + ANSWER_BYTES);
  const flag = new Int32Array(buffer, 0, 2);
  const bytes = new Uint8Array(buffer, 8);
  return {
    buffer,
    send(text) {
      const data = new TextEncoder().encode(text).subarray(0, ANSWER_BYTES);
      bytes.set(data);
      Atomics.store(flag, 1, data.length);
      Atomics.store(flag, 0, 1);
      Atomics.notify(flag, 0);                       // wake the worker
    },
  };
}

// A terminal-like console: lines, and questions answered in place.
function makeConsole(emptyText) {
  const body = h("div", { class: "console-body term", "aria-live": "polite" });
  const meta = h("div", { class: "console-meta" }, "Ctrl+Enter to run");
  const scroll = () => { body.scrollTop = body.scrollHeight; };
  body.addEventListener("click", () => {
    const input = body.querySelector(".console-input:not(:disabled)");
    if (input && !String(getSelection())) input.focus({ preventScroll: true });
  });
  const con = {
    body, meta,
    clear() { fill(body); },
    empty() { fill(body, h("div", { class: "faint small" }, emptyText)); },
    line(text, cls = "") { body.append(h("div", { class: `console-line ${cls}` }, text)); scroll(); },
    show(node) { body.append(node); scroll(); },   // a picture or a web page
    ask(prompt, onAnswer) {
      const input = h("input", { class: "console-input", type: "text", spellcheck: false, autocomplete: "off",
        autocapitalize: "off", autocorrect: "off", enterkeyhint: "send", "data-gramm": "false",
        "aria-label": prompt.trim() || "Your answer" });
      const row = h("div", { class: "console-line ask" }, h("span", {}, prompt), input);
      input.addEventListener("keydown", (e) => {
        if (e.key !== "Enter" || e.isComposing) return;
        e.preventDefault();
        input.replaceWith(h("span", { class: "typed" }, input.value));
        row.classList.remove("ask");
        onAnswer(input.value);
      });
      body.append(row);
      scroll();
      input.focus({ preventScroll: true });
    },
    stopAsking() { for (const input of body.querySelectorAll(".console-input")) input.disabled = true; },
    status(...nodes) { fill(meta, ...nodes); },
  };
  con.empty();
  return con;
}

const seconds = (ms) => `${(ms / 1000).toFixed(2)} s`;
const LEVEL = { log: "", info: "info", warn: "warn", error: "stderr", debug: "faint" };

// ------------------------------------------------------------------ runners
// Python: one worker, kept between runs (loading Python is the slow part);
// each run starts with an empty namespace.  Stop ends the worker.
function pythonRunner(con, setRunning) {
  let worker = null, channel = null, runId = 0, nextId = 1;

  function start() {
    worker = new Worker("/static/js/python-worker.js", { type: "module" });
    channel = answerChannel();
    if (channel) worker.postMessage({ type: "stdin", buffer: channel.buffer });
    worker.onmessage = ({ data }) => {
      if (data.id !== undefined && data.id !== runId) return;
      if (data.type === "status") con.status(h("span", {}, data.text));
      else if (data.type === "out") con.line(data.text);
      else if (data.type === "err") con.line(data.text, "stderr");
      else if (data.type === "image") con.show(h("img", { class: "py-figure", alt: "A matplotlib figure", src: `data:image/png;base64,${data.data}` }));
      else if (data.type === "html") con.show(htmlFrame(data.html, { height: data.height }));
      else if (data.type === "input") {
        con.status(h("span", { class: "asking" }, "⌨ input() is waiting: type your answer in the console and press Enter"));
        con.ask(data.prompt, (answer) => { con.status(h("span", {}, "Running…")); channel.send(answer); });
      } else if (data.type === "done") finish(h("span", {}, "✓ finished"), h("span", {}, seconds(data.ms)));
      else if (data.type === "error") { con.line(data.text, "err"); finish(h("span", {}, "✗ error")); }
      else if (data.type === "fatal") {
        con.line(`Python could not be loaded: ${data.text}`, "err");
        con.line("It is downloaded from cdn.jsdelivr.net, so check your internet connection and try again.", "faint");
        kill();
        finish(h("span", {}, "✗ Python could not load"));
      }
    };
    worker.onerror = (event) => {
      event.preventDefault();
      con.line(`Python could not start: ${event.message || "your browser blocked the worker"}`, "err");
      kill();
      finish(h("span", {}, "✗ error"));
    };
  }

  let running = false;
  function finish(...meta) {
    running = false;
    setRunning(false);
    con.stopAsking();
    con.status(...meta);
  }
  function kill() {
    worker?.terminate();
    worker = null;
  }

  return {
    run(files) {
      if (running) kill();                       // a run in progress: start afresh
      if (!worker) start();
      running = true;
      setRunning(true);
      con.clear();
      con.status(h("span", {}, "Starting Python… (about 10 MB the first time)"));
      runId = nextId++;
      worker.postMessage({ id: runId, code: files["main.py"], reset: true });
    },
    stop() {
      if (!running) return;
      kill();
      con.line("■ stopped", "faint");
      finish(h("span", {}, "■ stopped: Python starts afresh on the next run"));
    },
    dispose: kill,
  };
}

// JavaScript: a fresh worker for each run.  It stays alive after the code
// finishes, so timers and promises can still print; Run or Stop ends it.
function jsRunner(con, setRunning) {
  let worker = null, runId = 0, running = false;

  function kill() {
    worker?.terminate();
    worker = null;
  }
  function finish(...meta) {
    running = false;
    setRunning(false);
    con.stopAsking();
    con.status(...meta);
  }

  return {
    run(files) {
      kill();
      con.clear();
      running = true;
      setRunning(true);
      const id = ++runId;
      worker = new Worker("/static/js/js-worker.js");
      const channel = answerChannel();
      if (channel) worker.postMessage({ type: "stdin", buffer: channel.buffer });
      worker.onmessage = ({ data }) => {
        if (data.id !== id) return;
        if (data.type === "log") con.line(data.text, LEVEL[data.level] ?? "");
        else if (data.type === "clear") con.clear();
        else if (data.type === "input") {
          con.status(h("span", { class: "asking" }, "⌨ prompt() is waiting: type your answer in the console and press Enter"));
          con.ask(data.prompt, (answer) => { con.status(h("span", {}, "Running…")); channel.send(answer); });
        } else if (data.type === "done") finish(h("span", {}, "✓ finished"), h("span", {}, seconds(data.ms)));
        else if (data.type === "error") { con.line(`Uncaught ${data.text}`, "err"); finish(h("span", {}, "✗ error")); }
      };
      worker.onerror = (event) => {
        event.preventDefault();
        con.line(event.message || "The JavaScript worker could not start", "err");
        finish(h("span", {}, "✗ error"));
      };
      con.status(h("span", {}, "Running…"));
      worker.postMessage({ id, code: files["main.js"] });
    },
    stop() {
      if (!worker) return;
      kill();
      if (running) con.line("■ stopped", "faint");
      finish(h("span", {}, "■ stopped"));
    },
    dispose: kill,
  };
}

// A web page: a new sandboxed frame for each run, so every run starts clean.
// The new frame is drawn over the old one, which goes once the new one is in.
function webRunner(con, previewHost) {
  let frame = null, files = null;

  function onMessage(event) {
    if (!frame || event.source !== frame.contentWindow) return;
    const data = event.data || {};
    if (data.type === "frame-ready") {
      frame.contentWindow.postMessage({ type: "render", html: files["index.html"], css: files["style.css"], js: files["script.js"] }, "*");
      const current = frame;
      setTimeout(() => { for (const old of previewHost.querySelectorAll("iframe")) if (old !== current) old.remove(); }, 80);
    } else if (data.type === "console") con.line(String(data.text), LEVEL[data.level] ?? "");
    else if (data.type === "clear") con.clear();
  }
  window.addEventListener("message", onMessage);

  return {
    run(next) {
      files = next;
      con.clear();
      frame = h("iframe", { title: "Preview of your page", src: "/static/play-frame.html",
        sandbox: "allow-scripts allow-modals allow-forms allow-popups" });
      previewHost.append(frame);
      con.status(h("span", {}, `✓ updated ${new Date().toLocaleTimeString()}`));
    },
    stop() {
      for (const old of previewHost.querySelectorAll("iframe")) old.remove();
      frame = null;
      con.status(h("span", {}, "■ stopped: Run to show the page again"));
    },
    dispose() {
      window.removeEventListener("message", onMessage);
    },
  };
}

// ------------------------------------------------------------------ the app
export async function mount(root) {
  const draftKey = (kind) => `play:draft:${kind}`;
  const loadDraft = (kind) => {
    try {
      const saved = JSON.parse(localStorage.getItem(draftKey(kind)));
      if (saved && saved.files) return { name: saved.name || null, files: { ...BLANK[kind], ...saved.files }, file: saved.file };
    } catch { /* a broken draft: start from the first example */ }
    return { name: null, files: { ...EXAMPLES[kind][0].files }, file: null };
  };

  let kind = KINDS[localStorage.getItem("play:kind")] ? localStorage.getItem("play:kind") : "python";
  const tabs = h("div", { class: "tabs play-tabs", role: "tablist" });
  const panels = {};
  const disposers = [];

  for (const k of Object.keys(KINDS)) {
    panels[k] = buildPanel(k);
  }

  function setKind(k) {
    kind = k;
    localStorage.setItem("play:kind", k);
    fill(tabs, Object.entries(KINDS).map(([id, spec]) => h("button", {
      class: id === kind ? "active" : "", role: "tab", "aria-selected": String(id === kind),
      onClick: () => setKind(id),
    }, spec.tab)));
    for (const [id, panel] of Object.entries(panels)) panel.el.hidden = id !== kind;
    panels[kind].shown();
  }

  root.append(
    h("div", { class: "page-head" }, h("div", {}, h("h1", {}, "Code Playground"),
      h("p", { class: "sub" }, "Write and run Python, a web page (HTML + CSS + JS) or plain JavaScript. Everything runs in your browser; input() and prompt() ask in the console. Your drafts stay in this browser, and Save keeps code in your account."))),
    tabs,
    ...Object.values(panels).map((p) => p.el));
  setKind(kind);

  function buildPanel(k) {
    const spec = KINDS[k];
    const fileNames = Object.keys(spec.files);
    const state = loadDraft(k);
    let file = fileNames.includes(state.file) ? state.file : fileNames[0];

    const saveDraft = debounce(() => localStorage.setItem(draftKey(k), JSON.stringify({ name: state.name, files: state.files, file })), 300);
    const liveRun = debounce(() => { if (k === "web" && live.checked) run(); }, 700);

    // one editor per file; the web tab shows one at a time
    const editors = {};
    for (const name of fileNames) {
      editors[name] = codeEditor({
        lang: spec.files[name], value: state.files[name] || "", label: `${name} source code`,
        onChange: (value) => { state.files[name] = value; saveDraft(); liveRun(); },
        onRun: () => run(),
      });
    }
    const editorHost = h("div", { class: "play-editor" });
    const fileTabs = h("div", { class: "file-tabs", role: "tablist" });
    function showFile(name) {
      file = name;
      fill(editorHost, editors[name].el);
      editors[name].refresh();
      fill(fileTabs, fileNames.map((n) => h("button", { class: n === file ? "active" : "", role: "tab",
        "aria-selected": String(n === file), onClick: () => { showFile(n); saveDraft(); } }, n)));
    }

    const con = makeConsole(k === "web" ? "console.log output of your page appears here." : "Press Run (or Ctrl+Enter) to see the output here.");
    const previewHost = k === "web" ? h("div", { class: "play-preview" }) : null;
    const runBtn = h("button", { class: "btn primary", onClick: () => run() }, icon("play"), "Run");
    const stopBtn = h("button", { class: "btn", hidden: k !== "web", title: "Stop the program", onClick: () => runner.stop() }, icon("x"), "Stop");
    const setRunning = (on) => { stopBtn.hidden = !on && k !== "web"; };
    const runner = k === "python" ? pythonRunner(con, setRunning) : k === "js" ? jsRunner(con, setRunning) : webRunner(con, previewHost);
    disposers.push(() => runner.dispose());
    const live = h("input", { type: "checkbox", checked: localStorage.getItem("play:live") !== "0",
      onChange: () => { localStorage.setItem("play:live", live.checked ? "1" : "0"); if (live.checked) run(); } });
    const nameLabel = h("span", { class: "faint small play-name" });
    const showName = () => { nameLabel.textContent = state.name ? `“${state.name}”` : "unsaved"; };

    function run() {
      runner.run({ ...state.files });
    }

    function load(files, name) {
      state.files = { ...BLANK[k], ...files };
      state.name = name;
      for (const n of fileNames) editors[n].value = state.files[n] || "";
      showName();
      saveDraft();
      loadSnippets();
      if (k === "web") run();
    }

    async function save() {
      const name = await modal((close) => {
        const input = h("input", { class: "input", value: state.name || "", placeholder: "my_program", maxlength: 60 });
        return h("form", { onSubmit: (e) => { e.preventDefault(); close(input.value.trim()); } },
          h("h2", {}, `Save ${spec.tab.replace(/^\S+\s/, "")} code`),
          field("Name", input, "Saving with the name of something you saved before replaces it."),
          h("div", { class: "actions" }, h("button", { type: "button", class: "btn ghost", onClick: () => close(null) }, "Cancel"),
            h("button", { class: "btn primary" }, "Save")));
      });
      if (!name) return;
      try {
        await api.post("/api/play/snippets", { lang: k, name, files: state.files });
        state.name = name;
        showName();
        saveDraft();
        toast(`Saved “${name}”`, "success");
        loadSnippets();
      } catch (err) { toast(err.message, "error"); }
    }

    const snippetsHost = h("div", { class: "list" });
    async function loadSnippets() {
      let snippets = [];
      try { ({ snippets } = await api.get(`/api/play/snippets?lang=${k}`)); } catch { /* shown as empty */ }
      fill(snippetsHost, snippets.length ? snippets.map((sn) => h("div", {
        class: `list-item ${sn.name === state.name ? "active" : ""}`, title: `Open “${sn.name}”`,
        onClick: () => load(sn.files, sn.name),
      }, icon("code", 16), h("div", { class: "grow" }, h("div", { class: "small" }, sn.name), h("div", { class: "meta" }, fmt.ago(sn.updated_at))),
      h("button", { class: "btn ghost sm", title: "Delete", "aria-label": `Delete ${sn.name}`, onClick: async (e) => {
        e.stopPropagation();
        if (!(await confirmDialog("Delete this code?", `“${sn.name}” will be removed from your account.`))) return;
        await api.del(`/api/play/snippets/${sn.id}`);
        if (state.name === sn.name) { state.name = null; showName(); saveDraft(); }
        loadSnippets();
      } }, icon("trash"))))
        : h("div", { class: "faint small" }, "Code you save appears here, on every device you log in on."));
    }

    const examplesHost = h("div", { class: "list" }, EXAMPLES[k].map((ex) => h("div", {
      class: "list-item", title: `Load “${ex.title}”`, onClick: () => { load(ex.files, null); if (k !== "web") run(); },
    }, icon("sparkle", 16), h("div", { class: "small grow" }, ex.title))));

    const newBtn = h("button", { class: "btn", title: "Start with an empty file",
      onClick: async () => {
        if (Object.values(state.files).some((v) => v.trim()) && !(await confirmDialog("Start again?",
          state.name ? `Your saved “${state.name}” stays in My code.` : "This unsaved code will be cleared.", "Clear"))) return;
        load(BLANK[k], null);
      } }, icon("plus"), "New");
    const saveBtn = h("button", { class: "btn", onClick: save }, icon("save"), "Save");

    const output = k === "web"
      ? h("section", { class: "card flush console play-output web" },
          h("div", { class: "play-output-head" }, h("b", { class: "small" }, "Preview"), h("span", { class: "grow" }),
            h("label", { class: "small faint play-live", title: "Update the preview as you type" }, live, " Live")),
          previewHost,
          h("div", { class: "play-output-head" }, h("b", { class: "small" }, "Console")),
          con.body, con.meta)
      : h("section", { class: "card flush console play-output" },
          h("div", { class: "play-output-head" }, h("b", { class: "small" }, "Console")),
          con.body, con.meta);

    const el = h("div", { class: "play-panel" },
      h("div", { class: "studio" },
        h("div", { class: "side" },
          h("section", { class: "card" }, h("div", { class: "card-head" }, h("h3", {}, "My code")), snippetsHost),
          h("section", { class: "card" }, h("div", { class: "card-head" }, h("h3", {}, "Examples")), examplesHost)),
        h("section", { class: "card flush editor-wrap" },
          h("div", { class: "editor-toolbar" }, runBtn, stopBtn, saveBtn, newBtn, h("div", { class: "grow" }), nameLabel),
          fileNames.length > 1 ? fileTabs : null,
          editorHost),
        output));

    showFile(file);
    showName();
    let first = true;
    return {
      el,
      shown() {
        for (const n of fileNames) editors[n].refresh();
        if (first) {
          first = false;
          loadSnippets();
          if (k === "web") run();                     // show the page straight away
        }
      },
    };
  }

  return () => { for (const dispose of disposers) dispose(); };
}
