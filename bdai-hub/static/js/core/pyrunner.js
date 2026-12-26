/**
 * core/pyrunner.js -- the "▶ Run Python" buttons under the Academy's examples.
 *
 * markdown.js turns every ```python run block into a .py-block holding the
 * code, a button and an empty output area.  This file runs that code in
 * js/python-worker.js (real Python, in the browser) and shows what it prints.
 *
 * The blocks of one lesson share their variables, like notebook cells: running
 * the third example first runs the two above it, so what they define exists.
 * "Stop" ends the worker; the next run starts Python again from the top.
 *
 * input() asks in the output, like a terminal: the prompt appears with a
 * caret, you type the answer and press Enter.  The worker is asleep until
 * then; the answer goes through a SharedArrayBuffer (see python-worker.js).
 */

import { h } from "./dom.js";
import { htmlFrame } from "./htmlframe.js";

const WORKER_URL = "/static/js/python-worker.js";
const ANSWER_BYTES = 64 * 1024;

export function wirePythonBlocks(article) {
  const blocks = [...article.querySelectorAll(".py-block")];
  if (!blocks.length) return () => {};

  let worker = null;
  let answerFlag = null;     // shared with the worker: Int32 [state, length]
  let answerBytes = null;
  let fresh = true;          // the next run must start a new, empty namespace
  let nextId = 1;
  let pending = null;        // { id, out, status, resolve } of the running block
  let busy = false;
  let stopped = false;      // the learner pressed Stop during this run
  const ran = new Set();     // blocks that ran without an error in this namespace

  const codeOf = (i) => decodeURIComponent(blocks[i].dataset.py);
  const outOf = (i) => blocks[i].querySelector(".py-out");
  const buttonOf = (i) => blocks[i].querySelector("[data-py-run]");
  const line = (out, text, cls) => {
    out.hidden = false;
    out.append(h("span", { class: cls }, `${text}\n`));
  };

  function startWorker() {
    worker = new Worker(WORKER_URL, { type: "module" });
    fresh = true;
    ran.clear();
    if (self.crossOriginIsolated && typeof SharedArrayBuffer === "function") {
      const buffer = new SharedArrayBuffer(8 + ANSWER_BYTES);
      answerFlag = new Int32Array(buffer, 0, 2);
      answerBytes = new Uint8Array(buffer, 8);
      worker.postMessage({ type: "stdin", buffer });
    }
    worker.onmessage = ({ data }) => {
      if (!pending || (data.id !== undefined && data.id !== pending.id)) return;
      const { out } = pending;
      if (data.type === "status") {
        pending.status.textContent = data.text;
      } else if (data.type === "out") {
        line(out, data.text, "");
      } else if (data.type === "input") {
        ask(out, data.prompt);
      } else if (data.type === "image") {         // a matplotlib figure
        out.hidden = false;
        out.append(h("img", { class: "py-figure", alt: "A matplotlib figure", src: `data:image/png;base64,${data.data}` }));
      } else if (data.type === "html") {          // display(HTML(...)) or display(df)
        out.hidden = false;
        out.append(htmlFrame(data.html, { height: data.height }));
      } else if (data.type === "err") {
        line(out, data.text, "py-err");
      } else if (data.type === "done") {
        finish(out, true, `✓ ran in ${(data.ms / 1000).toFixed(2)} s`);
      } else if (data.type === "error") {
        line(out, data.text, "py-err");
        finish(out, false);
      } else if (data.type === "fatal") {
        line(out, `Python could not be loaded: ${data.text}`, "py-err");
        line(out, "It is downloaded from cdn.jsdelivr.net, so check your internet connection and try again.", "py-meta");
        stopWorker();
        finish(out, false);
      }
    };
    worker.onerror = (event) => {
      event.preventDefault();
      if (!pending) return;
      line(pending.out, `Python could not start: ${event.message || "your browser blocked the worker"}`, "py-err");
      stopWorker();
      finish(pending.out, false);
    };
  }

  // input() is waiting: show its prompt with a caret, as a terminal does.
  function ask(out, prompt) {
    out.hidden = false;
    const field = h("input", { class: "py-input", type: "text", spellcheck: false, autocomplete: "off",
      autocapitalize: "off", autocorrect: "off", enterkeyhint: "send", "data-gramm": "false",
      "aria-label": prompt.trim() || "Your answer for input()" });
    const row = h("span", { class: "py-ask" }, prompt, field);
    out.append(row);
    out.scrollTop = out.scrollHeight;
    field.focus({ preventScroll: true });
    const status = pending.status;
    const before = status.textContent;
    status.textContent = "⌨ input() is waiting: type your answer in the output and press Enter";
    field.addEventListener("keydown", (e) => {
      if (e.key !== "Enter" || e.isComposing) return;
      e.preventDefault();
      field.replaceWith(h("span", { class: "py-typed" }, field.value));
      row.append("\n");
      status.textContent = before;
      answer(field.value);
    });
  }

  function answer(text) {
    const bytes = new TextEncoder().encode(text).subarray(0, ANSWER_BYTES);
    answerBytes.set(bytes);
    Atomics.store(answerFlag, 1, bytes.length);
    Atomics.store(answerFlag, 0, 1);
    Atomics.notify(answerFlag, 0);                 // wake the worker
  }

  function stopWorker() {
    if (worker) worker.terminate();
    worker = null;
    ran.clear();
  }

  function finish(out, ok, meta) {
    const p = pending;
    if (!p) return;
    pending = null;
    p.status.remove();
    if (!out.lastChild) line(out, "(nothing printed)", "py-meta");
    if (meta) line(out, meta, "py-meta");
    p.resolve(ok);
  }

  function runOne(i) {
    if (!worker) startWorker();
    const out = outOf(i);
    out.replaceChildren();
    out.hidden = true;           // shown when the first line arrives
    const status = h("span", { class: "py-meta" }, "Starting Python…");
    const id = nextId++;
    return new Promise((resolve) => {
      pending = { id, out, status, resolve };
      out.before(status);
      worker.postMessage({ id, code: codeOf(i), reset: fresh });
      fresh = false;
    }).then((ok) => {
      if (ok) ran.add(i);
      return ok;
    });
  }

  function setBusy(on, target) {
    busy = on;
    blocks.forEach((_, i) => {
      const btn = buttonOf(i);
      const isTarget = i === target;
      btn.disabled = on && !isTarget;
      btn.textContent = on && isTarget ? "■ Stop" : "▶ Run Python";
      btn.classList.toggle("danger", on && isTarget);
    });
  }

  async function run(k) {
    stopped = false;
    setBusy(true, k);
    try {
      for (let j = 0; j < k; j++) {
        if (ran.has(j)) continue;
        if (!(await runOne(j))) {
          if (stopped) return;
          const out = outOf(k);
          out.replaceChildren();
          out.hidden = false;
          line(out, `Example ${j + 1} above, which this one builds on, stopped with an error.`, "py-err");
          return;
        }
      }
      await runOne(k);
    } finally {
      setBusy(false);
    }
  }

  function stop() {
    stopped = true;
    stopWorker();
    if (pending) {
      line(pending.out, "Stopped. Python will start afresh on the next run.", "py-meta");
      finish(pending.out, false);
    }
  }

  const onClick = (event) => {
    const out = event.target.closest(".py-out");
    if (out && !String(getSelection())) out.querySelector(".py-input")?.focus({ preventScroll: true });
    const btn = event.target.closest("[data-py-run]");
    if (!btn) return;
    const k = blocks.indexOf(btn.closest(".py-block"));
    if (busy) stop();
    else run(k);
  };
  article.addEventListener("click", onClick);

  return () => {
    article.removeEventListener("click", onClick);
    stopWorker();
    pending = null;
  };
}
