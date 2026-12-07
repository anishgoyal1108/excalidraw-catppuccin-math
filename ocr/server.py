"""Minimal HTTP shim around breezedeus/pix2text-mfr-1.5.

Speaks the contract the ExcaliMath scripts expect:

    POST /predict   multipart, field "file"  ->  {"latex": "...", "score": null}
    GET  /health                             ->  {"ok": true, "model": "..."}

Run:
    ~/.venvs/pix2text/bin/python ~/.local/share/pix2text-server/server.py

The model is loaded once at startup — the first request would otherwise pay the
whole download-and-initialise cost and look like a hang.
"""

import io
import json
import os
import socket
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

# transformers/optimum/PIL cost seconds to import. They are loaded inside
# load_model() so the listening socket exists almost immediately after start.

MODEL_ID = os.environ.get("PIX2TEXT_MODEL", "breezedeus/pix2text-mfr-1.5")
HOST = os.environ.get("PIX2TEXT_HOST", "127.0.0.1")
PORT = int(os.environ.get("PIX2TEXT_PORT", "8503"))

processor = None
model = None


def load_model() -> None:
    """Load the weights. Called after the socket is bound, never before."""
    global processor, model, Image
    print(f"loading {MODEL_ID} …", flush=True)
    from PIL import Image
    from transformers import TrOCRProcessor
    from optimum.onnxruntime import ORTModelForVision2Seq

    processor = TrOCRProcessor.from_pretrained(MODEL_ID)
    model = ORTModelForVision2Seq.from_pretrained(MODEL_ID, use_cache=False)
    print("model ready", flush=True)


def sd_notify(state: str) -> None:
    """Tell systemd we are ready, so the socket proxy is not started too early."""
    addr = os.environ.get("NOTIFY_SOCKET")
    if not addr:
        return
    if addr.startswith("@"):                      # abstract namespace
        addr = "\0" + addr[1:]
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sock:
            sock.connect(addr)
            sock.sendall(state.encode())
    except OSError as exc:
        print(f"sd_notify failed: {exc}", flush=True)


def recognise(image_bytes: bytes) -> str:
    image = Image.open(io.BytesIO(image_bytes)).convert("RGB")
    pixel_values = processor(images=[image], return_tensors="pt").pixel_values
    generated = model.generate(pixel_values)
    return processor.batch_decode(generated, skip_special_tokens=True)[0]


def parse_multipart(body: bytes, content_type: str) -> tuple[dict[str, str], bytes | None]:
    """Split a multipart body into its plain fields and its first file payload.

    Written by hand rather than with cgi.FieldStorage, which was removed in 3.13.
    """
    marker = "boundary="
    if marker not in content_type:
        raise ValueError("expected multipart/form-data with a boundary")
    boundary = content_type.split(marker, 1)[1].strip().strip('"')
    sep = b"--" + boundary.encode()

    fields: dict[str, str] = {}
    file_bytes: bytes | None = None
    for part in body.split(sep):
        if b"\r\n\r\n" not in part:
            continue
        raw_headers, payload = part.split(b"\r\n\r\n", 1)
        # Exactly one CRLF precedes the next boundary. Stripping a character set
        # here would silently truncate binary data ending in \r, \n or '-'.
        if payload.endswith(b"\r\n"):
            payload = payload[:-2]
        headers = raw_headers.decode("utf8", "replace")
        if "filename=" in headers:
            if file_bytes is None:
                file_bytes = payload
            continue
        name = ""
        for chunk in headers.split(";"):
            chunk = chunk.strip()
            if chunk.startswith("name="):
                name = chunk[5:].strip().strip('"').split("\r\n")[0]
        if name:
            fields[name] = payload.decode("utf8", "replace")
    return fields, file_bytes


def extract_file_part(body: bytes, content_type: str) -> bytes:
    _, blob = parse_multipart(body, content_type)
    if blob is None:
        raise ValueError("no file part found in the request")
    return blob


def simpletex_proxy(fields: dict[str, str], blob: bytes) -> dict:
    """Relay one image to SimpleTex from here rather than from the renderer.

    SimpleTex authenticates with a `token` header, but its CORS policy returns a
    fixed Access-Control-Allow-Headers list that does not include `token` — so a
    browser preflight always fails and fetch() reports only "Failed to fetch".
    Server-to-server has no such restriction. This endpoint only ever talks to
    SimpleTex; it is not a general-purpose proxy.
    """
    import requests

    token = fields.get("token", "").strip()
    if not token:
        raise ValueError("no SimpleTex token supplied")
    endpoint = fields.get("endpoint", "latex_ocr").strip() or "latex_ocr"
    if endpoint not in {"latex_ocr", "latex_ocr_turbo"}:
        raise ValueError(f"unexpected SimpleTex endpoint: {endpoint}")

    res = requests.post(
        f"https://server.simpletex.net/api/{endpoint}",
        headers={"token": token},
        files={"file": ("math.png", blob, "image/png")},
        timeout=60,
    )
    res.raise_for_status()
    return res.json()


class Handler(BaseHTTPRequestHandler):
    def _send(self, code: int, payload: dict) -> None:
        blob = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(blob)))
        # Obsidian's renderer runs on app://obsidian.md, so every request here is
        # cross-origin. Without this the browser blocks the *response* and the
        # caller sees an opaque network failure with no explanation.
        self._cors()
        self.end_headers()
        self.wfile.write(blob)

    def _cors(self) -> None:
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")

    def do_OPTIONS(self):  # noqa: N802
        # multipart/form-data is CORS-safelisted so a preflight is unlikely, but
        # answering one costs nothing and avoids a confusing failure mode.
        self.send_response(204)
        self._cors()
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):  # noqa: N802 - required by BaseHTTPRequestHandler
        if self.path.rstrip("/") == "/health":
            self._send(200, {"ok": True, "model": MODEL_ID})
        else:
            self._send(404, {"error": "not found"})

    def do_POST(self):  # noqa: N802
        route = self.path.rstrip("/")
        if route not in ("/predict", "/simpletex"):
            self._send(404, {"error": "not found"})
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(length)
            fields, blob = parse_multipart(body, self.headers.get("Content-Type", ""))
            if blob is None:
                raise ValueError("no file part found in the request")
            if route == "/simpletex":
                self._send(200, simpletex_proxy(fields, blob))
            else:
                self._send(200, {"latex": recognise(blob), "score": None})
        except Exception as exc:  # surfaced to the caller rather than logged and swallowed
            self._send(500, {"error": str(exc)})

    def log_message(self, fmt, *args):
        print(f"{self.address_string()} {fmt % args}", flush=True)


class Server(ThreadingHTTPServer):
    # Deep backlog: under socket activation the proxy dials in the instant the unit
    # starts, which is while the model is still loading. These connections sit here
    # until serve_forever() gets to them.
    request_queue_size = 128
    daemon_threads = True


if __name__ == "__main__":
    # Bind BEFORE loading the model. systemd-socket-proxyd connects as soon as the
    # service starts; if nothing is listening yet the connection is refused and the
    # caller sees an opaque "Failed to fetch". Binding first makes the kernel queue
    # that connection instead, so the first request after an idle stop waits for the
    # model rather than failing.
    server = Server((HOST, PORT), Handler)
    print(f"listening on http://{HOST}:{PORT}", flush=True)
    # Announce readiness the moment the port is bound. With Type=notify the proxy
    # is not started until this arrives, so it can never dial a dead port. The
    # model then loads while any early connection waits in the backlog.
    sd_notify("READY=1")
    load_model()
    sd_notify("STATUS=model ready")
    server.serve_forever()
