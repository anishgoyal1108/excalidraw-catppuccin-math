/*
ExcaliMath — Math Pen settings.

Holds the settings used by "ExcaliMath Convert Math Pen", which is the script you
bind to a hotkey. Draw in the math-pen colour, press the key, and every matching
stroke on the current page becomes rendered LaTeX.

Both the math-pen ink colour and the output tint have a default/light value and a
separate Catppuccin Mocha value. The tint is picked from the canvas's actual
background colour at run time (not Excalidraw's light/dark flag, which the Mocha
template never touches); either ink converts on any canvas, and the Math Pen Tool
draws in the one that suits the canvas.

Settings are written to Excalidraw/Scripts/lib/mathpen-settings.json so the
converter picks them up whether or not this panel is open.
```js*/

const SCRIPT_NAME = "ExcaliMath Math Pen";
const MATH_INK_FALLBACK = "#1971c2";        // Excalidraw's default blue stroke
const MATH_INK_MOCHA_FALLBACK = "#89b4fa";  // Catppuccin Mocha "Blue"
const SETTINGS_PATH = "Excalidraw/Scripts/lib/mathpen-settings.json";
const REGION_SCRIPT = "Excalidraw/Scripts/ExcaliMath Convert Region.md";

// Free quota per simpletex.net/api. "Cumulative" is a one-off lifetime grant;
// the monthly figure recurs. Switching model therefore changes both.
const SIMPLETEX_QUOTA = {
  latex_ocr:       { cumulative: 500,  monthly: 100 },   // standard
  latex_ocr_turbo: { cumulative: 1000, monthly: 100 },   // turbo
};

const app = ea.plugin.app;

const DEFAULTS = {
  mode: "aligned",
  scale: 1,
  tint: null,             // used on a default/light background
  tintMocha: "#cdd6f4",   // used instead, when the background is Catppuccin Mocha
  mathInk: MATH_INK_FALLBACK,             // freedraw stroke colour that marks "math pen" ink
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

let settings = { ...DEFAULTS };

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
      settings = { ...DEFAULTS, ...JSON.parse(await app.vault.adapter.read(SETTINGS_PATH)) };
    }
  } catch (err) {
    console.error("ExcaliMath: could not read math pen settings", err);
  }
  if (!settings.model) settings.model = (await centralDefaultModel()) ?? DEFAULTS.model;
}

// ══ Theme detection ══
// The Catppuccin Mocha template sets a custom viewBackgroundColor rather than
// switching Excalidraw's own light/dark theme flag, so that flag can't be trusted —
// read the actual background colour instead. The known Mocha base colours are
// matched exactly; anything else dark enough falls back to the same treatment.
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

// This panel is a sidepanel tab with no drawing of its own, so ea.targetView is
// null here — resolve whichever Excalidraw view is actually open, same as the
// "Select a region to convert" button does below.
function currentDrawingView() {
  return ea.targetView
    ?? ea.plugin.activeExcalidrawView
    ?? app.workspace.getLeavesOfType("excalidraw").map((l) => l.view).find(Boolean)
    ?? null;
}

function currentBackground() {
  try {
    const st = currentDrawingView()?.excalidrawAPI?.getAppState?.();
    return st ? normalizeHex(st.viewBackgroundColor) : null;
  } catch { return null; }
}

function isMochaBackground() {
  const bg = currentBackground();
  return bg != null && (CATPPUCCIN_MOCHA_BG.has(bg) || relativeLuminance(bg) < 0.35);
}

let saveTimer = null;
function saveSettings() {
  window.clearTimeout(saveTimer);
  saveTimer = window.setTimeout(async () => {
    try {
      await app.vault.adapter.write(SETTINGS_PATH, JSON.stringify(settings, null, 2));
      setStatus("Settings saved.");
    } catch (err) {
      setStatus(`Could not save settings: ${err?.message ?? err}`, true);
    }
  }, 250);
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

await loadSettings();
await ensureSidepanelNearDrawing();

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
.exp-wrap { display:flex; flex-direction:column; gap:10px; padding:10px; box-sizing:border-box; }
.exp-label { font-size:12px; font-weight:600; color:var(--text-muted); text-transform:uppercase; letter-spacing:.04em; }
.exp-hint { font-size:11px; color:var(--text-muted); line-height:1.4; }
.exp-ink { display:inline-block; width:11px; height:11px; border-radius:3px; vertical-align:middle; border:1px solid var(--background-modifier-border); }
.exp-row { display:flex; gap:8px; }
.exp-row button { flex:1; }
.exp-modes { display:flex; gap:4px; }
.exp-modes button { flex:1; font-size:12px; padding:4px 6px; }
.exp-modes button.exp-on { background:var(--interactive-accent); color:var(--text-on-accent); }
.exp-grid { display:grid; grid-template-columns:auto 1fr auto 1fr; gap:6px; align-items:center; font-size:12px; color:var(--text-muted); }
.exp-grid input, .exp-grid select { width:100%; min-width:0; box-sizing:border-box; }
.exp-status { font-size:11px; color:var(--text-muted); min-height:14px; }
.exp-err { color:var(--text-error); }
`;
root.appendChild(style);

const wrap = document.createElement("div");
wrap.className = "exp-wrap";
root.appendChild(wrap);

function el(tag, cls, parent, text) {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text !== undefined) n.textContent = text;
  (parent || wrap).appendChild(n);
  return n;
}
function labelled(parent, label, node) { el("span", null, parent, label); parent.appendChild(node); return node; }

const status = el("div", "exp-status", wrap);
function setStatus(text, isError) {
  status.textContent = text;
  status.classList.toggle("exp-err", Boolean(isError));
}

// ── How it works ──
const hint = el("div", "exp-hint", wrap);
function renderHowItWorks() {
  const mocha = isMochaBackground();
  const ink = mocha ? settings.mathInkMocha : settings.mathInk;
  hint.innerHTML =
    `Draw with the math pen (<span class="exp-ink" style="background:${ink}"></span> <code>${ink}</code>), ` +
    `then run <b>ExcaliMath Convert Math Pen</b> — bind it to a hotkey in Obsidian's settings. ` +
    `Every math-ink stroke on the current page is converted at once (select strokes to convert just those).`;
}
renderHowItWorks();

const bgRow = el("div", "exp-row", wrap);
const bgStatus = el("span", "exp-hint", bgRow);
function renderBgStatus() {
  const bg = currentBackground();
  bgStatus.textContent = bg == null
    ? "Detected background: no drawing open"
    : `Detected background: ${isMochaBackground() ? "Catppuccin Mocha" : "default/light"} (${bg}) — using the ${isMochaBackground() ? "Mocha" : "default"} ink and tint`;
}
renderBgStatus();
const bgRefresh = el("button", null, bgRow, "Refresh");
bgRefresh.addEventListener("click", () => {
  renderBgStatus(); renderHowItWorks();
  paintTint(); paintTintMocha(); paintInk(); paintInkMocha();
});

// ── Capture ──
el("div", "exp-label", wrap, "Capture");
const captureRow = el("div", "exp-row", wrap);
const regionBtn = el("button", null, captureRow, "Select a region to convert");
regionBtn.classList.add("mod-cta");
regionBtn.addEventListener("click", async () => {
  try {
    const file = app.vault.getAbstractFileByPath(REGION_SCRIPT);
    if (!file) throw new Error(`${REGION_SCRIPT} not found`);
    const text = await app.vault.read(file);
    // executeScript builds the script's ea from the view it is handed. This panel
    // is a sidepanel tab with no drawing of its own, so ea.targetView is null here
    // and the region script would find no canvas — resolve the real one first.
    const view = ea.targetView
      ?? ea.plugin.activeExcalidrawView
      ?? app.workspace.getLeavesOfType("excalidraw").map((l) => l.view).find(Boolean);
    if (!view) throw new Error("open an Excalidraw drawing first");
    await ea.plugin.scriptEngine.executeScript(view, text, "ExcaliMath Convert Region", file);
  } catch (err) {
    setStatus(`Could not start region capture: ${err?.message ?? err}`, true);
  }
});
const regionHint = el("div", "exp-hint", wrap);
regionHint.innerHTML =
  "Drag a box over the canvas and whatever maths is inside is converted — any colour, "
  + "any pen. Also available as <b>ExcaliMath Convert Region</b> in the command palette "
  + "and the Obsidian Tools panel, so it can take its own hotkey.";

// ── Mode ──
el("div", "exp-label", wrap, "Output");
const modesRow = el("div", "exp-modes", wrap);
function renderModes() {
  while (modesRow.firstChild) modesRow.removeChild(modesRow.firstChild);
  for (const [key, name] of [["single", "Single"], ["aligned", "Aligned"], ["segmented", "Segmented"]]) {
    const b = el("button", settings.mode === key ? "exp-on" : null, modesRow, name);
    b.addEventListener("click", () => { settings.mode = key; renderModes(); syncGapState(); saveSettings(); });
  }
}
renderModes();

// ── Style ──
el("div", "exp-label", wrap, "Style");
const grid = el("div", "exp-grid", wrap);

const scaleInput = document.createElement("input");
scaleInput.type = "number"; scaleInput.step = "0.1"; scaleInput.min = "0.2"; scaleInput.value = String(settings.scale);
scaleInput.addEventListener("change", () => { settings.scale = parseFloat(scaleInput.value) || 1; saveSettings(); });
labelled(grid, "scale", scaleInput);

// Excalidraw's own palette rather than the browser colour input: it offers the
// standard stroke swatches plus the colours already used in this drawing, so a
// pick matches what is on the canvas instead of being picked from scratch.
//
// Every colour comes in a default/light + Catppuccin Mocha pair; the converter
// scripts pick whichever one matches the canvas's actual background at run time.
// "Clear" on a tint means "no override" (null); on an ink it resets to the
// Excalidraw/Catppuccin default, since ink matching needs a real colour.
function colorPickerRow(label, get, set, clearValue) {
  const btn = document.createElement("button");
  btn.style.cssText = "display:flex;align-items:center;gap:8px;width:100%;justify-content:flex-start";
  const swatch = document.createElement("span");
  swatch.style.cssText =
    "width:14px;height:14px;border-radius:3px;flex:none;border:1px solid var(--background-modifier-border)";
  const text = document.createElement("span");
  btn.appendChild(swatch);
  btn.appendChild(text);

  function paint() {
    const v = get();
    swatch.style.background = v || "transparent";
    swatch.style.borderStyle = v ? "solid" : "dashed";
    text.textContent = v || "drawing's own colour";
  }

  btn.addEventListener("click", async () => {
    try {
      const picked = await ea.showColorPicker(btn, "elementStroke");
      if (picked === null) return;                 // dismissed — leave it as it was
      set(picked);
      paint();
      saveSettings();
    } catch (err) {
      setStatus(`Colour picker unavailable: ${err?.message ?? err}`, true);
    }
  });
  labelled(grid, label, btn);

  const clear = document.createElement("button");
  clear.textContent = "Clear";
  clear.addEventListener("click", () => { set(clearValue); paint(); saveSettings(); });
  labelled(grid, "", clear);

  paint();
  return paint;
}

const paintTint = colorPickerRow("tint", () => settings.tint, (v) => { settings.tint = v; }, null);
const paintTintMocha = colorPickerRow("tint · Mocha", () => settings.tintMocha, (v) => { settings.tintMocha = v; }, null);
const paintInk = colorPickerRow("math ink", () => settings.mathInk, (v) => { settings.mathInk = v; }, MATH_INK_FALLBACK);
const paintInkMocha = colorPickerRow("math ink · Mocha", () => settings.mathInkMocha, (v) => { settings.mathInkMocha = v; }, MATH_INK_MOCHA_FALLBACK);

const replaceCheck = document.createElement("input");
replaceCheck.type = "checkbox"; replaceCheck.checked = settings.replaceInk !== false;
replaceCheck.addEventListener("change", () => { settings.replaceInk = replaceCheck.checked; saveSettings(); });
labelled(grid, "replace ink", replaceCheck);

const gapXInput = document.createElement("input");
gapXInput.type = "number"; gapXInput.value = String(settings.gapX);
gapXInput.addEventListener("change", () => { settings.gapX = parseFloat(gapXInput.value) || 14; saveSettings(); });
labelled(grid, "col gap", gapXInput);

const gapYInput = document.createElement("input");
gapYInput.type = "number"; gapYInput.value = String(settings.gapY);
gapYInput.addEventListener("change", () => { settings.gapY = parseFloat(gapYInput.value) || 18; saveSettings(); });
labelled(grid, "row gap", gapYInput);

// Aligned and Single produce one element, so there is nothing for the gaps to space.
// Leaving the inputs live made them look broken when they were simply not applicable.
function syncGapState() {
  const segmented = settings.mode === "segmented";
  for (const input of [gapXInput, gapYInput]) {
    input.disabled = !segmented;
    input.title = segmented ? "" : "Only applies in Segmented mode";
    input.style.opacity = segmented ? "1" : ".45";
  }
  gapNote.textContent = segmented
    ? "Spacing between the parts of a segmented equation."
    : "Column and row gaps apply to Segmented output only — Aligned and Single are a single element.";
}
const gapNote = el("div", "exp-hint", wrap);
syncGapState();

el("div", "exp-hint", wrap,
  "Scale and the column/row gaps apply to both the math pen and region capture. The tint (output colour) and math ink "
  + "(input colour, math pen only) each have a default/light and a Mocha version. The tint that matches the canvas's "
  + "actual background is used automatically, so the region-select overlay's own quick tint swatch edits the right one; "
  + "either ink converts on any canvas. Existing equations and plots follow the canvas too (ExcaliMath Sync Colours). "
  + "Clear on a tint returns to the drawing's own colour; Clear on an ink resets to the Excalidraw/Catppuccin default. "
  + "\"Replace ink\" applies to the math pen only — region capture never deletes what you selected.");

// ── Recognition engine ──
el("div", "exp-label", wrap, "Recognition engine");
const engineGrid = el("div", "exp-grid", wrap);

function selector(parent, label, value, options, onChange) {
  const sel = document.createElement("select");
  for (const [v, text] of options) {
    const o = document.createElement("option");
    o.value = v; o.textContent = text;
    sel.appendChild(o);
  }
  sel.value = value;
  sel.addEventListener("change", () => { onChange(sel.value); saveSettings(); });
  return labelled(parent, label, sel);
}

selector(engineGrid, "engine", settings.engine || "simpletex",
  [["simpletex", "SimpleTex"], ["pix2text", "pix2text"], ["claude", "Claude"]],
  (v) => { settings.engine = v; refreshQuota(); });

selector(engineGrid, "fallback", settings.fallbackEngine || "pix2text",
  [["pix2text", "pix2text"], ["simpletex", "SimpleTex"], ["claude", "Claude"], ["none", "none"]],
  (v) => { settings.fallbackEngine = v; });

el("div", "exp-hint", wrap,
  "The fallback only runs if the chosen engine fails. Claude is never used unless you " +
  "pick it here — it is accurate on multi-line and aligned maths but takes ~25s, versus ~2s for the others.");

// ── SimpleTex ──
el("div", "exp-label", wrap, "SimpleTex");
const stGrid = el("div", "exp-grid", wrap);

selector(stGrid, "model", settings.simpletexEndpoint || "latex_ocr",
  [["latex_ocr", "standard"], ["latex_ocr_turbo", "turbo"]],
  (v) => {
    settings.simpletexEndpoint = v;
    // Turbo and standard have different lifetime grants, so the counters would
    // otherwise keep measuring against the previous model's allowance.
    const q = SIMPLETEX_QUOTA[v];
    if (q) {
      settings.simpletexQuotaCumulative = q.cumulative;
      settings.simpletexQuotaMonthly = q.monthly;
      cumInput.value = String(q.cumulative);
      monInput.value = String(q.monthly);
    }
    refreshQuota();
  });

const cumInput = document.createElement("input");
cumInput.type = "number";
cumInput.value = String(settings.simpletexQuotaCumulative ?? 500);
cumInput.addEventListener("change", () => {
  settings.simpletexQuotaCumulative = parseInt(cumInput.value, 10) || 0;
  saveSettings(); refreshQuota();
});
labelled(stGrid, "cumulative", cumInput);

const monInput = document.createElement("input");
monInput.type = "number";
monInput.value = String(settings.simpletexQuotaMonthly ?? 100);
monInput.addEventListener("change", () => {
  settings.simpletexQuotaMonthly = parseInt(monInput.value, 10) || 0;
  saveSettings(); refreshQuota();
});
labelled(stGrid, "per month", monInput);

const usedInput = document.createElement("input");
usedInput.type = "number";
usedInput.value = String(settings.simpletexCalls ?? 0);
usedInput.addEventListener("change", () => {
  settings.simpletexCalls = parseInt(usedInput.value, 10) || 0;
  saveSettings(); refreshQuota();
});
labelled(stGrid, "used", usedInput);

const tokenInput = el("input", null, wrap);
tokenInput.type = "password";
tokenInput.value = settings.simpletexToken || "";
tokenInput.placeholder = "SimpleTex user access token";
tokenInput.addEventListener("change", () => {
  settings.simpletexToken = tokenInput.value.trim();
  saveSettings();
});

const quotaLine = el("div", "exp-hint", wrap);
function monthKey() {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
}
function refreshQuota() {
  const used = settings.simpletexCalls || 0;
  const monthUsed = settings.simpletexMonth === monthKey() ? (settings.simpletexMonthCalls || 0) : 0;
  const cumLeft = Math.max(0, (settings.simpletexQuotaCumulative || 0) - used);
  const monLeft = Math.max(0, (settings.simpletexQuotaMonthly || 0) - monthUsed);
  quotaLine.textContent =
    `Counted locally — SimpleTex reports no quota in its API. ` +
    `${used} calls used, ${cumLeft} cumulative and ${monLeft} monthly remaining. ` +
    `Correct "used" above if it drifts from the SimpleTex dashboard.`;
}
refreshQuota();

// ── pix2text ──
el("div", "exp-label", wrap, "pix2text");
const pxUrl = el("input", null, wrap);
pxUrl.type = "text";
pxUrl.value = settings.pix2textUrl || "";
pxUrl.placeholder = "http://127.0.0.1:8503/predict";
pxUrl.addEventListener("change", () => { settings.pix2textUrl = pxUrl.value.trim(); saveSettings(); });

const pxGrid = el("div", "exp-grid", wrap);
const pxField = document.createElement("input");
pxField.type = "text"; pxField.value = settings.pix2textField || "file";
pxField.addEventListener("change", () => { settings.pix2textField = pxField.value.trim() || "file"; saveSettings(); });
labelled(pxGrid, "form field", pxField);

const pxPath = document.createElement("input");
pxPath.type = "text"; pxPath.value = settings.pix2textPath || "latex";
pxPath.addEventListener("change", () => { settings.pix2textPath = pxPath.value.trim() || "latex"; saveSettings(); });
labelled(pxGrid, "json path", pxPath);

el("div", "exp-hint", wrap,
  "Posts the image as multipart to your local pix2text server and reads the LaTeX at " +
  "the given dot-path (e.g. \"latex\" or \"res.latex\"). Works with the stock server or your own shim.");

// ── Model ──
el("div", "exp-label", wrap, "Claude model");
const modelInput = el("input", null, wrap);
modelInput.type = "text";
modelInput.value = settings.model;
modelInput.placeholder = "claude-sonnet-4-5";
modelInput.addEventListener("change", () => {
  settings.model = modelInput.value.trim() || DEFAULTS.model;
  saveSettings();
});
el("div", "exp-hint", wrap,
  "Only used when Claude is the selected engine or fallback. A model id containing \"agent\" enables tools and is much slower.");

setStatus(`Math pen ready — ${isMochaBackground() ? settings.mathInkMocha : settings.mathInk}, ${settings.mode} output.`);
saveSettings();
