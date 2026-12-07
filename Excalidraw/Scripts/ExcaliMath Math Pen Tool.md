/*
ExcaliMath — Math Pen tool.

Selects the math pen: freedraw in the math-ink colour, ready to write. The ink
follows the canvas — the default/light ink (#1971c2) normally, the Catppuccin
Mocha ink (#89b4fa) on a Mocha background — as set in the ExcaliMath Math Pen
panel. Bind it to a hotkey (Ctrl+Alt+M pairs nicely with Ctrl+Alt+G for converting).

The first run also installs the pen into Excalidraw's own custom-pen row, so it
gets a dedicated button in the tool palette alongside your existing pens. It uses
a free slot and never overwrites a pen you already configured. That button always
draws #1971c2 (the pen row is shared by every drawing); Convert Math Pen accepts
it on any canvas.
```js*/

const MATH_INK = "#1971c2";
const MATH_INK_MOCHA = "#89b4fa";
const PEN_TYPE = "default";      // shapes the toolbar icon; blue makes it distinct
const SETTINGS_PATH = "Excalidraw/Scripts/lib/mathpen-settings.json";

const plugin = ea.plugin;
const settings = plugin.settings;

// The pen definition, matching the shape of the plugin's own PENS presets.
// Copied from the plugin's own "default" preset — pressure-varying, well-defined
// strokes — with only the colour changed. finetip's negative thinning made thin,
// weakly defined strokes.
const MATH_PEN = {
  type: PEN_TYPE,
  freedrawOnly: false,
  strokeColor: MATH_INK,
  backgroundColor: "transparent",
  fillStyle: "hachure",
  strokeWidth: 0,
  roughness: 0,
  penOptions: {
    highlighter: false,
    constantPressure: false,
    hasOutline: false,
    outlineWidth: 1,
    options: {
      thinning: 0.6, smoothing: 0.5, streamline: 0.5, easing: "easeOutSine",
      start: { cap: true, taper: 0, easing: "linear" },
      end: { cap: true, taper: 0, easing: "linear" },
    },
  },
};

const isMathPen = (pen) =>
  String(pen?.strokeColor || "").toLowerCase() === MATH_INK.toLowerCase();

// ══ Theme ══
// Same test as the converter: the Catppuccin Mocha template sets a custom
// viewBackgroundColor rather than Excalidraw's dark flag, so read the colour itself.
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

function isMochaBackground(api) {
  try {
    const bg = normalizeHex(api.getAppState().viewBackgroundColor);
    return CATPPUCCIN_MOCHA_BG.has(bg) || relativeLuminance(bg) < 0.35;
  } catch { return false; }
}

// The ink pair lives with the rest of the math pen settings, so the converter and
// this tool always agree on what "math ink" means.
async function inkFor(api) {
  let saved = {};
  try {
    const adapter = plugin.app.vault.adapter;
    if (await adapter.exists(SETTINGS_PATH)) saved = JSON.parse(await adapter.read(SETTINGS_PATH));
  } catch (err) {
    console.error("ExcaliMath: could not read math pen settings", err);
  }
  return isMochaBackground(api) ? (saved.mathInkMocha || MATH_INK_MOCHA) : (saved.mathInk || MATH_INK);
}

/**
 * Give the math pen a slot in the custom-pen row.
 *
 * numberOfCustomPens is how many of the ten slots are shown, so an unused slot
 * beyond that count is free real estate — claiming one never disturbs a pen the
 * user has already set up.
 */
async function installPen() {
  const pens = settings.customPens;
  if (!Array.isArray(pens)) return -1;

  const shown = settings.numberOfCustomPens ?? 0;
  const existing = pens.findIndex(isMathPen);
  if (existing >= 0) {
    // Refresh in place so edits to MATH_PEN take effect on an already-installed
    // pen, instead of leaving whatever shape was written the first time.
    const current = JSON.stringify(pens[existing]);
    const wanted = JSON.stringify(MATH_PEN);
    const needsShowing = existing >= shown;
    if (current !== wanted || needsShowing) {
      pens[existing] = JSON.parse(wanted);
      if (needsShowing) settings.numberOfCustomPens = Math.min(pens.length, existing + 1);
      await plugin.saveSettings();
    }
    return existing;
  }
  if (shown >= pens.length) {
    new Notice("All custom pen slots are in use — free one to add the math pen.", 6000);
    return -1;
  }

  pens[shown] = JSON.parse(JSON.stringify(MATH_PEN));
  settings.numberOfCustomPens = shown + 1;
  await plugin.saveSettings();
  new Notice(`Math pen added to the pen row (slot ${shown + 1}).`, 4000);
  return shown;
}

/**
 * Apply a pen to the canvas.
 *
 * Mirrors the plugin's internal setPen(): the pen's look lives in appState, and
 * resetCustomPen remembers what to restore when the pen is switched off — so it
 * is only captured if something else has not already stashed it.
 */
function applyPen(pen, api) {
  const st = api.getAppState();
  const patch = {
    currentStrokeOptions: pen.penOptions ?? null,
    currentItemStrokeVariability: pen.penOptions?.constantPressure ? "constant" : "variable",
    ...(pen.strokeColor ? { currentItemStrokeColor: pen.strokeColor } : null),
    ...(pen.backgroundColor ? { currentItemBackgroundColor: pen.backgroundColor } : null),
    ...(pen.fillStyle === "" ? null : { currentItemFillStyle: pen.fillStyle }),
    ...(pen.roughness !== null && pen.roughness !== undefined
      ? { currentItemRoughness: pen.roughness } : null),
    ...(pen.strokeWidth ? { currentItemStrokeWidth: pen.strokeWidth } : null),
    ...(st.resetCustomPen ? null : {
      resetCustomPen: {
        currentItemStrokeWidthKey: st.currentItemStrokeWidthKey ?? null,
        currentItemStrokeWidth: st.currentItemStrokeWidth ?? null,
        currentItemStrokeVariability: st.currentItemStrokeVariability ?? null,
        currentItemStrokeColor: st.currentItemStrokeColor ?? null,
        currentItemBackgroundColor: st.currentItemBackgroundColor ?? null,
        currentItemFillStyle: st.currentItemFillStyle ?? null,
        currentItemRoughness: st.currentItemRoughness ?? null,
      },
    }),
  };
  api.updateScene({ appState: patch, captureUpdate: "NEVER" });
  api.setActiveTool({ type: "freedraw" });
}

// ── Run ──

// A hotkey can fire while the sidepanel has focus, where ea has no view bound.
const view = ea.targetView
  ?? plugin.activeExcalidrawView
  ?? plugin.app.workspace.getLeavesOfType("excalidraw").map((l) => l.view).find(Boolean);
if (!view) { new Notice("Open an Excalidraw drawing first."); return; }
if (ea.targetView !== view) { try { ea.setView(view); } catch { ea.targetView = view; } }

const api = view.excalidrawAPI ?? ea.getExcalidrawAPI();
if (!api) { new Notice("ExcaliMath: the Excalidraw API is unavailable."); return; }

const index = await installPen();
const ink = await inkFor(api);
// The installed pen keeps MATH_INK (that is how installPen finds it again); this
// copy carries the ink that suits the canvas.
const pen = { ...(index >= 0 ? settings.customPens[index] : MATH_PEN), strokeColor: ink };

// Redraw the pen row so a newly added pen shows up without reopening the view. This
// also empties the menu's per-view pen cache, so the click below caches `pen` — with
// the canvas's ink — instead of a copy made on an earlier run.
try { view.obsidianMenu?.invalidateCustomPenCache?.(); } catch { /* cosmetic only */ }

const menu = view.obsidianMenu;
// The menu's own toggle rule: a click turns the pen off only while it is active
// *and* freedraw is the current tool; otherwise the click re-applies it.
const turningOff = Boolean(menu) && index >= 0 && menu.activePenIndex === index &&
  api.getAppState().activeTool?.type === "freedraw";

if (menu && index >= 0 && typeof menu.actionCustomPenLabelClick === "function") {
  // Go through the menu's own handler rather than applying the pen directly.
  // It owns activePenIndex — which is what highlights the button in the tool
  // palette — and it already implements toggling: pressing it again while the
  // pen is active restores the stroke settings captured in resetCustomPen.
  //
  // The handler treats two calls inside 500ms as a double-click and opens the
  // pen settings modal, so clear the timestamp first: a repeated hotkey press
  // should toggle the pen, not open a dialog.
  try { if (Array.isArray(menu.clickTimestamp)) menu.clickTimestamp[index] = 0; } catch { /* not fatal */ }
  menu.actionCustomPenLabelClick(index, pen);
  new Notice(turningOff ? "Math pen off — previous pen restored." : `Math pen selected (${ink}).`, 2500);
} else {
  // No menu (or no free slot): apply the pen directly. The palette will not show
  // it as selected, but drawing still uses math ink.
  applyPen(pen, api);
  new Notice(`Math pen selected (${ink}).`, 2500);
}
