// =========================================================================
// Python playground worker. Runs real Python (CPython compiled to
// WebAssembly by the Pyodide project) in the browser, off the main thread so
// a long-running program never freezes the page. Pyodide is downloaded from
// the jsDelivr CDN the first time (about 10 MB) and then cached by the browser.
//
// Messages in:  { code, stdin }
// Messages out: { type: "status" | "ready" | "out" | "err" | "done" | "error" | "fatal", ... }
// =========================================================================

const PYODIDE_URL = "https://cdn.jsdelivr.net/pyodide/v314.0.8/full/";

let pyodide = null;
let inputLines = [];

// Python output is sent a line at a time. A line without its newline yet (such as
// an input() prompt) waits here, so the answer can be shown after it as in a terminal.
const decoder = new TextDecoder();
let pendingOut = "";

function writeOut(bytes) {
  const lines = (pendingOut + decoder.decode(bytes, { stream: true })).split("\n");
  pendingOut = lines.pop();
  for (const text of lines) postMessage({ type: "out", text });
  return bytes.length;
}

function flushOut(extra = "") {
  if (pendingOut || extra) postMessage({ type: "out", text: pendingOut + extra });
  pendingOut = "";
}

// At the end of a run: empty Python's own buffers, then send what is left.
function endOutput() {
  try {
    pyodide.runPython("import sys\nsys.stdout.flush()\nsys.stderr.flush()");
  } catch {
    // a program that replaced sys.stdout may not flush; nothing to show then
  }
  flushOut();
}

function readLine() {
  if (!inputLines.length) return null;   // no more input: input() raises EOFError
  const line = inputLines.shift();
  flushOut(line);   // echo the answer after its prompt
  return `${line}\n`;
}

// Python's own frames (inside Pyodide) only get in the way of the user's traceback.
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
  postMessage({ type: "status", text: "Loading Python… (about 10 MB the first time)" });
  const { loadPyodide } = await import(`${PYODIDE_URL}pyodide.mjs`);
  pyodide = await loadPyodide({ indexURL: PYODIDE_URL });
  pyodide.setStdout({ write: writeOut });
  pyodide.setStderr({ batched: (text) => postMessage({ type: "err", text }) });
  // input() reads the lines typed in the "Input" box, one per call.
  pyodide.setStdin({ stdin: readLine });
  postMessage({ type: "ready", version: pyodide.version });
}

const ready = load().catch((error) => {
  postMessage({ type: "fatal", text: String(error && error.message || error) });
  throw error;
});

self.onmessage = async (event) => {
  const { code = "", stdin = "" } = event.data || {};
  try {
    await ready;
  } catch {
    return;
  }
  inputLines = stdin === "" ? [] : stdin.split("\n");
  const started = performance.now();
  const globals = pyodide.globals.get("dict")();   // every run starts fresh
  globals.set("__name__", "__main__");
  try {
    await pyodide.loadPackagesFromImports(code, {
      messageCallback: (text) => postMessage({ type: "status", text }),
      errorCallback: (text) => postMessage({ type: "err", text }),
    });
    await pyodide.runPythonAsync(code, { globals, filename: "main.py" });
    endOutput();
    postMessage({ type: "done", ms: Math.round(performance.now() - started) });
  } catch (error) {
    endOutput();
    const text = cleanTraceback(String(error && error.message || error));
    const match = [...text.matchAll(/File "main\.py", line (\d+)/g)].pop();
    postMessage({ type: "error", text, line: match ? Number(match[1]) : null });
  } finally {
    globals.destroy();
  }
};
