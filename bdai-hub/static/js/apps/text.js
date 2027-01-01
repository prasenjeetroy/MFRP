/**
 * apps/text.js -- Text AI: sentiment analysis you can see inside of.
 *
 * Many AI demos are black boxes.  Here the server returns the EVIDENCE:
 * for each known word, log P(word|positive) - log P(word|negative).
 * Positive numbers pushed the verdict toward "positive", negative toward
 * "negative".  That's model interpretability in its simplest form.
 */

import { api } from "../core/api.js";
import { h, mount as fill, fmt, busy, debounce } from "../core/dom.js";
import { icon } from "../core/icons.js";
import { BarChart } from "../core/charts.js";

const SAMPLES = [
  "The new dashboard is beautiful and the server responds instantly. Great work!",
  "Login keeps crashing and support never answered. Very frustrating experience.",
  "The lesson on neural networks was clear. The exercises were a bit slow though.",
];

export function mount(root) {
  const input = h("textarea", { class: "textarea", style: { minHeight: "150px" }, placeholder: "Type or paste any English text…" }, SAMPLES[0]);
  const out = h("div", { class: "stack" });
  const btn = h("button", { class: "btn primary", onClick: () => busy(btn, analyze) }, icon("sparkle"), "Analyze");
  const live = h("input", { type: "checkbox", checked: true });

  root.append(
    h("div", { class: "page-head" }, h("div", {}, h("h1", {}, "Text AI"),
      h("p", { class: "sub" }, "A bag-of-words Naive Bayes sentiment model, trained on a small labelled corpus when the server starts. Watch which words drive each decision."))),
    h("div", { class: "split-wide" },
      h("div", { class: "stack" },
        h("section", { class: "card" }, input,
          h("div", { class: "row between", style: { marginTop: "10px" } },
            h("div", { class: "row" }, SAMPLES.map((t, i) => h("button", { class: "btn sm ghost", onClick: () => { input.value = t; analyze(); } }, `Sample ${i + 1}`))),
            h("div", { class: "row" }, h("label", { class: "check" }, live, "live"), btn))),
        out),
      h("section", { class: "card small" }, h("div", { class: "card-head" }, h("h3", {}, "How it works")),
        h("ol", { style: { paddingLeft: "18px", margin: 0 }, class: "muted" },
          h("li", {}, h("b", {}, "Tokenise: "), "lower-case, split into words, drop stop-words like “the”."),
          h("li", {}, h("b", {}, "Vectorise: "), "count each vocabulary word and word-pair (bigram)."),
          h("li", {}, h("b", {}, "Score: "), "add log-probabilities of each word under each class (Bayes' theorem)."),
          h("li", {}, h("b", {}, "Normalise: "), "softmax the two scores into probabilities.")),
        h("p", { class: "tiny faint", style: { marginTop: "12px" } }, "Limitations worth noticing: tiny vocabulary, no understanding of sarcasm, and “not good” only works if that bigram was in training. Modern transformers learn context instead of counting words."))));

  input.addEventListener("input", debounce(() => live.checked && analyze(), 450));

  async function analyze() {
    const text = input.value.trim();
    if (!text) return;
    try {
      render(await api.post("/api/ml/text", { text }));
    } catch (err) {
      fill(out, h("div", { class: "callout bad" }, icon("alert"), err.message));
    }
  }

  function render(r) {
    const termsEl = h("div");
    fill(out,
      h("section", { class: "card glow" },
        h("div", { class: "row between" },
          h("div", { class: `sentiment-big ${r.label}` }, icon(r.label === "positive" ? "smile" : "frown"),
            h("div", {}, h("div", { class: "label" }, r.label), h("div", { class: "muted small" }, `${fmt.pct(r.confidence)} confident`))),
          h("div", { style: { minWidth: "220px" } }, Object.entries(r.probabilities).map(([k, v]) =>
            h("div", { class: "bar-meter", style: { gridTemplateColumns: "70px 1fr 50px" } }, h("span", {}, k),
              h("div", { class: "track" }, h("div", { class: "fill", style: { width: `${v * 100}%`, background: k === "positive" ? "var(--good)" : "var(--bad)" } })),
              h("span", { class: "v" }, fmt.pct(v, 0)))))),
        r.note ? h("div", { class: "callout warn", style: { marginTop: "12px" } }, icon("alert"), r.note) : null),
      h("div", { class: "grid grid-2" },
        h("section", { class: "card" }, h("div", { class: "card-head" }, h("h3", {}, "Evidence"), h("span", { class: "hint" }, "log-likelihood ratio")),
          r.evidence.length ? h("div", {}, r.evidence.map((e) => h("span", { class: `word-chip ${e.weight >= 0 ? "pos" : "neg"}` },
            h("span", { class: "w" }, e.weight >= 0 ? "+" : "−"), e.term, h("span", { class: "faint" }, Math.abs(e.weight).toFixed(2)))))
            : h("div", { class: "faint small" }, "No word from the training vocabulary was found.")),
        h("section", { class: "card" }, h("div", { class: "card-head" }, h("h3", {}, "Statistics")),
          h("div", { class: "metric-row" }, Object.entries(r.stats).map(([k, v]) =>
            h("div", { class: "metric" }, h("div", { class: "label" }, k.replace(/_/g, " ")), h("div", { class: "value", style: { fontSize: "1.1rem" } }, v)))))),
      h("div", { class: "grid grid-2" },
        h("section", { class: "card" }, h("div", { class: "card-head" }, h("h3", {}, "Per sentence")),
          r.sentences.map((s) => h("div", { class: "sentence-row" },
            h("span", { class: `badge ${s.label === "positive" ? "good" : "bad"}` }, icon(s.label === "positive" ? "smile" : "frown", 12), s.label),
            h("span", {}, s.text)))),
        h("section", { class: "card" }, h("div", { class: "card-head" }, h("h3", {}, "Top terms")), termsEl,
          h("div", { class: "tiny faint", style: { marginTop: "8px" } }, "Tokens: ", r.tokens.join(" · ")))));
    if (r.top_terms.length) new BarChart(termsEl, { labels: r.top_terms.map((t) => t[0]), values: r.top_terms.map((t) => t[1]), height: 200, format: (v) => `${v}×` });
  }

  analyze();
}
