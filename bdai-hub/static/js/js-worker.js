/**
 * js-worker.js -- runs the Code Playground's JavaScript tab.
 *
 * The code runs in a Web Worker, a separate thread: an endless loop can't
 * freeze the page, and Stop simply ends the worker.  console.log and its
 * friends are replaced so their output goes to the playground's console.
 *
 * prompt() and input() ask in the console, like a terminal.  The worker
 * really stops and waits: it posts the question, then sleeps in
 * Atomics.wait() on memory it shares with the page until the answer is
 * written there (the same trick as python-worker.js).
 *
 * The worker has the page's origin, so its Content-Security-Policy (see
 * bdai/web/security.py) forbids every network request: code you paste here
 * can't call the Hub's API with your login.  It may use eval, which is how
 * your code is run.
 *
 * Messages in:  { type: "stdin", buffer }   the shared answer buffer:
 *               Int32 [0] = 0 waiting, 1 answered, 2 no answer; Int32 [1] =
 *               the answer's length in bytes; the bytes from offset 8
 *               { id, code }                run this code
 * Messages out: { id, type: "log", level, text }   level: log, info, warn, error, debug
 *               { id, type: "input", prompt }      prompt()/input() is waiting
 *               { id, type: "clear" }              console.clear()
 *               { id, type: "done", ms }  |  { id, type: "error", text, line }
 */

let current = null;
let inputFlag = null;
let inputBytes = null;
const decoder = new TextDecoder();
const send = (msg) => postMessage({ id: current, ...msg });

// ------------------------------------------------------------------ inspect
// Show a value the way a browser console would, as plain text.
function inspect(value, depth = 0, seen = new Set()) {
  const type = typeof value;
  if (value === null) return "null";
  if (type === "undefined") return "undefined";
  if (type === "string") return depth ? JSON.stringify(value) : value;
  if (type === "number" || type === "boolean") return Object.is(value, -0) ? "-0" : String(value);
  if (type === "bigint") return `${value}n`;
  if (type === "symbol") return value.toString();
  if (type === "function") {
    const kind = /^class\b/.test(Function.prototype.toString.call(value)) ? "class" : "ƒ";
    return `[${kind} ${value.name || "(anonymous)"}]`;
  }
  if (value instanceof Error) return value.stack && depth === 0 ? cleanStack(value) : `${value.name}: ${value.message}`;
  if (seen.has(value)) return "[Circular]";
  if (depth > 3) return Array.isArray(value) ? "[Array]" : "[Object]";
  seen.add(value);
  try {
    const inner = (v) => inspect(v, depth + 1, seen);
    if (Array.isArray(value)) {
      const items = value.slice(0, 100).map(inner);
      if (value.length > 100) items.push(`… ${value.length - 100} more`);
      return `[${items.join(", ")}]`;
    }
    if (value instanceof Map) {
      return `Map(${value.size}) {${[...value].slice(0, 50).map(([k, v]) => `${inner(k)} => ${inner(v)}`).join(", ")}}`;
    }
    if (value instanceof Set) return `Set(${value.size}) {${[...value].slice(0, 50).map(inner).join(", ")}}`;
    if (value instanceof Date) return isNaN(value) ? "Invalid Date" : value.toISOString();
    if (value instanceof RegExp) return String(value);
    if (value instanceof Promise) return "Promise {…}";
    if (ArrayBuffer.isView(value)) return `${value.constructor.name}(${value.length}) [${[...value].slice(0, 50).join(", ")}]`;
    const name = value.constructor && value.constructor !== Object ? `${value.constructor.name} ` : "";
    const keys = Object.keys(value);
    const parts = keys.slice(0, 50).map((k) => `${/^[A-Za-z_$][\w$]*$/.test(k) ? k : JSON.stringify(k)}: ${inner(value[k])}`);
    if (keys.length > 50) parts.push(`… ${keys.length - 50} more`);
    return `${name}{${parts.length ? ` ${parts.join(", ")} ` : ""}}`;
  } finally {
    seen.delete(value);
  }
}

// printf-style %s %d %i %f %o %O %j, then the rest separated by spaces.
function format(args) {
  if (typeof args[0] === "string" && /%[sdifoOjc%]/.test(args[0])) {
    let i = 1;
    const head = args[0].replace(/%([sdifoOjc%])/g, (m, f) => {
      if (f === "%") return "%";
      if (i >= args.length) return m;
      const v = args[i++];
      if (f === "s") return typeof v === "string" ? v : inspect(v, 1);
      if (f === "d" || f === "i") return String(parseInt(v, 10));
      if (f === "f") return String(parseFloat(v));
      if (f === "c") return "";                       // CSS styling: ignored here
      return inspect(v, 1);
    });
    return [head, ...args.slice(i).map((a) => inspect(a))].join(" ");
  }
  return args.map((a) => inspect(a)).join(" ");
}

// The line in YOUR code: an AsyncFunction body starts two lines into its source.
function lineOf(error) {
  const m = /<anonymous>:(\d+):(\d+)/.exec(error && error.stack || "");
  return m ? Math.max(1, Number(m[1]) - 2) : null;
}

function cleanStack(error) {
  const line = lineOf(error);
  return `${error.name}: ${error.message}${line ? ` (line ${line})` : ""}`;
}

// ------------------------------------------------------------------ console
const counts = new Map();
const timers = new Map();
let groupDepth = 0;
const log = (level) => (...args) => send({ type: "log", level, text: "  ".repeat(groupDepth) + format(args) });
const fakeConsole = {
  log: log("log"), info: log("info"), warn: log("warn"), error: log("error"), debug: log("debug"),
  trace: log("log"),
  dir: (v) => send({ type: "log", level: "log", text: inspect(v, 1) }),
  table: (data) => {
    if (!data || typeof data !== "object") return fakeConsole.log(data);
    const rows = Object.entries(data);
    const cols = [...new Set(rows.flatMap(([, r]) => (r && typeof r === "object" ? Object.keys(r) : ["Values"])))];
    const cell = (r, c) => (r && typeof r === "object" ? (c in r ? inspect(r[c], 1) : "") : c === "Values" ? inspect(r, 1) : "");
    const table = [["(index)", ...cols], ...rows.map(([k, r]) => [k, ...cols.map((c) => cell(r, c))])];
    const widths = table[0].map((_, j) => Math.max(...table.map((row) => String(row[j]).length)));
    const line = (row) => row.map((v, j) => String(v).padEnd(widths[j])).join(" │ ");
    send({ type: "log", level: "log", text: [line(table[0]), widths.map((w) => "─".repeat(w)).join("─┼─"), ...table.slice(1).map(line)].join("\n") });
  },
  clear: () => send({ type: "clear" }),
  count: (label = "default") => { counts.set(label, (counts.get(label) || 0) + 1); log("log")(`${label}: ${counts.get(label)}`); },
  countReset: (label = "default") => counts.delete(label),
  time: (label = "default") => timers.set(label, performance.now()),
  timeEnd: (label = "default") => {
    if (!timers.has(label)) return log("warn")(`Timer '${label}' does not exist`);
    log("log")(`${label}: ${(performance.now() - timers.get(label)).toFixed(3)} ms`);
    timers.delete(label);
  },
  timeLog: (label = "default", ...rest) => timers.has(label) && log("log")(`${label}: ${(performance.now() - timers.get(label)).toFixed(3)} ms`, ...rest),
  group: (...args) => { if (args.length) log("log")(...args); groupDepth++; },
  groupCollapsed: (...args) => { if (args.length) log("log")(...args); groupDepth++; },
  groupEnd: () => { groupDepth = Math.max(0, groupDepth - 1); },
  assert: (ok, ...args) => { if (!ok) log("error")("Assertion failed:", ...args); },
};
self.console = fakeConsole;

// ------------------------------------------------------------------ input
function ask(question = "") {
  if (!inputFlag) {
    log("error")("prompt() can't ask for an answer in this browser: the page isn't cross-origin isolated.");
    return null;
  }
  Atomics.store(inputFlag, 0, 0);
  send({ type: "input", prompt: String(question) });
  Atomics.wait(inputFlag, 0, 0);                    // sleeps until the page answers
  if (Atomics.load(inputFlag, 0) === 2) return null;
  return decoder.decode(inputBytes.slice(0, Atomics.load(inputFlag, 1)));
}
self.prompt = (question = "", _default) => ask(question);
self.input = (question = "") => ask(question);
self.alert = (message = "") => log("info")(String(message));
self.confirm = (question = "") => /^(y|yes|ok|true|1)$/i.test((ask(`${question} (y/n) `) || "").trim());

self.addEventListener("unhandledrejection", (event) => {
  event.preventDefault();
  const r = event.reason;
  send({ type: "log", level: "error", text: `Uncaught (in promise) ${r instanceof Error ? cleanStack(r) : inspect(r, 1)}` });
});
self.addEventListener("error", (event) => {
  event.preventDefault();
  send({ type: "log", level: "error", text: `Uncaught ${event.error ? cleanStack(event.error) : event.message}` });
});

// ------------------------------------------------------------------ run
const AsyncFunction = Object.getPrototypeOf(async function () {}).constructor;

self.onmessage = async (event) => {
  const data = event.data || {};
  if (data.type === "stdin") {
    inputFlag = new Int32Array(data.buffer, 0, 2);
    inputBytes = new Uint8Array(data.buffer, 8);
    return;
  }
  current = data.id;
  const started = performance.now();
  try {
    await new AsyncFunction(data.code)();          // top-level await works
    send({ type: "done", ms: Math.round(performance.now() - started) });
  } catch (error) {
    if (error instanceof Error) send({ type: "error", text: cleanStack(error), line: lineOf(error) });
    else send({ type: "error", text: `Uncaught ${inspect(error, 1)}` });
  }
};
