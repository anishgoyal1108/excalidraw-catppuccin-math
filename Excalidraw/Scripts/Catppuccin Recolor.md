/*
Catppuccin Recolor — toggle the open drawing between its normal Excalidraw look
and the colour scheme defined by the Catppuccin Excalidraw template.

First run (convert)
- Reads the palette, canvas colour, grid colours and default stroke colour from
  the template file (script setting; defaults to the Catppuccin Mocha template).
- Works out what each element colour currently *looks like*. Excalidraw dark
  mode renders stored colours through invert(93%) hue-rotate(180deg), so the
  script applies that filter first. If the visible canvas is light, the filter
  is applied once more so black ink on white becomes light ink on dark.
- Colours that are Excalidraw palette colours are mapped to the template entry
  with the same name and shade (red → red, gray → text ramp …). Anything else is
  snapped by lightness (neutrals) or nearest hue (accents). Pastel fills become
  the subtle shade, strong fills the full accent.
- Every recoloured element remembers its original colours in customData, and
  the original theme / canvas / palette are remembered on the first element.
- Switches the drawing to Excalidraw *light* mode (no inversion filter), sets
  the Mocha canvas and installs the palette.
- LaTeX equations and ExcaliMath plots are images with their colours baked in,
  so they are not recoloured here; "ExcaliMath Sync Colours" re-renders them for
  the new canvas (both directions).

Second run (revert)
- Detects that the drawing is in Catppuccin mode and puts everything back:
  remembered originals are restored exactly; elements drawn after conversion
  (or drawings created from the template, which have no originals) are mapped
  back to Excalidraw's default palette. Theme, canvas, grid and palette are
  restored from the remembered snapshot, or from the script settings when
  there is none.

If elements are selected when converting, you are asked whether to recolour
only the selection or the whole drawing. Ctrl+Z undoes the element changes.
```js*/

const DEFAULT_TEMPLATE = "99. Templates/Excalidraw/Catppuccin Mocha.md";
const NEUTRAL_CHROMA = 0.05;       // OKLCh chroma below this counts as grey
const PASTEL_DELTA_L = 0.22;       // fill lightness this close to the canvas → subtle shade
const NEUTRAL_NAMES = new Set(["text", "surface", "gray", "grey", "neutral", "black", "white"]);
const SECONDARY_PENALTY = 8;       // hue-distance penalty for secondary accents
const SECONDARY_ACCENTS = new Set(["maroon", "sapphire", "lavender", "bronze", "orange", "cyan", "violet"]);
const KEY_EL = "ctp";              // customData key holding an element's original colours
const KEY_DOC = "ctpDoc";          // customData key holding the drawing's original app state

// Excalidraw's built-in palette, in the same shape as appState.colorPalette.
const EX = {
  transparent: "transparent", black: "#1e1e1e", white: "#ffffff",
  gray: ["#f8f9fa", "#e9ecef", "#ced4da", "#868e96", "#343a40"],
  red: ["#fff5f5", "#ffc9c9", "#ff8787", "#fa5252", "#e03131"],
  pink: ["#fff0f6", "#fcc2d7", "#f783ac", "#e64980", "#c2255c"],
  grape: ["#f8f0fc", "#eebefa", "#da77f2", "#be4bdb", "#9c36b5"],
  violet: ["#f3f0ff", "#d0bfff", "#9775fa", "#7950f2", "#6741d9"],
  blue: ["#e7f5ff", "#a5d8ff", "#4dabf7", "#228be6", "#1971c2"],
  cyan: ["#e3fafc", "#99e9f2", "#3bc9db", "#15aabf", "#0c8599"],
  teal: ["#e6fcf5", "#96f2d7", "#38d9a9", "#12b886", "#099268"],
  green: ["#ebfbee", "#b2f2bb", "#69db7c", "#40c057", "#2f9e44"],
  yellow: ["#fff9db", "#ffec99", "#ffd43b", "#fab005", "#f08c00"],
  orange: ["#fff4e6", "#ffd8a8", "#ffa94d", "#fd7e14", "#e8590c"],
  bronze: ["#f8f1ee", "#eaddd7", "#d2bab0", "#a18072", "#846358"],
};
const EXCALIDRAW_PALETTE = { elementStroke: EX, elementBackground: EX, canvasBackground: { white: "#ffffff" } };

// ---------------------------------------------------------------- settings
let settings = ea.getScriptSettings();
let settingsDirty = false;
const ensure = (key, value, description) => {
  if (!settings[key]) { settings[key] = { value, description }; settingsDirty = true; }
};
ensure("Template path", DEFAULT_TEMPLATE,
  "Excalidraw template whose colorPalette, canvas colour, grid colour and default stroke colour define the Catppuccin scheme.");
ensure("Revert theme", "dark",
  "Excalidraw theme (light or dark) to restore when reverting a drawing that has no remembered original state, e.g. one created from the template.");
ensure("Revert canvas colour", "#ffffff",
  "Canvas colour to restore when reverting a drawing that has no remembered original state.");
if (settingsDirty) await ea.setScriptSettings(settings);
const templatePath = settings["Template path"].value;
const revertTheme = String(settings["Revert theme"].value).toLowerCase() === "light" ? "light" : "dark";
const revertCanvas = settings["Revert canvas colour"].value || "#ffffff";

// ---------------------------------------------------------------- template
const tplFile = app.vault.getAbstractFileByPath(templatePath);
if (!tplFile) {
  new Notice(`Catppuccin Recolor: template not found at "${templatePath}". Set it in the script settings.`, 8000);
  return;
}
const tplText = await app.vault.read(tplFile);
let tplJson = null;
const plain = tplText.match(/```json\n([\s\S]*?)\n```/);
const packed = tplText.match(/```compressed-json\n([\s\S]*?)\n```/);
if (plain) tplJson = plain[1];
else if (packed) tplJson = ea.decompressFromBase64(packed[1]);
if (!tplJson) {
  new Notice("Catppuccin Recolor: could not find a drawing block in the template.", 8000);
  return;
}
const tpl = JSON.parse(tplJson).appState ?? {};
const CTP_PALETTE = tpl.colorPalette;
if (!CTP_PALETTE?.elementStroke || !CTP_PALETTE?.elementBackground) {
  new Notice("Catppuccin Recolor: template has no colorPalette with elementStroke/elementBackground.", 8000);
  return;
}
const CTP_CANVAS = tpl.viewBackgroundColor ?? "#1e1e2e";
const CTP_INK = tpl.currentItemStrokeColor ?? "#cdd6f4";
const EX_INK = "#1e1e1e";

// ---------------------------------------------------------------- colour maths
const isHex = (c) => typeof c === "string" && /^#([0-9a-f]{3}|[0-9a-f]{6}|[0-9a-f]{8})$/i.test(c);
const hexToRgb = (h) => {
  const s = h.replace("#", "");
  const n = s.length === 3 ? s.split("").map((c) => c + c).join("") : s.slice(0, 6);
  const v = parseInt(n, 16);
  return [(v >> 16) & 255, (v >> 8) & 255, v & 255];
};
const lin = (c) => { c /= 255; return c <= 0.04045 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4); };
const oklch = ([r, g, b]) => {
  const lr = lin(r), lg = lin(g), lb = lin(b);
  const l = Math.cbrt(0.4122214708 * lr + 0.5363325363 * lg + 0.0514459929 * lb);
  const m = Math.cbrt(0.2119034982 * lr + 0.6806995451 * lg + 0.1073969566 * lb);
  const s = Math.cbrt(0.0883024619 * lr + 0.2817188376 * lg + 0.6299787005 * lb);
  const L = 0.2104542553 * l + 0.7936177850 * m - 0.0040720468 * s;
  const a = 1.9779984951 * l - 2.4285922050 * m + 0.4505937099 * s;
  const bb = 0.0259040371 * l + 0.7827717662 * m - 0.8086757660 * s;
  return { L, C: Math.hypot(a, bb), H: ((Math.atan2(bb, a) * 180) / Math.PI + 360) % 360 };
};
const hueDist = (a, b) => { const d = Math.abs(a - b) % 360; return d > 180 ? 360 - d : d; };
const lightnessOf = (hex) => oklch(hexToRgb(hex)).L;

// Excalidraw dark-mode canvas filter: invert(93%) then hue-rotate(180deg), in sRGB.
const P = 0.93;
const HR = [[-0.574, 1.430, 0.144], [0.426, 0.430, 0.144], [0.426, 1.430, -0.856]];
const darkFilter = ([r, g, b]) => {
  const v = [r, g, b].map((x) => P + (1 - 2 * P) * (x / 255));
  return HR.map((row) => Math.max(0, Math.min(1, row[0] * v[0] + row[1] * v[1] + row[2] * v[2])) * 255);
};

const shadesOf = (entry) => (Array.isArray(entry) ? entry : [entry]);
const canonical = (entry) => { const s = shadesOf(entry); return s[Math.min(4, s.length - 1)]; };

// ---------------------------------------------------------------- palette analysis
// Describe a palette: neutral ramp (by lightness), accents (by name/hue), name lookup for every hex.
const analyse = (palette, canvasHex) => {
  const names = [...Object.keys(palette.elementStroke), ...Object.keys(palette.elementBackground)];
  const hasNamedNeutrals = names.some((n) => NEUTRAL_NAMES.has(n.toLowerCase()));
  const isNeutral = (name, hex) =>
    hasNamedNeutrals ? NEUTRAL_NAMES.has(name.toLowerCase()) : oklch(hexToRgb(hex)).C < NEUTRAL_CHROMA;
  const neutralRamp = [];
  const accents = {};                        // name → { stroke: string[], fill: string[], H }
  const lookup = new Map();                  // hex → { name, idx, kind }
  for (const kind of ["elementStroke", "elementBackground"]) {
    for (const [name, entry] of Object.entries(palette[kind] ?? {})) {
      const shades = shadesOf(entry);
      shades.forEach((s, idx) => { if (isHex(s) && !lookup.has(s.toLowerCase())) lookup.set(s.toLowerCase(), { name, idx, kind }); });
      if (name === "transparent") continue;
      const hex = canonical(entry);
      if (!isHex(hex)) continue;
      if (isNeutral(name, hex)) {
        for (const s of shades) if (isHex(s)) neutralRamp.push({ hex: s, L: lightnessOf(s) });
      } else if (oklch(hexToRgb(hex)).C >= NEUTRAL_CHROMA) {
        const a = accents[name] ?? (accents[name] = { stroke: null, fill: null, H: oklch(hexToRgb(hex)).H });
        a[kind === "elementStroke" ? "stroke" : "fill"] = shades;
      }
    }
  }
  for (const a of Object.values(accents)) { a.stroke ??= a.fill; a.fill ??= a.stroke; }
  neutralRamp.push({ hex: canvasHex, L: lightnessOf(canvasHex) });
  return { neutralRamp, accents, lookup };
};

// Build a colour mapper from the current drawing state to a target palette.
//   source: { palette, dark, canvas, ink }   — palette describes the *stored* colours
//   target: { palette, canvas, ink }          — stored colours to produce
// "ink" is the palette's default stroke colour; ink maps to ink and the canvas
// colour maps to the canvas colour, whatever the lightness maths would say.
const makeMapper = (source, target) => {
  const src = analyse(source.palette, source.canvas);
  const dst = analyse(target.palette, target.canvas);
  const visible = (hex) => (source.dark ? darkFilter(hexToRgb(hex)) : hexToRgb(hex));
  const visibleCanvasIsLight = oklch(visible(source.canvas)).L > 0.5;
  const targetCanvasIsLight = lightnessOf(target.canvas) > 0.5;
  // Moving between a light and a dark canvas: run visible colours through the
  // dark-mode filter once more (black ink → light ink and back).
  const perceive = (hex) => (visibleCanvasIsLight !== targetCanvasIsLight ? darkFilter(visible(hex)) : visible(hex));
  const canvasL = oklch(perceive(source.canvas)).L;
  const cache = new Map();
  const pickShade = (arr, idx) => arr[Math.min(idx, arr.length - 1)];
  return (color, role) => {
    if (!isHex(color)) return color;
    const key = role + "|" + color.toLowerCase();
    if (cache.has(key)) return cache.get(key);
    const alpha = color.length === 9 ? color.slice(7) : "";
    const base6 = color.slice(0, 7).toLowerCase();
    let out;
    const known = src.lookup.get(base6);
    if (source.ink && target.ink && base6 === source.ink.toLowerCase()) {
      out = target.ink + alpha;                                      // default ink ↔ default ink
    } else if (base6 === source.canvas.toLowerCase()) {
      out = target.canvas + alpha;                                   // canvas-coloured ↔ canvas-coloured
    } else if (dst.lookup.has(base6)) {
      out = color;                                                   // already a target colour
    } else if (known && dst.accents[known.name]) {
      const a = dst.accents[known.name];                             // same-named accent, same shade
      out = pickShade(role === "fill" ? a.fill : a.stroke, known.idx) + alpha;
    } else {
      const { L, C, H } = oklch(perceive(base6));
      const neutral = C < NEUTRAL_CHROMA || (known && NEUTRAL_NAMES.has(known.name.toLowerCase()));
      const accentList = Object.entries(dst.accents);
      if (neutral || accentList.length === 0) {
        let best = dst.neutralRamp[0];
        for (const n of dst.neutralRamp) if (Math.abs(n.L - L) < Math.abs(best.L - L)) best = n;
        out = best.hex + alpha;
      } else {
        let best = null, bestScore = Infinity;
        for (const [name, a] of accentList) {
          const score = hueDist(H, a.H) + (SECONDARY_ACCENTS.has(name) ? SECONDARY_PENALTY : 0);
          if (score < bestScore) { bestScore = score; best = a; }
        }
        if (role === "fill") out = (Math.abs(L - canvasL) < PASTEL_DELTA_L ? pickShade(best.fill, 1) : pickShade(best.fill, 4)) + alpha;
        else out = pickShade(best.stroke, 4) + alpha;
      }
    }
    cache.set(key, out);
    return out;
  };
};

// ---------------------------------------------------------------- current state
const api = ea.getExcalidrawAPI();
const st = api.getAppState();
const allElements = ea.getViewElements().filter((el) => !el.isDeleted);
if (allElements.length === 0) {
  new Notice("Catppuccin Recolor: the drawing is empty.", 4000);
  return;
}
const docEl = allElements.find((el) => el.customData?.[KEY_DOC]);
const canvasNow = st.viewBackgroundColor && st.viewBackgroundColor !== "transparent" ? st.viewBackgroundColor : "#ffffff";
const inCatppuccin =
  !!docEl ||
  allElements.some((el) => el.customData?.[KEY_EL]) ||
  (st.theme === "light" && canvasNow.toLowerCase() === CTP_CANVAS.toLowerCase());

const NO_COLOR_TYPES = new Set(["image"]);
const stripKey = (customData, key) => {
  if (!customData || !(key in customData)) return customData;
  const rest = { ...customData };
  delete rest[key];
  return Object.keys(rest).length ? rest : undefined;
};

let changed = 0, restored = 0, mapped = 0;
let appStatePatch;

if (!inCatppuccin) {
  // ============================================================ convert
  let elements = allElements;
  const selected = ea.getViewSelectedElements().filter((el) => !el.isDeleted);
  if (selected.length > 0) {
    const choice = await utils.suggester(
      [`Recolour selection only (${selected.length} elements)`, `Recolour whole drawing (${allElements.length} elements)`, "Cancel"],
      ["selection", "all", "cancel"],
      "Catppuccin Recolor",
    );
    if (!choice || choice === "cancel") return;
    if (choice === "selection") elements = selected;
  }
  const mapColor = makeMapper(
    { palette: st.colorPalette ?? EXCALIDRAW_PALETTE, dark: st.theme === "dark", canvas: canvasNow, ink: st.colorPalette ? null : EX_INK },
    { palette: CTP_PALETTE, canvas: CTP_CANVAS, ink: CTP_INK },
  );
  const snapshot = {
    theme: st.theme,
    viewBackgroundColor: st.viewBackgroundColor,
    colorPalette: st.colorPalette ?? null,
    colorTopPicks: st.colorTopPicks ?? null,
    currentItemStrokeColor: st.currentItemStrokeColor,
    currentItemBackgroundColor: st.currentItemBackgroundColor,
    gridColor: st.gridColor ?? null,
  };
  const edits = new Map();                   // id → { stroke, fill }
  for (const el of elements) {
    if (NO_COLOR_TYPES.has(el.type)) continue;
    const stroke = mapColor(el.strokeColor, "stroke");
    const fill = mapColor(el.backgroundColor, "fill");
    if (stroke !== el.strokeColor || fill !== el.backgroundColor) edits.set(el.id, { stroke, fill });
  }
  const holder = allElements[0];             // remembers the drawing-level original state
  const toCopy = allElements.filter((el) => edits.has(el.id) || el.id === holder.id);
  ea.copyViewElementsToEAforEditing(toCopy);
  for (const el of toCopy) {
    const e = ea.getElement(el.id);
    const p = edits.get(el.id);
    let cd = e.customData ? { ...e.customData } : {};
    if (p) {
      cd[KEY_EL] = { s: el.strokeColor, b: el.backgroundColor };
      e.strokeColor = p.stroke;
      e.backgroundColor = p.fill;
      changed++;
    }
    if (el.id === holder.id) cd[KEY_DOC] = snapshot;
    e.customData = cd;
  }
  await ea.addElementsToView(false, true, false);
  appStatePatch = {
    theme: "light",
    viewBackgroundColor: CTP_CANVAS,
    colorPalette: CTP_PALETTE,
    currentItemStrokeColor: CTP_INK,
    currentItemBackgroundColor: tpl.currentItemBackgroundColor ?? "transparent",
  };
  if (tpl.gridColor) appStatePatch.gridColor = tpl.gridColor;
  if (tpl.colorTopPicks) appStatePatch.colorTopPicks = tpl.colorTopPicks;
  mapped = changed;
} else {
  // ============================================================ revert
  const snapshot = docEl?.customData?.[KEY_DOC] ?? null;
  const targetTheme = snapshot?.theme ?? revertTheme;
  const targetCanvas = snapshot?.viewBackgroundColor && snapshot.viewBackgroundColor !== "transparent"
    ? snapshot.viewBackgroundColor : revertCanvas;
  const targetPalette = snapshot?.colorPalette ?? EXCALIDRAW_PALETTE;
  const mapColor = makeMapper(
    { palette: CTP_PALETTE, dark: st.theme === "dark", canvas: canvasNow, ink: CTP_INK },
    { palette: targetPalette, canvas: targetCanvas, ink: snapshot?.colorPalette ? null : EX_INK },
  );
  const toCopy = [];
  const plan = new Map();
  for (const el of allElements) {
    const orig = el.customData?.[KEY_EL];
    let stroke = el.strokeColor, fill = el.backgroundColor;
    if (orig) {
      stroke = orig.s; fill = orig.b; restored++;
    } else if (!NO_COLOR_TYPES.has(el.type)) {
      stroke = mapColor(el.strokeColor, "stroke");
      fill = mapColor(el.backgroundColor, "fill");
      if (stroke !== el.strokeColor || fill !== el.backgroundColor) mapped++;
    }
    const touch = orig || el.customData?.[KEY_DOC] || stroke !== el.strokeColor || fill !== el.backgroundColor;
    if (touch) { toCopy.push(el); plan.set(el.id, { stroke, fill }); }
  }
  if (toCopy.length > 0) {
    ea.copyViewElementsToEAforEditing(toCopy);
    for (const el of toCopy) {
      const e = ea.getElement(el.id);
      const p = plan.get(el.id);
      e.strokeColor = p.stroke;
      e.backgroundColor = p.fill;
      e.customData = stripKey(stripKey(e.customData, KEY_EL), KEY_DOC);
      changed++;
    }
    await ea.addElementsToView(false, true, false);
  }
  appStatePatch = {
    theme: targetTheme,
    viewBackgroundColor: targetCanvas,
    colorPalette: snapshot?.colorPalette ?? null,
    colorTopPicks: snapshot?.colorTopPicks ?? { elementStroke: null, elementBackground: null, bucketFill: null },
    currentItemStrokeColor: snapshot?.currentItemStrokeColor ?? EX_INK,
    currentItemBackgroundColor: snapshot?.currentItemBackgroundColor ?? "transparent",
  };
  if (snapshot?.gridColor) appStatePatch.gridColor = snapshot.gridColor;
}

ea.viewUpdateScene({ appState: appStatePatch });

// ---------------------------------------------------------------- equations and plots
// The canvas colour is already current here (updateScene flushes synchronously), so
// the sync script sees the new background. It re-renders only the equations and
// plots drawn for the other theme, and hands back the counts.
const SYNC_SCRIPT = "Excalidraw/Scripts/ExcaliMath Sync Colours.md";
let synced = null;
try {
  const syncFile = app.vault.getAbstractFileByPath(SYNC_SCRIPT);
  if (syncFile) {
    ea.clear();
    synced = await ea.plugin.scriptEngine.executeScriptFile(
      ea.targetView, syncFile, "ExcaliMath Sync Colours", "catppuccin-recolor");
  }
} catch (err) {
  console.error("Catppuccin Recolor: could not re-render the equations and plots", err);
}
const equationNote = [
  synced?.changed ? `${synced.changed} equation(s) re-tinted` : "",
  synced?.plots ? `${synced.plots} plot(s) re-drawn` : "",
].filter(Boolean).map((s) => ` ${s}.`).join("");

new Notice(
  (inCatppuccin
    ? `Catppuccin Recolor: reverted (${restored} restored exactly, ${mapped} mapped back to Excalidraw colours) → ${appStatePatch.theme} mode.`
    : `Catppuccin Recolor: ${changed} of ${allElements.length} elements recoloured → Catppuccin mode.`) + equationNote,
  6000,
);
