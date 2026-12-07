# Setup

I wanted the maths on my drawings to follow the page colours, instead of keeping black equations on a dark canvas. These Obsidian Excalidraw scripts add equations, graphs, shapes and handwriting conversion, plus a Catppuccin recolour toggle. The startup hook retints equations and graphs when a drawing opens in the other theme.

The maths tools are adapted from [ExcaliMath](https://github.com/tamerUAE/excalimath), under its MIT licence. `LICENSE-excalimath` preserves that licence; `LICENSE` covers the additions. This is an Obsidian script kit, not a build of the original web application.

You need Obsidian, its Excalidraw plugin, and Excalidraw Extras with MathJax to SVG enabled. Copy the `Excalidraw` directory into your vault, keeping the script paths. Copy `templates` to your Excalidraw template folder and the stylesheet in `snippets` to `.obsidian/snippets`, then enable it. Set Excalidraw's startup script to `Excalidraw/ExcalidrawStartup.md`. The scripts appear in Excalidraw's script controls; Pin All Scripts can put them on the toolbar.

Graph needs Plotly 3.5.0. Download the full browser bundle from `https://cdn.plot.ly/plotly-3.5.0.min.js` and save it as `Excalidraw/Scripts/lib/plotly.js`. The large bundle is deliberately left out of this repository; retain its MIT notice when installing it.

Copy the two `.example.json` files in `Scripts/lib` to the same names without `.example`. They contain loopback defaults and no saved credentials. Math Pen settings let you choose local Pix2Text, SimpleTex, or a bridge model; AI Settings controls the bridge address and model list. The sample model choices are replaceable examples.

For local handwriting OCR, run `ocr/server.py` in an environment with Pillow, Transformers, Optimum's ONNX Runtime support and the model dependencies. It loads `breezedeus/pix2text-mfr-1.5` once and listens on `127.0.0.1:8503`. `PIX2TEXT_MODEL`, `PIX2TEXT_HOST` and `PIX2TEXT_PORT` override those defaults. The first start downloads model weights. SimpleTex needs your own access credential, entered locally through Math Pen settings. Bridge-based assistance needs a separately configured claude-bridge.

`recolor.py` exposes `Catppuccin(Path("palette.json")).recolor(scene)` for export pipelines working with decoded Excalidraw JSON. It returns the recoloured scene and a count; it preserves image elements. The bundled templates contain no text or embedded files and are stored as plain JSON so they can be inspected.


The shape browser reads the six included packs from `Excalidraw/Libraries`. Add your own `.excalidrawlib` files there.

Run **ExcaliMath Canvas Tools** from the script controls for shortcuts to the installed math panels. Live Check and Good Question require the optional Claude Canvas Obsidian plugin from claude-bridge. Opening the toolbox makes no AI requests. Clicking a review button sends context to the configured bridge.
