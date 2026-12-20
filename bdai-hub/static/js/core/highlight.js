/**
 * core/highlight.js -- Syntax highlighting for BDAI Script, Python, JS & more.
 *
 * A highlighter is a mini LEXER (compare bdai/dsl/lexer.py): it scans the
 * text with one big regular expression whose alternatives are the token
 * kinds, and wraps each match in a <span class="tok-...">.
 *
 * Output is HTML, so every piece of source text is escaped first.
 */

import { escapeHtml } from "./dom.js";

const LANGS = {
  bdai: {
    keywords: "let const define return if elif else while for in break continue and or not group module start end use import from as after delay blink loop input_type terminate",
    constants: "true false null None True False pi e self err",
    builtins: "print clr_scrn time clock len range map filter reduce sort dataset datasets train predict evaluate split shuffle head describe chart table explain confusion cross_validate tune kmeans pca sentiment tokenize scale select where format pct round mean sum min max std sqrt str num int float bool list set dict matrix identity zeros sorted reversed any all chr ord divmod bin oct hex isinstance input help keys values push pop zip enumerate Error ZeroDivisionError ValueError TypeError IndexError KeyError NameError AttributeError EOFError AssertionError ImportError",
    comment: "#",
  },
  python: {
    keywords: "def return if elif else while for in break continue and or not import from as class with try except finally raise lambda yield pass global nonlocal assert is async await del",
    constants: "True False None self cls",
    builtins: "print len range map filter sorted list dict set tuple str int float bool sum min max abs zip enumerate isinstance super open type round",
    comment: "#",
  },
  js: {
    keywords: "const let var function return if else for while of in break continue new class extends import export from default async await try catch finally throw typeof instanceof",
    constants: "true false null undefined this",
    builtins: "console document window fetch JSON Math Object Array Promise Map Set",
    comment: "//",
  },
  sql: {
    keywords: "select from where insert into values update set delete create table primary key not null unique references on and or order by desc asc limit join group having as index integer text real default",
    constants: "null",
    builtins: "count sum avg max min",
    comment: "--",
    caseInsensitive: true,
  },
};
LANGS.javascript = LANGS.js;
LANGS.py = LANGS.python;
LANGS.dsl = LANGS.bdai;

const cache = {};

function compile(lang) {
  if (cache[lang]) return cache[lang];
  const spec = LANGS[lang];
  const com = spec.comment.replace(/[/]/g, "\\/");
  const re = new RegExp([
    `(${com}.*)`,                                     // 1 comment
    `((?:\\b[tfrbTFRB]{1,2})?"(?:\\\\.|[^"\\\\\\n])*"|(?:\\b[tfrbTFRB]{1,2})?'(?:\\\\.|[^'\\\\\\n])*'|\`(?:\\\\.|[^\`\\\\])*\`)`, // 2 string
    `(\\b\\d[\\d_]*(?:\\.\\d+)?(?:e[+-]?\\d+)?\\b)`,  // 3 number
    `(@\\w+)`,                                        // 4 decorator
    `([A-Za-z_]\\w*)`,                                // 5 word
    `(\\*\\{\\{|\\}\\}\\*|==>|\\|>|=>|==|!=|<=|>=|\\*\\*|[-+*/%=<>!?@])`,    // 6 operator
  ].join("|"), "g" + (spec.caseInsensitive ? "i" : ""));
  const norm = (s) => (spec.caseInsensitive ? s.toLowerCase() : s);
  cache[lang] = {
    re,
    kw: new Set(spec.keywords.split(" ")),
    consts: new Set(spec.constants.split(" ")),
    bi: new Set(spec.builtins.split(" ")),
    norm,
  };
  return cache[lang];
}

export function highlight(code, lang = "bdai") {
  lang = (lang || "").toLowerCase();
  if (!LANGS[lang]) return escapeHtml(code);
  const { re, kw, consts, bi, norm } = compile(lang);
  let out = "", last = 0;
  re.lastIndex = 0;
  for (let m; (m = re.exec(code)); ) {
    out += escapeHtml(code.slice(last, m.index));
    last = re.lastIndex;
    const text = escapeHtml(m[0]);
    let cls = null;
    if (m[1]) cls = "com";
    else if (m[2]) cls = "str";
    else if (m[3]) cls = "num";
    else if (m[4]) cls = "dec";
    else if (m[5]) {
      const w = norm(m[5]);
      if (kw.has(w)) cls = "kw";
      else if (consts.has(w)) cls = "const";
      else if (bi.has(w)) cls = "bi";
      else if (code[last] === "(") cls = "fn";
    } else if (m[6]) cls = "op";
    out += cls ? `<span class="tok-${cls}">${text}</span>` : text;
    if (m[0].length === 0) re.lastIndex++;
  }
  return out + escapeHtml(code.slice(last));
}
