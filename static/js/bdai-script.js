// =========================================================================
// BDAI Script: a small language made for DSL Studio.
//
// The interpreter runs in the browser. Programs can wait (`-- delay`),
// schedule work (`-- after`) and clear the screen (`clr_scrn`), so it runs
// asynchronously and gives the page a chance to redraw between steps.
//
//   import { runBdai } from "./bdai-script.js";
//   await runBdai(source, { print(text) {}, clear() {}, sleep(ms) {}, stopped() {} });
//
// Programs only ever see BDAI values (numbers, text, lists, dicts, groups,
// modules). There is no way from a script to reach JavaScript objects.
// =========================================================================

export const MAX_DELAY_MS = 10 * 60 * 1000;   // one `delay` or `after` can wait at most 10 minutes
const MAX_CALL_DEPTH = 1000;
const YIELD_EVERY = 1000;                     // statements between pauses for the browser

// The error types a script can catch with  expr *{{if ZeroDivisionError ...}}*.
// `Error` catches all of them.
export const ERROR_TYPES = ["Error", "ZeroDivisionError", "ValueError", "TypeError", "IndexError",
  "KeyError", "NameError", "AttributeError", "EOFError", "ImportError"];

// Message -> Python-style error type. The first rule that matches wins.
const ERROR_RULES = [
  [/by zero|to a negative power/, "ZeroDivisionError"],
  [/outside the (list|text)|on an empty list/, "IndexError"],
  [/has no key/, "KeyError"],
  [/^Unknown (name|variable)/, "NameError"],
  [/has no (field|'|method)/, "AttributeError"],
  [/no answer/i, "EOFError"],
  [/Can't turn|of a negative number|can't be 0|has no real answer|can't be negative|Expected (a whole number|a number|yes or no)/, "ValueError"],
  [/must be a number|Can't compare|needs |not a function|Can't set|Can't take|whole numbers|takes \d+ value/, "TypeError"],
];

export function classifyError(message) {
  for (const [pattern, type] of ERROR_RULES) if (pattern.test(message)) return type;
  return "Error";
}

export class BdaiError extends Error {
  /** type: a Python-style name such as "ZeroDivisionError"; limit: a sandbox
   *  limit (too many steps, too deep), which a script can't catch. */
  constructor(message, line, { type, limit = false } = {}) {
    super(message);
    this.line = line;
    this.limit = limit;
    this.type = limit ? "LimitError" : type || classifyError(message);
  }
}

class Stopped extends Error {}

// Thrown by print() when it is about to show text that an  *{{if Error("text") ...}}*
// guard is watching for; the guard catches it and runs its handler instead.
class CustomMatch extends Error {
  constructor(owner, value) {
    super("custom error");
    this.owner = owner;
    this.value = value;
  }
}

// ------------------------------------------------------------------ lexer

const KEYWORDS = new Set([
  "let", "return", "if", "elif", "else", "while", "for", "in", "break", "continue",
  "group", "module", "end", "use", "true", "false", "none", "and", "or", "not", "self",
  "clr_scrn", "define", "None", "True", "False",
]);
// Longest first: `*{{` before `*`, `==>` before `==`.
const SYMBOLS = ["*{{", "}}*", "==>", "**", "==", "!=", "<=", ">=", "+=", "-=", "*=", "/=", "=>",
  "+", "-", "*", "/", "%", "<", ">", "=", "(", ")", "[", "]", "{", "}", ",", ".", ":", ";", "?"];

// After a line break: does the next line (skipping blank and comment lines)
// start with `*{{`? Then it carries on the line before, like a guard on its own line.
const CONTINUES = /^(?:[ \t\r]*(?:#[^\n]*)?\n)*[ \t\r]*\*\{\{/;

const ESCAPES = { n: "\n", t: "\t", "\\": "\\", '"': '"', "'": "'" };

export function tokenize(source) {
  const tokens = [];
  let i = 0;
  let line = 1;
  let depth = 0;           // inside ( or [ a newline does not end the statement
  let lineStart = true;    // `--` only means "timing" as the first thing on a line
  const push = (type, value) => {
    tokens.push({ type, value, line });
    lineStart = false;
  };

  while (i < source.length) {
    const c = source[i];
    if (c === "\n") {
      if (depth === 0 && !CONTINUES.test(source.slice(i + 1, i + 2000))) {
        tokens.push({ type: "newline", value: "\n", line });
      }
      line += 1;
      i += 1;
      lineStart = true;
      continue;
    }
    if (c === " " || c === "\t" || c === "\r") { i += 1; continue; }
    if (c === "#") {
      while (i < source.length && source[i] !== "\n") i += 1;
      continue;
    }
    if (c === "-" && source[i + 1] === "-" && lineStart) {
      push("timing", "--");
      i += 2;
      continue;
    }
    if (/[0-9]/.test(c) || (c === "." && /[0-9]/.test(source[i + 1] || ""))) {
      let j = i;
      while (j < source.length && /[0-9_]/.test(source[j])) j += 1;
      if (source[j] === "." && /[0-9]/.test(source[j + 1] || "")) {
        j += 1;
        while (j < source.length && /[0-9_]/.test(source[j])) j += 1;
      }
      push("number", Number(source.slice(i, j).replaceAll("_", "")));
      i = j;
      continue;
    }
    const template = c === "t" && (source[i + 1] === '"' || source[i + 1] === "'");
    if (c === '"' || c === "'" || template) {
      // t"Hi {name}" is a template: the text between { } is code, run when the
      // line runs. Its token keeps the raw text; the parser splits it.
      const quote = template ? source[i + 1] : c;
      let j = template ? i + 2 : i + 1;
      let text = "";
      while (j < source.length && source[j] !== quote) {
        if (source[j] === "\n") throw new BdaiError("Text is missing its closing quote", line, { type: "SyntaxError" });
        if (source[j] === "\\") {
          const next = source[j + 1];
          text += ESCAPES[next] ?? `\\${next}`;
          j += 2;
        } else {
          text += source[j];
          j += 1;
        }
      }
      if (j >= source.length) throw new BdaiError("Text is missing its closing quote", line, { type: "SyntaxError" });
      push(template ? "template" : "string", text);
      i = j + 1;
      continue;
    }
    if (/[A-Za-z_]/.test(c)) {
      let j = i;
      while (j < source.length && /[A-Za-z0-9_]/.test(source[j])) j += 1;
      const word = source.slice(i, j);
      push(KEYWORDS.has(word) ? "keyword" : "name", word);
      i = j;
      continue;
    }
    const symbol = SYMBOLS.find((s) => source.startsWith(s, i));
    if (symbol) {
      if (symbol === "(" || symbol === "[" || symbol === "*{{") depth += 1;
      if ((symbol === ")" || symbol === "]" || symbol === "}}*") && depth > 0) depth -= 1;
      push("symbol", symbol);
      i += symbol.length;
      continue;
    }
    throw new BdaiError(`Unexpected character '${c}'`, line, { type: "SyntaxError" });
  }
  tokens.push({ type: "newline", value: "\n", line });
  tokens.push({ type: "eof", value: "", line });
  return tokens;
}

// ------------------------------------------------------------------ parser

export const INPUT_TYPES = ["str", "int", "float", "number", "bool"];

/** Parse a program; with expressionOnly, parse one expression (the code in a t"{...}"). */
export function parse(source, { expressionOnly = false, line = 1 } = {}) {
  const tokens = tokenize(source);
  if (line !== 1) for (const t of tokens) t.line += line - 1;
  let pos = 0;

  const peek = (offset = 0) => tokens[pos + offset];
  const is = (type, value) => {
    const t = peek();
    return t.type === type && (value === undefined || t.value === value);
  };
  const isSymbol = (value) => is("symbol", value);
  const isKeyword = (value) => is("keyword", value);
  const describe = (t) => (t.type === "newline" ? "end of line" : t.type === "eof" ? "end of program" : `'${t.value}'`);
  const fail = (message, t = peek()) => { throw new BdaiError(message, t.line, { type: "SyntaxError" }); };
  const next = () => tokens[pos++];
  const expect = (type, value, what) => {
    if (!is(type, value)) fail(`Expected ${what || `'${value}'`} but found ${describe(peek())}`);
    return next();
  };
  const expectName = (what = "a name") => {
    if (!is("name")) fail(`Expected ${what} but found ${describe(peek())}`);
    return next().value;
  };
  const skipNewlines = () => { while (is("newline") || isSymbol(";")) next(); };
  const endOfStatement = () => {
    if (is("newline") || isSymbol(";")) { next(); return; }
    if (isSymbol("}") || is("eof")) return;
    fail(`Expected the end of the line but found ${describe(peek())}`);
  };

  function program() {
    const body = [];
    skipNewlines();
    while (!is("eof")) {
      if (isKeyword("end")) fail("'end' without a 'module ... : start' before it");
      body.push(statement());
      skipNewlines();
    }
    return body;
  }

  function block() {
    expect("symbol", "{", "'{' to start a block");
    const body = [];
    skipNewlines();
    while (!isSymbol("}")) {
      if (is("eof")) fail("This block is missing its closing '}'");
      body.push(statement());
      skipNewlines();
    }
    next();
    return body;
  }

  function statement() {
    const t = peek();
    const node = statementInner();
    node.line = node.line || t.line;
    return node;
  }

  function statementInner() {
    const t = peek();
    if (t.type === "timing") return timing();
    if (t.type === "keyword") {
      switch (t.value) {
        case "let": {
          next();
          const name = expectName("a variable name after 'let'");
          let value = null;
          if (isSymbol("=")) { next(); value = expression(); }
          endOfStatement();
          return { kind: "let", name, value, line: t.line };
        }
        case "define": {
          // define name(a, b) { ... }    (define(a, b) { ... } alone is a function value)
          if (peek(1).type === "name") {
            next();
            const name = next().value;
            const fn = functionRest(name);
            endOfStatement();
            return { kind: "fndef", name, fn, line: t.line };
          }
          if (peek(1).type === "symbol" && peek(1).value === "(") break;
          fail("Expected a function name after 'define'", peek(1));
          break;
        }
        case "return": {
          next();
          const value = is("newline") || isSymbol(";") || isSymbol("}") || is("eof") ? null : expression();
          endOfStatement();
          return { kind: "return", value, line: t.line };
        }
        case "break": case "continue":
          next();
          endOfStatement();
          return { kind: t.value, line: t.line };
        case "if": return ifStatement();
        case "while": {
          next();
          const test = expression();
          const body = block();
          endOfStatement();
          return { kind: "while", test, body, line: t.line };
        }
        case "for": {
          next();
          const name = expectName("a loop variable after 'for'");
          expect("keyword", "in", "'in'");
          const iterable = expression();
          const body = block();
          endOfStatement();
          return { kind: "for", name, iterable, body, line: t.line };
        }
        case "group": return groupStatement();
        case "module": return moduleStatement();
        case "use": {
          next();
          const name = expectName("a module name after 'use'");
          endOfStatement();
          return { kind: "use", name, line: t.line };
        }
        case "clr_scrn": {
          next();
          if (isSymbol("(")) { next(); expect("symbol", ")"); }
          endOfStatement();
          return { kind: "clear", line: t.line };
        }
        default: break;
      }
    }
    if (t.type === "name") {
      const second = peek(1);
      if (t.value === "import" && (second.type === "name" || second.type === "string")) return importStatement();
      if (t.value === "from" && (second.type === "name" || second.type === "string")
          && peek(2).type === "name" && peek(2).value === "import") return fromImportStatement();
      if (oldFn()) fail("BDAI Script uses define instead of fn: define name(a, b) { ... }");
    }
    if (isSymbol("{")) {
      const body = block();
      endOfStatement();
      return { kind: "block", body, line: t.line };
    }
    // An expression, or an assignment such as `x = 1`, `p.x += 2`, `items[0] = 5`.
    const target = expression();
    if (["=", "+=", "-=", "*=", "/="].some((op) => isSymbol(op))) {
      const op = next().value;
      if (!["name", "member", "index"].includes(target.kind)) fail("You can only assign to a variable, a field or a list item", t);
      const value = expression();
      endOfStatement();
      return { kind: "assign", target, op, value, line: t.line };
    }
    endOfStatement();
    return { kind: "expr", expr: target, line: t.line };
  }

  // -- after time(5000) <statement>     -- delay time(2000)     -- blink ...
  function timing() {
    const t = next();
    if (!is("name") || !["after", "delay", "blink"].includes(peek().value)) {
      fail("After '--' write 'after time(ms) ...', 'delay time(ms)' or 'blink ...'");
    }
    const word = next().value;
    if (word === "blink") return blink(t);
    const ms = timeCall(word);
    if (word === "delay") {
      endOfStatement();
      return { kind: "delay", ms, line: t.line };
    }
    if (is("newline") || is("eof")) fail("Say what to do after the wait, e.g. -- after time(5000) clr_scrn");
    const action = statement();
    return { kind: "after", ms, action, line: t.line };
  }

  // time(ms), after the word that needs it
  function timeCall(word) {
    if (!is("name", "time")) fail(`Expected time(milliseconds) after '${word}'`);
    next();
    expect("symbol", "(", "'(' after 'time'");
    const ms = expression();
    expect("symbol", ")", "')' to close time(...)");
    return ms;
  }

  // -- blink "." after time(300), "." after time(300), clr_scrn, loop() while times <= 10, clr_scrn
  // Each part shows its text on the same line (then waits), clr_scrn clears,
  // and loop() while ... runs the parts again; `times` is the round number.
  // A clr_scrn after loop() clears once, when the whole animation is over.
  function blink(t) {
    const parts = [];
    let loop = null;
    let clearAtEnd = false;
    for (;;) {
      if (is("name", "loop") && peek(1).type === "symbol" && peek(1).value === "(") {
        next(); next();
        expect("symbol", ")", "')' after loop(");
        if (!isKeyword("while")) fail("Expected 'while' after loop(), e.g. loop() while times <= 10");
        next();
        loop = expression();
        if (isSymbol(",")) {
          next();
          if (!isKeyword("clr_scrn")) fail("After loop() while ... only clr_scrn can come (to clear the screen at the end)");
          next();
          if (isSymbol("(")) { next(); expect("symbol", ")"); }
          clearAtEnd = true;
        }
        break;
      }
      if (isKeyword("clr_scrn")) {
        next();
        if (isSymbol("(")) { next(); expect("symbol", ")"); }
        parts.push({ clear: true });
      } else {
        if (is("newline") || is("eof")) fail("Say what to show, e.g. -- blink \".\" after time(300), clr_scrn");
        const value = expression();
        const ms = is("name", "after") ? (next(), timeCall("after")) : null;
        parts.push({ value, ms });
      }
      if (!isSymbol(",")) break;
      next();
    }
    if (!parts.length) fail("A blink needs at least one thing to show", t);
    endOfStatement();
    return { kind: "blink", parts, loop, clearAtEnd, line: t.line };
  }

  function ifStatement() {
    const t = next();
    const branches = [{ test: expression(), body: block() }];
    let otherwise = null;
    for (;;) {
      // `elif`/`else` may sit on the line after the closing brace.
      const save = pos;
      skipNewlines();
      if (isKeyword("elif")) {
        next();
        branches.push({ test: expression(), body: block() });
      } else if (isKeyword("else") && peek(1).type === "keyword" && peek(1).value === "if") {
        next(); next();
        branches.push({ test: expression(), body: block() });
      } else if (isKeyword("else")) {
        next();
        otherwise = block();
        break;
      } else {
        pos = save;
        break;
      }
    }
    endOfStatement();
    return { kind: "if", branches, otherwise, line: t.line };
  }

  // import tools  |  import tools as t  |  import "My Tools" as t
  function importStatement() {
    const t = next();
    const what = next();
    let alias = null;
    if (is("name", "as")) { next(); alias = expectName("a name after 'as'"); }
    else if (what.type === "string") fail(`Give it a name to use: import "${what.value}" as tools`);
    if (!(is("newline") || isSymbol(";") || isSymbol("}") || is("eof"))) {
      fail("Expected the end of the line after the import, e.g. import tools as t");
    }
    endOfStatement();
    return { kind: "import", module: what.value, alias, names: null, line: t.line };
  }

  // from tools import greet, add  |  from tools import *
  function fromImportStatement() {
    const t = next();
    const module = next().value;
    next();                                          // import
    let names;
    if (isSymbol("*")) { next(); names = ["*"]; }
    else {
      names = [expectName("a name after 'import' (a name, or * for everything)")];
      while (isSymbol(",")) { next(); names.push(expectName("a name after ','")); }
    }
    endOfStatement();
    return { kind: "import", module, alias: null, names, line: t.line };
  }

  // The old `fn name(...) {`, `fn(x) { ... }` or `fn(x) => ...`? (fn is an ordinary
  // name now, so a function called fn can still be called: fn(2).)
  function oldFn() {
    if (!is("name", "fn")) return false;
    const second = peek(1);
    if (second.type === "name") return true;
    if (second.type !== "symbol" || second.value !== "(") return false;
    const after = afterParens(pos + 1);
    return after.type === "symbol" && ["{", "=>", "==>"].includes(after.value);
  }

  function functionRest(name) {
    expect("symbol", "(", "'(' after the function name");
    const params = [];
    while (!isSymbol(")")) {
      const param = expectName("a parameter name");
      if (params.includes(param)) fail(`Parameter '${param}' is listed twice`);
      params.push(param);
      if (!isSymbol(")")) expect("symbol", ",", "',' or ')'");
    }
    next();
    return { name, params, body: block() };
  }

  // group Name { let field = value   define __constructor__(a) { ... }   define method() { ... } }
  function groupStatement() {
    const t = next();
    const name = expectName("a group name");
    expect("symbol", "{", "'{' after the group name");
    const fields = [];
    const methods = [];
    skipNewlines();
    while (!isSymbol("}")) {
      if (is("eof")) fail(`Group '${name}' is missing its closing '}'`);
      const member = peek();
      if (oldFn()) fail("BDAI Script uses define instead of fn: define name() { ... }");
      if (isKeyword("define")) {
        next();
        const methodName = expectName("a method name");
        methods.push(functionRest(methodName));
      } else if (isKeyword("let")) {
        next();
        const field = expectName("a field name");
        let value = null;
        if (isSymbol("=")) { next(); value = expression(); }
        fields.push({ name: field, value, line: member.line });
      } else {
        fail(`Inside a group, write 'define name() { ... }' or 'let field = value', not ${describe(member)}`);
      }
      endOfStatement();
      skipNewlines();
    }
    next();
    endOfStatement();
    return { kind: "group", name, fields, methods, line: t.line };
  }

  // module name : start  ...  end
  function moduleStatement() {
    const t = next();
    const name = expectName("a module name");
    expect("symbol", ":", "':' after the module name (module name : start)");
    if (!is("name", "start")) fail("Expected 'start' (module name : start)");
    next();
    const body = [];
    skipNewlines();
    while (!isKeyword("end")) {
      if (is("eof")) fail(`Module '${name}' needs an 'end' line`, t);
      body.push(statement());
      skipNewlines();
    }
    next();
    endOfStatement();
    return { kind: "module", name, body, line: t.line };
  }

  // ---- expressions, lowest precedence first

  function expression() { return conditional(); }

  // value if condition else other  (chainable), with  *{{if ErrorType handler}}*
  // guards straight after the part they protect.
  function conditional() {
    let node = orExpr();
    while (isSymbol("*{{")) {
      const t = next();
      const clauses = catchClauses();
      if (!clauses.length) {
        fail("Inside *{{ }}* write which error to catch, e.g. *{{if ZeroDivisionError print(\"Can't divide by zero\")}}*");
      }
      expect("symbol", "}}*", "'}}*' to close the error handler");
      node = { kind: "guard", expr: node, clauses, line: t.line };
    }
    if (!isKeyword("if")) return node;
    const t = next();
    if (is("name") && ERROR_TYPES.includes(peek().value)) {
      fail(`An error handler goes inside *{{ }}*, e.g. x / y *{{if ${peek().value} print("Something went wrong")}}*`);
    }
    const test = orExpr();
    if (!isKeyword("else")) fail("Expected 'else': a one-line if is: value if condition else other_value");
    next();
    return { kind: "conditional", test, then: node, otherwise: conditional(), line: t.line };
  }

  // ("if" ErrorType ("(" value ")")? handler)+  -- only Error takes a value.
  function catchClauses() {
    const clauses = [];
    while (isKeyword("if") && peek(1).type === "name" && ERROR_TYPES.includes(peek(1).value)) {
      next();
      const name = next().value;
      let arg = null;
      if (isSymbol("(")) {
        if (name !== "Error") fail(`Only Error(...) takes a value; write ${name} on its own`);
        next();
        arg = expression();
        expect("symbol", ")", "')' to close Error(...)");
      }
      if (isSymbol("}}*") || isKeyword("if") || is("newline") || is("eof")) {
        fail(`Say what to do when ${name} happens, e.g. *{{if ${name} print("Something went wrong")}}*`);
      }
      clauses.push({ name, arg, handler: orExpr() });
    }
    return clauses;
  }

  // The token after the brackets that open at tokens[start] (eof if they never close).
  function afterParens(start) {
    let depth = 0;
    for (let j = start; j < tokens.length; j += 1) {
      const t = tokens[j];
      if (t.type === "eof") return t;
      if (t.type === "symbol" && (t.value === "(" || t.value === "[")) depth += 1;
      if (t.type === "symbol" && (t.value === ")" || t.value === "]")) {
        depth -= 1;
        if (depth === 0) return tokens[j + 1];
      }
    }
    return tokens[tokens.length - 1];
  }

  // Is the "(" at the current position the start of  (a, b) ==> ... ?
  function arrowAfterParens() {
    const after = afterParens(pos);
    return after.type === "symbol" && (after.value === "==>" || after.value === "=>");
  }

  // The body of a short function is one expression: its value is returned.
  function arrow(params, t) {
    next();                                         // ==> or =>
    const value = expression();
    return { kind: "lambda", fn: { name: "anonymous", params, body: [{ kind: "return", value, line: t.line }] }, line: t.line };
  }

  // t"Hi {name}, you are {age:>3}"  ->  text and code parts. {{ and }} are plain braces.
  function template(t) {
    const raw = t.value;
    const parts = [];
    let text = "";
    let i = 0;
    while (i < raw.length) {
      const c = raw[i];
      if ((c === "{" || c === "}") && raw[i + 1] === c) { text += c; i += 2; continue; }
      if (c === "}") fail("A single '}' in a t-string: write }} for a plain brace", t);
      if (c !== "{") { text += c; i += 1; continue; }
      let depth = 0;
      let quote = null;
      let colon = -1;
      let j = i + 1;
      for (; j < raw.length; j += 1) {
        const d = raw[j];
        if (quote) { if (d === "\\") j += 1; else if (d === quote) quote = null; continue; }
        if (d === '"' || d === "'") quote = d;
        else if ("([{".includes(d)) depth += 1;
        else if (")]".includes(d)) depth -= 1;
        else if (d === "}") { if (depth === 0) break; depth -= 1; }
        else if (d === ":" && depth === 0 && colon < 0) colon = j;
      }
      if (j >= raw.length) fail("A '{' in a t-string is missing its '}'", t);
      const code = raw.slice(i + 1, colon < 0 ? j : colon);
      if (!code.trim()) fail("Empty {} in a t-string: put a value inside, like {name}", t);
      if (text) parts.push(text);
      text = "";
      parts.push({ expr: parse(code, { expressionOnly: true, line: t.line }), spec: colon < 0 ? "" : raw.slice(colon + 1, j) });
      i = j + 1;
    }
    if (text || !parts.length) parts.push(text);
    return { kind: "template", parts, line: t.line };
  }

  // ? "prompt" input_type = int
  function inputExpression(t) {
    const prompt = is("newline") || is("eof") || is("name", "input_type") ? null : additive();
    let type = "str";
    if (is("name", "input_type")) {
      next();
      expect("symbol", "=", "'=' after input_type");
      type = expectName(`a type after input_type = (${INPUT_TYPES.join(", ")})`);
      if (!INPUT_TYPES.includes(type)) fail(`input_type can be ${INPUT_TYPES.join(", ")}, not '${type}'`);
    }
    return { kind: "input", prompt, type, line: t.line };
  }

  function binaryLevel(nextLevel, ops) {
    return () => {
      let left = nextLevel();
      for (;;) {
        const t = peek();
        const op = ops.find((o) => (t.type === "symbol" || t.type === "keyword") && t.value === o);
        if (!op) return left;
        next();
        left = { kind: "binary", op, left, right: nextLevel(), line: t.line };
      }
    };
  }

  function orExpr() {
    let left = andExpr();
    while (isKeyword("or")) {
      const t = next();
      left = { kind: "logic", op: "or", left, right: andExpr(), line: t.line };
    }
    return left;
  }
  function andExpr() {
    let left = notExpr();
    while (isKeyword("and")) {
      const t = next();
      left = { kind: "logic", op: "and", left, right: notExpr(), line: t.line };
    }
    return left;
  }
  function notExpr() {
    if (isKeyword("not")) {
      const t = next();
      return { kind: "unary", op: "not", operand: notExpr(), line: t.line };
    }
    return comparison();
  }
  const comparison = binaryLevel(() => additive(), ["==", "!=", "<=", ">=", "<", ">", "in"]);
  const additive = binaryLevel(() => multiplicative(), ["+", "-"]);
  const multiplicative = binaryLevel(() => unary(), ["*", "/", "%"]);

  function unary() {
    if (isSymbol("-")) {
      const t = next();
      return { kind: "unary", op: "-", operand: unary(), line: t.line };
    }
    return power();
  }
  function power() {
    const base = postfix();
    if (isSymbol("**")) {
      const t = next();
      return { kind: "binary", op: "**", left: base, right: unary(), line: t.line };
    }
    return base;
  }

  function postfix() {
    let node = primary();
    for (;;) {
      const t = peek();
      if (isSymbol("(")) {
        next();
        const args = [];
        while (!isSymbol(")")) {
          args.push(expression());
          if (!isSymbol(")")) expect("symbol", ",", "',' or ')'");
        }
        next();
        node = { kind: "call", callee: node, args, line: t.line };
      } else if (isSymbol(".")) {
        next();
        const t2 = peek();
        if (t2.type !== "name" && t2.type !== "keyword") fail("Expected a name after '.'");
        next();
        node = { kind: "member", object: node, name: t2.value, line: t.line };
      } else if (isSymbol("[")) {
        next();
        const index = expression();
        expect("symbol", "]", "']'");
        node = { kind: "index", object: node, index, line: t.line };
      } else {
        return node;
      }
    }
  }

  function primary() {
    const t = peek();
    if (t.type === "number" || t.type === "string") { next(); return { kind: "literal", value: t.value, line: t.line }; }
    if (t.type === "template") { next(); return template(t); }
    if (t.type === "name") {
      if (oldFn()) fail("BDAI Script uses define instead of fn: write (x) ==> x * 2, or define(x) { ... } for a function with several lines");
      next();
      if (isSymbol("==>")) return arrow([t.value], t);          // n ==> n * n
      return { kind: "name", name: t.value, line: t.line };
    }
    if (isSymbol("?")) { next(); return inputExpression(t); }
    if (isSymbol("(") && arrowAfterParens()) {                  // (a, b) ==> a + b
      next();
      const params = [];
      while (!isSymbol(")")) {
        const param = expectName("a parameter name");
        if (params.includes(param)) fail(`Parameter '${param}' is listed twice`);
        params.push(param);
        if (!isSymbol(")")) expect("symbol", ",", "',' or ')'");
      }
      next();
      return arrow(params, t);
    }
    if (t.type === "keyword") {
      if (["true", "false", "True", "False"].includes(t.value)) {
        next();
        return { kind: "literal", value: t.value.toLowerCase() === "true", line: t.line };
      }
      if (t.value === "none" || t.value === "None") { next(); return { kind: "literal", value: null, line: t.line }; }
      if (t.value === "self") { next(); return { kind: "self", line: t.line }; }
      if (t.value === "define" && peek(1).type === "symbol" && peek(1).value === "(") {
        const after = afterParens(pos + 1);
        if (after.type === "symbol" && (after.value === "==>" || after.value === "=>")) {
          fail("For a one-expression function write (a, b) ==> a + b; define(a, b) takes a { block }");
        }
        next();
        return { kind: "lambda", fn: functionRest("anonymous"), line: t.line };
      }
    }
    if (isSymbol("(")) {
      next();
      const inner = expression();
      expect("symbol", ")", "')'");
      return inner;
    }
    if (isSymbol("[")) {
      next();
      const items = [];
      while (!isSymbol("]")) {
        items.push(expression());
        if (!isSymbol("]")) expect("symbol", ",", "',' or ']'");
      }
      next();
      return { kind: "list", items, line: t.line };
    }
    if (isSymbol("{")) {
      next();
      const entries = [];
      skipNewlines();
      while (!isSymbol("}")) {
        const key = peek();
        if (key.type !== "string" && key.type !== "name") fail("Dict keys are names or text, like {\"a\": 1} or {a: 1}");
        next();
        expect("symbol", ":", "':' after the key");
        skipNewlines();
        entries.push({ key: String(key.value), value: expression() });
        skipNewlines();
        if (!isSymbol("}")) { expect("symbol", ",", "',' or '}'"); skipNewlines(); }
      }
      next();
      return { kind: "dict", entries, line: t.line };
    }
    fail(`Unexpected ${describe(t)}`);
  }

  if (expressionOnly) {
    const node = expression();
    if (!is("newline") && !is("eof")) fail(`Unexpected ${describe(peek())} inside {...} of a t-string`);
    return node;
  }
  return program();
}

// ------------------------------------------------------------------ values

class Scope {
  constructor(parent = null) {
    this.vars = new Map();
    this.parent = parent;
  }
  find(name) {
    for (let s = this; s; s = s.parent) if (s.vars.has(name)) return s;
    return null;
  }
}

class BdaiFunction {
  constructor(def, closure, self = null, origin = null) {
    this.name = def.name;
    this.params = def.params;
    this.body = def.body;
    this.closure = closure;
    this.self = self;
    this.origin = origin;     // the saved script it came from (null: this one)
  }
}

class Builtin {
  constructor(name, fn) {
    this.name = name;
    this.fn = fn;
  }
}

class Group {
  constructor(name, fields, methods, scope, origin = null) {
    this.name = name;
    this.fields = fields;
    this.methods = methods;   // Map name -> function definition
    this.scope = scope;
    this.origin = origin;     // the saved script it came from (null: this one)
  }
}

class Instance {
  constructor(group) {
    this.group = group;
    this.fields = new Map();
  }
}

class Module {
  constructor(name, members) {
    this.name = name;
    this.members = members;   // Map
  }
}

class Signal {
  constructor(type, value = null) {
    this.type = type;   // "return" | "break" | "continue"
    this.value = value;
  }
}

export function typeName(value) {
  if (value === null || value === undefined) return "none";
  if (typeof value === "boolean") return "bool";
  if (typeof value === "number") return "number";
  if (typeof value === "string") return "text";
  if (Array.isArray(value)) return "list";
  if (value instanceof Map) return "dict";
  if (value instanceof BdaiFunction || value instanceof Builtin) return "function";
  if (value instanceof Group) return "group";
  if (value instanceof Instance) return value.group.name;
  if (value instanceof Module) return "module";
  return "unknown";
}

function formatNumber(n) {
  if (Number.isInteger(n)) return String(n);
  return String(Math.round(n * 1e12) / 1e12);
}

export function show(value, nested = false) {
  if (value === null || value === undefined) return "none";
  if (typeof value === "boolean") return value ? "true" : "false";
  if (typeof value === "number") return formatNumber(value);
  if (typeof value === "string") return nested ? JSON.stringify(value) : value;
  if (Array.isArray(value)) return `[${value.map((v) => show(v, true)).join(", ")}]`;
  if (value instanceof Map) return `{${[...value].map(([k, v]) => `${JSON.stringify(k)}: ${show(v, true)}`).join(", ")}}`;
  if (value instanceof BdaiFunction) return `<fn ${value.name}>`;
  if (value instanceof Builtin) return `<built-in fn ${value.name}>`;
  if (value instanceof Group) return `<group ${value.name}>`;
  if (value instanceof Module) return `<module ${value.name}>`;
  if (value instanceof Instance) {
    const fields = [...value.fields].map(([k, v]) => `${k}=${show(v, true)}`).join(", ");
    return `<${value.group.name}${fields ? ` ${fields}` : ""}>`;
  }
  return String(value);
}

// Python-style format specs for t"{value:spec}":  [[fill]align][sign][,][width][.precision][f|%|d|e]
function formatValue(value, spec) {
  if (!spec) return show(value);
  const m = /^(?:(.)?([<>^]))?([+ ])?(,)?(\d+)?(?:\.(\d+))?([fdeg%s])?$/.exec(spec);
  if (!m) throw new BdaiError(`Unknown format ${JSON.stringify(spec)} in a t-string`, 0, { type: "ValueError" });
  const [, fill = " ", align, sign, comma, width, precision, kind] = m;
  let text;
  if (typeof value === "number" && kind !== "s") {
    let n = kind === "%" ? value * 100 : value;
    if (kind === "d") n = Math.round(n);
    if (kind === "e") text = n.toExponential(precision === undefined ? 6 : Number(precision));
    else if (precision !== undefined || kind === "f" || kind === "%") text = n.toFixed(precision === undefined ? 6 : Number(precision));
    else text = formatNumber(n);
    if (comma) {
      const [whole, frac] = text.replace("-", "").split(".");
      text = (n < 0 ? "-" : "") + whole.replace(/\B(?=(\d{3})+(?!\d))/g, ",") + (frac ? `.${frac}` : "");
    }
    if (sign && n >= 0) text = sign + text;
    if (kind === "%") text += "%";
  } else {
    text = show(value);
    if (precision !== undefined) text = text.slice(0, Number(precision));
  }
  const size = Number(width || 0);
  if (text.length >= size) return text;
  const pad = size - text.length;
  const side = align || (typeof value === "number" ? ">" : "<");
  if (side === "<") return text + fill.repeat(pad);
  if (side === ">") return fill.repeat(pad) + text;
  return fill.repeat(Math.floor(pad / 2)) + text + fill.repeat(Math.ceil(pad / 2));
}

function truthy(value) {
  if (value === null || value === false || value === 0 || value === "") return false;
  if (Array.isArray(value)) return value.length > 0;
  if (value instanceof Map) return value.size > 0;
  return true;
}

function equal(a, b) {
  if (Array.isArray(a) && Array.isArray(b)) return a.length === b.length && a.every((v, i) => equal(v, b[i]));
  if (a instanceof Map && b instanceof Map) {
    return a.size === b.size && [...a].every(([k, v]) => b.has(k) && equal(v, b.get(k)));
  }
  return a === b;
}

// ------------------------------------------------------------------ interpreter

/**
 * Run a BDAI Script program.
 * host: { print(text), clear(), sleep(ms) -> Promise, stopped() -> bool, onWait(ms)?, maxSteps?,
 *         input(prompt) -> Promise<string | null>?, append(text)?,
 *         importer(name) -> Promise<{ name, source } | null>? }
 * importer finds a saved script for `import name` (DSL Studio looks in My scripts).
 * append adds text to the current line (for -- blink); without it each piece goes on its own line.
 * `? "prompt"` and input() ask host.input; null (or no host.input) means there is no answer.
 */
export async function runBdai(source, host) {
  const program = parse(source);
  const globals = new Scope();
  const state = { steps: 0, depth: 0, line: 0, midLine: false, file: null };   // file: the saved script running (null: this one)
  const modules = new Map();   // saved name -> its module: each is imported once per run
  const importing = [];        // imports in progress, to catch a cycle
  let builtinVars = null;      // what an imported script starts with
  const maxSteps = host.maxSteps ?? Infinity;
  const printChecks = [];   // values that  *{{if Error("text") ...}}*  guards are watching print() for

  const error = (message, line = state.line, options) => new BdaiError(message, line, options);
  const limit = (message) => new BdaiError(message, state.line, { limit: true });
  const need = (cond, message) => { if (!cond) throw error(message); };

  // Output. A blink leaves its line open; the next whole line starts on a new one.
  const writeLine = (text) => {
    if (state.midLine) { host.append("\n"); state.midLine = false; }
    host.print(text);
  };
  const writeInline = (text) => {
    if (!host.append) { host.print(text); return; }
    host.append(text);
    state.midLine = true;
  };
  const clearScreen = () => { host.clear(); state.midLine = false; };
  const isNum = (v) => typeof v === "number";
  const num = (v, what) => {
    need(isNum(v) && Number.isFinite(v), `${what} must be a number, not ${typeName(v)}`);
    return v;
  };

  // ---- built-in functions
  const builtins = {
    print: (...args) => {
      const text = args.map((a) => show(a)).join(" ");
      for (const check of printChecks) {
        for (const value of check) {
          if (typeof value !== "boolean" && show(value) === text) throw new CustomMatch(check, value);
        }
      }
      writeLine(text);
      return null;
    },
    input: async (prompt = "") => readInput(show(prompt), "str"),
    len: (x) => {
      need(typeof x === "string" || Array.isArray(x) || x instanceof Map, `len() needs text, a list or a dict, not ${typeName(x)}`);
      return x instanceof Map ? x.size : x.length;
    },
    range: (a, b, step = 1) => {
      let start = 0;
      let stop = a;
      if (b !== undefined) { start = a; stop = b; }
      num(start, "range() start"); num(stop, "range() end"); num(step, "range() step");
      need(step !== 0, "range() step can't be 0");
      need(Math.abs((stop - start) / step) <= 1_000_000, "range() is limited to a million numbers");
      const out = [];
      for (let i = start; step > 0 ? i < stop : i > stop; i += step) out.push(i);
      return out;
    },
    str: (x) => show(x),
    num: (x) => {
      if (isNum(x)) return x;
      const n = Number(String(x).trim());
      need(String(x).trim() !== "" && Number.isFinite(n), `Can't turn ${show(x, true)} into a number`);
      return n;
    },
    int: (x) => Math.trunc(builtins.num(x)),
    round: (x, digits = 0) => {
      const f = 10 ** num(digits, "round() digits");
      return Math.round(num(x, "round() value") * f) / f;
    },
    abs: (x) => Math.abs(num(x, "abs() value")),
    sqrt: (x) => {
      need(num(x, "sqrt() value") >= 0, "sqrt() of a negative number");
      return Math.sqrt(x);
    },
    floor: (x) => Math.floor(num(x, "floor() value")),
    ceil: (x) => Math.ceil(num(x, "ceil() value")),
    min: (...xs) => {
      const items = xs.length === 1 && Array.isArray(xs[0]) ? xs[0] : xs;
      need(items.length > 0, "min() needs at least one number");
      return Math.min(...items.map((v) => num(v, "min() values")));
    },
    max: (...xs) => {
      const items = xs.length === 1 && Array.isArray(xs[0]) ? xs[0] : xs;
      need(items.length > 0, "max() needs at least one number");
      return Math.max(...items.map((v) => num(v, "max() values")));
    },
    random: (a, b) => {
      if (a === undefined) return Math.random();
      num(a, "random() low"); num(b, "random() high");
      return Math.floor(Math.random() * (Math.floor(b) - Math.ceil(a) + 1)) + Math.ceil(a);
    },
    type: (x) => typeName(x),
    now: () => Date.now(),
    keys: (d) => { need(d instanceof Map, "keys() needs a dict"); return [...d.keys()]; },
  };
  for (const [name, fn] of Object.entries(builtins)) globals.vars.set(name, new Builtin(name, fn));

  // ---- methods on text and lists. Only a table's own names count, so
  // inherited JavaScript names such as `constructor` are never reachable.
  const own = (table, name) => (Object.hasOwn(table, name) ? table[name] : undefined);
  function method(object, name) {
    if (typeof object === "string") {
      const m = own({
        upper: () => object.toUpperCase(),
        lower: () => object.toLowerCase(),
        trim: () => object.trim(),
        split: (sep = " ") => object.split(String(sep)),
        replace: (a, b) => object.split(String(a)).join(String(b)),
        contains: (x) => object.includes(String(x)),
        starts_with: (x) => object.startsWith(String(x)),
      }, name);
      if (m) return new Builtin(name, m);
    }
    if (Array.isArray(object)) {
      const m = own({
        push: (x) => { object.push(x); return object; },
        insert: (index, x) => {         // as in Python: the index first, then the value
          need(Number.isInteger(index), `insert() needs a whole-number index first, not ${show(index, true)}`);
          object.splice(index < 0 ? Math.max(0, object.length + index) : Math.min(index, object.length), 0, x);
          return object;
        },
        pop: () => { need(object.length > 0, "pop() on an empty list"); return object.pop(); },
        join: (sep = ", ") => object.map((v) => show(v)).join(String(sep)),
        contains: (x) => object.some((v) => equal(v, x)),
        reverse: () => { object.reverse(); return object; },
        sort: () => {
          object.sort((a, b) => (isNum(a) && isNum(b) ? a - b : show(a) < show(b) ? -1 : show(a) > show(b) ? 1 : 0));
          return object;
        },
      }, name);
      if (m) return new Builtin(name, m);
    }
    if (object instanceof Map) {
      if (object.has(name)) return object.get(name);
      const m = own({
        keys: () => [...object.keys()],
        values: () => [...object.values()],
        has: (k) => object.has(String(k)),
        get: (k, fallback = null) => (object.has(String(k)) ? object.get(String(k)) : fallback),
      }, name);
      if (m) return new Builtin(name, m);
    }
    return undefined;
  }

  async function tick(line) {
    state.line = line;
    state.steps += 1;
    if (state.steps > maxSteps) throw limit("The program ran too many steps and was stopped");
    if (state.steps % YIELD_EVERY === 0) {
      await new Promise((resolve) => setTimeout(resolve, 0));
    }
    if (host.stopped()) throw new Stopped();
  }

  async function wait(msValue, line) {
    const ms = num(msValue, "time()");
    need(ms >= 0, "time() can't be negative");
    need(ms <= MAX_DELAY_MS, `time() is limited to ${MAX_DELAY_MS} ms (10 minutes)`);
    state.line = line;
    if (host.onWait) host.onWait(ms);
    await host.sleep(ms);
    if (host.onWait) host.onWait(0);
    if (host.stopped()) throw new Stopped();
  }

  // ---- statements

  async function execBlock(body, scope) {
    for (const node of body) {
      const signal = await exec(node, scope);
      if (signal) return signal;
    }
    return null;
  }

  async function exec(node, scope) {
    await tick(node.line);
    switch (node.kind) {
      case "expr": await evaluate(node.expr, scope); return null;
      case "let":
        scope.vars.set(node.name, node.value ? await evaluate(node.value, scope) : null);
        return null;
      case "assign": await assign(node, scope); return null;
      case "fndef":
        scope.vars.set(node.name, new BdaiFunction(node.fn, scope, null, state.file));
        return null;
      case "return": return new Signal("return", node.value ? await evaluate(node.value, scope) : null);
      case "break": return new Signal("break");
      case "continue": return new Signal("continue");
      case "block": return execBlock(node.body, scope);
      case "if": {
        for (const branch of node.branches) {
          if (truthy(await evaluate(branch.test, scope))) return execBlock(branch.body, scope);
        }
        return node.otherwise ? execBlock(node.otherwise, scope) : null;
      }
      case "while": {
        while (truthy(await evaluate(node.test, scope))) {
          const signal = await execBlock(node.body, scope);
          if (signal?.type === "break") break;
          if (signal?.type === "return") return signal;
          await tick(node.line);
        }
        return null;
      }
      case "for": {
        let items = await evaluate(node.iterable, scope);
        if (typeof items === "string") items = [...items];
        else if (items instanceof Map) items = [...items.keys()];
        need(Array.isArray(items), `'for' needs a list, text or dict to go through, not ${typeName(items)}`);
        for (const item of [...items]) {
          scope.vars.set(node.name, item);
          const signal = await execBlock(node.body, scope);
          if (signal?.type === "break") break;
          if (signal?.type === "return") return signal;
          await tick(node.line);
        }
        return null;
      }
      case "group": {
        const methods = new Map(node.methods.map((m) => [m.name, m]));
        scope.vars.set(node.name, new Group(node.name, node.fields, methods, scope, state.file));
        return null;
      }
      case "module": {
        const moduleScope = new Scope(scope);
        const signal = await execBlock(node.body, moduleScope);
        if (signal) throw error(`'${signal.type}' can't be used directly inside a module`, node.line);
        scope.vars.set(node.name, new Module(node.name, moduleScope.vars));
        return null;
      }
      case "import": {
        const mod = await importModule(node);
        if (!node.names) {                                  // import tools [as t]
          scope.vars.set(node.alias || node.module, mod);
        } else if (node.names[0] === "*") {                 // from tools import *
          for (const [name, value] of mod.members) if (!name.startsWith("_")) scope.vars.set(name, value);
        } else {                                            // from tools import a, b
          for (const name of node.names) {
            if (!mod.members.has(name)) {
              throw error(`The saved script "${mod.name}" has no '${name}'`, node.line, { type: "ImportError" });
            }
            scope.vars.set(name, mod.members.get(name));
          }
        }
        return null;
      }
      case "use": {
        const holder = scope.find(node.name);
        const mod = holder?.vars.get(node.name);
        need(mod instanceof Module, `'${node.name}' is not a module`);
        for (const [name, value] of mod.members) scope.vars.set(name, value);
        return null;
      }
      case "clear": clearScreen(); return null;
      case "blink": {
        const local = new Scope(scope);         // `times` is the round number, 1, 2, 3, ...
        for (let times = 1; ; times += 1) {
          local.vars.set("times", times);
          if (times > 1) {
            if (!truthy(await evaluate(node.loop, local))) {
              if (node.clearAtEnd) clearScreen();   // the animation is over
              return null;
            }
            await tick(node.line);
          }
          for (const part of node.parts) {
            if (part.clear) { clearScreen(); continue; }
            writeInline(show(await evaluate(part.value, local)));
            if (part.ms) await wait(await evaluate(part.ms, local), node.line);
          }
          if (!node.loop) return null;
        }
      }
      case "delay": await wait(await evaluate(node.ms, scope), node.line); return null;
      case "after": {
        await wait(await evaluate(node.ms, scope), node.line);
        return exec(node.action, scope);
      }
      default: throw error(`Unknown statement ${node.kind}`);
    }
  }

  async function assign(node, scope) {
    let value = await evaluate(node.value, scope);
    const target = node.target;
    const combine = async (current) => (node.op === "=" ? value : binary(node.op.slice(0, 1), current, value));
    if (target.kind === "name") {
      const holder = scope.find(target.name) || scope;
      if (node.op !== "=") need(holder.vars.has(target.name), `Unknown variable '${target.name}'`);
      value = await combine(holder.vars.get(target.name));
      holder.vars.set(target.name, value);
    } else if (target.kind === "member") {
      const object = await evaluate(target.object, scope);
      if (object instanceof Instance) {
        if (node.op !== "=") need(object.fields.has(target.name), `${object.group.name} has no field '${target.name}'`);
        object.fields.set(target.name, await combine(object.fields.get(target.name)));
      } else if (object instanceof Map) {
        object.set(target.name, await combine(object.get(target.name)));
      } else if (object instanceof Module) {
        object.members.set(target.name, await combine(object.members.get(target.name)));
      } else {
        throw error(`Can't set '${target.name}' on ${typeName(object)}`);
      }
    } else {
      const object = await evaluate(target.object, scope);
      const index = await evaluate(target.index, scope);
      if (Array.isArray(object)) {
        const i = listIndex(object, index);
        object[i] = await combine(object[i]);
      } else if (object instanceof Map) {
        const key = show(index);
        object.set(key, await combine(object.get(key)));
      } else {
        throw error(`Can't set an item on ${typeName(object)}`);
      }
    }
  }

  function listIndex(list, index) {
    need(Number.isInteger(index), `List positions are whole numbers, not ${show(index, true)}`);
    const i = index < 0 ? list.length + index : index;
    need(i >= 0 && i < list.length, `Position ${index} is outside the list (it has ${list.length} items)`);
    return i;
  }

  // ---- expressions

  function binary(op, a, b) {
    switch (op) {
      case "+":
        if (typeof a === "string" || typeof b === "string") return show(a) + show(b);
        if (Array.isArray(a) && Array.isArray(b)) return [...a, ...b];
        return num(a, "'+' left side") + num(b, "'+' right side");
      case "-": return num(a, "'-' left side") - num(b, "'-' right side");
      case "*":
        if (typeof a === "string" && isNum(b)) {
          need(b >= 0 && b * a.length <= 1_000_000, "Text repeated too many times");
          return a.repeat(b);
        }
        return num(a, "'*' left side") * num(b, "'*' right side");
      case "/":
        need(num(b, "'/' right side") !== 0, "Division by zero");
        return num(a, "'/' left side") / b;
      case "%":
        need(num(b, "'%' right side") !== 0, "Division by zero");
        return ((num(a, "'%' left side") % b) + b) % b;
      case "**": {
        num(a, "'**' base"); num(b, "'**' power");
        need(!(a === 0 && b < 0), "0 can't be raised to a negative power");
        const result = a ** b;
        need(!Number.isNaN(result), `${a < 0 ? `(${formatNumber(a)})` : formatNumber(a)} ** ${formatNumber(b)} has no real answer`);
        return result;
      }
      case "==": return equal(a, b);
      case "!=": return !equal(a, b);
      case "<": case ">": case "<=": case ">=": {
        const ok = (isNum(a) && isNum(b)) || (typeof a === "string" && typeof b === "string");
        need(ok, `Can't compare ${typeName(a)} with ${typeName(b)}`);
        return op === "<" ? a < b : op === ">" ? a > b : op === "<=" ? a <= b : a >= b;
      }
      case "in":
        if (typeof b === "string") return b.includes(show(a));
        if (Array.isArray(b)) return b.some((v) => equal(v, a));
        if (b instanceof Map) return b.has(show(a));
        throw error(`'in' needs text, a list or a dict on the right, not ${typeName(b)}`);
      default: throw error(`Unknown operator ${op}`);
    }
  }

  async function evaluate(node, scope) {
    state.line = node.line ?? state.line;
    switch (node.kind) {
      case "literal": return node.value;
      case "name": {
        const holder = scope.find(node.name);
        need(holder, `Unknown name '${node.name}'`);
        return holder.vars.get(node.name);
      }
      case "self": {
        const holder = scope.find("self");
        need(holder, "'self' only works inside a group's functions");
        return holder.vars.get("self");
      }
      case "list": {
        const out = [];
        for (const item of node.items) out.push(await evaluate(item, scope));
        return out;
      }
      case "dict": {
        const out = new Map();
        for (const entry of node.entries) out.set(entry.key, await evaluate(entry.value, scope));
        return out;
      }
      case "lambda": return new BdaiFunction(node.fn, scope, null, state.file);
      case "template": {
        let out = "";
        for (const part of node.parts) {
          if (typeof part === "string") { out += part; continue; }
          const value = await evaluate(part.expr, scope);
          try {
            out += formatValue(value, part.spec);
          } catch (err) {
            err.line = node.line;
            throw err;
          }
        }
        return out;
      }
      case "input": {
        const prompt = node.prompt ? show(await evaluate(node.prompt, scope)) : "";
        state.line = node.line;
        return readInput(prompt, node.type);
      }
      case "conditional":
        return truthy(await evaluate(node.test, scope)) ? evaluate(node.then, scope) : evaluate(node.otherwise, scope);
      case "guard": return guard(node, scope);
      case "unary": {
        const v = await evaluate(node.operand, scope);
        return node.op === "not" ? !truthy(v) : -num(v, "'-' value");
      }
      case "logic": {
        const left = await evaluate(node.left, scope);
        if (node.op === "and") return truthy(left) ? evaluate(node.right, scope) : left;
        return truthy(left) ? left : evaluate(node.right, scope);
      }
      case "binary": {
        const a = await evaluate(node.left, scope);
        const b = await evaluate(node.right, scope);
        state.line = node.line;
        return binary(node.op, a, b);
      }
      case "member": {
        const object = await evaluate(node.object, scope);
        state.line = node.line;
        return getMember(object, node.name);
      }
      case "index": {
        const object = await evaluate(node.object, scope);
        const index = await evaluate(node.index, scope);
        state.line = node.line;
        if (Array.isArray(object)) return object[listIndex(object, index)];
        if (typeof object === "string") return object[listIndex([...object], index)];
        if (object instanceof Map) {
          need(object.has(show(index)), `The dict has no key ${show(index, true)}`);
          return object.get(show(index));
        }
        throw error(`Can't take an item from ${typeName(object)}`);
      }
      case "call": {
        const callee = await evaluate(node.callee, scope);
        const args = [];
        for (const arg of node.args) args.push(await evaluate(arg, scope));
        state.line = node.line;
        return call(callee, args, node);
      }
      default: throw error(`Unknown expression ${node.kind}`);
    }
  }

  // expr *{{if ErrorType handler if Error(x) handler ...}}*
  async function guard(node, scope) {
    const watched = [];                         // [value, handler] from Error(value)
    for (const clause of node.clauses) {
      if (!clause.arg) continue;
      const value = await evaluate(clause.arg, scope);
      if (typeof value === "boolean") {         // Error(condition): checked first
        if (value) return handle(clause.handler, "The Error(...) condition was true", scope);
      } else {
        watched.push([value, clause.handler]);
      }
    }
    const check = watched.map(([value]) => value);
    printChecks.push(check);
    let caught = null;
    let result;
    try {
      result = await evaluate(node.expr, scope);
    } catch (err) {
      if (err instanceof CustomMatch && err.owner === check) {
        const [, handler] = watched.find(([value]) => value === err.value);
        caught = [handler, `It was about to print ${show(err.value, true)}`];
      } else if (err instanceof BdaiError && !err.limit) {
        const clause = node.clauses.find((c) => !c.arg && (c.name === "Error" || c.name === err.type));
        if (!clause) throw err;
        caught = [clause.handler, err.message];
      } else {
        throw err;
      }
    } finally {
      printChecks.pop();                        // before the handler runs: it may print
    }
    if (caught) return handle(caught[0], caught[1], scope);
    for (const [value, handler] of watched) {   // Error(value): the result is value
      if (equal(result, value)) return handle(handler, `The result was ${show(value, true)}`, scope);
    }
    return result;
  }

  // Run a handler with `err` holding the message; its value is the guard's value.
  function handle(handler, message, scope) {
    const local = new Scope(scope);
    local.vars.set("err", message);
    return evaluate(handler, local);
  }

  async function readInput(prompt, type) {
    const answer = host.input ? await host.input(prompt) : null;
    if (host.stopped()) throw new Stopped();
    if (answer === null || answer === undefined) {
      throw error("The script asks for input, but there is no answer", state.line, { type: "EOFError" });
    }
    const text = String(answer);
    writeLine(prompt + text);                   // show the question with its answer
    const value = text.trim();
    switch (type) {
      case "int":
        need(/^[+-]?\d+$/.test(value), `Expected a whole number, not ${JSON.stringify(text)}`);
        return Number(value);
      case "float": case "number": {
        const n = Number(value);
        need(value !== "" && Number.isFinite(n), `Expected a number, not ${JSON.stringify(text)}`);
        return n;
      }
      case "bool": {
        const word = value.toLowerCase();
        if (["yes", "y", "true", "1"].includes(word)) return true;
        if (["no", "n", "false", "0"].includes(word)) return false;
        throw error(`Expected yes or no, not ${JSON.stringify(text)}`);
      }
      default: return text;
    }
  }

  function getMember(object, name) {
    if (object instanceof Instance) {
      if (object.fields.has(name)) return object.fields.get(name);
      const def = object.group.methods.get(name);
      if (def) return new BdaiFunction(def, object.group.scope, object, object.group.origin);
      throw error(`${object.group.name} has no field or function '${name}'`);
    }
    if (object instanceof Module) {
      need(object.members.has(name), `Module '${object.name}' has no '${name}'`);
      return object.members.get(name);
    }
    const m = method(object, name);
    need(m !== undefined, `${typeName(object)} has no '${name}'`);
    return m;
  }

  async function call(callee, args, node) {
    const label = node.callee.kind === "name" ? node.callee.name : node.callee.kind === "member" ? node.callee.name : "that";
    if (callee instanceof Builtin) {
      try {
        return await callee.fn(...args);
      } catch (err) {
        if (err instanceof BdaiError || err instanceof CustomMatch || err instanceof Stopped) throw err;
        throw error(`${label}() failed: ${err.message}`);
      }
    }
    if (callee instanceof Group) {
      const instance = new Instance(callee);
      for (const field of callee.fields) {
        instance.fields.set(field.name, field.value ? await evaluate(field.value, callee.scope) : null);
      }
      const ctor = callee.methods.get("__constructor__");
      if (ctor) {
        await invoke(new BdaiFunction(ctor, callee.scope, instance, callee.origin), args, `${callee.name}()`);
      } else {
        need(args.length === 0, `${callee.name} has no __constructor__, so it takes no values`);
      }
      return instance;
    }
    if (callee instanceof BdaiFunction) return invoke(callee, args, `${label}()`);
    throw error(`'${label}' is ${typeName(callee)}, not a function you can call`);
  }

  async function invoke(fn, args, label) {
    need(args.length === fn.params.length,
      `${label} takes ${fn.params.length} value${fn.params.length === 1 ? "" : "s"} but got ${args.length}`);
    if (state.depth >= MAX_CALL_DEPTH) throw limit("Too many nested function calls (is a function calling itself forever?)");
    const local = new Scope(fn.closure);
    fn.params.forEach((p, i) => local.vars.set(p, args[i]));
    if (fn.self) local.vars.set("self", fn.self);
    const callerLine = state.line;
    const callerFile = state.file;
    state.file = fn.origin;
    state.depth += 1;
    try {
      const signal = await execBlock(fn.body, local);
      if (signal?.type === "return") return signal.value;
      if (signal) throw error(`'${signal.type}' is only allowed inside a loop`);
      return null;
    } catch (err) {
      // An error inside another script: its line number belongs to that script.
      if (err instanceof BdaiError && fn.origin !== callerFile) relocate(err, callerLine, fn.origin);
      throw err;
    } finally {
      state.depth -= 1;
      state.line = callerLine;
      state.file = callerFile;
    }
  }

  // An error from another script: point at the line here that led to it.
  function relocate(err, line, origin) {
    const where = origin === null ? "this script" : `"${origin}"`;
    err.message = `${err.message} (in ${where}, line ${err.line})`;
    err.line = line;
  }

  // import: run a saved script once (with only the built-ins) and keep what it made.
  async function importModule(node) {
    const fail = (message) => error(message, node.line, { type: "ImportError" });
    if (!host.importer) throw fail("import works with your saved scripts, which only DSL Studio can reach");
    const found = await host.importer(node.module);
    if (!found) throw fail(`There is no saved script called "${node.module}". Save it first (Save as… under My scripts)`);
    const { name, source: text } = found;
    if (modules.has(name)) return modules.get(name);
    if (importing.includes(name)) {
      throw fail(`Import cycle: ${[...importing, name].join(" -> ")}. Two scripts can't import each other`);
    }
    let body;
    try {
      body = parse(text);
    } catch (err) {
      if (err instanceof BdaiError) throw fail(`The saved script "${name}" has a mistake on line ${err.line}: ${err.message}`);
      throw err;
    }
    const base = new Scope();
    for (const [key, value] of builtinVars) base.vars.set(key, value);
    const moduleScope = new Scope(base);
    const callerFile = state.file;
    state.file = name;
    importing.push(name);
    try {
      const signal = await execBlock(body, moduleScope);
      if (signal) throw error(`'${signal.type}' can't be used outside a function or a loop`);
    } catch (err) {
      if (err instanceof BdaiError) relocate(err, node.line, name);
      throw err;
    } finally {
      importing.pop();
      state.file = callerFile;
      state.line = node.line;
    }
    const mod = new Module(name, moduleScope.vars);
    modules.set(name, mod);
    return mod;
  }

  builtinVars = new Map(globals.vars);
  try {
    const signal = await execBlock(program, globals);
    if (signal && signal.type !== "return") throw error(`'${signal.type}' is only allowed inside a loop`);
    return { stopped: false, steps: state.steps };
  } catch (err) {
    if (err instanceof Stopped) return { stopped: true, steps: state.steps };
    if (err instanceof BdaiError) throw err;
    if (err instanceof RangeError) throw limit("The program went too deep (too much nesting or recursion)");
    throw err;
  }
}
