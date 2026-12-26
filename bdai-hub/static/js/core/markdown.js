/**
 * core/markdown.js -- A compact Markdown -> HTML renderer for lessons & notes.
 *
 * Supports: # headings, paragraphs, **bold**, *italic*, `code`, ```fenced
 * code``` (with syntax highlighting), > quotes, - / 1. lists, | tables |,
 * --- rules, [links](url) and ![images](url).
 *
 * Code blocks tagged ```bdai get a "Run in DSL Studio" button.  With
 * { pythonRun: true } (the Academy), blocks tagged ```python run get a
 * "Run Python" button and an output area; apps/learn.js runs them.
 *
 * The approach: split into BLOCKS line by line (a small state machine), then
 * apply INLINE rules inside each block.  Everything is HTML-escaped first,
 * and link URLs are restricted to safe schemes, so notes typed by a user can
 * never inject scripts.
 */

import { escapeHtml } from "./dom.js";
import { highlight } from "./highlight.js";

function safeUrl(url) {
  const u = url.trim();
  return /^(https?:|mailto:|#|\/)/i.test(u) ? u : "#";
}

export function slugify(text) {
  return text.toLowerCase().replace(/<[^>]+>/g, "").replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");
}

export function inline(text) {
  const codes = [];
  let s = escapeHtml(text).replace(/`([^`]+)`/g, (_, c) => {
    codes.push(c);
    return `\u0000${codes.length - 1}\u0000`; // protect code spans from other rules
  });
  s = s
    .replace(/!\[([^\]]*)\]\(([^)\s]+)\)/g, (_, alt, url) => `<img alt="${alt}" src="${safeUrl(url)}">`)
    .replace(/\[([^\]]+)\]\(([^)\s]+)\)/g, (_, label, url) => {
      const href = safeUrl(url);
      const ext = /^https?:/i.test(href) ? ' target="_blank" rel="noopener noreferrer"' : "";
      return `<a href="${href}"${ext}>${label}</a>`;
    })
    .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
    .replace(/(^|[^*\w])\*([^*\n]+)\*(?!\w)/g, "$1<em>$2</em>")
    .replace(/(^|\W)_([^_\n]+)_(?!\w)/g, "$1<em>$2</em>")
    .replace(/~~([^~]+)~~/g, "<del>$1</del>");
  return s.replace(/\u0000(\d+)\u0000/g, (_, i) => `<code>${codes[+i]}</code>`);
}

/**
 * Render markdown.  Returns { html, headings } where headings feed the
 * lesson's table of contents.
 */
export function renderMarkdown(src, options = {}) {
  const lines = src.replace(/\r\n?/g, "\n").split("\n");
  const out = [];
  const headings = [];
  let i = 0;

  const isBlank = (l) => !l.trim();
  const startsBlock = (l) => /^(#{1,6}\s|```|>|\s*[-*+]\s|\s*\d+\.\s|\||---\s*$|\*\*\*\s*$)/.test(l);

  while (i < lines.length) {
    const line = lines[i];
    if (isBlank(line)) { i++; continue; }

    // fenced code block
    const fence = line.match(/^```\s*([\w+-]*)(.*)$/);
    if (fence) {
      const lang = fence[1] || "";
      const flags = fence[2].trim().toLowerCase().split(/\s+/);
      const body = [];
      i++;
      while (i < lines.length && !lines[i].startsWith("```")) body.push(lines[i++]);
      i++;
      const code = body.join("\n");
      const runnable = ["bdai", "dsl"].includes(lang.toLowerCase()) && !flags.includes("norun");
      if (options.pythonRun && lang.toLowerCase() === "python" && flags.includes("run")) {
        out.push(`<div class="py-block" data-py="${escapeHtml(encodeURIComponent(code))}">` +
          `<pre class="code" data-lang="python"><code>${highlight(code, lang)}</code></pre>` +
          `<div class="code-run"><button class="btn sm" data-py-run>▶ Run Python</button></div>` +
          `<pre class="py-out" hidden></pre></div>`);
        continue;
      }
      out.push(`<pre class="code" data-lang="${escapeHtml(lang)}"><code>${highlight(code, lang)}</code></pre>` +
        (runnable ? `<div class="code-run"><button class="btn sm" data-run="${escapeHtml(encodeURIComponent(code))}">${escapeHtml(options.runLabel || "▶ Run in DSL Studio")}</button></div>` : ""));
      continue;
    }

    // heading
    const hm = line.match(/^(#{1,6})\s+(.*)$/);
    if (hm) {
      const level = hm[1].length;
      const html = inline(hm[2]);
      const id = slugify(hm[2]);
      if (level <= 3) headings.push({ level, text: hm[2].replace(/[`*]/g, ""), id });
      out.push(`<h${level} id="${id}">${html}</h${level}>`);
      i++;
      continue;
    }

    // horizontal rule
    if (/^(---|\*\*\*)\s*$/.test(line)) { out.push("<hr>"); i++; continue; }

    // blockquote (recursive: the quote can contain any markdown)
    if (line.startsWith(">")) {
      const body = [];
      while (i < lines.length && lines[i].startsWith(">")) body.push(lines[i++].replace(/^>\s?/, ""));
      out.push(`<blockquote>${renderMarkdown(body.join("\n"), options).html}</blockquote>`);
      continue;
    }

    // table
    if (line.startsWith("|") && i + 1 < lines.length && /^\|?\s*:?-+/.test(lines[i + 1])) {
      const cells = (l) => l.trim().replace(/^\||\|$/g, "").split("|").map((c) => c.trim());
      const head = cells(line);
      i += 2;
      const rows = [];
      while (i < lines.length && lines[i].startsWith("|")) rows.push(cells(lines[i++]));
      out.push(`<table><thead><tr>${head.map((c) => `<th>${inline(c)}</th>`).join("")}</tr></thead><tbody>` +
        rows.map((r) => `<tr>${r.map((c) => `<td>${inline(c)}</td>`).join("")}</tr>`).join("") + "</tbody></table>");
      continue;
    }

    // lists (one level, with continuation lines)
    const lm = line.match(/^\s*([-*+]|\d+\.)\s+/);
    if (lm) {
      const ordered = /\d/.test(lm[1]);
      const items = [];
      while (i < lines.length) {
        const m = lines[i].match(/^\s*([-*+]|\d+\.)\s+(.*)$/);
        if (m && /\d/.test(m[1]) === ordered) { items.push(m[2]); i++; }
        else if (!isBlank(lines[i]) && /^\s{2,}/.test(lines[i]) && items.length) { items[items.length - 1] += " " + lines[i].trim(); i++; }
        else break;
      }
      const tag = ordered ? "ol" : "ul";
      out.push(`<${tag}>${items.map((it) => {
        const task = it.match(/^\[([ xX])\]\s+(.*)$/);
        return task ? `<li>${task[1] === " " ? "☐" : "☑"} ${inline(task[2])}</li>` : `<li>${inline(it)}</li>`;
      }).join("")}</${tag}>`);
      continue;
    }

    // paragraph: gather lines until a blank line or another block starts
    const para = [];
    while (i < lines.length && !isBlank(lines[i]) && !(para.length && startsBlock(lines[i]))) para.push(lines[i++]);
    out.push(`<p>${inline(para.join(" "))}</p>`);
  }
  return { html: out.join("\n"), headings };
}
