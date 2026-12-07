/*
ExcaliMath — Graph panel.

Opens a persistent sidepanel tab for plotting functions and data with Plotly.
Insert drops the plot onto the canvas as an SVG image whose full configuration
is stored in customData, so it can be re-opened and edited at any time.

  • Load selection — re-opens the selected plot's config for editing. Updating
    keeps the plot's position and its on-canvas size.
  • Re-theme plots — re-renders every plot in the drawing for the canvas colour:
    Catppuccin Mocha axes, labels and curves on a dark canvas, the light palette
    otherwise. "ExcaliMath Sync Colours" does the same automatically when
    Catppuccin Recolor flips a drawing and whenever a drawing opens.

Requires Excalidraw/Scripts/lib/plotly.js (vendored alongside this script).
Ported from https://github.com/tamerUAE/excalimath (packages/core/src/plugins/graph).
```js*/

const SCRIPT_NAME = "ExcaliMath Graph";
const PLOTLY_PATH = "Excalidraw/Scripts/lib/plotly.js";

const TRACE_COLORS = ["#6965db", "#e03131", "#2f9e44", "#e8590c", "#1971c2"];

const defaultAxis = () => ({
  xMin: -10, xMax: 10, yMin: -10, yMax: 10,
  xLabel: "x", yLabel: "y", showGrid: true,
});

const defaultConfig = () => ({
  functions: [{ expression: "", color: TRACE_COLORS[0] }],
  params: {},
  dataTraces: [],
  axis: defaultAxis(),
  width: 500,
  height: 400,
  backgroundColor: "transparent",
});

// ── Templates, ported from ExcaliMath's templates.ts ──
const TEMPLATES = [
  { name: "Linear Function", description: "y = x", config: {
    functions: [{ expression: "x", color: TRACE_COLORS[0], label: "y = x" }],
    dataTraces: [], axis: defaultAxis(), width: 500, height: 400, backgroundColor: "transparent" } },
  { name: "Parabola", description: "y = x²", config: {
    functions: [{ expression: "x^2", color: TRACE_COLORS[0], label: "y = x²" }],
    dataTraces: [], axis: { ...defaultAxis(), yMin: -2, yMax: 20 }, width: 500, height: 400, backgroundColor: "transparent" } },
  { name: "Trigonometric Functions", description: "sin(x) and cos(x)", config: {
    functions: [
      { expression: "sin(x)", color: TRACE_COLORS[0], label: "sin(x)" },
      { expression: "cos(x)", color: TRACE_COLORS[1], label: "cos(x)" }],
    dataTraces: [],
    axis: { xMin: -2 * Math.PI, xMax: 2 * Math.PI, yMin: -1.5, yMax: 1.5, xLabel: "x", yLabel: "y", showGrid: true },
    width: 500, height: 400, backgroundColor: "transparent" } },
  { name: "Unit Circle", description: "±√(1 − x²)", config: {
    functions: [
      { expression: "sqrt(1 - x^2)", color: TRACE_COLORS[0], label: "upper" },
      { expression: "-sqrt(1 - x^2)", color: TRACE_COLORS[0], label: "lower" }],
    dataTraces: [],
    axis: { xMin: -1.5, xMax: 1.5, yMin: -1.5, yMax: 1.5, xLabel: "x", yLabel: "y", showGrid: true },
    width: 450, height: 450, backgroundColor: "transparent" } },
  { name: "Number Line", description: "Horizontal axis from -10 to 10", config: {
    functions: [{ expression: "0", color: TRACE_COLORS[0], label: "" }],
    dataTraces: [],
    axis: { xMin: -10, xMax: 10, yMin: -1, yMax: 1, xLabel: "", yLabel: "", showGrid: false, tickInterval: 1 },
    width: 600, height: 150, backgroundColor: "transparent" } },
  { name: "Exponential Growth", description: "y = eˣ", config: {
    functions: [{ expression: "exp(x)", color: TRACE_COLORS[0], label: "y = eˣ" }],
    dataTraces: [],
    axis: { xMin: -3, xMax: 3, yMin: -1, yMax: 20, xLabel: "x", yLabel: "y", showGrid: true },
    width: 500, height: 400, backgroundColor: "transparent" } },
  { name: "Absolute Value", description: "y = |x|", config: {
    functions: [{ expression: "abs(x)", color: TRACE_COLORS[0], label: "y = |x|" }],
    dataTraces: [], axis: defaultAxis(), width: 500, height: 400, backgroundColor: "transparent" } },
];

// ══ Expression evaluator ══
// ExcaliMath uses mathjs; vendoring a second multi-megabyte library for f(x)
// is not worth it, so this is a small recursive-descent parser that compiles
// an expression to a closure. eval() is never used.
//
// Expressions may name variables other than x. Those resolve at call time from a
// scope object rather than at compile time, which is what makes the sliders cheap:
// dragging one re-runs the same compiled closure against a new scope instead of
// recompiling and re-parsing on every frame.

const FUNCS1 = {
  sin: Math.sin, cos: Math.cos, tan: Math.tan,
  asin: Math.asin, acos: Math.acos, atan: Math.atan,
  arcsin: Math.asin, arccos: Math.acos, arctan: Math.atan,
  sinh: Math.sinh, cosh: Math.cosh, tanh: Math.tanh,
  sec: (v) => 1 / Math.cos(v), csc: (v) => 1 / Math.sin(v), cot: (v) => 1 / Math.tan(v),
  exp: Math.exp, sqrt: Math.sqrt, abs: Math.abs, sign: Math.sign,
  floor: Math.floor, ceil: Math.ceil, round: Math.round,
  ln: Math.log, log: Math.log10, log10: Math.log10, log2: Math.log2,
};
const FUNCS2 = { pow: Math.pow, atan2: Math.atan2, min: Math.min, max: Math.max, mod: (a, b) => a % b };
const CONSTS = { pi: Math.PI, e: Math.E, tau: Math.PI * 2, infty: Infinity };

const isFunctionName = (name) =>
  Object.prototype.hasOwnProperty.call(FUNCS1, name) || Object.prototype.hasOwnProperty.call(FUNCS2, name);

// ── LaTeX → plain expression ──

const GREEK_NAMES = [
  "alpha", "beta", "gamma", "delta", "epsilon", "varepsilon", "zeta", "eta", "theta",
  "vartheta", "iota", "kappa", "lambda", "mu", "nu", "xi", "omicron", "pi", "varpi",
  "rho", "varrho", "sigma", "varsigma", "tau", "upsilon", "phi", "varphi", "chi", "psi",
  "omega", "Gamma", "Delta", "Theta", "Lambda", "Xi", "Pi", "Sigma", "Upsilon", "Phi",
  "Psi", "Omega", "ell", "hbar",
];
// Purely presentational commands: keep the argument, drop the styling.
const WRAPPERS = [
  "mathrm", "mathbf", "mathit", "mathsf", "mathtt", "mathcal", "mathbb", "mathnormal",
  "text", "textrm", "textbf", "operatorname", "displaystyle", "boldsymbol", "vec",
  "bar", "hat", "tilde", "overline", "underline", "left", "right",
];

/**
 * Rewrite LaTeX into the plain infix grammar the parser below understands.
 *
 * This is a rewriter, not a second parser: \frac and \sqrt become ordinary calls
 * and parentheses, subscripted names collapse into single identifiers (n_{0} -> n_0),
 * and anything unrecognised passes through as a name so it can surface as a free
 * variable instead of being rejected. Input with no backslash or brace is returned
 * untouched, so plain "sin(x)" pays nothing for this.
 */
function latexToExpression(source) {
  const s = String(source ?? "");
  if (!/[\\{}]/.test(s)) return s;
  if (/\\(?:pm|mp)(?![a-zA-Z])/.test(s)) {
    throw new Error("\\pm describes two curves — add them as two separate functions");
  }

  let out = "";
  let i = 0;

  // Contents of the {...} starting at `at`, plus the index just past its closer.
  const group = (at) => {
    let depth = 0;
    for (let j = at; j < s.length; j++) {
      if (s[j] === "\\") { j++; continue; }
      if (s[j] === "{") depth++;
      else if (s[j] === "}" && --depth === 0) return [s.slice(at + 1, j), j + 1];
    }
    throw new Error("Unbalanced { } in the LaTeX");
  };

  // One argument to a command: a braced group, a parenthesised run, another
  // command, a number, or a single character — matching TeX's own argument rules.
  const argument = (at) => {
    let j = at;
    while (j < s.length && /\s/.test(s[j])) j++;
    if (j >= s.length) return ["", j];
    if (s[j] === "{") { const [inner, next] = group(j); return [latexToExpression(inner), next]; }
    if (s[j] === "(") {
      let depth = 0;
      for (let k = j; k < s.length; k++) {
        if (s[k] === "(") depth++;
        else if (s[k] === ")" && --depth === 0) return [latexToExpression(s.slice(j + 1, k)), k + 1];
      }
      return [latexToExpression(s.slice(j + 1)), s.length];
    }
    const command = /^\\[A-Za-z]+/.exec(s.slice(j));
    if (command) return [latexToExpression(command[0]), j + command[0].length];
    const number = /^\d+(?:\.\d+)?/.exec(s.slice(j));
    if (number) return [number[0], j + number[0].length];
    return [s[j], j + 1];
  };

  while (i < s.length) {
    const ch = s[i];

    if (ch === "\\") {
      const match = /^\\([A-Za-z]+|.)/.exec(s.slice(i));
      if (!match) { i++; continue; }
      const name = match[1];
      i += match[0].length;

      if (!/^[A-Za-z]+$/.test(name)) { out += " "; continue; }   // \, \; \! \\ — spacing

      if (name === "left" || name === "right") {
        while (i < s.length && /\s/.test(s[i])) i++;
        if (s[i] === ".") i++;            // \left. and \right. have no delimiter
        continue;                         // the delimiter itself is emitted normally
      }
      if (/^[dtc]?frac$/.test(name)) {
        const [numerator, afterNumerator] = argument(i); i = afterNumerator;
        const [denominator, afterDenominator] = argument(i); i = afterDenominator;
        out += `((${numerator})/(${denominator}))`;
        continue;
      }
      if (name === "sqrt") {
        let index = null;
        while (i < s.length && /\s/.test(s[i])) i++;
        if (s[i] === "[") {
          const close = s.indexOf("]", i);
          if (close > 0) { index = latexToExpression(s.slice(i + 1, close)); i = close + 1; }
        }
        const [radicand, next] = argument(i); i = next;
        out += index ? `((${radicand})^(1/(${index})))` : `sqrt(${radicand})`;
        continue;
      }
      if (name === "cdot" || name === "times" || name === "ast") { out += "*"; continue; }
      if (name === "div") { out += "/"; continue; }
      if (WRAPPERS.includes(name)) {
        const [inner, next] = argument(i); i = next;
        out += `(${inner})`;
        continue;
      }
      if (GREEK_NAMES.includes(name)) { out += ` ${name} `; continue; }
      if (isFunctionName(name)) {
        // \sin^{2}\theta is (sin(theta))^2, not sin(2 theta) — the power binds outside.
        let power = null;
        let j = i;
        while (j < s.length && /\s/.test(s[j])) j++;
        if (s[j] === "^") { const [p, next] = argument(j + 1); power = p; i = next; }
        const [arg, next] = argument(i); i = next;
        out += power ? `((${name}(${arg}))^(${power}))` : `${name}(${arg})`;
        continue;
      }
      out += ` ${name} `;                 // unknown command: let it become a variable
      continue;
    }

    if (ch === "{") { const [inner, next] = group(i); i = next; out += `(${latexToExpression(inner)})`; continue; }
    if (ch === "}") { i++; continue; }    // stray closer, already reported elsewhere
    if (ch === "_") {
      // A subscript is part of the name, not an operation: n_{0} is one variable.
      const [sub, next] = argument(i + 1); i = next;
      out += `_${sub.replace(/[^A-Za-z0-9]/g, "")} `;
      continue;
    }
    out += ch; i++;
  }
  return out;
}

// Juxtaposition means multiplication — "2x", "n_0 sqrt(2)", "(x+1)(x-1)" — but only
// between things that are values. A function name followed by "(" is a call.
function insertImplicitMultiplication(tokens) {
  const out = [];
  for (let k = 0; k < tokens.length; k++) {
    const a = tokens[k], b = tokens[k + 1];
    out.push(a);
    if (b === undefined) continue;
    const aIsValue = /^[\d.]/.test(a) || a === ")" ||
      (/^[A-Za-z_]/.test(a) && !isFunctionName(a.toLowerCase()));
    const bOpensValue = /^[\d.]/.test(b) || /^[A-Za-z_]/.test(b) || b === "(";
    if (aIsValue && bOpensValue) out.push("*");
  }
  return out;
}

/**
 * Compile to { fn, variables }. fn(x, scope) takes the free variables from `scope`;
 * a name missing from the scope evaluates to NaN, which plots as a gap rather than
 * throwing mid-render.
 */
function compileExpression(source) {
  const src = latexToExpression(source);
  const raw = [];
  const re = /\s*([A-Za-z_][A-Za-z0-9_]*|\d+\.?\d*|\.\d+|\*\*|[+\-*/%^(),])/g;
  let pos = 0, m;
  while ((m = re.exec(src)) !== null) {
    if (m.index !== pos && src.slice(pos, m.index).trim()) {
      throw new Error(`Unexpected character at ${pos + 1}`);
    }
    raw.push(m[1] === "**" ? "^" : m[1]);
    pos = re.lastIndex;
  }
  if (src.slice(pos).trim()) throw new Error(`Unexpected character at ${pos + 1}`);
  if (!raw.length) throw new Error("Empty expression");

  const tokens = insertImplicitMultiplication(raw);
  const variables = new Set();

  let i = 0;
  const peek = () => tokens[i];
  const eat = (t) => { if (tokens[i] !== t) throw new Error(`Expected '${t}'`); i++; };

  function parseExpr() {
    let left = parseTerm();
    while (peek() === "+" || peek() === "-") {
      const op = tokens[i++], right = parseTerm();
      left = op === "+" ? ((l, r) => (x, s) => l(x, s) + r(x, s))(left, right)
                        : ((l, r) => (x, s) => l(x, s) - r(x, s))(left, right);
    }
    return left;
  }
  function parseTerm() {
    let left = parseUnary();
    while (peek() === "*" || peek() === "/" || peek() === "%") {
      const op = tokens[i++], right = parseUnary();
      left = op === "*" ? ((l, r) => (x, s) => l(x, s) * r(x, s))(left, right)
           : op === "/" ? ((l, r) => (x, s) => l(x, s) / r(x, s))(left, right)
                        : ((l, r) => (x, s) => l(x, s) % r(x, s))(left, right);
    }
    return left;
  }
  // Unary minus binds looser than '^', so -2^2 is -(2^2) = -4, matching mathjs.
  function parseUnary() {
    if (peek() === "-") { i++; const v = parseUnary(); return (x, s) => -v(x, s); }
    if (peek() === "+") { i++; return parseUnary(); }
    return parsePower();
  }
  // Right-associative: 2^3^2 is 2^(3^2). The exponent takes a unary so 2^-2 parses.
  function parsePower() {
    const base = parsePrimary();
    if (peek() === "^") { i++; const exp = parseUnary(); return (x, s) => Math.pow(base(x, s), exp(x, s)); }
    return base;
  }
  function parsePrimary() {
    const t = peek();
    if (t === undefined) throw new Error("Unexpected end of expression");
    if (t === "(") { i++; const v = parseExpr(); eat(")"); return v; }
    if (/^[\d.]/.test(t)) { i++; const n = parseFloat(t); return () => n; }
    if (/^[A-Za-z_]/.test(t)) {
      i++;
      const lower = t.toLowerCase();
      if (peek() === "(") {
        i++;
        const args = [];
        if (peek() !== ")") { args.push(parseExpr()); while (peek() === ",") { i++; args.push(parseExpr()); } }
        eat(")");
        if (FUNCS1[lower] && args.length === 1) { const f = FUNCS1[lower], a = args[0]; return (x, s) => f(a(x, s)); }
        if (FUNCS2[lower] && args.length === 2) { const f = FUNCS2[lower], a = args[0], b = args[1]; return (x, s) => f(a(x, s), b(x, s)); }
        throw new Error(`Unknown function '${t}' with ${args.length} argument(s)`);
      }
      if (lower === "x") return (x) => x;
      if (lower in CONSTS) { const c = CONSTS[lower]; return () => c; }
      // Anything else is a free variable. Case matters: Gamma is not gamma.
      variables.add(t);
      return (x, s) => {
        const v = s ? s[t] : undefined;
        return typeof v === "number" ? v : NaN;
      };
    }
    throw new Error(`Unexpected token '${t}'`);
  }

  const fn = parseExpr();
  if (i !== tokens.length) throw new Error(`Unexpected token '${tokens[i]}'`);
  return { fn, variables: [...variables] };
}

function validateExpression(expression) {
  if (!expression.trim()) return null;
  try { compileExpression(expression); return null; }
  catch (err) { return err?.message ?? "Invalid expression"; }
}

// Every free variable across every function, in first-seen order.
function freeVariablesOf(functions) {
  const seen = [];
  for (const fn of functions) {
    if (!fn.expression || !fn.expression.trim()) continue;
    try {
      for (const name of compileExpression(fn.expression).variables) {
        if (!seen.includes(name)) seen.push(name);
      }
    } catch { /* an expression that will not compile contributes no sliders */ }
  }
  return seen;
}

const scopeOf = (params) => {
  const scope = {};
  for (const [name, p] of Object.entries(params || {})) scope[name] = Number(p.value);
  return scope;
};

function evaluateFunction(expression, xMin, xMax, scope, numPoints = 400) {
  const { fn } = compileExpression(expression);
  const step = (xMax - xMin) / numPoints;
  const x = [], y = [];
  for (let k = 0; k <= numPoints; k++) {
    const xv = xMin + k * step;
    x.push(xv);
    let yv;
    try { yv = fn(xv, scope); } catch { yv = NaN; }
    // NaN breaks the line at discontinuities rather than bridging them.
    y.push(typeof yv === "number" && isFinite(yv) ? yv : NaN);
  }
  return { x, y };
}

// ══ Auto-scale ══

/**
 * Fit the y range to what the curves actually do over the current x range.
 *
 * Plain min/max is useless here: one asymptote near a pole drags the range to
 * 1e17 and flattens everything else into the axis. Trimming to the 2nd–98th
 * percentile of the finite samples keeps the body of the curve visible and lets
 * the spike run off the top, which is what Desmos-style autoscale does too.
 */
function autoScaleAxis(config) {
  const scope = scopeOf(config.params);
  const samples = [];
  for (const fn of config.functions) {
    if (!fn.expression || !fn.expression.trim()) continue;
    try {
      const { y } = evaluateFunction(fn.expression, config.axis.xMin, config.axis.xMax, scope, 600);
      for (const v of y) if (typeof v === "number" && isFinite(v)) samples.push(v);
    } catch { /* an expression that will not compile cannot constrain the view */ }
  }
  for (const dt of config.dataTraces || []) {
    for (const v of dt.yValues || []) if (isFinite(v)) samples.push(v);
  }
  if (samples.length < 2) return false;

  samples.sort((a, b) => a - b);
  const at = (q) => samples[Math.min(samples.length - 1, Math.max(0, Math.round(q * (samples.length - 1))))];
  let lo = at(0.02), hi = at(0.98);
  if (!(hi > lo)) { lo = samples[0]; hi = samples[samples.length - 1]; }
  if (!(hi > lo)) { lo -= 1; hi += 1; }                 // a constant function

  const pad = (hi - lo) * 0.08;
  lo -= pad; hi += pad;
  if (lo > 0 && lo < (hi - lo) * 0.5) lo = 0;           // keep zero in view when close
  if (hi < 0 && -hi < (hi - lo) * 0.5) hi = 0;

  // Round outward to a readable step so the ticks are not 3.7194…
  const step = Math.pow(10, Math.floor(Math.log10(Math.max(1e-12, hi - lo)))) / 2;
  config.axis.yMin = Math.floor(lo / step) * step;
  config.axis.yMax = Math.ceil(hi / step) * step;
  return true;
}

// ══ AI assist ══
// Models and the bridge URL come from lib/excalimath-ai.json so every ExcaliMath
// script agrees on them; this panel never hardcodes a model of its own.

const AI_SETTINGS_PATH = "Excalidraw/Scripts/lib/excalimath-ai.json";
const AI_DEFAULTS = {
  bridgeUrl: "http://127.0.0.1:8765",
  defaultModel: "claude-sonnet-5",
  models: [{ id: "claude-sonnet-5", label: "Claude Sonnet 5", provider: "claude" }],
};

async function loadAiSettings() {
  try {
    if (await app.vault.adapter.exists(AI_SETTINGS_PATH)) {
      return { ...AI_DEFAULTS, ...JSON.parse(await app.vault.adapter.read(AI_SETTINGS_PATH)) };
    }
  } catch (err) {
    console.error("ExcaliMath: could not read AI settings", err);
  }
  return { ...AI_DEFAULTS };
}

async function bridgeToken(base) {
  const res = await fetch(`${base}/token`);
  if (!res.ok) throw new Error(`bridge token handshake failed (${res.status})`);
  return (await res.json()).token;
}

const AI_SYSTEM = [
  "You repair and configure 2-D function plots. Reply with one JSON object and nothing else.",
  "Schema: {\"functions\":[{\"expression\":string,\"label\":string}],",
  "\"params\":{name:{\"value\":number,\"min\":number,\"max\":number,\"step\":number}},",
  "\"axis\":{\"xMin\":number,\"xMax\":number,\"yMin\":number,\"yMax\":number},\"note\":string}",
  "Expressions use plain infix syntax in the single variable x: + - * / ^ % and the",
  "functions sin cos tan asin acos atan sinh cosh tanh sec csc cot exp sqrt abs sign",
  "floor ceil round ln log log2 log10 pow atan2 min max mod, with the constants pi, e, tau.",
  "Any other name is a free parameter and must appear in params with a sensible range.",
  "Keep the user's intent; fix only what is broken. Omit any key you do not want changed.",
].join(" ");

async function askAi(model, provider, payload, note) {
  const settings = await loadAiSettings();
  // The Claude Canvas plugin's URL is per device (desktop vs iPad); the JSON is shared.
  const cc = ea.plugin.app.plugins.plugins["claude-bridge"];
  const base = String(cc?.settings?.bridgeUrl || settings.bridgeUrl || AI_DEFAULTS.bridgeUrl).replace(/\/+$/, "");
  const token = await bridgeToken(base);
  const path = provider === "codex" ? "/codex/v1/chat/completions" : "/v1/chat/completions";
  const res = await fetch(base + path, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${token}`,
      "x-api-key": token,
    },
    body: JSON.stringify({
      model,
      max_tokens: 1200,
      messages: [
        { role: "system", content: AI_SYSTEM },
        { role: "user", content: `${note}\n\n${JSON.stringify(payload, null, 2)}` },
      ],
    }),
  });
  if (!res.ok) throw new Error(`bridge returned ${res.status}: ${(await res.text()).slice(0, 200)}`);
  const json = await res.json();
  const text = json.choices?.[0]?.message?.content
    ?? (json.content || []).map((c) => c.text || "").join("")
    ?? "";
  return parseAiReply(text);
}

// The model is asked for bare JSON, but fenced or prose-wrapped replies are common
// enough that recovering the first balanced object costs less than a retry.
function parseAiReply(text) {
  const cleaned = String(text || "").trim().replace(/^```(?:json)?\s*|\s*```$/g, "").trim();
  const attempts = [cleaned];
  const brace = cleaned.match(/\{[\s\S]*\}/);
  if (brace) attempts.push(brace[0]);
  let failure = null;
  for (const attempt of attempts) {
    try { return JSON.parse(attempt); } catch (err) { failure = err; }
  }
  throw new Error(`the model did not return JSON (${failure?.message ?? "unknown"})`);
}

function applyAiReply(reply) {
  const changed = [];
  if (Array.isArray(reply.functions) && reply.functions.length) {
    config.functions = reply.functions
      .filter((f) => f && typeof f.expression === "string")
      .map((f, idx) => ({
        expression: f.expression,
        label: typeof f.label === "string" ? f.label : "",
        color: config.functions[idx]?.color ?? TRACE_COLORS[idx % TRACE_COLORS.length],
      }));
    if (!config.functions.length) config.functions = [{ expression: "", color: TRACE_COLORS[0] }];
    changed.push("functions");
  }
  // Sliders are reconciled against the expressions first, so a suggested range for
  // a variable that no longer exists is dropped rather than left dangling.
  const live = syncParams();
  if (reply.params && typeof reply.params === "object") {
    for (const [name, p] of Object.entries(reply.params)) {
      if (!live.includes(name) || !p || typeof p !== "object") continue;
      const target = config.params[name];
      for (const key of ["value", "min", "max", "step"]) {
        if (typeof p[key] === "number" && isFinite(p[key])) target[key] = p[key];
      }
    }
    changed.push("parameters");
  }
  if (reply.axis && typeof reply.axis === "object") {
    for (const key of ["xMin", "xMax", "yMin", "yMax"]) {
      if (typeof reply.axis[key] === "number" && isFinite(reply.axis[key])) config.axis[key] = reply.axis[key];
    }
    changed.push("axes");
  }
  return changed;
}

// ══ Plotly loading ══

const app = ea.plugin.app;

async function loadPlotly() {
  if (window._excalimathPlotly) return window._excalimathPlotly;
  if (!(await app.vault.adapter.exists(PLOTLY_PATH))) {
    throw new Error(`Plotly not found at ${PLOTLY_PATH}`);
  }
  const code = await app.vault.adapter.read(PLOTLY_PATH);
  // Obsidian's renderer defines module/exports, so this bundled library takes the
  // CommonJS branch. Pass a shim to capture it without touching window.
  const shim = { exports: {} };
  new Function("module", "exports", code)(shim, shim.exports);
  const P = shim.exports && shim.exports.newPlot ? shim.exports : window.Plotly;
  if (!P || !P.newPlot) throw new Error("Plotly loaded but newPlot was not found");
  window._excalimathPlotly = P;
  return P;
}

// ══ Theme ══
// Read the canvas colour, not Excalidraw's light/dark flag: the Catppuccin Mocha
// template keeps the flag on "light" (so nothing is inverted) and paints the canvas
// #1e1e2e, so the flag alone gave dark axes and labels on a dark canvas. In
// Excalidraw's dark mode the canvas and SVG images are inverted together, so judging
// the stored colour stays right there too.
const CATPPUCCIN_MOCHA_BG = new Set(["#1e1e2e", "#181825", "#11111b"]);

function normalizeHex(hex) {
  let h = String(hex ?? "").trim().toLowerCase();
  if (/^#[0-9a-f]{3}$/.test(h)) h = "#" + [...h.slice(1)].map((c) => c + c).join("");
  return h;
}

function relativeLuminance(hex) {
  const h = normalizeHex(hex);
  if (!/^#[0-9a-f]{6}$/.test(h)) return 1;
  const [r, g, b] = [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16) / 255);
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

function isDarkCanvas() {
  try {
    const bg = normalizeHex(ea.getExcalidrawAPI().getAppState().viewBackgroundColor);
    return CATPPUCCIN_MOCHA_BG.has(bg) || relativeLuminance(bg) < 0.35;
  } catch { return document.body.classList.contains("theme-dark"); }
}

// The default trace colours and their Catppuccin Mocha counterparts — the same pairs
// Catppuccin Recolor maps strokes to, so a plot matches the rest of the drawing. A
// plot's stored colours never change; each render translates them to the side that
// suits the canvas, so flipping back and forth is exact. Other colours pass through.
const MOCHA_TRACE = {
  "#6965db": "#b4befe",  // violet → lavender
  "#e03131": "#f38ba8",  // red
  "#2f9e44": "#a6e3a1",  // green
  "#e8590c": "#fab387",  // orange → peach
  "#1971c2": "#89b4fa",  // blue
};
const LIGHT_TRACE = Object.fromEntries(Object.entries(MOCHA_TRACE).map(([light, mocha]) => [mocha, light]));

// A plot with a solid background of its own is themed against that; a transparent
// one (the default) against the canvas it sits on.
function themeFor(config) {
  const solid = normalizeHex(config?.backgroundColor);
  const dark = /^#[0-9a-f]{6}$/.test(solid) ? relativeLuminance(solid) < 0.35 : isDarkCanvas();
  return dark
    ? { dark: true, fg: "#cdd6f4", grid: "rgba(205,214,244,0.12)", zero: "#9399b2",
        trace: (c) => MOCHA_TRACE[normalizeHex(c)] ?? c }
    : { dark: false, fg: "#1e1e1e", grid: "rgba(0,0,0,0.12)", zero: "#444444",
        trace: (c) => LIGHT_TRACE[normalizeHex(c)] ?? c };
}

// ══ Rendering ══

function svgToDataUrl(svg) {
  const bytes = new TextEncoder().encode(svg);
  let bin = "";
  for (const b of bytes) bin += String.fromCharCode(b);
  return "data:image/svg+xml;base64," + btoa(bin);
}

async function renderGraph(config) {
  const Plotly = await loadPlotly();
  const theme = themeFor(config);
  const { functions, dataTraces, axis, width, height } = config;
  const traces = [];
  const scope = scopeOf(config.params);

  for (const fn of functions) {
    if (!fn.expression || !fn.expression.trim()) continue;
    try {
      const { x, y } = evaluateFunction(fn.expression, axis.xMin, axis.xMax, scope);
      traces.push({ x, y, type: "scatter", mode: "lines",
        name: fn.label || fn.expression, line: { color: theme.trace(fn.color), width: 2.5 } });
    } catch { /* skip invalid functions, as ExcaliMath does */ }
  }
  for (const dt of dataTraces) {
    const colour = theme.trace(dt.color);
    traces.push({ x: dt.xValues, y: dt.yValues, type: "scatter",
      mode: dt.mode === "scatter" ? "markers" : "lines",
      name: dt.label || "Data", marker: { color: colour, size: 6 }, line: { color: colour, width: 2 } });
  }
  if (!traces.length) throw new Error("No valid traces to plot");

  const axisBase = (range, label) => ({
    range, title: { text: label, font: { color: theme.fg } },
    showgrid: axis.showGrid, gridcolor: theme.grid,
    zeroline: true, zerolinewidth: 1.5, zerolinecolor: theme.zero,
    linecolor: theme.fg, tickfont: { color: theme.fg },
    dtick: axis.tickInterval,
  });

  const layout = {
    width, height,
    xaxis: axisBase([axis.xMin, axis.xMax], axis.xLabel),
    yaxis: axisBase([axis.yMin, axis.yMax], axis.yLabel),
    margin: { l: 50, r: 30, t: 20, b: 50 },
    paper_bgcolor: config.backgroundColor === "transparent" ? "rgba(0,0,0,0)" : config.backgroundColor,
    plot_bgcolor: config.backgroundColor === "transparent" ? "rgba(0,0,0,0)" : config.backgroundColor,
    showlegend: traces.length > 1,
    legend: { x: 0.02, y: 0.98, font: { color: theme.fg } },
    font: { family: "Arial, sans-serif", size: 12, color: theme.fg },
  };

  const container = document.createElement("div");
  container.style.cssText = "position:absolute;left:-9999px;top:-9999px;visibility:hidden";
  document.body.appendChild(container);
  try {
    await Plotly.newPlot(container, traces, layout, { staticPlot: true, responsive: false });
    const svgEl = container.querySelector("svg");
    if (!svgEl) throw new Error("Plotly did not generate SVG output");
    if (config.backgroundColor === "transparent") {
      svgEl.querySelectorAll("rect.bg").forEach((n) => n.remove());
      const mainBg = svgEl.querySelector(".main-svg > rect");
      if (mainBg) mainBg.setAttribute("fill", "none");
    }
    svgEl.setAttribute("xmlns", "http://www.w3.org/2000/svg");
    const svg = svgEl.outerHTML;
    Plotly.purge(container);
    return { svg, dataUrl: svgToDataUrl(svg), width, height, theme: theme.dark ? "dark" : "light" };
  } finally {
    document.body.removeChild(container);
  }
}

function parseCsvData(csv) {
  const lines = csv.trim().split("\n").map((l) => l.trim()).filter(Boolean);
  if (!lines.length) throw new Error("No data found");
  const xValues = [], yValues = [];
  for (const line of lines) {
    const parts = line.split(/[,\t]+/).map((s) => s.trim());
    if (parts.length < 2) continue;
    const x = parseFloat(parts[0]), y = parseFloat(parts[1]);
    if (isNaN(x) || isNaN(y)) continue; // silently drops a header row
    xValues.push(x); yValues.push(y);
  }
  if (!xValues.length) throw new Error("No valid numeric data found");
  return { xValues, yValues };
}

// ══ Canvas ══

// customData matches ExcaliMath's own schema so plots stay interoperable.
function graphConfigOf(element) {
  const raw = element?.customData?.excalimath_graph_config;
  if (!raw || element?.customData?.excalimath_type !== "graph") return null;
  try { return JSON.parse(raw); } catch { return null; }
}

async function placeGraph(config, x, y, viewWidth, viewHeight) {
  const { dataUrl, theme } = await renderGraph(config);
  ea.clear();
  const id = await ea.addImage({ topX: x, topY: y, imageFile: dataUrl, scale: false });
  const el = ea.getElement(id);
  if (el) {
    // Preserve the plot's on-canvas footprint; honour a changed aspect ratio
    // by deriving the height from the retained width.
    if (viewWidth && viewHeight) {
      el.width = viewWidth;
      el.height = viewWidth * (config.height / config.width);
    } else {
      el.width = config.width;
      el.height = config.height;
    }
  }
  ea.addAppendUpdateCustomData(id, {
    excalimath_type: "graph",
    excalimath_source: "excalimath",
    excalimath_graph_config: JSON.stringify(config),
    [GRAPH_THEME_KEY]: theme,
  });
  return id;
}

// ══ Re-theming ══

// The theme a plot was last drawn for. Plots from before this was recorded were all
// drawn with the light palette: the old theme test only saw Excalidraw's flag, which
// the Catppuccin Mocha template leaves on light.
const GRAPH_THEME_KEY = "excalimath_graph_theme";
const drawnFor = (element) => element.customData?.[GRAPH_THEME_KEY] ?? "light";

// The plot's SVG file when no other note links it, so it can be re-rendered in place;
// null when it is shared or not a vault file.
function ownSvgFile(view, fileId) {
  const file = view.excalidrawData?.getFile?.(fileId)?.file;
  if (!file || file.extension !== "svg") return null;
  const shared = Object.entries(app.metadataCache.resolvedLinks)
    .some(([source, links]) => source !== view.file?.path && links[file.path]);
  return shared ? null : file;
}

/**
 * Re-render plots so their axes, labels and curves suit the canvas. Only plots drawn
 * for the other theme are touched, unless `force` is set. Each element keeps its id,
 * position, size and groups. A plot whose SVG file belongs to this drawing alone is
 * re-rendered into that same file, so flipping a drawing back and forth leaves no
 * stray "Pasted Image" files; a shared file is left alone and the plot gets a new one.
 */
async function rethemeGraphs({ force = false } = {}) {
  const view = ea.targetView;
  const result = { changed: 0, failed: 0, graphs: 0, dark: isDarkCanvas() };
  if (!view?.excalidrawAPI) return result;

  // Elements copied from one plot share its file — and its config — so render once.
  const byFile = new Map();
  for (const element of ea.getViewElements()) {
    const config = graphConfigOf(element);
    if (!config) continue;
    result.graphs++;
    const want = themeFor(config).dark ? "dark" : "light";
    if (!force && drawnFor(element) === want) continue;
    if (!byFile.has(element.fileId)) byFile.set(element.fileId, { config, want, elements: [] });
    byFile.get(element.fileId).elements.push(element);
  }
  if (!byFile.size) return result;

  const rewritten = new Set();                    // files now holding the new render
  const replaced = new Map();                     // old file id → new image's file id
  ea.clear();
  for (const [fileId, plan] of byFile) {
    try {
      const rendered = await renderGraph(plan.config);
      const file = ownSvgFile(view, fileId);
      if (file) {
        await app.vault.modify(file, rendered.svg);
        rewritten.add(fileId);
      } else {
        // Let addImage register the image the way it does for a new plot, then
        // keep only that registration; the existing elements take its file id.
        const temp = await ea.addImage({ topX: 0, topY: 0, imageFile: rendered.dataUrl, scale: false });
        replaced.set(fileId, ea.getElement(temp).fileId);
        delete ea.elementsDict[temp];
      }
    } catch (err) {
      console.error("ExcaliMath: could not re-render a plot", err);
      result.failed += plan.elements.length;
    }
  }

  const done = [...byFile].filter(([fileId]) => rewritten.has(fileId) || replaced.has(fileId));
  if (!done.length) return result;
  ea.copyViewElementsToEAforEditing(done.flatMap(([, plan]) => plan.elements));
  for (const [fileId, plan] of done) {
    for (const element of plan.elements) {
      if (replaced.has(fileId)) ea.getElement(element.id).fileId = replaced.get(fileId);
      ea.addAppendUpdateCustomData(element.id, { [GRAPH_THEME_KEY]: plan.want });
      result.changed++;
    }
  }
  await ea.addElementsToView(false, false, false);
  ea.clear();
  // addElementsToView's own save would run before Excalidraw reports the change and
  // write nothing, so mark the drawing changed and save it now.
  view.setDirty?.();
  await view.save?.(false);
  // A rewritten file keeps its id, so ask the view to read it again from disk.
  if (rewritten.size) view.scheduleSceneFileDeferredValidation?.(rewritten, false, true);
  return result;
}


// Put the Excalidraw sidepanel in whichever window the drawing is in.
//
// The plugin's getOrCreate() takes getLeavesOfType(...)[0] regardless of window and
// otherwise falls back to getRightLeaf(), which only exists in the main window. With
// a drawing popped out to another monitor the panel therefore lands on the wrong
// screen. Window identity comes from the leaf's container, exactly as the plugin's
// own getContainerForDocument does.
//
// This is a no-op whenever a panel already sits in the right window, so repeated
// script runs never churn the layout or disturb other plugins' tabs.
const SIDEPANEL_TYPE = "excalidraw-sidepanel";

function containerOf(leaf) {
  try { return leaf?.getContainer?.() ?? null; } catch { return null; }
}

function drawingLeaf() {
  const ws = ea.plugin.app.workspace;
  const leaves = ws.getLeavesOfType("excalidraw");
  if (!leaves.length) return null;
  // Prefer the drawing actually being worked in.
  const lastId = ea.plugin.lastActiveExcalidrawLeafID;
  const last = lastId ? leaves.find((l) => l.id === lastId) : null;
  return last ?? leaves.find((l) => l === ws.activeLeaf) ?? leaves[0];
}

async function ensureSidepanelNearDrawing() {
  try {
    const ws = ea.plugin.app.workspace;
    const drawing = drawingLeaf();
    if (!drawing) return;                       // nothing open — leave the layout alone
    const target = containerOf(drawing);
    if (!target) return;

    const panels = ws.getLeavesOfType(SIDEPANEL_TYPE);
    // Common case: already in the right window. Do nothing at all.
    if (panels.some((p) => containerOf(p) === target)) return;

    // Any surviving panel in another window would win getLeavesOfType()[0].
    for (const p of panels) p.detach();

    // The main window has real sidebars, so let the plugin use getRightLeaf there.
    if (target === ws.rootSplit) return;

    // Popout windows have no sidebars: place the panel beside the drawing instead.
    const leaf = ws.createLeafBySplit(drawing);
    await leaf.setViewState({ type: SIDEPANEL_TYPE, active: true });
  } catch (err) {
    console.error("ExcaliMath: could not place the sidepanel", err);
  }
}

// A sidepanel tab restored at startup is executed as executeScript(void 0, …) — with
// no view — so ea.targetView is undefined and every canvas call silently no-ops.
// Rebind to whichever drawing is live before each action that touches the canvas.
function useDrawing() {
  const ws = ea.plugin.app.workspace;
  const view = ea.targetView
    ?? ea.plugin.activeExcalidrawView
    ?? ws.getLeavesOfType("excalidraw").map((l) => l.view).find(Boolean)
    ?? null;
  if (view && ea.targetView !== view) {
    try { ea.setView(view); } catch { ea.targetView = view; }
  }
  return view ?? null;
}

// ExcaliMath Sync Colours runs this script without a panel, only to re-theme the
// plots of the drawing it was handed.
if (utils?.executionSource === "excalimath-sync") return await rethemeGraphs();

await ensureSidepanelNearDrawing();

// ══ Panel ══
const existing = ea.checkForActiveSidepanelTabForScript
  ? ea.checkForActiveSidepanelTabForScript()
  : null;
if (existing) { ea.toggleSidepanelView?.(); return; }

const tab = await ea.createSidepanelTab(SCRIPT_NAME, true, true);
if (!tab) { new Notice("ExcaliMath: could not open the sidepanel tab."); return; }

const root = tab.contentEl;
while (root.firstChild) root.removeChild(root.firstChild);

const style = document.createElement("style");
style.textContent = `
.exg-wrap { display:flex; flex-direction:column; gap:10px; padding:10px; height:100%; box-sizing:border-box; overflow-y:auto; }
.exg-label { font-size:12px; font-weight:600; color:var(--text-muted); text-transform:uppercase; letter-spacing:.04em; }
.exg-tabs { display:flex; gap:4px; }
.exg-tabs button { flex:1; padding:4px 6px; font-size:12px; }
.exg-tabs button.exg-on { background:var(--interactive-accent); color:var(--text-on-accent); }
.exg-fn { display:flex; gap:6px; align-items:center; }
.exg-fn input[type=text] { flex:1; min-width:0; font-family:var(--font-monospace); font-size:12px; }
.exg-fn input[type=color] { width:28px; height:26px; padding:0; border:none; background:none; flex:none; }
.exg-fn button { flex:none; padding:2px 8px; }
.exg-err { color:var(--text-error); font-size:11px; font-family:var(--font-monospace); }
.exg-grid { display:grid; grid-template-columns:auto 1fr auto 1fr; gap:6px; align-items:center; font-size:12px; color:var(--text-muted); }
.exg-grid input { width:100%; min-width:0; box-sizing:border-box; }
.exg-preview { display:flex; align-items:center; justify-content:center; min-height:80px;
  background:var(--background-primary-alt); border:1px solid var(--background-modifier-border); border-radius:6px; padding:6px; }
.exg-preview img { max-width:100%; height:auto; }
.exg-row { display:flex; gap:8px; }
.exg-row button { flex:1; }
.exg-status { font-size:11px; color:var(--text-muted); min-height:14px; }
.exg-tpl { padding:5px 10px; font-size:13px; cursor:pointer; border-radius:4px; color:var(--text-normal); }
.exg-tpl:hover { background:var(--background-modifier-hover); }
.exg-tpl small { color:var(--text-muted); }
`;
root.appendChild(style);

style.textContent += `
  .exg-param { display: flex; align-items: center; gap: 6px; margin: 3px 0; }
  .exg-param-name { min-width: 54px; font-family: var(--font-monospace); font-size: 12px; }
  .exg-slider { flex: 1 1 auto; min-width: 60px; }
  .exg-param-num { width: 68px; }
  .exg-param-bound { width: 52px; opacity: 0.65; }
`;

const wrap = document.createElement("div");
wrap.className = "exg-wrap";
root.appendChild(wrap);

function el(tag, cls, parent, text) {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text !== undefined) n.textContent = text;
  (parent || wrap).appendChild(n);
  return n;
}
function field(parent, label, value, onChange, type = "number") {
  el("span", null, parent, label);
  const inp = el("input", null, parent);
  inp.type = type;
  inp.value = value;
  inp.addEventListener("change", () => onChange(inp.value));
  return inp;
}

let config = defaultConfig();
let editing = null;      // { element, viewWidth, viewHeight }
let activeTab = "functions";

const tabsRow = el("div", "exg-tabs", wrap);
const paneHost = el("div", null, wrap);
const paramHost = el("div", null, wrap);

el("div", "exg-label", wrap, "Axes");
const axisGrid = el("div", "exg-grid", wrap);

el("div", "exg-label", wrap, "Preview");
const preview = el("div", "exg-preview", wrap);

const aiRow = el("div", "exg-row", wrap);
const autoScaleBtn = el("button", null, aiRow, "Auto-scale");
autoScaleBtn.title = "Fit the y range to the curves, ignoring asymptote spikes";
const modelSelect = el("select", null, aiRow);
modelSelect.title = "Model used by Ask AI";
const askBtn = el("button", null, aiRow, "Ask AI");
askBtn.title = "Send the current expressions and errors for repair";

// Populated from the shared settings file; ExcaliMath AI Settings edits it.
let aiModels = [];
(async () => {
  const settings = await loadAiSettings();
  aiModels = settings.models || [];
  for (const m of aiModels) {
    const option = el("option", null, modelSelect, m.label || m.id);
    option.value = m.id;
  }
  if (aiModels.some((m) => m.id === settings.defaultModel)) modelSelect.value = settings.defaultModel;
})();

autoScaleBtn.addEventListener("click", () => {
  if (autoScaleAxis(config)) {
    renderAxis();
    schedulePreview();
    status.textContent = `Auto-scaled to y ∈ [${config.axis.yMin}, ${config.axis.yMax}].`;
  } else {
    status.textContent = "Nothing plottable to scale to yet.";
  }
});

askBtn.addEventListener("click", async () => {
  const chosen = aiModels.find((m) => m.id === modelSelect.value) ?? aiModels[0];
  if (!chosen) { status.textContent = "No models configured — open ExcaliMath AI Settings."; return; }
  askBtn.disabled = true;
  const previous = askBtn.textContent;
  askBtn.textContent = "Asking…";
  status.textContent = `Asking ${chosen.label || chosen.id}…`;
  try {
    const payload = {
      functions: config.functions.map((f) => ({
        expression: f.expression,
        error: validateExpression(f.expression) ?? null,
      })),
      params: config.params,
      axis: config.axis,
    };
    const reply = await askAi(chosen.id, chosen.provider, payload,
      "Repair these expressions and choose sensible parameter ranges and axes.");
    const changed = applyAiReply(reply);
    renderPane(); renderAxis(); schedulePreview();
    status.textContent = changed.length
      ? `Updated ${changed.join(", ")}.${reply.note ? " " + reply.note : ""}`
      : "The model suggested no changes.";
  } catch (err) {
    status.textContent = `Ask AI failed: ${err?.message ?? err}`;
  } finally {
    askBtn.disabled = false;
    askBtn.textContent = previous;
  }
});

const btnRow = el("div", "exg-row", wrap);
const insertBtn = el("button", null, btnRow, "Insert");
insertBtn.classList.add("mod-cta");
const loadBtn = el("button", null, btnRow, "Load selection");
const rethemeBtn = el("button", null, wrap, "Re-theme plots in this drawing");
const status = el("div", "exg-status", wrap);

function setEditing(target) {
  editing = target;
  insertBtn.textContent = target ? "Update plot" : "Insert";
  status.textContent = target ? "Editing the selected plot." : "";
}

// ── Panes ──

function renderTabs() {
  while (tabsRow.firstChild) tabsRow.removeChild(tabsRow.firstChild);
  for (const id of ["functions", "data", "templates"]) {
    const b = el("button", activeTab === id ? "exg-on" : null, tabsRow, id[0].toUpperCase() + id.slice(1));
    b.addEventListener("click", () => { activeTab = id; renderTabs(); renderPane(); });
  }
}

function renderPane() {
  while (paneHost.firstChild) paneHost.removeChild(paneHost.firstChild);
  if (activeTab === "functions") return renderFunctions();
  if (activeTab === "data") return renderData();
  return renderTemplates();
}

function renderFunctions() {
  config.functions.forEach((fn, idx) => {
    const row = el("div", "exg-fn", paneHost);
    const expr = el("input", null, row);
    expr.type = "text";
    expr.value = fn.expression;
    expr.placeholder = "e.g. sin(x) or x^2 - 3";
    expr.addEventListener("input", () => {
      fn.expression = expr.value; showErrors(); syncParams(); schedulePreview();
    });

    const colour = el("input", null, row);
    colour.type = "color";
    colour.value = fn.color;
    colour.addEventListener("change", () => { fn.color = colour.value; schedulePreview(); });

    const del = el("button", null, row, "×");
    del.title = "Remove this function";
    del.addEventListener("click", () => {
      config.functions.splice(idx, 1);
      if (!config.functions.length) config.functions.push({ expression: "", color: TRACE_COLORS[0] });
      renderPane(); schedulePreview();
    });

    const err = el("div", "exg-err", paneHost);
    err.dataset.for = String(idx);
  });

  const add = el("button", null, paneHost, "+ Add function");
  add.addEventListener("click", () => {
    config.functions.push({ expression: "", color: TRACE_COLORS[config.functions.length % TRACE_COLORS.length] });
    renderPane();
  });
  showErrors();
  syncParams();
}

// Reconcile the slider list with whatever the expressions currently reference:
// new names get a default range, names no longer mentioned are dropped, and names
// that persist keep the value the slider is already sitting at.
const PARAM_DEFAULT = { value: 1, min: -5, max: 5, step: 0.01 };

function syncParams() {
  const wanted = freeVariablesOf(config.functions);
  const next = {};
  for (const name of wanted) next[name] = config.params[name] ?? { ...PARAM_DEFAULT };
  config.params = next;
  renderParams();
  return wanted;
}

function renderParams() {
  while (paramHost.firstChild) paramHost.removeChild(paramHost.firstChild);
  const names = Object.keys(config.params);
  if (!names.length) return;

  el("div", "exg-label", paramHost, "PARAMETERS");
  for (const name of names) {
    const p = config.params[name];
    const row = el("div", "exg-param", paramHost);
    el("span", "exg-param-name", row, name);

    const slider = el("input", "exg-slider", row);
    slider.type = "range";
    slider.min = String(p.min); slider.max = String(p.max); slider.step = String(p.step);
    slider.value = String(p.value);

    const readout = el("input", "exg-param-num", row);
    readout.type = "number";
    readout.step = String(p.step);
    readout.value = String(p.value);

    // Dragging must not rebuild the DOM — that would drop the pointer capture and
    // stop the drag dead after the first pixel. Only the two fields are updated.
    const apply = (raw, echo) => {
      const v = Number(raw);
      if (!isFinite(v)) return;
      p.value = v;
      if (echo) echo.value = String(v);
      schedulePreview();
    };
    slider.addEventListener("input", () => apply(slider.value, readout));
    readout.addEventListener("input", () => apply(readout.value, slider));

    const bound = (key, title) => {
      const input = el("input", "exg-param-bound", row);
      input.type = "number";
      input.value = String(p[key]);
      input.title = title;
      input.addEventListener("change", () => {
        const v = Number(input.value);
        if (!isFinite(v)) return;
        p[key] = v;
        slider[key === "min" ? "min" : "max"] = String(v);
      });
      return input;
    };
    bound("min", `Lowest value for ${name}`);
    bound("max", `Highest value for ${name}`);
  }
}

function showErrors() {
  paneHost.querySelectorAll(".exg-err").forEach((node) => {
    const fn = config.functions[Number(node.dataset.for)];
    node.textContent = fn ? (validateExpression(fn.expression) ?? "") : "";
  });
}

function renderData() {
  el("div", "exg-label", paneHost, "Paste CSV (x,y per line)");
  const ta = el("textarea", null, paneHost);
  ta.style.cssText = "width:100%;min-height:80px;box-sizing:border-box;font-family:var(--font-monospace);font-size:12px";
  ta.placeholder = "0,1\n1,4\n2,9";

  const modeRow = el("div", "exg-fn", paneHost);
  el("span", null, modeRow, "Mode");
  const mode = el("select", null, modeRow);
  for (const m of ["line", "scatter"]) { const o = el("option", null, mode, m); o.value = m; }

  const add = el("button", null, paneHost, "+ Add data trace");
  add.addEventListener("click", () => {
    try {
      const { xValues, yValues } = parseCsvData(ta.value);
      config.dataTraces.push({
        xValues, yValues, mode: mode.value,
        color: TRACE_COLORS[config.dataTraces.length % TRACE_COLORS.length],
        label: `Data ${config.dataTraces.length + 1}`,
      });
      ta.value = "";
      renderPane(); schedulePreview();
    } catch (err) { status.textContent = String(err?.message ?? err); }
  });

  config.dataTraces.forEach((dt, idx) => {
    const row = el("div", "exg-fn", paneHost);
    el("span", null, row, `${dt.label} (${dt.xValues.length} pts, ${dt.mode})`);
    const del = el("button", null, row, "×");
    del.addEventListener("click", () => { config.dataTraces.splice(idx, 1); renderPane(); schedulePreview(); });
  });
}

function renderTemplates() {
  for (const t of TEMPLATES) {
    const item = el("div", "exg-tpl", paneHost);
    item.appendChild(document.createTextNode(t.name + " "));
    const small = document.createElement("small");
    small.textContent = t.description;
    item.appendChild(small);
    item.addEventListener("click", () => {
      config = JSON.parse(JSON.stringify(t.config));
      activeTab = "functions";
      renderTabs(); renderPane(); renderAxis(); schedulePreview();
    });
  }
}

function renderAxis() {
  while (axisGrid.firstChild) axisGrid.removeChild(axisGrid.firstChild);
  const a = config.axis;
  field(axisGrid, "x min", a.xMin, (v) => { a.xMin = parseFloat(v); schedulePreview(); });
  field(axisGrid, "x max", a.xMax, (v) => { a.xMax = parseFloat(v); schedulePreview(); });
  field(axisGrid, "y min", a.yMin, (v) => { a.yMin = parseFloat(v); schedulePreview(); });
  field(axisGrid, "y max", a.yMax, (v) => { a.yMax = parseFloat(v); schedulePreview(); });
  field(axisGrid, "x label", a.xLabel, (v) => { a.xLabel = v; schedulePreview(); }, "text");
  field(axisGrid, "y label", a.yLabel, (v) => { a.yLabel = v; schedulePreview(); }, "text");
  field(axisGrid, "width", config.width, (v) => { config.width = parseInt(v, 10) || 500; schedulePreview(); });
  field(axisGrid, "height", config.height, (v) => { config.height = parseInt(v, 10) || 400; schedulePreview(); });

  el("span", null, axisGrid, "grid");
  const grid = el("input", null, axisGrid);
  grid.type = "checkbox";
  grid.checked = a.showGrid;
  grid.addEventListener("change", () => { a.showGrid = grid.checked; schedulePreview(); });
  el("span", null, axisGrid, "");
  el("span", null, axisGrid, "");
}

// ── Preview ──

let previewTimer = null, previewToken = 0;
function schedulePreview() {
  window.clearTimeout(previewTimer);
  previewTimer = window.setTimeout(updatePreview, 250);
}

async function updatePreview() {
  const token = ++previewToken;
  try {
    const { dataUrl } = await renderGraph(config);
    if (token !== previewToken) return;
    while (preview.firstChild) preview.removeChild(preview.firstChild);
    const img = el("img", null, preview);
    img.src = dataUrl;
  } catch (err) {
    if (token !== previewToken) return;
    while (preview.firstChild) preview.removeChild(preview.firstChild);
    el("div", "exg-err", preview, String(err?.message ?? err));
  }
}

// ── Actions ──

insertBtn.addEventListener("click", async () => {
  if (!useDrawing()) { status.textContent = "Open an Excalidraw drawing first."; return; }
  try {
    if (editing) {
      const { x, y } = editing.element;
      ea.deleteViewElements([editing.element]);
      await placeGraph(config, x, y, editing.viewWidth, editing.viewHeight);
      await ea.addElementsToView(false, true);
      status.textContent = "Plot updated.";
      setEditing(null);
    } else {
      const c = ea.getViewCenterPosition();
      await placeGraph(config, c.x, c.y, null, null);
      await ea.addElementsToView(false, true);
      status.textContent = "Plot inserted.";
    }
  } catch (err) {
    status.textContent = `Failed: ${err?.message ?? err}`;
  }
});

loadBtn.addEventListener("click", () => {
  if (!useDrawing()) { status.textContent = "Open an Excalidraw drawing first."; return; }
  const selected = ea.getViewSelectedElements();
  if (selected.length !== 1) { status.textContent = "Select a single plot on the canvas first."; return; }
  const stored = graphConfigOf(selected[0]);
  if (!stored) { status.textContent = "That element is not an ExcaliMath plot."; return; }
  config = stored;
  config.params = config.params || {};   // plots saved before sliders existed
  setEditing({ element: selected[0], viewWidth: selected[0].width, viewHeight: selected[0].height });
  activeTab = "functions";
  renderTabs(); renderPane(); renderAxis(); updatePreview();
});

async function rethemeAll() {
  if (!useDrawing()) { status.textContent = "Open an Excalidraw drawing first."; return; }
  status.textContent = "Re-rendering plots…";
  // Forced: the button re-renders every plot, whatever theme it was last drawn for.
  const r = await rethemeGraphs({ force: true });
  status.textContent = r.graphs
    ? `Re-themed ${r.changed} of ${r.graphs} plot(s) for this ${r.dark ? "dark" : "light"} canvas.`
    : "No ExcaliMath plots in this drawing.";
}

rethemeBtn.addEventListener("click", rethemeAll);

// Chain onto any existing hook rather than replacing another script's.
const previousHook = ea.onCanvasColorChangeHook;
ea.onCanvasColorChangeHook = (eaRef, view, color) => {
  try { previousHook?.(eaRef, view, color); } catch { /* not ours to fix */ }
  schedulePreview();
};

tab.onFocus?.(() => {
  if (editing && !ea.getViewSelectedElements().some((e) => e.id === editing.element.id)) setEditing(null);
});

renderTabs();
renderPane();
renderAxis();
status.textContent = "Pick a template or type an expression to begin.";
