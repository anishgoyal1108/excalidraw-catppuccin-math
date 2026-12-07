/*
ExcaliMath — AI Settings.

One place to configure which model the ExcaliMath scripts talk to. Everything is
stored in Excalidraw/Scripts/lib/excalimath-ai.json, which the Graph panel and the
Math Pen converters both read, so changing the default here changes it everywhere.

"Refresh from bridge" asks claude-bridge what it can actually serve
(GET /v1/models and GET /codex/v1/models) rather than trusting a hardcoded list.

```js*/

const SCRIPT_NAME = "ExcaliMath AI Settings";
const AI_SETTINGS_PATH = "Excalidraw/Scripts/lib/excalimath-ai.json";

const app = ea.plugin.app;

const DEFAULTS = {
  bridgeUrl: "http://127.0.0.1:8765",
  defaultModel: "claude-sonnet-5",
  models: [
    { id: "claude-sonnet-5", label: "Claude Sonnet 5", provider: "claude" },
    { id: "claude-opus-5", label: "Claude Opus 5", provider: "claude" },
    { id: "claude-haiku-4-5-20251001", label: "Claude Haiku 4.5", provider: "claude" },
    { id: "gpt-5-codex", label: "GPT-5 Codex", provider: "codex" },
  ],
};

async function loadSettings() {
  try {
    if (await app.vault.adapter.exists(AI_SETTINGS_PATH)) {
      return { ...DEFAULTS, ...JSON.parse(await app.vault.adapter.read(AI_SETTINGS_PATH)) };
    }
  } catch (err) {
    console.error("ExcaliMath: could not read AI settings", err);
  }
  return { ...DEFAULTS };
}

async function saveSettings(settings) {
  await app.vault.adapter.write(AI_SETTINGS_PATH, JSON.stringify(settings, null, 2));
}

// ── Sidepanel placement (shared with the other ExcaliMath panels) ──

const SIDEPANEL_TYPE = "excalidraw-sidepanel";

function containerOf(leaf) {
  try { return leaf?.getContainer?.() ?? null; } catch { return null; }
}

function drawingLeaf() {
  const ws = app.workspace;
  const leaves = ws.getLeavesOfType("excalidraw");
  if (!leaves.length) return null;
  const lastId = ea.plugin.lastActiveExcalidrawLeafID;
  const last = lastId ? leaves.find((l) => l.id === lastId) : null;
  return last ?? leaves.find((l) => l === ws.activeLeaf) ?? leaves[0];
}

async function ensureSidepanelNearDrawing() {
  try {
    const ws = app.workspace;
    const drawing = drawingLeaf();
    if (!drawing) return;
    const target = containerOf(drawing);
    if (!target) return;
    const panels = ws.getLeavesOfType(SIDEPANEL_TYPE);
    if (panels.some((p) => containerOf(p) === target)) return;
    for (const p of panels) p.detach();
    if (target === ws.rootSplit) return;
    const leaf = ws.createLeafBySplit(drawing);
    await leaf.setViewState({ type: SIDEPANEL_TYPE, active: true });
  } catch (err) {
    console.error("ExcaliMath: could not place the sidepanel", err);
  }
}

await ensureSidepanelNearDrawing();

const existing = ea.checkForActiveSidepanelTabForScript
  ? ea.checkForActiveSidepanelTabForScript()
  : null;
if (existing) { ea.toggleSidepanelView?.(); return; }

const tab = await ea.createSidepanelTab(SCRIPT_NAME, true, true);
if (!tab) { new Notice("ExcaliMath: could not open the sidepanel tab."); return; }

const root = tab.contentEl;
const style = document.createElement("style");
style.textContent = `
  .exa-wrap { padding: 8px; display: flex; flex-direction: column; gap: 8px; }
  .exa-label { font-size: 11px; text-transform: uppercase; opacity: 0.7; letter-spacing: 0.05em; }
  .exa-row { display: flex; gap: 6px; align-items: center; }
  .exa-row input[type=text] { flex: 1 1 auto; }
  .exa-model { display: flex; gap: 6px; align-items: center; font-size: 12px; }
  .exa-model input[type=text] { flex: 1 1 auto; }
  .exa-status { font-size: 12px; opacity: 0.8; min-height: 1.2em; }
  .exa-hint { font-size: 11px; opacity: 0.6; line-height: 1.4; }
`;
root.appendChild(style);

const wrap = document.createElement("div");
wrap.className = "exa-wrap";
root.appendChild(wrap);

function el(tag, cls, parent, text) {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text !== undefined) node.textContent = text;
  (parent ?? wrap).appendChild(node);
  return node;
}

let settings = await loadSettings();

el("div", "exa-label", wrap, "Bridge URL");
const bridgeInput = el("input", null, wrap);
bridgeInput.type = "text";
bridgeInput.value = settings.bridgeUrl;
bridgeInput.addEventListener("change", () => { settings.bridgeUrl = bridgeInput.value.trim(); });

el("div", "exa-label", wrap, "Default model");
const defaultSelect = el("select", null, wrap);

el("div", "exa-label", wrap, "Models");
const modelHost = el("div", null, wrap);

const refreshRow = el("div", "exa-row", wrap);
const refreshBtn = el("button", null, refreshRow, "Refresh from bridge");
const addBtn = el("button", null, refreshRow, "+ Add model");

const saveBtn = el("button", null, wrap, "Save");
const status = el("div", "exa-status", wrap);
el("div", "exa-hint", wrap,
  "A model id containing 'agent' lets the bridge use tools, skills and MCP — slower, " +
  "but it can read your vault. Codex ids are routed to /codex/v1 automatically.");

function renderDefaultSelect() {
  while (defaultSelect.firstChild) defaultSelect.removeChild(defaultSelect.firstChild);
  for (const m of settings.models) {
    const option = el("option", null, defaultSelect, m.label || m.id);
    option.value = m.id;
  }
  defaultSelect.value = settings.defaultModel;
  // A default naming a model that has since been removed would silently fall back
  // to the first entry, so make that visible rather than pretending it is set.
  if (defaultSelect.value !== settings.defaultModel) {
    status.textContent = `"${settings.defaultModel}" is not in the model list.`;
  }
}

function renderModels() {
  while (modelHost.firstChild) modelHost.removeChild(modelHost.firstChild);
  settings.models.forEach((model, idx) => {
    const row = el("div", "exa-model", modelHost);

    const id = el("input", null, row);
    id.type = "text";
    id.value = model.id;
    id.title = "Model id sent to the bridge";
    id.addEventListener("change", () => { model.id = id.value.trim(); renderDefaultSelect(); });

    const provider = el("select", null, row);
    for (const p of ["claude", "codex", "openai"]) {
      const option = el("option", null, provider, p);
      option.value = p;
    }
    provider.value = model.provider || "claude";
    provider.title = "Which bridge endpoint to use";
    provider.addEventListener("change", () => { model.provider = provider.value; });

    const del = el("button", null, row, "×");
    del.title = "Remove";
    del.addEventListener("click", () => { settings.models.splice(idx, 1); renderModels(); renderDefaultSelect(); });
  });
}

defaultSelect.addEventListener("change", () => { settings.defaultModel = defaultSelect.value; });

addBtn.addEventListener("click", () => {
  settings.models.push({ id: "new-model", label: "", provider: "claude" });
  renderModels(); renderDefaultSelect();
});

refreshBtn.addEventListener("click", async () => {
  status.textContent = "Asking the bridge…";
  try {
    // The Claude Canvas plugin's URL is per device (desktop vs iPad); this file is shared.
    const cc = ea.plugin.app.plugins.plugins["claude-bridge"];
    const base = String(cc?.settings?.bridgeUrl || settings.bridgeUrl).replace(/\/+$/, "");
    const tokenRes = await fetch(`${base}/token`);
    if (!tokenRes.ok) throw new Error(`token handshake failed (${tokenRes.status})`);
    const token = (await tokenRes.json()).token;
    const headers = { Authorization: `Bearer ${token}`, "x-api-key": token };

    const discovered = [];
    for (const [path, provider] of [["/v1/models", "claude"], ["/codex/v1/models", "codex"]]) {
      try {
        const res = await fetch(base + path, { headers });
        if (!res.ok) continue;
        for (const entry of (await res.json()).data || []) {
          discovered.push({ id: entry.id, label: entry.id, provider });
        }
      } catch { /* one endpoint being down should not lose the other */ }
    }
    if (!discovered.length) throw new Error("the bridge listed no models");

    // Keep any hand-added entry the bridge does not know about — it may be a
    // provider reached through the openai-compatible shim.
    const known = new Set(discovered.map((m) => m.id));
    const kept = settings.models.filter((m) => !known.has(m.id) && m.provider === "openai");
    settings.models = [...discovered, ...kept];
    renderModels(); renderDefaultSelect();
    status.textContent = `Found ${discovered.length} model(s). Press Save to keep them.`;
  } catch (err) {
    status.textContent = `Could not reach the bridge: ${err?.message ?? err}`;
  }
});

saveBtn.addEventListener("click", async () => {
  try {
    settings.bridgeUrl = bridgeInput.value.trim() || DEFAULTS.bridgeUrl;
    await saveSettings(settings);
    status.textContent = `Saved. Default model: ${settings.defaultModel}.`;
  } catch (err) {
    status.textContent = `Save failed: ${err?.message ?? err}`;
  }
});

renderModels();
renderDefaultSelect();
status.textContent = `Default model: ${settings.defaultModel}.`;
