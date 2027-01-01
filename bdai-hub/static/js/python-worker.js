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
 * Pictures and pages: matplotlib draws with the "Agg" backend into a PNG, and
 * plt.show() (or the end of the run, as in a notebook) sends it to the page;
 * display(HTML("...")) and display(df) send a web page, which the page shows
 * in a sandboxed frame.  The Python side is DISPLAY_PY and BACKEND_PY below.
 *
 * Messages out: { id, type: "status" | "out" | "err" | "done" | "error", text, ms }
 *               { id, type: "input", prompt }   input() is waiting for an answer
 *               { id, type: "image", data }     a PNG, base64 (a matplotlib figure)
 *               { id, type: "html", html, height }   a web page to show
 *               { type: "fatal", text }   Python itself could not be loaded
 */

const PYODIDE_URL = "https://cdn.jsdelivr.net/pyodide/v314.0.8/full/";

// bdai_display: display(), HTML and the figure sender.  Also importable as
// IPython.display, so notebook code works unchanged.
const DISPLAY_PY = `"""Show pictures and web pages in the output (the BDAI Hub's Python worker)."""
import base64, io, sys
from js import bdaiShow

def _flush():
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.flush()
        except Exception:
            pass

def show_png(data):
    _flush()
    bdaiShow("image", base64.b64encode(bytes(data)).decode("ascii"), 0)

def show_html(page, height=None):
    _flush()
    bdaiShow("html", str(page), int(height or 0))

def show_figure(fig):
    buffer = io.BytesIO()
    fig.savefig(buffer, format="png", dpi=100, bbox_inches="tight")
    show_png(buffer.getvalue())

class HTML:
    """HTML("<b>hi</b>"): a web page for display(), as in Jupyter."""
    def __init__(self, data=None, url=None, filename=None, metadata=None):
        self.data = "" if data is None else str(data)
    def _repr_html_(self):
        return self.data
    def __repr__(self):
        return "<IPython.core.display.HTML object>"

def display(*objs, **kwargs):
    """Show each value: a figure as a picture, anything with _repr_html_ (HTML,
    a pandas DataFrame) as a web page, the rest as print(repr(x)) would."""
    for obj in objs:
        figure = sys.modules.get("matplotlib.figure")
        if figure is not None and isinstance(obj, figure.Figure):
            show_figure(obj)
            continue
        maker = getattr(obj, "_repr_html_", None)
        html = None
        if callable(maker):
            try:
                html = maker()
            except Exception:
                html = None
        if html:
            show_html(html)
        else:
            print(repr(obj))

def flush_figures():
    """At the end of a run, show the figures plt.show() didn't (as a notebook does)."""
    plt = sys.modules.get("matplotlib.pyplot")
    if plt is None:
        return
    for number in plt.get_fignums():
        show_figure(plt.figure(number))
    plt.close("all")
`;

// matplotlib backend "module://bdai_mpl_backend": draw with Agg, show() sends PNGs.
const BACKEND_PY = `from matplotlib.backends.backend_agg import FigureCanvasAgg as FigureCanvas  # noqa: F401
from matplotlib.backend_bases import FigureManagerBase as FigureManager  # noqa: F401

def show(*args, **kwargs):
    import matplotlib.pyplot as plt
    import bdai_display
    for number in plt.get_fignums():
        bdai_display.show_figure(plt.figure(number))
    plt.close("all")
`;

const SETUP_PY = `import builtins, importlib.abc, importlib.util, os, sys
sys.path.insert(0, "/home/pyodide/.bdai")
os.environ["MPLBACKEND"] = "module://bdai_mpl_backend"
import bdai_display

class _IPythonShim(importlib.abc.MetaPathFinder, importlib.abc.Loader):
    """from IPython.display import HTML, display -- when there is no real IPython.
    Last on sys.meta_path, so a real IPython wins; made only when imported."""
    def find_spec(self, name, path, target=None):
        if name in ("IPython", "IPython.display"):
            return importlib.util.spec_from_loader(name, self, is_package=name == "IPython")
        return None
    def create_module(self, spec):
        return None
    def exec_module(self, module):
        if module.__name__ == "IPython":
            module.get_ipython = lambda: None        # not running inside IPython
            module.version_info = (8, 24, 0)
            module.__version__ = "8.24.0"
        else:
            module.display = bdai_display.display
            module.HTML = bdai_display.HTML
            module.display_html = lambda html, raw=True: bdai_display.show_html(html)

sys.meta_path.append(_IPythonShim())
builtins.display = bdai_display.display      # as in a notebook: no import needed
builtins.HTML = bdai_display.HTML
`;

// Python calls this (from js import bdaiShow) to send a picture or a page.
self.bdaiShow = (kind, payload, height) => {
  if (pendingOut) { postMessage({ id: current, type: "out", text: pendingOut }); pendingOut = ""; }
  if (kind === "image") postMessage({ id: current, type: "image", data: String(payload) });
  else postMessage({ id: current, type: "html", html: String(payload), height: Number(height) || 0 });
};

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
  pyodide.FS.mkdirTree("/home/pyodide/.bdai");
  pyodide.FS.writeFile("/home/pyodide/.bdai/bdai_display.py", DISPLAY_PY);
  pyodide.FS.writeFile("/home/pyodide/.bdai/bdai_mpl_backend.py", BACKEND_PY);
  pyodide.runPython(SETUP_PY);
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
    // Load the packages the code imports, except IPython: Pyodide has a real
    // one (a dozen packages, several MB) whose display() can't show anything
    // here, so the stand-in in SETUP_PY is used instead.
    const imports = pyodide.pyimport("pyodide.code").find_imports(code).toJs()
      .filter((name) => name !== "IPython" && !name.startsWith("IPython."));
    await pyodide.loadPackagesFromImports(imports.map((name) => `import ${name}`).join("\n"), {
      messageCallback: (text) => postMessage({ id, type: "status", text }),
      errorCallback: (text) => postMessage({ id, type: "err", text }),
    });
    await pyodide.runPythonAsync(code, { globals: namespace, filename: "example.py" });
    pyodide.runPython("import bdai_display\nbdai_display.flush_figures()");
    endOutput();
    postMessage({ id, type: "done", ms: Math.round(performance.now() - started) });
  } catch (error) {
    endOutput();
    postMessage({ id, type: "error", text: cleanTraceback(String((error && error.message) || error)) });
  }
};
