/*
Excalidraw startup script. The plugin runs it once when it loads (Excalidraw
settings → "Startup script"), and hooks set on `ea` here last for the plugin's
lifetime. It lives outside Excalidraw/Scripts so it does not show up as a
command.

ExcaliMath: whenever a drawing opens, re-render any LaTeX equation or ExcaliMath
plot drawn for the other theme (dark maths on Catppuccin Mocha, light maths on
white) with "ExcaliMath Sync Colours".
```js*/

const SYNC_SCRIPT = "Excalidraw/Scripts/ExcaliMath Sync Colours.md";
const SYNC_NAME = "ExcaliMath Sync Colours";
const READY_POLL_MS = 200;
const READY_TRIES = 50;                 // about ten seconds

const sleep = (ms) => new Promise((resolve) => window.setTimeout(resolve, ms));

// The hook fires once the file is parsed, which for a freshly opened view can be
// before React has mounted the canvas — wait for it rather than miss the drawing.
async function syncWhenReady(view) {
  for (let i = 0; i < READY_TRIES && !(view.excalidrawAPI && view.isLoaded); i++) {
    if (view.semaphores?.viewunload) return;
    await sleep(READY_POLL_MS);
  }
  if (!view.excalidrawAPI || !view.isLoaded || view.semaphores?.viewunload) return;

  // Most drawings have no maths images at all; leave those alone without running anything.
  const hasMaths = view.excalidrawAPI.getSceneElements().some((el) =>
    el.type === "image" && !el.isDeleted &&
    (view.excalidrawData?.hasEquation?.(el.fileId) || typeof el.customData?.latex === "string" ||
      el.customData?.excalimath_type === "graph"));
  if (!hasMaths) return;

  const file = app.vault.getAbstractFileByPath(SYNC_SCRIPT);
  if (!file) return;
  const result = await ea.plugin.scriptEngine.executeScriptFile(view, file, SYNC_NAME, "drawing-onload");
  const did = [
    result?.changed ? `re-tinted ${result.changed} equation(s)` : "",
    result?.plots ? `re-drew ${result.plots} plot(s)` : "",
  ].filter(Boolean).join(" and ");
  if (did) new Notice(`ExcaliMath: ${did} to suit this ${result.dark ? "dark" : "light"} canvas.`, 4000);
}

ea.onFileOpenHook = async ({ view }) => {
  // The EA handed to this hook is destroyed as soon as it returns, and opening a
  // drawing must not wait on a re-render, so the sync runs on its own afterwards with
  // the script engine's EA.
  if (!view) return;
  syncWhenReady(view).catch((err) => console.error("ExcaliMath: equation colour sync on open failed", err));
};
