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
 * input() asks in the output, like a terminal.  Python runs synchronously, so
 * this worker really stops and waits: it posts the prompt, then sleeps in
 * Atomics.wait() on a SharedArrayBuffer until the page writes the answer
 * there and wakes it.  Sharing memory needs a cross-origin isolated page
 * (the Cross-Origin-Opener/Embedder-Policy headers in bdai/web/security.py);
 * without it input() says why it can't ask and raises EOFError.
 *
 * Messages in:  { id, code, reset }   reset: start a new, empty namespace
 *               { type: "stdin", buffer }   the SharedArrayBuffer for answers:
 *               Int32 [0] = 0 waiting, 1 answered, 2 no answer (EOF);
 *               Int32 [1] = the answer's length in bytes; the bytes from offset 8
 * Messages out: { id, type: "status" | "out" | "err" | "done" | "error", text, ms }
 *               { id, type: "input", prompt }   input() is waiting for an answer
 *               { type: "fatal", text }   Python itself could not be loaded
 */

const PYODIDE_URL = "https://cdn.jsdelivr.net/pyodide/v314.0.8/full/";

let pyodide = null;
let namespace = null;
let current = null;   // id of the block that is running
let inputFlag = null;   // Int32Array over the shared answer buffer (see above)
let inputBytes = null;  // Uint8Array: the answer's UTF-8 bytes
const answerDecoder = new TextDecoder();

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

// input(): the text printed since the last newline is its prompt.  Show it,
// then sleep until the page writes the answer into the shared buffer.
function readLine() {
  if (!inputFlag) {
    postMessage({ id: current, type: "err", text: "input() can't ask for an answer in this browser: "
      + "the page isn't cross-origin isolated, so Python can't wait for you." });
    return null;                                     // EOFError
  }
  const prompt = pendingOut;
  pendingOut = "";
  Atomics.store(inputFlag, 0, 0);
  postMessage({ id: current, type: "input", prompt });
  Atomics.wait(inputFlag, 0, 0);                     // sleeps until the page answers
  if (Atomics.load(inputFlag, 0) === 2) return null;
  const length = Atomics.load(inputFlag, 1);
  return answerDecoder.decode(inputBytes.slice(0, length)) + "\n";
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
  pyodide.setStdin({ stdin: readLine });
  // scikit-learn's threadpoolctl trips over a Pyodide deprecation; the
  // warning is about Pyodide itself, not the learner's code, so hide it.
  pyodide.runPython('import warnings\nwarnings.filterwarnings("ignore", message=r"JsProxy\\.as_object_map")');
}

let ready = null;

self.onmessage = async (event) => {
  if (event.data && event.data.type === "stdin") {   // the page's shared answer buffer
    inputFlag = new Int32Array(event.data.buffer, 0, 2);
    inputBytes = new Uint8Array(event.data.buffer, 8);
    return;
  }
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
