"""Prototype: a tiny web app + Word add-in host, stdlib only.

- Reads the content controls (form fields) of a .docx and labels each one with
  the nearest preceding paragraph text.
- Seeds every field with RANDOM data, editable from the web app at /.
- Serves the Word add-in task pane at /addin/taskpane.html, which fetches
  /api/fields and writes the values into the open document.

Run:  python3 src/word-addin/server.py [path/to/form.docx] [--https]
"""

import json
import random
import re
import ssl
import sys
import threading
import zipfile
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
DEFAULT_DOCX = REPO / "TEC038_memoriaM1_2026.docx"
PORT = 3000

SDT_RE = re.compile(r"<w:sdt>(.*?)</w:sdt>", re.S)
PARA_RE = re.compile(r"<w:p[ >].*?</w:p>", re.S)
TEXT_RE = re.compile(r"<w:t(?: [^>]*)?>([^<]*)</w:t>")
ID_RE = re.compile(r'<w:id w:val="(-?\d+)"/>')

WORDS = (
    "festival mostra cinema audiovisual públic programació edició sostenibilitat "
    "talent activitats escoles igualtat col·laboració difusió territori cultura "
    "projecció taller debat estrena jornada xarxa comunitat innovació"
).split()


def _text(xml: str) -> str:
    return "".join(TEXT_RE.findall(xml)).strip()


def extract_fields(docx: Path) -> list[dict]:
    """Return the body content controls in document order with a label each."""
    with zipfile.ZipFile(docx) as z:
        xml = z.read("word/document.xml").decode("utf-8")

    fields = []
    last_label = ""
    pos = 0
    for m in SDT_RE.finditer(xml):
        # Paragraph text between the previous control and this one gives the label.
        for p in PARA_RE.findall(xml[pos : m.start()]):
            t = _text(p)
            if t and t.strip(" .…") != "":
                last_label = t
        pos = m.end()
        sdt_id = ID_RE.search(m.group(1))
        fields.append(
            {
                "index": len(fields),
                "sdt_id": int(sdt_id.group(1)) if sdt_id else None,
                "label": last_label or f"Field {len(fields) + 1}",
            }
        )
    return fields


def random_value(i: int) -> str:
    return f"RANDOM {i + 1}: " + " ".join(random.choices(WORDS, k=random.randint(4, 10)))


class State:
    def __init__(self, docx: Path):
        self.lock = threading.Lock()
        self.docx = docx
        self.fields = extract_fields(docx)
        for f in self.fields:
            f["value"] = random_value(f["index"])
        self.version = 1  # bumped on every change; the add-in polls it

    def snapshot(self) -> dict:
        with self.lock:
            return {"version": self.version, "document": self.docx.name, "fields": self.fields}

    def update(self, values: dict) -> dict:
        with self.lock:
            for f in self.fields:
                key = str(f["index"])
                if key in values:
                    f["value"] = str(values[key])
            self.version += 1
        return self.snapshot()

    def randomize(self) -> dict:
        with self.lock:
            for f in self.fields:
                f["value"] = random_value(f["index"])
            self.version += 1
        return self.snapshot()


class Handler(SimpleHTTPRequestHandler):
    state: State

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(HERE / "static"), **kwargs)

    def end_headers(self):
        # The add-in runs in Word's webview; allow it and the web app to call the API.
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def _json(self, data, status=200):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        self.send_response(204)
        self.end_headers()

    def do_GET(self):
        if self.path.startswith("/api/fields"):
            return self._json(self.state.snapshot())
        if self.path.startswith("/api/unprotected.docx"):
            return self._send_unprotected()
        if self.path == "/favicon.ico":
            self.path = "/addin/assets/icon-32.png"
        if self.path in ("/", ""):
            self.path = "/webapp.html"
        return super().do_GET()

    def _send_unprotected(self):
        """The same .docx without Restrict Editing, in case protection blocks the add-in."""
        import io

        src = self.state.docx
        buf = io.BytesIO()
        with zipfile.ZipFile(src) as zin, zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zout:
            for item in zin.infolist():
                data = zin.read(item.filename)
                if item.filename == "word/settings.xml":
                    data = re.sub(rb"<w:documentProtection[^>]*/>", b"", data)
                zout.writestr(item, data)
        body = buf.getvalue()
        self.send_response(200)
        self.send_header("Content-Type", "application/vnd.openxmlformats-officedocument.wordprocessingml.document")
        self.send_header("Content-Disposition", f'attachment; filename="{src.stem}_unprotected.docx"')
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        payload = json.loads(self.rfile.read(length) or b"{}")
        if self.path == "/api/fields":
            return self._json(self.state.update(payload.get("values", {})))
        if self.path == "/api/log":  # messages from the add-in, for debugging
            print(f"[add-in] {payload.get('msg')}", flush=True)
            return self._json({"ok": True})
        if self.path == "/api/randomize":
            return self._json(self.state.randomize())
        self._json({"error": "not found"}, 404)

    polls = 0

    def log_message(self, fmt, *args):
        first = str(args[0]) if args else ""
        if first.startswith("GET /api/fields"):
            Handler.polls += 1
            if Handler.polls % 40 != 1:
                return  # the add-in polls every 1.5 s; log only every 40th poll
            fmt += f"  (poll #{Handler.polls})"
        super().log_message(fmt, *args)


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    use_https = "--https" in sys.argv
    docx = Path(args[0]).resolve() if args else DEFAULT_DOCX
    Handler.state = State(docx)
    print(f"Loaded {len(Handler.state.fields)} fields from {docx.name}")

    httpd = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    scheme = "http"
    if use_https:
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(HERE / "certs" / "localhost.crt", HERE / "certs" / "localhost.key")
        httpd.socket = ctx.wrap_socket(httpd.socket, server_side=True)
        scheme = "https"
    print(f"Web app:  {scheme}://localhost:{PORT}/")
    print(f"Add-in:   {scheme}://localhost:{PORT}/addin/taskpane.html")
    httpd.serve_forever()


if __name__ == "__main__":
    main()
