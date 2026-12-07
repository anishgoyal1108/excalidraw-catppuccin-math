/*
ExcaliMath — Sync Colours.

Keeps rendered maths legible on the drawing's canvas. Equations and plots are
images with their colours baked in, so flipping a drawing to Catppuccin Mocha (or
back) leaves dark maths on a dark canvas.

- Equations are re-rendered in the tint set in the ExcaliMath Math Pen panel: the
  Mocha tint on a dark canvas, the default tint on a light one. Only black, white
  and grey equations change; a coloured one is left as you made it.
- Plots are re-drawn by ExcaliMath Graph with axes, labels and curves for the
  canvas: Catppuccin Mocha colours on a dark canvas, the light palette otherwise.

Each element keeps its position, size, group, frame and links.

Runs from the command palette, after Catppuccin Recolor flips a drawing, and from
Excalidraw/ExcalidrawStartup.md whenever a drawing opens.
```js*/

const SETTINGS_PATH = "Excalidraw/Scripts/lib/mathpen-settings.json";
const GRAPH_SCRIPT = "Excalidraw/Scripts/ExcaliMath Graph.md";
const TINT_MOCHA_FALLBACK = "#cdd6f4";  // Catppuccin Mocha "Text"
// OKLCh chroma below this reads as black, white or grey. Mocha's text ramp is
// slightly blue (#cdd6f4 is 0.043), while every accent sits at 0.11 or more.
const NEUTRAL_CHROMA = 0.06;
// Names whose colour MathJax and CSS agree on. Any other name — or a colour model
// such as \color[HTML]{…} — counts as a deliberate choice and is left alone.
const NAMED = { black: "#000000", white: "#ffffff" };

const app = ea.plugin.app;
const view = ea.targetView;
// Only a run from the command palette talks. Catppuccin Recolor and the open hook
// get the counts back as the return value and report them their own way.
const trigger = utils?.executionSource ?? "manual";
const verbose = trigger === "manual";
const onOpen = trigger === "drawing-onload";

async function loadTints() {
  let saved = {};
  try {
    if (await app.vault.adapter.exists(SETTINGS_PATH)) {
      saved = JSON.parse(await app.vault.adapter.read(SETTINGS_PATH));
    }
  } catch (err) {
    console.error("ExcaliMath: could not read math pen settings", err);
  }
  // The converters' defaults and their activeTint() pairing: no light tint means
  // MathJax's own black, and a dark canvas never falls back to that.
  const s = { tint: null, tintMocha: TINT_MOCHA_FALLBACK, ...saved };
  return { tint: s.tint || null, tintMocha: s.tintMocha || s.tint || TINT_MOCHA_FALLBACK };
}

// ══ Theme detection ══
// Same test as the converters: the Catppuccin Mocha template sets a custom
// viewBackgroundColor rather than Excalidraw's dark flag, so read the colour itself.
// Excalidraw's dark theme inverts the canvas and SVG images alike, so judging the
// stored colours stays right there too.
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
  } catch { return false; }
}

// OKLab lightness and chroma — perceptual, so "grey" and "dark" mean what they look like.
function oklab(hex) {
  const lin = (c) => (c <= 0.04045 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4));
  const [r, g, b] = [1, 3, 5].map((i) => lin(parseInt(hex.slice(i, i + 2), 16) / 255));
  const l = Math.cbrt(0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b);
  const m = Math.cbrt(0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b);
  const s = Math.cbrt(0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b);
  const L = 0.2104542553 * l + 0.7936177850 * m - 0.0040720468 * s;
  const A = 1.9779984951 * l - 2.4285922050 * m + 0.4505937099 * s;
  const B = 0.0259040371 * l + 0.7827717662 * m - 0.8086757660 * s;
  return { L, C: Math.hypot(A, B) };
}

// ══ Equations ══

// The LaTeX an image actually renders. The drawing's equation table is what the
// plugin renders from; customData.latex only travels with the element as a copy.
function sourceOf(el) {
  if (el.type !== "image" || el.isDeleted || !el.fileId) return null;
  // A picture, PDF page or embedded drawing is not an equation.
  if (view.excalidrawData.getFile?.(el.fileId)) return null;
  const fromTable = view.excalidrawData.getEquation?.(el.fileId)?.latex;
  if (typeof fromTable === "string" && fromTable.trim()) return fromTable;
  const fromElement = el.customData?.latex;
  return typeof fromElement === "string" && fromElement.trim() ? fromElement : null;
}

// A colour for the whole equation is a \color{…} right at the start; one further in
// colours only part of it and is never touched.
const LEADING_COLOUR = /^\s*\\color\s*(\[[^\]]*\])?\s*\{([^{}]*)\}\s*/;

/**
 * The re-tinted source for one equation, or null to leave it as it is.
 *
 * Only neutral colours move, and only when they would disappear: dark ones on a dark
 * canvas, light ones on a light canvas. No colour at all renders as MathJax's black.
 */
function retinted(latex, dark, tints) {
  const lead = LEADING_COLOUR.exec(latex);
  if (lead?.[1]) return null;                              // \color[model]{…}: deliberate
  const body = lead ? latex.slice(lead[0].length) : latex.replace(/^\s+/, "");
  const named = lead ? lead[2].trim().toLowerCase() : "black";
  const hex = NAMED[named] ?? normalizeHex(named);
  if (!/^#[0-9a-f]{6}$/.test(hex)) return null;            // another name: deliberate

  const { L, C } = oklab(hex);
  if (C >= NEUTRAL_CHROMA) return null;                    // a real colour: leave it
  if (dark ? L >= 0.6 : L <= 0.6) return null;             // already legible here

  const tint = dark ? tints.tintMocha : tints.tint;
  const next = tint ? `\\color{${tint}} ${body}` : body;
  return next === latex ? null : next;
}

async function syncEquations(result, tints) {
  // One render per distinct new source; every element showing it takes the new image.
  const plans = new Map();                                 // new source → elements
  for (const el of ea.getViewElements()) {
    const latex = sourceOf(el);
    if (!latex) continue;
    result.equations++;
    const next = retinted(latex, result.dark, tints);
    if (!next) continue;
    if (!plans.has(next)) plans.set(next, []);
    plans.get(next).push(el);
  }
  if (!plans.size) return;

  // Opening a drawing must never raise the Excalidraw Extras activation prompt, so the
  // open hook checks MathJax is live first and quietly does nothing when it is not.
  if (onOpen && !app.plugins.plugins["excalidraw-extras"]?.api?.features?.isActive?.("mathjax")) {
    result.failed += [...plans.values()].reduce((n, els) => n + els.length, 0);
    return;
  }

  const rendered = new Map();                              // new source → image
  for (const [latex, els] of plans) {
    let image = null;
    try { image = await ea.tex2dataURL(latex, 4); }
    catch (err) { console.error("ExcaliMath: could not re-render\n" + latex, err); }
    if (image?.fileId && image.dataURL) rendered.set(latex, image);
    else result.failed += els.length;
  }
  if (!rendered.size) return;

  ea.clear();
  ea.copyViewElementsToEAforEditing([...rendered.keys()].flatMap((latex) => plans.get(latex)));
  for (const [latex, image] of rendered) {
    // Registered the way addLaTex registers a new equation, so the drawing's equation
    // table, its saved "## Embedded Files" and the LaTeX editors all see the new source.
    ea.imagesDict[image.fileId] = {
      mimeType: image.mimeType,
      id: image.fileId,
      dataURL: image.dataURL,
      created: image.created,
      file: null,
      hasSVGwithBitmap: false,
      latex,
    };
    for (const el of plans.get(latex)) {
      const copy = ea.getElement(el.id);
      if (!copy) continue;
      // Same element — id, position, size, groups, frame, links — showing a new picture.
      // A colour change moves no glyph, so the element keeps its size as well.
      copy.fileId = image.fileId;
      ea.addAppendUpdateCustomData(el.id, { latex });
      result.changed++;
    }
  }
  await ea.addElementsToView(false, false, false);
  ea.clear();
  // A save inside addElementsToView runs before Excalidraw reports the change, finds
  // the drawing clean and writes nothing, leaving it to autosave a minute later. Mark
  // it changed and save now, so closing the drawing (or the iPad suspending Obsidian)
  // cannot lose the re-tint. The superseded equations drop out of the file on this
  // save; undo can still bring them back, because the plugin keeps every equation
  // it has seen.
  view.setDirty?.();
  await view.save?.(false);
}

// ══ Plots ══

// ExcaliMath Graph owns Plotly and the plot format, so it re-draws them itself, run
// without its panel — and only when this drawing has plots at all, since loading
// Plotly is not free.
async function syncPlots(result) {
  const hasPlots = ea.getViewElements()
    .some((e) => e.type === "image" && !e.isDeleted && e.customData?.excalimath_type === "graph");
  if (!hasPlots) return;
  const file = app.vault.getAbstractFileByPath(GRAPH_SCRIPT);
  if (!file) return;
  try {
    const plots = await ea.plugin.scriptEngine.executeScriptFile(view, file, "ExcaliMath Graph", "excalimath-sync");
    result.graphs = plots?.graphs ?? 0;
    result.plots = plots?.changed ?? 0;
    result.failed += plots?.failed ?? 0;
  } catch (err) {
    console.error("ExcaliMath: could not re-theme the plots", err);
  }
}

// ══ Run ══

// `changed` counts equations, `plots` re-drawn plots.
const result = { changed: 0, plots: 0, failed: 0, equations: 0, graphs: 0, dark: false };

if (!view?.excalidrawData || !ea.getExcalidrawAPI()) {
  if (verbose) new Notice("Open an Excalidraw drawing first.", 4000);
  return result;
}

result.dark = isDarkCanvas();
await syncEquations(result, await loadTints());
await syncPlots(result);

if (verbose) {
  const canvas = result.dark ? "dark" : "light";
  const did = [
    result.changed ? `re-tinted ${result.changed} equation(s)` : "",
    result.plots ? `re-drew ${result.plots} plot(s)` : "",
  ].filter(Boolean).join(" and ");
  const message = did
    ? `ExcaliMath: ${did} for this ${canvas} canvas`
    : result.equations || result.graphs
      ? `ExcaliMath: every equation and plot already suits this ${canvas} canvas`
      : "ExcaliMath: this drawing has no equations or plots";
  new Notice(message +
    (result.failed ? ` — ${result.failed} could not be re-rendered; see the developer console` : "") + ".",
    result.failed ? 8000 : 4000);
}
return result;
