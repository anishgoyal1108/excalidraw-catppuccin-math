/*
ExcaliMath — Pin all scripts.

Pins every script in the scripts folder to the Obsidian Tools panel, so each one
gets its icon button on the canvas. Run it again after adding new scripts.

ExcaliMath tools are ordered first so they sit together beside the pens; this
script excludes itself, being a maintenance action rather than a canvas tool.

Pins are stored as vault paths in the plugin's settings, and this goes through
loadSettings/saveSettings — the same path the pin button uses — so it will not be
clobbered by whatever Obsidian is holding in memory.
```js*/

const plugin = ea.plugin;
const app = plugin.app;

const SELF_NAME = "ExcaliMath Pin All Scripts";
const folder = (plugin.settings.scriptFolderPath || "Excalidraw/Scripts").replace(/\/+$/, "");

// Every .md under the scripts folder is a script; its .svg sibling is the icon.
const scripts = app.vault.getFiles()
  .filter((f) => f.extension === "md" && f.path.startsWith(`${folder}/`))
  .map((f) => f.path)
  .sort();

if (!scripts.length) {
  new Notice(`No scripts found under ${folder}.`, 6000);
  return;
}

// Re-read from disk first: the plugin's own pin action does the same, and it keeps
// this from writing back a stale copy of everything else in the settings.
await plugin.loadSettings();

const before = (plugin.settings.pinnedScripts ?? []).length;

// This script is a maintenance action, not something to reach for on the canvas.
const isSelf = (path) => path.endsWith(`/${SELF_NAME}.md`);
const isExcaliMath = (path) => (path.split("/").pop() || "").startsWith("ExcaliMath ");

const wanted = scripts.filter((path) => !isSelf(path));

// The toolbar draws pens first, then pinned scripts in array order — so whatever
// comes first here sits directly beside the pens. Keep the ExcaliMath tools
// together at the front and let everything else follow.
const ordered = [
  ...wanted.filter(isExcaliMath).sort(),
  ...wanted.filter((path) => !isExcaliMath(path)).sort(),
];

const missingIcons = ordered
  .filter((path) => !app.vault.getAbstractFileByPath(path.replace(/\.md$/, ".svg")))
  .map((path) => path.split("/").pop());

const removed = (plugin.settings.pinnedScripts ?? []).filter((p) => !ordered.includes(p)).length;
plugin.settings.pinnedScripts = ordered;

await plugin.saveSettings();

// Repaint the tool panel in every open drawing so the buttons appear immediately.
try {
  for (const leaf of app.workspace.getLeavesOfType("excalidraw")) {
    leaf.view?.updatePinnedCustomPens?.();
  }
  plugin.scriptEngine?.updateToolPannels?.();
} catch (err) {
  console.error("ExcaliMath: could not refresh the tool panel", err);
}

let msg = `Pinned ${plugin.settings.pinnedScripts.length} script(s), ExcaliMath first (was ${before})`;
if (removed > 0) msg += `, ${removed} unpinned`;
if (missingIcons.length) msg += `. No icon for: ${missingIcons.join(", ")}`;
new Notice(msg + ".", 8000);
