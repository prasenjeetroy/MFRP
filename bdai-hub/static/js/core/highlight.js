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
    keywords: "let const define return if elif else while for in break continue and or not interface module start end use import from as after delay animate loop input_type terminate try except finally err_name piecewise inline eqtn store remove once loopbl",
    constants: "true false null undefined NaN pi e inf self err",
    builtins: "print warn tuple JSON nq self_str returned reset stored blcntr inline_var inline_const terms TermError html plot plot3d requests algebra trig calc rdignum random rletter ritem lcode seed clr_scrn time clock len range map filter reduce sort reverse dataset datasets train predict evaluate split shuffle head describe chart table explain confusion cross_validate tune kmeans pca sentiment tokenize scale select where format pct round mean sum min max std variance mode sqrt root abs exp log log2 log10 sin cos tan asin acos atan atan2 sinh cosh tanh asinh acosh atanh sec csc cot erf gamma hypot degrees radians sign clamp floor ceil factorial gcd lcm comb perm is_prime primes factors divisors linspace poly_roots complex hyperbolic dual re im conj arg derivative gradient integral limit solve sigma product str num int float bool list set dict matrix identity zeros any all chr ord divmod bin oct hex isinstance help keys values push pop zip enumerate Error ZeroDivisionError ValueError TypeError IndexError KeyError NameError AttributeError EOFError AssertionError ImportError ConnectionError TimeoutError HTTPError FunctionReturnError StoreError",
    comment: "#",
    longComment: "\\/#[^]*?(?:#\\/|$(?![^]))",     // /# ... #/, over several lines
    numVar: true,      // n{name}: the number name held in a variable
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
    `(${spec.longComment ? spec.longComment + "|" : ""}${com}.*)`,  // 1 comment
    `((?:\\b[tfrbnTFRB]{1,2})?(?:'''[^]*?(?:'''|$(?![^]))|"""[^]*?(?:"""|$(?![^])))|(?:\\b[tfrbnTFRB]{1,2})?"(?:\\\\.|[^"\\\\\\n])*"|(?:\\b[tfrbnTFRB]{1,2})?'(?:\\\\.|[^'\\\\\\n])*'|\`(?:\\\\.|[^\`\\\\])*\`)`, // 2 string
    `((?<=[\\w)\\]}"])\\.\\d+f(?![\\w])|\\b\\d[\\d_]*(?:\\.\\d+)?(?:(?:e|%e)[+-]?\\d+)?(?:[ij]|@e|ε)?(?![\\w]))`,  // 3 number (4i, 4j, 4@e, 10%e100, x.2f too)
    `(@\\w+)`,                                        // 4 decorator
    `(${spec.numVar ? "(?<![\\w.])n\\{\\s*[A-Za-z_]\\w*\\s*\\}" : "(?!)"})`,  // 5 n{name}
    `([A-Za-z_]\\w*)`,                                // 6 word
    `(\\\\\\\\|\\*\\{\\{|\\}\\}\\*|\\*\\{|\\}\\*|==>|-->|\\|\\||\\|>|=>|===|!==|==|!=|<=|>=|\\*\\*|\\+\\/-|[-+*/%=<>!?@±|])`,    // 7 operator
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

const tok = (cls, text) => `<span class="tok-${cls}">${escapeHtml(text)}</span>`;

// HTML: tags, attributes, their values and comments.  (What is inside
// <style> and <script> stays plain: the playground has tabs for those.)
function highlightHtml(code) {
  let out = "", last = 0;
  const re = /<!--[^]*?(?:-->|$)|<!DOCTYPE[^>]*>?|<\/?[A-Za-z][\w:-]*(?:"[^"]*"?|'[^']*'?|[^'">])*>?/gi;
  for (const m of code.matchAll(re)) {
    out += escapeHtml(code.slice(last, m.index));
    last = m.index + m[0].length;
    const t = m[0];
    if (t.startsWith("<!--") || /^<!DOCTYPE/i.test(t)) { out += tok("com", t); continue; }
    const name = /^<\/?[\w:-]+/.exec(t)[0];
    out += tok("kw", name);
    let rest = t.slice(name.length), tail = "";
    const end = /\/?>$/.exec(rest);
    if (end) { tail = end[0]; rest = rest.slice(0, -tail.length); }
    out += rest.replace(/([^\s=]+)(\s*=\s*)?("[^"]*"?|'[^']*'?|[^\s"']+)?|(\s+)/g, (all, attr, eq, value, space) =>
      space ? space : tok("bi", attr) + (eq ? escapeHtml(eq) : "") + (value ? tok("str", value) : ""));
    out += tail ? tok("kw", tail) : "";
  }
  return out + escapeHtml(code.slice(last));
}

// CSS: selectors outside { }, properties and values inside, comments,
// strings, numbers with units, #colours and @rules.
function highlightCss(code) {
  let out = "", depth = 0;
  const re = /(\/\*[^]*?(?:\*\/|$))|("(?:\\.|[^"\\])*"?|'(?:\\.|[^'\\])*'?)|(@[\w-]+)|(#[0-9a-fA-F]{3,8}\b|-?\b\d*\.?\d+(?:%|[a-zA-Z]+)?\b)|([{}])|(--[\w-]+|-?[A-Za-z_][\w-]*)(?=\s*:(?!:))|(!important)|([^\s{}"'/@#;:,()0-9][^\s{}"'/@#;:,()]*)|([^])/g;
  for (const m of code.matchAll(re)) {
    const [t, com, str, at, num, brace, prop, imp, word] = m;
    if (com) out += tok("com", t);
    else if (str) out += tok("str", t);
    else if (at) out += tok("dec", t);
    else if (brace) { depth = Math.max(0, depth + (t === "{" ? 1 : -1)); out += escapeHtml(t); }
    else if (prop && depth > 0) out += tok("bi", t);
    else if (num) out += depth > 0 ? tok("num", t) : t.startsWith("#") ? tok("fn", t) : escapeHtml(t);
    else if (imp) out += tok("kw", t);
    else if ((word || prop) && depth === 0) out += tok("fn", t);
    else if (word && depth > 0) out += tok("const", t);
    else out += escapeHtml(t);
  }
  return out;
}

// t"Hi {name}" (BDAI Script), f"Hi {name}" (Python) and `Hi ${name}` (JS):
// the text is a string, but what is inside { } is ordinary code, so it is
// highlighted as code.  {{ and }} are plain braces in t- and f-strings.
// Returns null for a string that fills nothing in.
function interpolated(text, lang) {
  let open, start;
  if (text.startsWith("`")) {
    if (!(lang === "js" || lang === "javascript")) return null;
    open = "${"; start = 1;
  } else {
    const prefix = /^[A-Za-z]*/.exec(text)[0].toLowerCase();
    const wanted = lang === "python" || lang === "py" ? "f" : lang === "bdai" || lang === "dsl" ? "t" : null;
    if (!wanted || !prefix.includes(wanted)) return null;
    open = "{"; start = prefix.length + 1;
  }
  let quotes = 1;                            // t"""...""": three quotes each end
  const q = text[start - 1];
  if (open === "{" && text.startsWith(q.repeat(3), start - 1)) {
    quotes = text.length - start >= 5 && text.endsWith(q.repeat(3)) ? 3 : 0;
    start += 2;
  }
  const body = text.slice(start, text.length - quotes), close = text.slice(text.length - quotes);
  let out = tok("str", text.slice(0, start)), buf = "", i = 0;
  const flush = () => { if (buf) out += tok("str", buf); buf = ""; };
  while (i < body.length) {
    if (body[i] === "\\") { buf += body.slice(i, i + 2); i += 2; continue; }
    if (open === "{" && (body.startsWith("{{", i) || body.startsWith("}}", i))) { buf += body.slice(i, i + 2); i += 2; continue; }
    if (!body.startsWith(open, i)) { buf += body[i++]; continue; }
    let depth = 0, j = i + open.length;
    for (; j < body.length; j++) {
      const c = body[j];
      if (c === "{" || c === "(" || c === "[") depth++;
      else if (c === ")" || c === "]") depth--;
      else if (c === "}") { if (depth === 0) break; depth--; }
    }
    flush();
    let code = body.slice(i + open.length, j), spec = "";
    if (open === "{") {                      // {value:.2f} -- the format after : stays string
      const colon = code.search(/:(?![^([{]*[)\]}])/);
      if (colon > 0 && lang !== "js") { spec = code.slice(colon); code = code.slice(0, colon); }
    }
    out += tok("op", open) + highlight(code, lang) + (spec ? tok("str", spec) : "") + (j < body.length ? tok("op", "}") : "");
    i = j + 1;
  }
  flush();
  return out + tok("str", close);
}

export function highlight(code, lang = "bdai") {
  lang = (lang || "").toLowerCase();
  if (lang === "html") return highlightHtml(code);
  if (lang === "css") return highlightCss(code);
  if (!LANGS[lang]) return escapeHtml(code);
  const { re: shared, kw, consts, bi, norm } = compile(lang);
  const re = new RegExp(shared);              // its own lastIndex: t"{...}" highlights inside a string
  let out = "", last = 0;
  for (let m; (m = re.exec(code)); ) {
    out += escapeHtml(code.slice(last, m.index));
    last = re.lastIndex;
    const text = escapeHtml(m[0]);
    let cls = null;
    if (m[1]) cls = "com";
    else if (m[2]) {
      const inner = interpolated(m[0], lang);
      if (inner !== null) { out += inner; if (m[0].length === 0) re.lastIndex++; continue; }
      cls = "str";
    }
    else if (m[3]) cls = "num";
    else if (m[4]) cls = "dec";
    else if (m[5]) {                           // n{name}: n{ } coloured, the name a plain variable
      const [, open, name, close] = /^(n\{\s*)(\w+)(\s*\})$/.exec(m[0]);
      out += tok("const", open) + escapeHtml(name) + tok("const", close);
      continue;
    }
    else if (m[6]) {
      const w = norm(m[6]);
      if (kw.has(w)) cls = "kw";
      else if (consts.has(w)) cls = "const";
      else if (bi.has(w)) cls = "bi";
      else if (code[last] === "(") cls = "fn";
    } else if (m[7]) cls = "op";
    out += cls ? `<span class="tok-${cls}">${text}</span>` : text;
    if (m[0].length === 0) re.lastIndex++;
  }
  return out + escapeHtml(code.slice(last));
}
