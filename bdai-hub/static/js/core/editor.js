/**
 * core/editor.js -- a small code editor for the Code Playground.
 *
 * The same trick as DSL Studio: you type into a real <textarea> (so undo,
 * selection, IME and accessibility just work) whose text is invisible, over a
 * <pre> that shows the same text with syntax colours.
 *
 *   Tab / Shift+Tab   indent or unindent the line (or every selected line)
 *   Enter             keeps the indentation, one level more after : { [ ( or <tag>
 *   ( [ { " ' `       add their closing partner; typing the closer steps over it
 *   Ctrl+Enter        runs the code (onRun)
 */

import { h } from "./dom.js";
import { highlight } from "./highlight.js";

const PAIRS = { "(": ")", "[": "]", "{": "}", '"': '"', "'": "'", "`": "`" };
const CLOSERS = ")]}";

export function codeEditor({ lang, value = "", label = "Code", onChange, onRun }) {
  const textarea = h("textarea", { spellcheck: false, autocapitalize: "off", autocomplete: "off", autocorrect: "off",
    writingsuggestions: "false", "data-gramm": "false", "data-gramm_editor": "false", "data-enable-grammarly": "false",
    "aria-label": label });
  const pre = h("pre", { "aria-hidden": "true" });
  const gutter = h("div", { class: "gutter" });
  const layers = h("div", { class: "layers" }, pre, textarea);
  const el = h("div", { class: "editor" }, gutter, layers);
  let lines = 0;

  const indentUnit = () => (lang === "python" ? "    " : "  ");

  function sync() {
    const code = textarea.value;
    pre.innerHTML = highlight(code, lang) + "\n";
    const n = code.split("\n").length;
    if (n !== lines) {
      lines = n;
      gutter.replaceChildren(...Array.from({ length: n }, (_, i) => h("div", {}, i + 1)));
    }
    textarea.style.height = "auto";
    textarea.style.height = `${Math.max(textarea.scrollHeight, layers.clientHeight)}px`;
    textarea.style.width = "auto";
    textarea.style.width = `${Math.max(textarea.scrollWidth, layers.clientWidth)}px`;
  }

  function changed() {
    sync();
    onChange?.(textarea.value);
  }

  // Replace a..b with `text`, caret `caret` characters into it; keeps undo.
  function insertText(text, a, b, caret = text.length) {
    textarea.focus();
    textarea.setSelectionRange(a, b);
    if (!document.execCommand?.("insertText", false, text)) textarea.setRangeText(text, a, b, "end");
    textarea.setSelectionRange(a + caret, a + caret);
    changed();
  }

  textarea.addEventListener("input", changed);
  layers.addEventListener("scroll", () => { gutter.scrollTop = layers.scrollTop; });

  textarea.addEventListener("keydown", (e) => {
    const { selectionStart: a, selectionEnd: b, value: text } = textarea;
    const prev = text[a - 1], next = text[a];
    const lineStart = text.lastIndexOf("\n", a - 1) + 1;
    if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
      e.preventDefault();
      onRun?.();
      return;
    }
    if (e.ctrlKey || e.metaKey || e.altKey || e.isComposing) return;
    if (e.key === "Tab") {
      e.preventDefault();
      const unit = indentUnit();
      if (a === b && !e.shiftKey) { insertText(unit, a, b); return; }
      const blockStart = lineStart;
      const blockEnd = text.indexOf("\n", b - (b > a && text[b - 1] === "\n" ? 1 : 0));
      const end = blockEnd === -1 ? text.length : blockEnd;
      const block = text.slice(blockStart, end).split("\n");
      const changedBlock = block.map((line) => (e.shiftKey
        ? line.replace(new RegExp(`^ {1,${unit.length}}|^\\t`), "")
        : unit + line)).join("\n");
      insertText(changedBlock, blockStart, end);
      textarea.setSelectionRange(blockStart, blockStart + changedBlock.length);
      return;
    }
    if (e.key === "Enter") {
      e.preventDefault();
      const line = text.slice(lineStart, a);
      const indent = /^[ \t]*/.exec(line)[0];
      const trimmed = line.trimEnd();
      const opens = lang === "python" ? /:$/.test(trimmed) || /[([{]$/.test(trimmed)
        : lang === "html" ? /<([a-zA-Z][\w-]*)(?:\s[^<>]*)?>$/.test(trimmed) && !/<(br|hr|img|input|meta|link|area|base|col|embed|source|track|wbr)\b/i.test(trimmed.slice(trimmed.lastIndexOf("<")))
        : /[([{]$/.test(trimmed);
      const inner = opens ? indent + indentUnit() : indent;
      if (a === b && PAIRS[prev] && PAIRS[prev] === next && CLOSERS.includes(next)) {
        insertText(`\n${inner}\n${indent}`, a, b, inner.length + 1);   // { | }  ->  three lines
      } else if (lang === "html" && opens && a === b && text.slice(a).startsWith("</")) {
        insertText(`\n${inner}\n${indent}`, a, b, inner.length + 1);   // <div>|</div>
      } else {
        insertText(`\n${inner}`, a, b);
      }
      return;
    }
    if (e.key === "Backspace" && a === b && PAIRS[prev] && PAIRS[prev] === next) {
      e.preventDefault();
      insertText("", a - 1, a + 1, 0);                                  // (|) -> |
      return;
    }
    if (CLOSERS.includes(e.key) && a === b && next === e.key) {
      e.preventDefault();
      textarea.setSelectionRange(a + 1, a + 1);                         // step over the closer
      return;
    }
    if (PAIRS[e.key] && !(lang === "html" && e.key !== '"')) {
      const quote = PAIRS[e.key] === e.key;
      if (quote && next === e.key && a === b) {                         // step over a closing quote
        e.preventDefault();
        textarea.setSelectionRange(a + 1, a + 1);
        return;
      }
      if (quote && a === b && (/\w/.test(prev || "") || /\w/.test(next || ""))) return;   // it's / don't
      if (!quote && a === b && next && /\w/.test(next)) return;         // (word: no partner
      e.preventDefault();
      insertText(e.key + text.slice(a, b) + PAIRS[e.key], a, b, 1 + (b - a));
    }
  });

  textarea.value = value;
  requestAnimationFrame(sync);
  new ResizeObserver(() => sync()).observe(layers);

  return {
    el,
    get value() { return textarea.value; },
    set value(v) { textarea.value = v; sync(); },
    focus() { textarea.focus(); },
    refresh: sync,
  };
}
