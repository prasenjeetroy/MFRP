/**
 * apps/api.js -- API Explorer: a mini "Postman" for this server.
 *
 * The route list comes from GET /api/system/routes, which reads the
 * router's table at runtime -- the documentation can never go stale.
 */

import { api } from "../core/api.js";
import { h, mount as fill, busy, segmented } from "../core/dom.js";
import { icon } from "../core/icons.js";
import { highlight } from "../core/highlight.js";

const SAMPLE_BODIES = {
  "/api/ml/train": { algorithm: "tree", dataset: "iris", params: { max_depth: 3 }, test_size: 0.25, scale: true },
  "/api/dsl/run": { source: 'print("Hello from the API!")\nprint(evaluate(train("knn", dataset("iris")), dataset("iris")))' },
  "/api/ml/text": { text: "This API explorer is really helpful!" },
  "/api/notes": { title: "Created from the API Explorer", body: "Hello **API**", tags: "api" },
  "/api/tasks": { title: "Learn REST verbs", priority: 1 },
  "/api/ml/cluster": { dataset: "iris", k: 3 },
  "/api/ml/playground": { dataset: "xor", hidden_layers: [4], epochs: 60 },
  "/api/dsl/inspect": { source: "let x = 1 + 2 * 3" },
};

export async function mount(root) {
  const { routes } = await api.get("/api/system/routes");
  let filter = "all";
  const search = h("input", { class: "input", type: "search", placeholder: "Filter routes…" });
  const listHost = h("div");
  const method = h("select", { class: "select", style: { width: "110px" } }, ["GET", "POST", "PUT", "DELETE"].map((m) => h("option", {}, m)));
  const path = h("input", { class: "input mono", value: "/api/system/health" });
  const body = h("textarea", { class: "textarea mono", placeholder: "JSON body (for POST / PUT)" });
  const responseHost = h("div");
  const sendBtn = h("button", { class: "btn primary", onClick: () => busy(sendBtn, send) }, icon("play"), "Send");

  root.append(
    h("div", { class: "page-head" }, h("div", {}, h("h1", {}, "API Explorer"),
      h("p", { class: "sub" }, `This server exposes ${routes.length} REST endpoints. The browser apps are just clients of this API — so is curl, Python's requests, or a mobile app.`))),
    h("div", { class: "split-wide" },
      h("section", { class: "card flush" },
        h("div", { class: "row", style: { padding: "12px" } }, h("div", { class: "grow" }, search),
          segmented([["all", "All"], ["GET", "GET"], ["POST", "POST"], ["PUT", "PUT"], ["DELETE", "DELETE"]], filter, (v) => { filter = v; renderList(); })),
        listHost),
      h("div", { class: "stack sticky" },
        h("section", { class: "card api-console" },
          h("div", { class: "card-head" }, h("h3", {}, "Request")),
          h("div", { class: "input-group", style: { marginBottom: "10px" } }, method, path),
          body,
          h("div", { class: "row", style: { marginTop: "10px", justifyContent: "flex-end" } }, sendBtn),
          h("p", { class: "tiny faint", style: { marginTop: "8px" } }, "Requests carry your session cookie, so they act as you. Replace <params> in paths with real values.")),
        h("section", { class: "card" }, h("div", { class: "card-head" }, h("h3", {}, "Response")), responseHost),
        h("section", { class: "card small" }, h("div", { class: "card-head" }, h("h3", {}, "Same call with curl")),
          h("pre", { class: "code", style: { fontSize: "0.72rem", whiteSpace: "pre-wrap" } },
            `# 1. log in and store the cookie\ncurl -c jar.txt -H "Content-Type: application/json" \\\n  -d '{"username":"you","password":"…"}' \\\n  ${location.origin}/api/auth/login\n\n# 2. call any endpoint with it\ncurl -b jar.txt ${location.origin}/api/dashboard`)))));

  search.addEventListener("input", renderList);

  function renderList() {
    const q = search.value.toLowerCase();
    const shown = routes.filter((r) => (filter === "all" || r.method === filter) && `${r.path} ${r.summary}`.toLowerCase().includes(q));
    const groups = {};
    shown.forEach((r) => (groups[r.module] ||= []).push(r));
    fill(listHost, Object.entries(groups).map(([mod, rs]) => h("div", {},
      h("div", { class: "section-label", style: { padding: "10px 12px 0" } }, mod.replace("_api", "")),
      rs.map((r) => h("div", { class: "route-row", style: { cursor: "pointer" }, onClick: () => choose(r) },
        h("span", { class: `method ${r.method}` }, r.method),
        h("span", { class: "path", title: r.path }, r.path),
        h("span", { class: "sum", title: r.summary }, r.summary),
        h("span", { class: "flags row", style: { gap: "4px" } },
          r.admin ? h("span", { class: "badge warn" }, "admin") : r.auth ? h("span", { class: "badge", title: "Requires login" }, icon("lock", 11)) : h("span", { class: "badge good" }, "public")))))));
  }

  function choose(r) {
    method.value = r.method;
    path.value = r.path.replace("<int:model_id>", "1").replace("<slug:name>", "iris").replace("<slug:slug>", "01-welcome");
    body.value = r.method === "POST" || r.method === "PUT" ? JSON.stringify(SAMPLE_BODIES[r.path] || {}, null, 2) : "";
  }

  async function send() {
    let payload;
    if (body.value.trim() && method.value !== "GET") {
      try { payload = JSON.parse(body.value); } catch (e) {
        return fill(responseHost, h("div", { class: "callout bad" }, icon("alert"), `Body is not valid JSON: ${e.message}`));
      }
    }
    const started = performance.now();
    const res = await fetch(path.value, {
      method: method.value,
      headers: { "X-Requested-With": "fetch", ...(payload !== undefined ? { "Content-Type": "application/json" } : {}) },
      body: payload !== undefined ? JSON.stringify(payload) : undefined,
    });
    const ms = Math.round(performance.now() - started);
    const text = await res.text();
    let pretty = text;
    try { pretty = JSON.stringify(JSON.parse(text), null, 2); } catch { /* not JSON */ }
    const ok = res.ok;
    fill(responseHost,
      h("div", { class: "row", style: { marginBottom: "8px" } },
        h("span", { class: `badge ${ok ? "good" : "bad"}` }, icon(ok ? "check" : "alert", 12), `${res.status} ${res.statusText}`),
        h("span", { class: "badge" }, `${ms} ms`), h("span", { class: "badge" }, `${text.length.toLocaleString()} bytes`)),
      h("pre", { class: "code response-box", html: highlight(pretty.length > 40000 ? pretty.slice(0, 40000) + "\n…truncated" : pretty, "js") }));
  }

  renderList();
}
