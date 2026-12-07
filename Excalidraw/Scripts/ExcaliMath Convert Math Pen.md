/*
ExcaliMath — Convert Math Pen.

Bind this to a hotkey. It converts every stroke drawn in the math-pen colour
on the current page into rendered LaTeX, using whatever settings the
ExcaliMath Math Pen panel last saved.

No selecting required — draw in the math-pen colour, press the key. Selecting
strokes first converts just those. Both math inks (default/light and Catppuccin
Mocha) are recognised on any canvas; the output tint is theme-aware, picked from
the canvas's actual background colour at run time (not Excalidraw's light/dark
flag, which the Mocha template never touches).

Talks to the local claude-bridge directly rather than going through the plugin's
AI layer, which measured far slower for this payload.
```js*/

const MATH_INK_FALLBACK = "#1971c2";        // Excalidraw's default blue stroke
const MATH_INK_MOCHA_FALLBACK = "#89b4fa";  // Catppuccin Mocha "Blue"
// The Math Pen Tool installs its pen-row button in this colour, and a tap on that
// button (the only way on the iPad, which has no hotkeys) always draws it.
const PEN_ROW_INK = "#1971c2";
// Bridge URL, resolved per device at call time: the Claude Canvas plugin's setting wins
// (its data.json lives in the device's own Obsidian config folder, so desktop and iPad
// differ), then lib/excalimath-ai.json, then loopback. Never hardcode it here.
const BRIDGE_FALLBACK = "http://127.0.0.1:8765";
let BRIDGE = BRIDGE_FALLBACK;
async function resolveBridge() {
  let fromJson = null;
  try {
    const adapter = ea.plugin.app.vault.adapter;
    if (await adapter.exists(AI_SETTINGS_PATH)) fromJson = JSON.parse(await adapter.read(AI_SETTINGS_PATH)).bridgeUrl;
  } catch { /* fall through to the defaults */ }
  const cc = ea.plugin.app.plugins.plugins["claude-bridge"];
  BRIDGE = String(cc?.settings?.bridgeUrl || fromJson || BRIDGE_FALLBACK).replace(/\/+$/, "");
  return BRIDGE;
}
const SETTINGS_PATH = "Excalidraw/Scripts/lib/mathpen-settings.json";

const app = ea.plugin.app;

const DEFAULTS = {
  mode: "aligned",        // single | aligned | segmented
  scale: 1,
  tint: null,             // e.g. "#ff0000" or null — used on a default/light background
  tintMocha: "#cdd6f4",   // output colour used instead, when the background is Catppuccin Mocha
  mathInk: MATH_INK_FALLBACK,        // freedraw stroke colour that marks "math pen" ink
  mathInkMocha: MATH_INK_MOCHA_FALLBACK,  // same, but for a Catppuccin Mocha background
  gapX: 14,
  gapY: 18,
  replaceInk: true,
  model: "claude-sonnet-5",
  engine: "simpletex",             // simpletex | pix2text | claude
  fallbackEngine: "pix2text",      // pix2text | none — Claude is never automatic
  simpletexToken: "",
  simpletexEndpoint: "latex_ocr",  // latex_ocr (standard, 500 cumulative) | latex_ocr_turbo (1000)
  simpletexQuotaCumulative: 500,
  simpletexQuotaMonthly: 100,
  simpletexCalls: 0,
  simpletexMonth: "",
  simpletexMonthCalls: 0,
  pix2textUrl: "http://127.0.0.1:8503/predict",
  pix2textField: "file",
  pix2textPath: "latex",
};

// The model list lives in lib/excalimath-ai.json so every ExcaliMath script agrees
// on it; the value stored here is only an override for this panel.
const AI_SETTINGS_PATH = "Excalidraw/Scripts/lib/excalimath-ai.json";

async function centralDefaultModel() {
  try {
    if (await app.vault.adapter.exists(AI_SETTINGS_PATH)) {
      const ai = JSON.parse(await app.vault.adapter.read(AI_SETTINGS_PATH));
      const known = (ai.models || []).map((m) => m.id);
      if (ai.defaultModel && (!known.length || known.includes(ai.defaultModel))) return ai.defaultModel;
    }
  } catch (err) {
    console.error("ExcaliMath: could not read the shared AI settings", err);
  }
  return null;
}

async function loadSettings() {
  try {
    if (await app.vault.adapter.exists(SETTINGS_PATH)) {
      const stored = { ...DEFAULTS, ...JSON.parse(await app.vault.adapter.read(SETTINGS_PATH)) };
      if (!stored.model) stored.model = (await centralDefaultModel()) ?? DEFAULTS.model;
      return stored;
    }
  } catch (err) {
    console.error("ExcaliMath: could not read math pen settings", err);
  }
  return { ...DEFAULTS };
}

// ══ Theme detection ══
// The Catppuccin Mocha template sets a custom viewBackgroundColor rather than
// switching Excalidraw's own light/dark theme flag, so that flag can't be trusted —
// read the actual background colour instead. The known Mocha base colours are
// matched exactly; anything else dark enough falls back to the same treatment so
// other dark templates still get a recognised ink colour and a legible tint.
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

function isMochaBackground() {
  try {
    const bg = normalizeHex(ea.getExcalidrawAPI().getAppState().viewBackgroundColor);
    return CATPPUCCIN_MOCHA_BG.has(bg) || relativeLuminance(bg) < 0.35;
  } catch { return false; }
}

// Resolved once from `settings` but never written back into it — bumpSimpletexCount
// persists the whole settings object, and the Mocha choice must not get baked into
// what the default/light tint means.
function activeTint(settings) {
  return isMochaBackground() ? (settings.tintMocha || settings.tint) : settings.tint;
}

// ══ Ink selection ══

// Excalidraw stores #rrggbb, but a #rgb or an alpha suffix must still match.
function normalizeInk(colour) {
  const h = normalizeHex(colour);
  return /^#[0-9a-f]{8}$/.test(h) ? h.slice(0, 7) : h;
}

// Every colour that counts as math ink, whatever the canvas. The pen-row button
// always draws PEN_ROW_INK, the Math Pen Tool picks the Mocha ink on a Mocha canvas,
// and Catppuccin Recolor maps one into the other — none of them turns up by accident
// on the other background, so accepting all of them removes the trap of drawing in
// one colour and converting with the other.
function mathInks(settings) {
  return [...new Set(
    [settings.mathInk || MATH_INK_FALLBACK, settings.mathInkMocha || MATH_INK_MOCHA_FALLBACK, PEN_ROW_INK]
      .map(normalizeInk))];
}

const pointInside = (p, r) => p.x >= r.x && p.x <= r.x + r.width && p.y >= r.y && p.y <= r.y + r.height;

function overlapArea(a, b) {
  const w = Math.min(a.x + a.width, b.x + b.width) - Math.max(a.x, b.x);
  const h = Math.min(a.y + a.height, b.y + b.height) - Math.max(a.y, b.y);
  return w > 0 && h > 0 ? w * h : 0;
}

function boundsOf(el) {
  const bb = ea.getBoundingBox([el]);
  return { x: bb.topX, y: bb.topY, width: bb.width, height: bb.height };
}

function viewportRect() {
  const st = ea.getExcalidrawAPI().getAppState();
  const zoom = st.zoom?.value ?? 1;
  return { x: -st.scrollX, y: -st.scrollY, width: st.width / zoom, height: st.height / zoom };
}

// Pages in reading order — top to bottom, then left to right — so a notice can say
// "page 3" even though the Printable Layout Wizard names every page "1".
function pagesInReadingOrder(elements) {
  return elements
    .filter((e) => e.type === "frame")
    .sort((a, b) => (Math.abs(a.y - b.y) > 1 ? a.y - b.y : a.x - b.x));
}

// The page a stroke belongs to. Excalidraw never adopts children into a locked or
// marker frame — every page the Printable Layout Wizard makes is both — so frameId is
// almost always null and membership has to come from geometry. The stroke's centre
// decides, so a stroke crossing the gap between two pages still belongs to just one.
function pageOf(el, pages) {
  const owner = el.frameId ? pages.find((p) => p.id === el.frameId) : null;
  if (owner) return owner;
  const b = boundsOf(el);
  const centre = { x: b.x + b.width / 2, y: b.y + b.height / 2 };
  return pages.find((p) => pointInside(centre, p)) ?? null;
}

const pageLabel = (page, pages) => `page ${pages.indexOf(page) + 1}`;

/**
 * Pick the strokes to convert. First match wins:
 *   1. math-ink strokes you selected;
 *   2. the page (frame) you selected;
 *   3. the visible page with ink under the middle of the screen, else the most visible
 *      page with ink, else visible ink that sits on no page at all;
 *   4. a drawing without pages: every math-ink stroke in it.
 */
function collectInk(inks) {
  const elements = ea.getViewElements().filter((e) => !e.isDeleted);
  const isInk = (e) => e.type === "freedraw" && inks.includes(normalizeInk(e.strokeColor));
  const allInk = elements.filter(isInk);
  const pages = pagesInReadingOrder(elements);
  const selected = ea.getViewSelectedElements();
  const result = { allInk, pages, page: null, pageOfInk: new Map() };

  const selectedInk = selected.filter(isInk);
  if (selectedInk.length) return { ...result, ink: selectedInk, scope: "selection" };
  if (!pages.length) return { ...result, ink: allInk, scope: "drawing" };

  for (const e of allInk) result.pageOfInk.set(e.id, pageOf(e, pages));
  const inkOn = (page) => allInk.filter((e) => result.pageOfInk.get(e.id) === page);
  const vp = viewportRect();
  const mostVisible = (list) => [...list].sort((a, b) => overlapArea(b, vp) - overlapArea(a, vp))[0] ?? null;

  // Every page of a Printable Layout Wizard drawing shares one group, so selecting one
  // selects them all; the one you are looking at is the one meant.
  const selectedPages = selected.filter((e) => e.type === "frame");
  if (selectedPages.length) {
    const page = mostVisible(selectedPages);
    return { ...result, ink: inkOn(page), page, scope: "page" };
  }

  const centre = { x: vp.x + vp.width / 2, y: vp.y + vp.height / 2 };
  const withInk = pages.filter((p) => overlapArea(p, vp) > 0 && inkOn(p).length);
  const page = withInk.find((p) => pointInside(centre, p)) ?? mostVisible(withInk);
  if (page) return { ...result, ink: inkOn(page), page, scope: "page" };

  const loose = allInk.filter((e) => !result.pageOfInk.get(e.id) && overlapArea(boundsOf(e), vp) > 0);
  if (loose.length) return { ...result, ink: loose, scope: "viewport" };

  // Nothing to convert here; remember which page is on screen for the notice.
  const here = pages.find((p) => pointInside(centre, p)) ?? mostVisible(pages.filter((p) => overlapArea(p, vp) > 0));
  return { ...result, ink: [], page: here, scope: "page" };
}

// Says where the ink actually is, so a miss explains itself instead of looking broken.
function describeMissingInk(found, inks) {
  const colours = inks.join(" / ");
  if (!found.allInk.length) return `No math-pen strokes (${colours}) in this drawing.`;
  const counts = new Map();
  for (const e of found.allInk) {
    const page = found.pageOfInk.get(e.id) ?? null;
    counts.set(page, (counts.get(page) ?? 0) + 1);
  }
  const where = [...counts]
    .sort(([a], [b]) => (a ? found.pages.indexOf(a) : Infinity) - (b ? found.pages.indexOf(b) : Infinity))
    .map(([page, n]) => (page ? `${n} on ${pageLabel(page, found.pages)}` : `${n} off the pages`))
    .join(", ");
  const here = found.page ? pageLabel(found.page, found.pages) : "the visible area";
  return `No math-pen ink (${colours}) on ${here} — ${where}. ` +
    "Bring that page into view, or select the strokes, and run it again.";
}

// ══ Image ══

let filesLoader = null;
function embeddedFilesLoader() {
  if (!filesLoader) {
    try { filesLoader = ea.getEmbeddedFilesLoader?.(false) ?? null; } catch { filesLoader = null; }
  }
  return filesLoader ?? undefined;
}

function scaleFor(elements) {
  try {
    const bb = ea.getBoundingBox(elements);
    const longest = Math.max(bb.width || 0, bb.height || 0);
    if (!longest) return 2;
    return Math.min(3, Math.max(0.5, 1568 / longest));  // Claude resamples past 1568 px
  } catch { return 2; }
}

async function pngOfElements(elements) {
  ea.clear();
  ea.copyViewElementsToEAforEditing(elements, false);
  // Export black ink on a white canvas whatever the theme: the Mocha template's pale
  // strokes on white (or blue ink on a dark canvas) are hard for both OCR and a vision
  // model. These are EA-local copies that are cleared, never written back.
  const copies = typeof ea.getElements === "function" ? ea.getElements() : Object.values(ea.elementsDict || {});
  for (const el of copies) if (el && el.type !== "image") el.strokeColor = "#111111";
  if (ea.canvas) { ea.canvas.viewBackgroundColor = "#ffffff"; ea.canvas.theme = "light"; }
  let exportSettings;
  try { exportSettings = ea.getExportSettings?.(true, false); } catch { exportSettings = undefined; }
  const fn = ea.createPNGBase64 ?? ea.craetePNGBase64;
  if (typeof fn !== "function") throw new Error("createPNGBase64 is unavailable");
  const png = await fn.call(ea, undefined, scaleFor(elements), exportSettings, embeddedFilesLoader(), "light", 12);
  ea.clear();
  return png;
}

// ══ Recognition engines ══
// SimpleTex (hosted, ~2s) and pix2text (local, MIT) both return a single LaTeX
// string which is then structured locally, with no second model call.
// Claude vision is only used when explicitly selected — never as an auto-fallback.

const SIMPLETEX_BASE = "https://server.simpletex.net/api/";

function obsidianRequestUrl() {
  // ea.obsidian is the Obsidian module handle ExcalidrawAutomate exposes to scripts;
  // require("obsidian") does not resolve in script scope. requestUrl bypasses CORS on
  // desktop and iPad alike, so SimpleTex needs no local relay.
  try { return ea.obsidian?.requestUrl ?? require("obsidian")?.requestUrl ?? null; } catch { return null; }
}

function base64Of(dataUrl) {
  const raw = String(dataUrl);
  return raw.startsWith("data:") ? raw.slice(raw.indexOf(",") + 1) : raw;
}

function pngBytes(dataUrl) {
  const binary = atob(base64Of(dataUrl));
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i);
  return bytes;
}

// Multipart is assembled by hand because external hosts are subject to CORS from
// the renderer, so requests go through Obsidian's requestUrl, which takes raw bytes.
function multipartBody(boundary, field, filename, bytes, fields) {
  const enc = new TextEncoder();
  const chunks = [];
  for (const [name, value] of Object.entries(fields || {})) {
    chunks.push(enc.encode(
      `--${boundary}\r\nContent-Disposition: form-data; name="${name}"\r\n\r\n${value}\r\n`));
  }
  chunks.push(enc.encode(
    `--${boundary}\r\nContent-Disposition: form-data; name="${field}"; filename="${filename}"\r\n` +
    `Content-Type: image/png\r\n\r\n`));
  chunks.push(bytes);
  chunks.push(enc.encode(`\r\n--${boundary}--\r\n`));

  const total = chunks.reduce((n, c) => n + c.length, 0);
  const body = new Uint8Array(total);
  let at = 0;
  for (const c of chunks) { body.set(c, at); at += c.length; }
  return body;
}

async function postMultipart(url, extraHeaders, field, bytes, fields) {
  const boundary = `----ExcaliMath${Date.now().toString(16)}`;
  const body = multipartBody(boundary, field || "file", "math.png", bytes, fields);
  const headers = { ...(extraHeaders || {}), "Content-Type": `multipart/form-data; boundary=${boundary}` };
  const requestUrl = obsidianRequestUrl();
  if (requestUrl) {
    const res = await requestUrl({ url, method: "POST", headers, body: body.buffer, throw: false });
    if (res.status < 200 || res.status >= 300) {
      throw new Error(`HTTP ${res.status}: ${String(res.text ?? "").slice(0, 160)}`);
    }
    return res.json;
  }
  const res = await fetch(url, { method: "POST", headers, body });
  if (!res.ok) throw new Error(`HTTP ${res.status}: ${(await res.text()).slice(0, 160)}`);
  return res.json();
}

// Dot path with numeric indices, e.g. "res.latex" or "data.0.text".
function digInto(value, path) {
  if (!path) return value;
  let current = value;
  for (const key of String(path).split(".")) {
    if (current == null) return undefined;
    current = current[/^\d+$/.test(key) ? Number(key) : key];
  }
  return current;
}

// Where to relay browser-hostile requests. Same host as the pix2text server.
function relayBase(settings) {
  try { return new URL(settings.pix2textUrl || "http://127.0.0.1:8503/predict").origin; }
  catch { return "http://127.0.0.1:8503"; }
}

/**
 * SimpleTex authenticates with a `token` header, but its CORS policy returns a
 * fixed Access-Control-Allow-Headers list that never includes `token` — so a
 * browser preflight always fails and fetch() reports only "Failed to fetch".
 * Obsidian's requestUrl sidesteps CORS entirely and is reachable as ea.obsidian.requestUrl;
 * the relay through the local pix2text host is only a last resort when it is not.
 */
async function ocrSimpleTex(pngDataUrl, token, endpoint, settings) {
  const bytes = pngBytes(pngDataUrl);
  const requestUrl = obsidianRequestUrl();
  const json = requestUrl
    ? await postMultipart(SIMPLETEX_BASE + (endpoint || "latex_ocr"), { token }, "file", bytes)
    : await postMultipart(`${relayBase(settings)}/simpletex`, {}, "file", bytes,
        { token, endpoint: endpoint || "latex_ocr" });
  if (!json || json.status !== true) {
    throw new Error(`SimpleTex refused the request: ${JSON.stringify(json ?? {}).slice(0, 200)}`);
  }
  const latex = json.res?.latex;
  if (!latex || latex === "[EMPTY]") throw new Error("SimpleTex found no formula in that image");
  if (latex === "[DOCIMG]") throw new Error("SimpleTex classified that as a document, not a formula");
  return { latex, conf: typeof json.res?.conf === "number" ? json.res.conf : null };
}

// Endpoint, form field and response path are all configurable, so this works
// against the stock pix2text server or any shim you put in front of the model.
async function ocrPix2Text(pngDataUrl, settings) {
  const url = settings.pix2textUrl;
  if (!url) throw new Error("no pix2text endpoint configured");
  const json = await postMultipart(url, {}, settings.pix2textField || "file", pngBytes(pngDataUrl));
  const found = digInto(json, settings.pix2textPath || "latex");
  const latex = typeof found === "string" ? found : found?.latex;
  if (!latex || !String(latex).trim()) {
    throw new Error(`pix2text returned nothing at "${settings.pix2textPath || "latex"}"`);
  }
  const conf = digInto(json, "score");
  return { latex: String(latex), conf: typeof conf === "number" ? conf : null };
}

// ── Local structuring: one LaTeX string to lines/segments, no model involved.
// Handles both engines' quirks — SimpleTex emits \begin{aligned} with & markers and
// \mathrm{} wrapping; pix2text emits \begin{array} { l } with every line double-brace
// wrapped and \qquad used as fake alignment padding.
const RELATIONS = ["\\implies", "\\leq", "\\geq", "\\approx", "\\equiv", "\\neq", "\\to", "=", "<", ">"];

function stripOuterBraces(text) {
  let out = text.trim();
  for (let pass = 0; pass < 6; pass++) {
    if (!out.startsWith("{") || !out.endsWith("}")) break;
    let depth = 0;
    let spansWhole = true;
    for (let i = 0; i < out.length; i++) {
      if (out[i] === "\\") { i++; continue; }          // skip escaped braces
      if (out[i] === "{") depth++;
      else if (out[i] === "}") {
        depth--;
        if (depth === 0 && i < out.length - 1) { spansWhole = false; break; }
      }
    }
    if (!spansWhole || depth !== 0) break;
    out = out.slice(1, -1).trim();
  }
  return out;
}

// ── Differential notation ──
// House style: an upright d in derivatives and integrals, and a thin space between
// an integrand and its differential — \int f(x)\ \mathrm{d}x and \frac{\mathrm{d}y}{\mathrm{d}x}.
//
// This must run *after* the padding-macro strip (which eats "\ ") and after the
// \mathrm{} unwrapping (which eats the upright d), or the pipeline undoes it. Being
// downstream of both also makes it idempotent: input already in house style is
// stripped back to a bare "dx" upstream and rebuilt identically here.
const GREEK_LETTER =
  "alpha|beta|gamma|delta|epsilon|varepsilon|zeta|eta|theta|vartheta|iota|kappa|" +
  "lambda|mu|nu|xi|pi|varpi|rho|varrho|sigma|varsigma|tau|upsilon|phi|varphi|chi|" +
  "psi|omega|Gamma|Delta|Theta|Lambda|Xi|Pi|Sigma|Upsilon|Phi|Psi|Omega|ell";

// The variable a differential is taken with respect to: one Latin letter or a Greek
// command, optionally subscripted. Deliberately not a whole expression.
const DIFF_VAR = `(?:\\\\(?:${GREEK_LETTER})(?![a-zA-Z])|[A-Za-z])(?:_\\{[^{}]*\\}|_[A-Za-z0-9])?`;
const POWER = "(?:\\^\\s*\\{?\\s*\\d+\\s*\\}?)?";

const INTEGRAL_RE = /\\(?:int|iint|iiint|iiiint|idotsint|oint|oiint|oiiint)(?![a-zA-Z])/;

// \frac{dy}{dx}, \frac{d^{2}y}{dx^{2}}, \frac{d}{dx} — and the dfrac/tfrac/cfrac variants.
const DERIVATIVE_RE = new RegExp(
  `\\\\([dtc]?frac)\\s*\\{\\s*d\\s*(${POWER})\\s*(${DIFF_VAR})?\\s*\\}` +
  `\\s*\\{\\s*d\\s*(${DIFF_VAR})\\s*(${POWER})\\s*\\}`, "g");

// A bare differential: "dx", "d\theta", "d x". Never preceded by a letter or a
// backslash, so \cdot and variables ending in d are left alone.
const DIFFERENTIAL_RE = new RegExp(`(^|[^\\\\A-Za-z])\\s*d\\s*(${DIFF_VAR})(?![A-Za-z])`, "g");

// Derivatives are converted first, then parked under a placeholder so the integral
// pass cannot match their upright d a second time and wrongly space it.
const PARKED_D = "@@MATHRM_D@@";

function formatDifferentials(latex, forceIntegral) {
  let out = String(latex ?? "");

  out = out.replace(DERIVATIVE_RE, (_m, frac, numPower, numVar, denVar, denPower) =>
    `\\${frac}{\\mathrm{d}${numPower || ""}${numVar || ""}}{\\mathrm{d}${denVar}${denPower || ""}}`);

  if (forceIntegral || INTEGRAL_RE.test(out)) {
    out = out.split("\\mathrm{d}").join(PARKED_D);
    out = out.replace(DIFFERENTIAL_RE, (_m, before, variable) =>
      `${/\s/.test(before) ? "" : before}\\ \\mathrm{d}${variable}`);
    out = out.split(PARKED_D).join("\\mathrm{d}");
  }
  return out;
}

/**
 * Split the body into rows at "\\", but only at brace depth 0.
 *
 * pix2text nests row breaks inside groups — "{ { { \int ... \\ ... } }" — so a plain
 * split cuts through the middle of a group and leaves every row with unbalanced
 * braces. MathJax then returns an error node whose title contains a raw "&", which
 * is not legal XML, so the renderer's DOMParser yields a parsererror and dies
 * reading .width.baseVal on it.
 */
function splitRows(body) {
  const rows = [];
  let depth = 0;
  let start = 0;
  for (let i = 0; i < body.length; i++) {
    const ch = body[i];
    if (ch === "{") { depth++; continue; }
    if (ch === "}") { depth = Math.max(0, depth - 1); continue; }
    if (ch !== "\\") continue;
    let j = i;
    while (body[j] === "\\") j++;
    const run = j - i;
    if (run < 2) { i = j; continue; }             // a command such as \int, skip its name
    if (depth > 0) { i = j - 1; continue; }       // row break trapped in a group
    let end = j;
    const spacing = /^\s*\[[^\]]*\]/.exec(body.slice(end));   // \\[6pt]
    if (spacing) end += spacing[0].length;
    rows.push(body.slice(start, i));
    start = end;
    i = end - 1;
  }
  rows.push(body.slice(start));
  return rows;
}

// Make a fragment renderable on its own: drop closers that open nothing, close
// whatever stays open, and pair \left with \right. MathJax treats any of these as
// a hard error, and one bad row loses the whole conversion.
function repairFragment(text) {
  let out = "";
  let depth = 0;
  for (let i = 0; i < text.length; i++) {
    const ch = text[i];
    if (ch === "\\") { out += text.slice(i, i + 2); i++; continue; }
    if (ch === "}" && depth === 0) continue;                  // unmatched closer
    if (ch === "{") depth++;
    else if (ch === "}") depth--;
    out += ch;
  }
  out += "}".repeat(depth);

  // \left and \right must pair *within the same group*, so an inserted partner
  // lands in the wrong place as often as not. Dropping both keywords is the repair
  // that always works: the delimiters stay and simply lose their automatic sizing.
  const opens = (out.match(/\\left(?![a-zA-Z])/g) || []).length;
  const closes = (out.match(/\\right(?![a-zA-Z])/g) || []).length;
  if (opens !== closes) {
    out = out.replace(/\\(?:left|right)(?![a-zA-Z])\s*\./g, "")   // \left. has no delimiter to keep
             .replace(/\\(?:left|right)(?![a-zA-Z])\s*/g, "");
  }
  return out.trim();
}

// Index just past the "{" at `start`, or -1 when it is never closed.
function matchingBrace(text, start) {
  let depth = 0;
  for (let i = start; i < text.length; i++) {
    if (text[i] === "\\") { i++; continue; }        // escaped character, not a brace
    if (text[i] === "{") depth++;
    else if (text[i] === "}" && --depth === 0) return i;
  }
  return -1;
}

// A command relation must not run into a longer command: "\\to" may not match "\\theta".
function relationAt(text, i) {
  let best = null;
  for (const rel of RELATIONS) {
    if (!text.startsWith(rel, i)) continue;
    if (/^\\[a-zA-Z]+$/.test(rel) && /[a-zA-Z]/.test(text[i + rel.length] ?? "")) continue;
    if (!best || rel.length > best.length) best = rel;
  }
  return best;
}

/**
 * Locate the next relation that actually separates the two sides of the line.
 *
 * pix2text brackets nearly every token — "{ n \\sin \\theta_{1} } { = } { \\sin \\theta_{2} }" —
 * so scanning with indexOf finds the "=" *inside* "{ = }" and cuts the line through
 * the middle of a group. That leaves both halves with unbalanced braces, and
 * buildAligned then prefixes the fragment to produce "{ &= }". An "&" inside a group
 * is invalid in an aligned environment, MathJax returns an error node instead of an
 * <svg>, and the Excalidraw Extras renderer dies reading `.width.baseVal` on it —
 * surfacing only as a null from addLaTex.
 *
 * So: consider only depth-0 positions, step over balanced groups whole, and treat a
 * group that holds nothing but a relation as that relation.
 */
function findRelation(line) {
  for (let i = 0; i < line.length; i++) {
    const rel = relationAt(line, i);
    if (rel) return { idx: i, rel, end: i + rel.length };
    const ch = line[i];
    if (ch === "\\") { i++; continue; }
    if (ch !== "{") continue;
    const close = matchingBrace(line, i);
    if (close < 0) continue;                        // unbalanced: treat as ordinary text
    const inner = line.slice(i + 1, close).trim();
    const wrapped = relationAt(inner, 0);
    if (wrapped && wrapped.length === inner.length) return { idx: i, rel: inner, end: close + 1 };
    i = close;                                      // ordinary group — skip it entirely
  }
  return null;
}

function structureLatex(latex) {
  let body = String(latex || "").trim();
  body = body
    .replace(/^\$\$?|\$\$?$/g, "")
    .replace(/^\\\[|\\\]$/g, "")
    .replace(/\\begin\{aligned\}|\\end\{aligned\}/g, "")
    .replace(/\\begin\{align\*?\}|\\end\{align\*?\}/g, "")
    // pix2text writes "\begin{array} { l }" — note the space before the column spec.
    .replace(/\\begin\{array\}\s*(?:\{[^}]*\})?|\\end\{array\}/g, "")
    .replace(/\\begin\{split\}|\\end\{split\}/g, "")
    .trim();
  // \mathrm{x} around plain variables is an OCR artefact, not intent.
  let previous;
  do { previous = body; body = body.replace(/\\mathrm\{([^{}]*)\}/g, "$1"); } while (body !== previous);

  // Unwrap whole-body braces before looking for row breaks: pix2text wraps entire
  // multi-row outputs in "{ { ... } }", which would otherwise hide every "\\" at
  // depth > 0 and collapse the result to a single row.
  body = stripOuterBraces(repairFragment(body));

  const lines = [];
  // A LaTeX line break may carry a spacing argument, e.g. \\[6pt].
  for (const rawLine of splitRows(body)) {
    let line = rawLine
      // Padding macros the models use to fake alignment — layout, not content.
      .replace(/\\(?:qquad|quad|hspace\{[^}]*\}|[,;:!])/g, " ")
      .replace(/\\ /g, " ")
      // & is the model's guess at alignment; roles decide alignment for us.
      // ~ is a non-breaking space some models sprinkle in — spacing, not intent.
      .replace(/&/g, " ")
      .replace(/~/g, " ")
      .replace(/\s+/g, " ")
      .trim();
    line = stripOuterBraces(repairFragment(line));
    // Tighten sub/superscripts so "\theta _ { 1 }" reads as "\theta_{1}".
    line = line.replace(/\s*([_^])\s*\{\s*([^{}]*?)\s*\}/g, "$1{$2}").replace(/\s+/g, " ").trim();
    line = formatDifferentials(line);
    if (!line) continue;

    const segments = [];
    let rest = line;
    let guard = 0;
    while (guard++ < 8) {
      const found = findRelation(rest);
      if (!found) break;
      const left = stripOuterBraces(rest.slice(0, found.idx).trim());
      if (left) segments.push({ latex: left, role: segments.length ? "rhs" : "lhs" });
      segments.push({ latex: found.rel, role: "rel" });
      rest = rest.slice(found.end).trim();
    }
    rest = stripOuterBraces(rest);
    if (rest) segments.push({ latex: rest, role: segments.length ? "rhs" : "expr" });
    if (segments.length) lines.push({ segments });
  }
  return lines;
}

// ── SimpleTex usage counter. The API reports no quota whatsoever — no headers, no
// fields — so this is a local tally measured against limits you enter yourself.
function monthKey() {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
}

async function bumpSimpletexCount(settings) {
  try {
    settings.simpletexCalls = (settings.simpletexCalls || 0) + 1;
    if (settings.simpletexMonth !== monthKey()) {
      settings.simpletexMonth = monthKey();
      settings.simpletexMonthCalls = 0;
    }
    settings.simpletexMonthCalls = (settings.simpletexMonthCalls || 0) + 1;
    await app.vault.adapter.write(SETTINGS_PATH, JSON.stringify(settings, null, 2));
  } catch (err) {
    console.error("ExcaliMath: could not record SimpleTex usage", err);
  }
}

function quotaSummary(settings) {
  const used = settings.simpletexCalls || 0;
  const monthUsed = settings.simpletexMonth === monthKey() ? (settings.simpletexMonthCalls || 0) : 0;
  const cumulativeLeft = Math.max(0, (settings.simpletexQuotaCumulative || 0) - used);
  const monthlyLeft = Math.max(0, (settings.simpletexQuotaMonthly || 0) - monthUsed);
  return `${cumulativeLeft} cumulative / ${monthlyLeft} monthly left`;
}

// ── Failure dialog ────────────────────────────────────────────────────────────
// Obsidian's Modal class is not reachable from script scope (require("obsidian")
// does not resolve here), so this is a plain DOM dialog. It exists because silently
// falling back to another engine hid which one actually failed and why.

function excalimathDialog({ title, detail, confirmText, cancelText }) {
  return new Promise((resolve) => {
    const overlay = document.createElement("div");
    overlay.style.cssText =
      "position:fixed;inset:0;z-index:100000;display:flex;align-items:center;justify-content:center;" +
      "background:rgba(0,0,0,.45)";

    const box = document.createElement("div");
    box.style.cssText =
      "min-width:420px;max-width:min(680px,90vw);max-height:80vh;display:flex;flex-direction:column;gap:12px;" +
      "padding:18px 20px;border-radius:10px;background:var(--background-primary,#1e1e1e);" +
      "color:var(--text-normal,#ddd);border:1px solid var(--background-modifier-border,#444);" +
      "box-shadow:0 8px 32px rgba(0,0,0,.45)";
    overlay.appendChild(box);

    const heading = document.createElement("div");
    heading.textContent = title;
    heading.style.cssText = "font-size:15px;font-weight:700";
    box.appendChild(heading);

    // The whole message, selectable and scrollable — never truncated.
    const pre = document.createElement("pre");
    pre.textContent = detail;
    pre.style.cssText =
      "margin:0;padding:10px;overflow:auto;flex:1;white-space:pre-wrap;word-break:break-word;" +
      "font-family:var(--font-monospace,monospace);font-size:12px;line-height:1.45;" +
      "background:var(--background-primary-alt,#252525);border:1px solid var(--background-modifier-border,#444);" +
      "border-radius:6px;user-select:text";
    box.appendChild(pre);

    const row = document.createElement("div");
    row.style.cssText = "display:flex;gap:8px;justify-content:flex-end";
    box.appendChild(row);

    const finish = (value) => {
      window.removeEventListener("keydown", onKey, true);
      overlay.remove();
      resolve(value);
    };
    const onKey = (e) => {
      if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); finish(false); }
      if (e.key === "Enter" && confirmText) { e.preventDefault(); finish(true); }
    };
    window.addEventListener("keydown", onKey, true);
    overlay.addEventListener("mousedown", (e) => { if (e.target === overlay) finish(false); });

    const copy = document.createElement("button");
    copy.textContent = "Copy";
    copy.addEventListener("click", () => {
      navigator.clipboard?.writeText(detail).then(
        () => { copy.textContent = "Copied"; },
        () => { copy.textContent = "Copy failed"; });
    });
    row.appendChild(copy);

    const cancel = document.createElement("button");
    cancel.textContent = cancelText || "Close";
    cancel.addEventListener("click", () => finish(false));
    row.appendChild(cancel);

    if (confirmText) {
      const ok = document.createElement("button");
      ok.textContent = confirmText;
      ok.classList.add("mod-cta");
      ok.addEventListener("click", () => finish(true));
      row.appendChild(ok);
      window.setTimeout(() => ok.focus(), 0);
    }

    document.body.appendChild(overlay);
  });
}

const ENGINE_LABEL = { simpletex: "SimpleTex", pix2text: "pix2text", claude: "Claude" };
const engineLabel = (id) => ENGINE_LABEL[id] || id;

function describeFailure(engine, err) {
  const detail = err?.stack || err?.message || String(err);
  return `${engineLabel(engine)} failed.\n\n${detail}`;
}

// ── Engine dispatch. Claude never runs unless it is the chosen engine or the
// explicitly chosen fallback, and the fallback is now a decision the user makes
// with the primary engine's full error in front of them.
async function runEngine(engine, png, settings, onPhase) {
  onPhase?.(engine === "claude" ? "reading handwriting" : `${engine} OCR`);
  if (engine === "simpletex") {
    if (!settings.simpletexToken) throw new Error("no SimpleTex token configured");
    const r = await ocrSimpleTex(png, settings.simpletexToken, settings.simpletexEndpoint, settings);
    await bumpSimpletexCount(settings);
    const lines = structureLatex(r.latex);
    if (!lines.length) throw new Error("could not structure the SimpleTex output");
    return { lines, via: "SimpleTex", conf: r.conf, quota: quotaSummary(settings) };
  }
  if (engine === "pix2text") {
    const r = await ocrPix2Text(png, settings);
    const lines = structureLatex(r.latex);
    if (!lines.length) throw new Error("could not structure the pix2text output");
    return { lines, via: "pix2text", conf: r.conf, quota: null };
  }
  if (engine === "claude") {
    let raw;
    try {
      raw = await askBridgeStreaming(png, settings.model, (p, c) => onPhase?.(p, c));
    } catch (streamErr) {
      console.warn("ExcaliMath: streaming failed, falling back to one shot", streamErr);
      raw = await askBridge(png, settings.model);
    }
    return { lines: parseTranscription(raw), via: "Claude", conf: null, quota: null };
  }
  throw new Error(`unknown engine "${engine}"`);
}

async function recognise(png, settings, onPhase) {
  const primary = settings.engine || "simpletex";
  const configured = settings.fallbackEngine;
  const fallback = configured && configured !== "none" && configured !== primary ? configured : null;

  try {
    return await runEngine(primary, png, settings, onPhase);
  } catch (primaryErr) {
    console.warn(`ExcaliMath: ${primary} failed`, primaryErr);
    const detail = describeFailure(primary, primaryErr);

    if (!fallback) {
      await excalimathDialog({ title: "Recognition failed", detail });
      throw new Error(`${engineLabel(primary)} failed — see the dialog for details`);
    }

    onPhase?.("waiting for your choice");
    const useFallback = await excalimathDialog({
      title: "Recognition failed",
      detail: `${detail}

Fall back to ${engineLabel(fallback)}?`,
      confirmText: `Use ${engineLabel(fallback)}`,
      cancelText: "Cancel",
    });
    if (!useFallback) throw new Error(`${engineLabel(primary)} failed — fallback declined`);

    try {
      return await runEngine(fallback, png, settings, onPhase);
    } catch (fallbackErr) {
      console.warn(`ExcaliMath: ${fallback} failed`, fallbackErr);
      await excalimathDialog({
        title: "Both engines failed",
        detail: `${detail}

${describeFailure(fallback, fallbackErr)}`,
      });
      throw new Error(`${engineLabel(primary)} and ${engineLabel(fallback)} both failed`);
    }
  }
}

// ══ Bridge ══

const SYSTEM_PROMPT =
  "You transcribe handwritten mathematics into LaTeX. You are precise and never " +
  "add commentary, explanations, code fences, or math delimiters.";

const INSTRUCTION =
  "Transcribe the handwritten mathematics in the image. Reply with ONLY a JSON " +
  "object, no code fence, matching exactly:\n" +
  '{"lines":[{"segments":[{"latex":"...","role":"lhs"},{"latex":"=","role":"rel"},{"latex":"...","role":"rhs"}]}]}\n' +
  "Rules:\n" +
  "- One entry in \"lines\" per written line of maths.\n" +
  "- Split each line at its relation symbol (=, <, >, \\leq, \\geq, \\approx, \\equiv, \\to, \\implies). " +
  "The relation goes in its own segment with role \"rel\".\n" +
  "- Everything before the first relation is role \"lhs\"; everything after is role \"rhs\".\n" +
  "- If a line has no relation, emit a single segment with role \"expr\".\n" +
  "- \"latex\" holds the LaTeX body only — no $, no \\[, no environment wrappers.\n" +
  "- Interpret the mathematics: \\frac for division bars, \\pm for +-, \\sqrt for radicals, " +
  "^{} and _{} for scripts, proper Greek commands.\n" +
  "- Preserve the written order exactly. Do not solve, simplify, or correct the maths.";

// The bridge only hands the token to the Obsidian renderer, which is us.
async function bridgeToken() {
  const base = await resolveBridge();
  // Cached per base URL, so switching bridges never reuses a stale token.
  if (typeof window._excalimathBridgeToken !== "object" || !window._excalimathBridgeToken) window._excalimathBridgeToken = {};
  const cache = window._excalimathBridgeToken;
  if (cache[base]) return cache[base];
  const res = await fetch(`${base}/token`);
  if (!res.ok) throw new Error(`bridge token handshake failed (${res.status}) at ${base}`);
  const token = (await res.json()).token;
  cache[base] = token;
  return token;
}

// /query/stream emits SSE frames: "event: <kind>\ndata: <json>\n\n".
// Streaming does not reduce total time, but it replaces a dead wait with visible
// progress — and it surfaces mid-stream failures instead of hanging.
async function askBridgeStreaming(imageDataUrl, model, onProgress) {
  const token = await bridgeToken();
  const res = await fetch(`${BRIDGE}/query/stream`, {
    method: "POST",
    headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}` },
    body: JSON.stringify({
      prompt: INSTRUCTION,
      images: [imageDataUrl],
      system: SYSTEM_PROMPT,
      model,
      tools: false,  // a pure vision call: no tools, no MCP startup, obeys the JSON contract
      workspace: ea.plugin.app.vault.getName(),  // the vault name, so the bridge sends a routed vault's prompts to Clay
    }),
  });
  if (!res.ok || !res.body) {
    throw new Error(`stream returned ${res.status}: ${(await res.text()).slice(0, 200)}`);
  }

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let text = "";
  let thinkingChars = 0;
  let sessionId = null;
  let finished = false;

  try {
    while (!finished) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });

      let split;
      while ((split = buffer.indexOf("\n\n")) >= 0) {
        const frame = buffer.slice(0, split);
        buffer = buffer.slice(split + 2);
        const rows = frame.split("\n");
        const kind = rows.find((r) => r.startsWith("event: "))?.slice(7).trim();
        const dataRow = rows.find((r) => r.startsWith("data: "))?.slice(6);
        if (!kind || dataRow === undefined) continue;
        let payload;
        try { payload = JSON.parse(dataRow); } catch { continue; }

        if (kind === "session") sessionId = payload.session_id ?? null;
        else if (kind === "delta") { text += payload.text || ""; onProgress?.("transcribing", text.length); }
        else if (kind === "thinking") { thinkingChars += (payload.text || "").length; onProgress?.("thinking", thinkingChars); }
        else if (kind === "error") throw new Error(payload.detail || "stream error");
        else if (kind === "result") {
          // Most of the answer arrives here, not as deltas — the deltas are only a
          // partial view, so the result payload is authoritative.
          if (payload.ok === false) throw new Error(payload.result || "the model reported an error");
          if (typeof payload.result === "string" && payload.result.trim()) text = payload.result;
          sessionId = payload.session_id ?? sessionId;
          finished = true;
        }
      }
    }
  } finally {
    try { await reader.cancel(); } catch { /* already closed */ }
    // Each /query call opens a session; drop it so they do not accumulate.
    if (sessionId) {
      fetch(`${BRIDGE}/session/${sessionId}`, {
        method: "DELETE",
        headers: { Authorization: `Bearer ${token}` },
      }).catch(() => {});
    }
  }
  return text;
}

async function askBridge(imageDataUrl, model) {
  const token = await bridgeToken();
  // Only the rasterised image is sent — no element/vector data of any kind.
  // Strip whatever data-URL header is present rather than assuming an exact one.
  const raw = String(imageDataUrl);
  const base64 = raw.startsWith("data:") ? raw.slice(raw.indexOf(",") + 1) : raw;
  const res = await fetch(`${BRIDGE}/v1/messages`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${token}`,
      "x-api-key": token,
      "anthropic-version": "2023-06-01",
    },
    body: JSON.stringify({
      model,
      workspace: ea.plugin.app.vault.getName(),  // read by the bridge only (see /query/stream above)
      max_tokens: 2000,
      system: SYSTEM_PROMPT,
      messages: [{
        role: "user",
        content: [
          { type: "image", source: { type: "base64", media_type: "image/png", data: base64 } },
          { type: "text", text: INSTRUCTION },
        ],
      }],
    }),
  });
  if (!res.ok) throw new Error(`bridge returned ${res.status}: ${(await res.text()).slice(0, 200)}`);
  const json = await res.json();
  return (json.content || []).map((c) => c.text || "").join("");
}

/**
 * Make LaTeX-bearing JSON parseable.
 *
 * Models routinely emit "\cos" and "\theta" inside JSON strings without doubling
 * the backslash. "\c" is not a legal JSON escape and throws outright, but the far
 * worse cases are silent: "\frac" and "\nabla" parse happily, because \f and \n
 * *are* legal escapes, and yield a formfeed plus "rac". So every backslash that is
 * not part of \\, \" or \/ is treated as the literal backslash it plainly is.
 *
 * Matching the two-character pair in the first alternative is what makes this safe
 * to run on already-correct JSON: the pair is consumed whole, so an escaped
 * backslash is never re-escaped, and the repair is idempotent.
 */
function escapeLatexBackslashes(text) {
  return text.replace(/\\(["\\/])|\\/g, (match, kept) => (kept ? match : "\\\\"));
}

function parseTranscription(raw) {
  const text = String(raw ?? "").trim().replace(/^```(?:json)?\s*|\s*```$/g, "").trim();
  const braced = text.match(/\{[\s\S]*\}/);
  const attempts = [
    escapeLatexBackslashes(text),
    braced ? escapeLatexBackslashes(braced[0]) : null,
    text,                                   // last resort: JSON that needed no repair
    braced ? braced[0] : null,
  ].filter(Boolean);

  let parsed = null;
  let failure = null;
  for (const attempt of attempts) {
    try { parsed = JSON.parse(attempt); break; } catch (err) { failure = err; }
  }
  if (!parsed) {
    throw new Error(
      `Model did not return usable JSON (${failure?.message ?? "unknown"}): ${text.slice(0, 160)}`);
  }
  const lines = (parsed.lines || []).map((line) => {
    const segments = (line.segments || [])
      .filter((s) => s && typeof s.latex === "string" && s.latex.trim())
      .map((s) => ({ latex: s.latex.trim(), role: s.role || "expr" }));
    // The integrand and its differential can land in different segments, so the
    // whole row decides whether this is an integral context.
    const integral = INTEGRAL_RE.test(segments.map((s) => s.latex).join(" "));
    return {
      segments: segments.map((s) => ({ ...s, latex: formatDifferentials(s.latex, integral) })),
    };
  }).filter((l) => l.segments.length);
  if (!lines.length) throw new Error("Model returned no usable lines");
  return lines;
}

// ══ Output ══

const styled = (latex, colour) => (colour ? `\\color{${colour}} ${latex}` : latex);
const flat = (line) => line.segments.map((s) => s.latex).join(" ");

function buildSingle(lines) { return lines.map(flat).join(" \\\\ "); }

function buildAligned(lines) {
  const rows = lines.map((line) =>
    line.segments.map((s) => (s.role === "rel" ? `&${s.latex}` : s.latex)).join(" "));
  return `\\begin{aligned}\n${rows.join(" \\\\\n")}\n\\end{aligned}`;
}

// addLaTex itself stamps the source it rendered into customData.latex, which is what
// makes these elements editable by the ExcaliMath Equation panel (and by Excalidraw's
// own "Edit LaTeX formula") — so nothing here stamps it again.
let tintDropped = null;
let alignmentDropped = false;

// The extras plugin logs the real exception ("ExcalidrawExtras MathJax Error")
// and then hands back a bare null, so the only way to learn why a render failed
// is to listen while it happens.
async function renderLatex(x, y, source) {
  const reasons = [];
  const original = console.error;
  console.error = (...args) => {
    try {
      if (/MathJax/i.test(String(args[0] ?? ""))) {
        reasons.push(args.slice(1).map((a) => a?.message ?? String(a)).join(" "));
      }
    } catch { /* never let logging break the render */ }
    original.apply(console, args);
  };
  try {
    return { id: await ea.addLaTex(x, y, source), reasons };
  } finally {
    console.error = original;
  }
}

// Returns { id, reasons }; id is null when MathJax produced nothing usable.
async function tryEquation(latex, x, y, tint) {
  const source = styled(latex, tint);
  let { id, reasons } = await renderLatex(x, y, source);
  // addLaTex answers null for every failure alike — unrenderable source, an
  // unusable colour, a broken preamble — and says nothing about which. Retrying
  // without the tint separates a colour problem from a maths one and still
  // yields usable output in the first case.
  if (!id && tint) {
    const plain = await renderLatex(x, y, latex);
    id = plain.id;
    reasons = reasons.concat(plain.reasons);
    if (id) tintDropped = tint;
  }
  return { id, reasons };
}

function unrenderable(latex, reasons) {
  console.error("ExcaliMath: MathJax rendered nothing for:\n" + latex);
  const why = reasons.filter(Boolean).join("; ");
  return new Error(
    "MathJax could not render the recognised LaTeX — nothing was placed and the ink was kept." +
    (why ? " Reason: " + why + "." : "") +
    " Source: " + (latex.length > 200 ? latex.slice(0, 200) + "\u2026" : latex));
}

async function addEquation(latex, x, y, tint) {
  const { id, reasons } = await tryEquation(latex, x, y, tint);
  if (!id) throw unrenderable(latex, reasons);
  return id;
}

// Candidates are ordered best-first. An alignment MathJax refuses should cost the
// alignment, not the whole conversion, so the unaligned build is tried next.
async function placeFlat(candidates, x, y, scale, tint) {
  const reasons = [];
  for (const latex of candidates) {
    ea.clear();
    const attempt = await tryEquation(latex, x, y, tint);
    reasons.push(...attempt.reasons);
    if (!attempt.id) continue;
    if (latex !== candidates[0]) alignmentDropped = true;
    const el = ea.getElement(attempt.id);
    if (el && scale !== 1 && el.width && el.height) { el.width *= scale; el.height *= scale; }
    await ea.addElementsToView(false, true);
    return el ? 1 : 0;
  }
  ea.clear();
  throw unrenderable(candidates[0], reasons);
}

async function placeSegmented(lines, x, y, s) {
  ea.clear();
  const built = [];
  for (const line of lines) {
    const row = [];
    for (const seg of line.segments) {
      const id = await addEquation(seg.latex, 0, 0, s.tint);
      const el = ea.getElement(id);
      if (!el) continue;
      let w = el.width || Math.max(24, seg.latex.length * 11);
      let h = el.height || 34;
      if (s.scale !== 1) { w *= s.scale; h *= s.scale; el.width = w; el.height = h; }
      row.push({ el, w, h });
    }
    if (row.length) built.push(row);
  }
  if (!built.length) throw new Error("Nothing to place");

  const columns = Math.max(...built.map((r) => r.length));
  const colWidth = [];
  for (let c = 0; c < columns; c++) colWidth[c] = Math.max(0, ...built.map((r) => (r[c] ? r[c].w : 0)));
  const colX = []; let cursor = 0;
  for (let c = 0; c < columns; c++) { colX[c] = cursor; cursor += colWidth[c] + s.gapX; }

  let rowY = 0;
  for (const row of built) {
    const rowH = Math.max(...row.map((r) => r.h));
    row.forEach((seg, c) => {
      const offset = c === 0 ? colWidth[c] - seg.w : 0;   // right-align the lhs column
      seg.el.x = x + colX[c] + offset;
      seg.el.y = y + rowY + (rowH - seg.h) / 2;
    });
    rowY += rowH + s.gapY;
  }
  await ea.addElementsToView(false, true);
  return built.flat().length;
}


/**
 * Refuse to run if LaTeX cannot actually be rendered.
 *
 * tex2dataURL() fetches MathJax through the plugin's extras gateway and simply
 * returns null when it is unavailable — no error, no image. addLaTex then creates
 * an element with nothing in it, which looks exactly like success. With
 * "replace ink" on, the strokes were deleted and nothing took their place.
 * Checking first turns silent data loss into a message.
 */
async function ensureLatexRenderer() {
  // Probe the real render path rather than inspecting the gateway: MathJax lives in
  // the Excalidraw Extras plugin and can be missing for several unrelated reasons
  // (plugin not installed, not enabled, its "MathJax to SVG" feature switched off,
  // an activation prompt dismissed). tex2dataURL answers null for all of them, so
  // rendering one trivial glyph is the only trustworthy check. MathJax is cached
  // after the first call, so this costs nothing on later runs.
  const reasons = [];
  const original = console.error;
  console.error = (...args) => {
    try {
      if (/MathJax/i.test(String(args[0] ?? ""))) {
        reasons.push(args.slice(1).map((a) => a?.message ?? String(a)).join(" "));
      }
    } catch { /* never let logging break the probe */ }
    original.apply(console, args);
  };
  let probe = null;
  try { probe = await ea.tex2dataURL("x", 1); }
  catch (err) { reasons.push(err?.message ?? String(err)); }
  finally { console.error = original; }
  if (probe) return;

  const why = reasons.filter(Boolean).join("; ");
  throw new Error(
    "LaTeX cannot be rendered: MathJax returned nothing." +
    (why ? " Reason: " + why + "." : "") +
    ' Enable the "Excalidraw Extras" community plugin (Settings \u2192 Community plugins) and ' +
    'check that its "MathJax to SVG" feature is on. Nothing was changed.');
}

// ══ Run ══

const settings = await loadSettings();
const inks = mathInks(settings);
const effectiveTint = activeTint(settings);
const found = collectInk(inks);
const { ink } = found;

if (!ink.length) {
  new Notice(describeMissingInk(found, inks), 6000);
  return;
}

const where = {
  selection: "the selected strokes",
  page: found.page ? pageLabel(found.page, found.pages) : "this page",
  viewport: "the visible area",
  drawing: "this drawing",
}[found.scope];
const notice = new Notice(
  `Converting matching-colored pen to math in ${where} using the current settings…`, 0);

const started = Date.now();
const elapsed = () => ((Date.now() - started) / 1000).toFixed(0);
const say = (msg) => { try { notice.setMessage(msg); } catch { /* older Notice API */ } };

// Keep the ticker running between stream events so the notice never looks stuck.
let lastPhase = "rendering";
let lastChars = 0;
const ticker = window.setInterval(() => {
  say(`Converting math pen — ${lastPhase}… ${elapsed()}s` +
      (lastChars ? ` (${lastChars} chars)` : ""));
}, 500);

try {
  await ensureLatexRenderer();
  const png = await pngOfElements(ink);

  const result = await recognise(png, settings, (phase, chars) => {
    lastPhase = phase;
    if (typeof chars === "number") lastChars = chars;
  });
  const { lines, via, conf, quota } = result;

  const bb = ea.getBoundingBox(ink);
  let count;
  if (settings.mode === "segmented") {
    count = await placeSegmented(lines, bb.topX, bb.topY, { ...settings, tint: effectiveTint });
  } else {
    const candidates = settings.mode === "single"
      ? [buildSingle(lines)]
      : [buildAligned(lines), buildSingle(lines)];
    console.log("ExcaliMath recognised LaTeX:\n" + candidates[0]);
    count = await placeFlat(candidates, bb.topX, bb.topY, settings.scale || 1, effectiveTint);
  }

  // Only ever remove the ink once something has actually replaced it.
  if (settings.replaceInk && count > 0) ea.deleteViewElements(ink);

  notice.hide();
  // Confidence is surfaced rather than acted on — a low score is a hint to re-check,
  // not a reason to silently spend 25s on the slow path.
  const confNote = conf === null ? "" : `, confidence ${conf.toFixed(2)}`;
  const quotaNote = quota ? ` — ${quota}` : "";
  const tintNote = tintDropped
    ? ` — the tint ${tintDropped} could not be rendered and was dropped`
    : "";
  const alignNote = alignmentDropped ? " — alignment was dropped to make it render" : "";
  new Notice(
    `Converted to ${count} element(s) in ${((Date.now() - started) / 1000).toFixed(1)}s ` +
    `via ${via}${confNote}${quotaNote}${tintNote}${alignNote}.`, 6000);
} catch (err) {
  notice.hide();
  new Notice(`Math pen failed: ${err?.message ?? err}`, 8000);
  console.error("ExcaliMath Convert Math Pen", err);
} finally {
  window.clearInterval(ticker);
}
