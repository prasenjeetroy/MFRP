/**
 * python-worker.js -- runs the Academy's Python examples in the browser.
 *
 * This is real Python 3 (CPython compiled to WebAssembly by the Pyodide
 * project), so `import numpy` and `from sklearn ...` work as in the lessons.
 * It runs here, in the learner's browser, and never on the server: running
 * code that anyone sends would let them take over the machine.
 *
 * A Web Worker is a separate thread, so a slow example never freezes the
 * page, and "Stop" can simply end the worker.  Pyodide comes from the jsDelivr
 * CDN the first time (about 10 MB) and is then cached by the browser.  The
 * server gives this one file its own Content-Security-Policy that allows that
 * CDN (see WORKER_CSP in bdai/web/security.py); the pages keep the strict one.
 *
 * Every block of a lesson runs in the same namespace, like the cells of a
 * notebook: a later example can use what an earlier one defined.
 *
 * Messages in:  { id, code, reset }   reset: start a new, empty namespace
 * Messages out: { id, type: "status" | "out" | "err" | "done" | "error", text, ms }
 *               { type: "fatal", text }   Python itself could not be loaded
 */

const PYODIDE_URL = "https://cdn.jsdelivr.net/pyodide/v314.0.8/full/";

let pyodide = null;
let namespace = null;
let current = null;   // id of the block that is running

// Output is sent a line at a time; a line without its newline yet waits here.
const decoder = new TextDecoder();
let pendingOut = "";

function writeOut(bytes) {
  const lines = (pendingOut + decoder.decode(bytes, { stream: true })).split("\n");
  pendingOut = lines.pop();
  for (const text of lines) postMessage({ id: current, type: "out", text });
  return bytes.length;
}

function endOutput() {
  try {
    pyodide.runPython("import sys\nsys.stdout.flush()\nsys.stderr.flush()");
  } catch {
    // a program that replaced sys.stdout may not flush; nothing to show then
  }
  if (pendingOut) postMessage({ id: current, type: "out", text: pendingOut });
  pendingOut = "";
}

// Python's own frames (inside Pyodide) only get in the way of the learner's traceback.
function cleanTraceback(text) {
  const out = [];
  let skipping = false;
  for (const line of text.split("\n")) {
    if (/^ {2}File "\/lib\//.test(line)) { skipping = true; continue; }
    if (skipping && /^ {4}/.test(line)) continue;
    skipping = false;
    out.push(line);
  }
  return out.join("\n").trim();
}

async function load() {
  const { loadPyodide } = await import(`${PYODIDE_URL}pyodide.mjs`);
  pyodide = await loadPyodide({ indexURL: PYODIDE_URL });
  pyodide.setStdout({ write: writeOut });
  pyodide.setStderr({ batched: (text) => postMessage({ id: current, type: "err", text }) });
  // The lessons' examples never ask for input; input() raises EOFError.
  pyodide.setStdin({ stdin: () => null });
  // scikit-learn's threadpoolctl trips over a Pyodide deprecation; the
  // warning is about Pyodide itself, not the learner's code, so hide it.
  pyodide.runPython('import warnings\nwarnings.filterwarnings("ignore", message=r"JsProxy\\.as_object_map")');
}

let ready = null;

self.onmessage = async (event) => {
  const { id, code = "", reset = false } = event.data || {};
  current = id;
  if (!ready) {
    postMessage({ id, type: "status", text: "Loading Python… (about 10 MB the first time)" });
    ready = load();
  }
  try {
    await ready;
  } catch (error) {
    postMessage({ type: "fatal", text: String((error && error.message) || error) });
    return;
  }
  if (reset || !namespace) {
    if (namespace) namespace.destroy();
    namespace = pyodide.globals.get("dict")();
    namespace.set("__name__", "__main__");
  }
  const started = performance.now();
  try {
    await pyodide.loadPackagesFromImports(code, {
      messageCallback: (text) => postMessage({ id, type: "status", text }),
      errorCallback: (text) => postMessage({ id, type: "err", text }),
    });
    await pyodide.runPythonAsync(code, { globals: namespace, filename: "example.py" });
    endOutput();
    postMessage({ id, type: "done", ms: Math.round(performance.now() - started) });
  } catch (error) {
    endOutput();
    postMessage({ id, type: "error", text: cleanTraceback(String((error && error.message) || error)) });
  }
};
