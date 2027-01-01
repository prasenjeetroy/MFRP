/**
 * core/htmlframe.js -- show a web page that a program made, in the output.
 *
 * Used for html(...) in BDAI Script and display(HTML(...)) in Python.  The
 * page goes into play-frame.html (the Code Playground's preview) inside an
 * <iframe sandbox="allow-scripts ..."> WITHOUT allow-same-origin: its scripts
 * run, so it can be interactive, but with an opaque origin it can't read the
 * Hub's cookies, storage or pages.
 *
 * The frame says {type: "frame-ready"} when it can take the page, and then
 * {type: "size", height} whenever the page's height changes, so the frame
 * fits it (up to 600 px, unless a height was given).
 */

import { h } from "./dom.js";

const frames = new Set();      // { iframe, html, fixed }

addEventListener("message", (event) => {
  const data = event.data || {};
  for (const entry of frames) {
    if (!entry.iframe.isConnected && entry.seen) { frames.delete(entry); continue; }
    if (event.source !== entry.iframe.contentWindow) continue;
    entry.seen = true;
    if (data.type === "frame-ready") event.source.postMessage({ type: "render", html: entry.html }, "*");
    else if (data.type === "size" && !entry.fixed) {
      entry.iframe.style.height = `${Math.min(600, Math.max(40, Math.ceil(Number(data.height) || 0)))}px`;
    }
    return;
  }
});

export function htmlFrame(html, { height = 0, title = "Web page from your code" } = {}) {
  const iframe = h("iframe", {
    class: "html-frame", title, src: "/static/play-frame.html",
    sandbox: "allow-scripts allow-modals allow-forms allow-popups",
    style: { height: `${height || 60}px` },
  });
  frames.add({ iframe, html: String(html), fixed: Boolean(height), seen: false });
  return iframe;
}
