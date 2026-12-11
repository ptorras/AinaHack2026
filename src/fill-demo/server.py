"""Form-filling demo: a tiny local "app" that clients fill forms from. Stdlib only.

The server keeps a registry of forms. Each form has fields with (RANDOM) values
that you edit in the web app at /. Clients that sit next to a real form fill
it from here:

- Word add-in (word-addin/manifest.xml): fills the .docx content controls.
  The .docx form is read at startup and served at GET /api/fields.
- Browser extension (extension/): its PDF viewer and its web-form content
  script extract the fields, register them with POST /api/form/schema, poll
  GET /api/form and fill in the values.

Ports: HTTPS on 3000 (Word requires HTTPS) and HTTP on 3001 on 127.0.0.1
(used by the browser extension, which avoids self-signed certificate issues).

Run:  python3 src/fill-demo/server.py [path/to/form.docx]
      (HTTPS is enabled when certs/localhost.crt exists, see make_cert.sh)
"""

import io
import json
import random
import re
import ssl
import sys
import threading
import zipfile
from datetime import date, timedelta
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse
from urllib.request import Request, urlopen

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
DEFAULT_DOCX = REPO / "TEC038_memoriaM1_2026.docx"
HTTPS_PORT = 3000
HTTP_PORT = 3001
CERT = HERE / "certs" / "localhost.crt"
KEY = HERE / "certs" / "localhost.key"
SELFTEST_DIR = HERE / "selftest-out"
PROXY_HOSTS = ("gencat.cat", "127.0.0.1", "localhost")  # the PDF proxy only fetches from these

SDT_RE = re.compile(r"<w:sdt>(.*?)</w:sdt>", re.S)
PARA_RE = re.compile(r"<w:p[ >].*?</w:p>", re.S)
TEXT_RE = re.compile(r"<w:t(?: [^>]*)?>([^<]*)</w:t>")
ID_RE = re.compile(r'<w:id w:val="(-?\d+)"/>')

WORDS = (
    "festival mostra cinema audiovisual públic programació edició sostenibilitat "
    "talent activitats escoles igualtat col·laboració difusió territori cultura "
    "projecció taller debat estrena jornada xarxa comunitat innovació"
).split()
NAMES = ["Anna", "Jordi", "Marta", "Pau", "Laia", "Oriol", "Núria", "Arnau"]
SURNAMES = ["Puig", "Vila", "Soler", "Ferrer", "Roca", "Serra", "Font", "Pujol"]
TOWNS = ["Barcelona", "Girona", "Lleida", "Tarragona", "Vic", "Reus", "Manresa"]


# --------------------------------------------------------------------------- docx


def _text(xml: str) -> str:
    return "".join(TEXT_RE.findall(xml)).strip()


def extract_docx_fields(docx: Path) -> list:
    """Body content controls in document order, labelled with the preceding paragraph."""
    with zipfile.ZipFile(docx) as z:
        xml = z.read("word/document.xml").decode("utf-8")
    fields, last_label, pos = [], "", 0
    for m in SDT_RE.finditer(xml):
        for p in PARA_RE.findall(xml[pos : m.start()]):
            t = _text(p)
            if t.strip(" .…"):
                last_label = t
        pos = m.end()
        sdt_id = ID_RE.search(m.group(1))
        fields.append(
            {
                "id": str(len(fields)),
                "index": len(fields),
                "sdt_id": int(sdt_id.group(1)) if sdt_id else None,
                "label": last_label or f"Field {len(fields) + 1}",
                "type": "textarea",
            }
        )
    return fields


def unprotected_docx(docx: Path) -> bytes:
    """The same .docx without Restrict Editing."""
    buf = io.BytesIO()
    with zipfile.ZipFile(docx) as zin, zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == "word/settings.xml":
                data = re.sub(rb"<w:documentProtection[^>]*/>", b"", data)
            zout.writestr(item, data)
    return buf.getvalue()


# ------------------------------------------------------------------ random values


def random_value(field: dict, n: int):
    """A plausible RANDOM value for a field, based on its type and label."""
    t = field.get("type", "text")
    label = f'{field.get("label") or ""} {field.get("id") or ""}'.lower()
    options = field.get("options") or []
    if t == "textarea":  # long free text (e.g. the Word form's sections)
        return f"RANDOM {n}: " + " ".join(random.choices(WORDS, k=random.randint(4, 10)))
    if t == "checkbox":
        return random.choice([True, False])
    if t in ("radio", "select") and options:
        return random.choice(options)["value"]
    if t == "date" or "data" in label and "naixement" in label:
        return (date(1960, 1, 1) + timedelta(days=random.randint(0, 20000))).isoformat()
    if t == "email" or "correu" in label or "mail" in label:
        return f"random{n}@example.com"
    if t == "tel" or "telèfon" in label or "telefon" in label:
        return "6" + "".join(random.choices("0123456789", k=8))
    if t == "number":
        return str(random.randint(1, 999))
    if "nif" in label or "dni" in label:
        num = random.randint(10000000, 99999999)
        return f"{num}{'TRWAGMYFPDXBNJZSQVHLCKE'[num % 23]}"
    if "nom" in label and "cognom" not in label and len(label) < 40:
        return f"RANDOM {random.choice(NAMES)}"
    if "cognom" in label:
        return f"RANDOM {random.choice(SURNAMES)} {random.choice(SURNAMES)}"
    if "municipi" in label or "localitat" in label or "població" in label:
        return random.choice(TOWNS)
    if "postal" in label:
        return f"08{random.randint(0, 999):03d}"
    return f"RANDOM {n}: " + " ".join(random.choices(WORDS, k=random.randint(1, 3)))


# ------------------------------------------------------------------------ registry


class Registry:
    """All known forms. A form: {id, kind, title, url, version, fields: [...]}."""

    def __init__(self):
        self.lock = threading.Lock()
        self.forms: dict = {}

    def _bump(self, form):
        form["version"] += 1

    def summary(self) -> list:
        with self.lock:
            return [
                {k: f[k] for k in ("id", "kind", "title", "url", "version")} | {"fields": len(f["fields"])}
                for f in self.forms.values()
            ]

    def get(self, form_id: str):
        with self.lock:
            return self.forms.get(form_id)

    def register(self, form_id: str, kind: str, title: str, url: str, fields: list) -> dict:
        """Add a form, or merge newly seen fields into it. Existing values are kept."""
        with self.lock:
            form = self.forms.get(form_id)
            if form is None:
                form = {"id": form_id, "kind": kind, "title": title, "url": url, "version": 0, "fields": []}
                self.forms[form_id] = form
            known = {f["id"]: f for f in form["fields"]}
            merged = []
            for i, f in enumerate(fields):
                old = known.get(f["id"])
                f = dict(f)
                f["value"] = old["value"] if old else random_value(f, i + 1)
                merged.append(f)
            form["fields"] = merged
            form["title"] = title or form["title"]
            self._bump(form)
            return form

    def set_values(self, form_id: str, values: dict):
        with self.lock:
            form = self.forms.get(form_id)
            if form is None:
                return None
            for f in form["fields"]:
                if f["id"] in values:
                    f["value"] = values[f["id"]]
            self._bump(form)
            return form

    def randomize(self, form_id: str):
        with self.lock:
            form = self.forms.get(form_id)
            if form is None:
                return None
            for i, f in enumerate(form["fields"]):
                f["value"] = random_value(f, i + 1)
            self._bump(form)
            return form


# ------------------------------------------------------------------------- server


class Handler(SimpleHTTPRequestHandler):
    registry: Registry
    docx: Path
    docx_form_id: str
    polls = 0

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(HERE / "static"), **kwargs)

    def end_headers(self):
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

    def _form_or_404(self, form):
        return self._json(form) if form else self._json({"error": "unknown form"}, 404)

    def do_OPTIONS(self):
        self.send_response(204)
        self.end_headers()

    def do_GET(self):
        url = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        if url.path == "/api/fields":  # Word add-in (docx form)
            form = self.registry.get(self.docx_form_id)
            return self._json({"version": form["version"], "document": form["title"], "fields": form["fields"]})
        if url.path == "/api/forms":
            return self._json(self.registry.summary())
        if url.path == "/api/form":
            return self._form_or_404(self.registry.get(q.get("id", "")))
        if url.path == "/api/unprotected.docx":
            body = unprotected_docx(self.docx)
            self.send_response(200)
            self.send_header("Content-Type", "application/vnd.openxmlformats-officedocument.wordprocessingml.document")
            self.send_header("Content-Disposition", f'attachment; filename="{self.docx.stem}_unprotected.docx"')
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            return self.wfile.write(body)
        if url.path == "/api/proxy":
            return self._proxy(q.get("url", ""))
        if url.path.startswith("/ext/"):
            # The extension's pages, served over HTTP so they can be self-tested in a normal tab.
            return self._send_file(HERE / "extension" / url.path[len("/ext/"):])
        if url.path == "/test/web-form-selftest.html":
            html = (HERE / "static" / "test" / "web-form.html").read_text(encoding="utf-8")
            html = html.replace("</body>", '<script src="/ext/content.js"></script></body>')
            return self._send_bytes(html.encode("utf-8"), "text/html; charset=utf-8")
        if url.path == "/favicon.ico":
            self.path = "/addin/assets/icon-32.png"
        elif url.path in ("/", ""):
            self.path = "/webapp.html"
        return super().do_GET()

    def _send_bytes(self, body: bytes, ctype: str):
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_file(self, path: Path):
        path = path.resolve()
        if not path.is_file() or (HERE / "extension") not in path.parents:
            return self._json({"error": "not found"}, 404)
        ctype = self.guess_type(str(path))
        if path.suffix == ".mjs":
            ctype = "text/javascript"
        return self._send_bytes(path.read_bytes(), ctype)

    def _proxy(self, target: str):
        """Fetch a PDF for the extension's viewer (avoids per-site extension permissions)."""
        host = urlparse(target).hostname or ""
        if urlparse(target).scheme not in ("http", "https") or not any(
            host == h or host.endswith("." + h) for h in PROXY_HOSTS
        ):
            return self._json({"error": f"host not allowed: {host}"}, 403)
        try:
            with urlopen(Request(target, headers={"User-Agent": "Mozilla/5.0"}), timeout=30) as r:
                body = r.read()
        except Exception as e:  # noqa: BLE001 - report any fetch error to the viewer
            return self._json({"error": str(e)}, 502)
        return self._send_bytes(body, "application/pdf")

    def do_POST(self):
        url = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        length = int(self.headers.get("Content-Length") or 0)
        payload = json.loads(self.rfile.read(length) or b"{}")
        reg = self.registry
        if url.path == "/api/fields":  # Word add-in compatibility: values keyed by index
            return self._json(reg.set_values(self.docx_form_id, payload.get("values", {})))
        if url.path == "/api/randomize":
            return self._json(reg.randomize(self.docx_form_id))
        if url.path == "/api/form/schema":
            return self._json(
                reg.register(q["id"], payload.get("kind", "web"), payload.get("title", ""),
                             payload.get("url", ""), payload.get("fields", []))
            )
        if url.path == "/api/form/values":
            return self._form_or_404(reg.set_values(q.get("id", ""), payload.get("values", {})))
        if url.path == "/api/form/randomize":
            return self._form_or_404(reg.randomize(q.get("id", "")))
        if url.path == "/api/selftest":  # a filled PDF saved by the viewer's self-test
            SELFTEST_DIR.mkdir(exist_ok=True)
            import base64

            out = SELFTEST_DIR / Path(payload["name"]).name
            out.write_bytes(base64.b64decode(payload["data"]))
            print(f"[selftest] wrote {out} ({out.stat().st_size} bytes)", flush=True)
            return self._json({"ok": True, "path": str(out)})
        if url.path == "/api/log":  # messages from clients, for debugging
            print(f"[{payload.get('source', 'client')}] {payload.get('msg')}", flush=True)
            return self._json({"ok": True})
        self._json({"error": "not found"}, 404)

    def log_message(self, fmt, *args):
        first = str(args[0]) if args else ""
        if first.startswith(("GET /api/fields", "GET /api/form?", "GET /api/forms")):
            Handler.polls += 1
            if Handler.polls % 100 != 1:
                return  # clients poll every ~1.5 s; log only a sample
            fmt += f"  (poll #{Handler.polls})"
        super().log_message(fmt, *args)


def serve(httpd, label):
    print(label, flush=True)
    httpd.serve_forever()


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    docx = Path(args[0]).resolve() if args else DEFAULT_DOCX

    registry = Registry()
    Handler.registry = registry
    Handler.docx = docx
    Handler.docx_form_id = f"docx:{docx.name}"
    registry.register(Handler.docx_form_id, "docx", docx.name, "", extract_docx_fields(docx))
    print(f"Loaded {len(registry.get(Handler.docx_form_id)['fields'])} fields from {docx.name}")

    threads = []
    http = ThreadingHTTPServer(("127.0.0.1", HTTP_PORT), Handler)
    threads.append(threading.Thread(
        target=serve, args=(http, f"Web app:  http://127.0.0.1:{HTTP_PORT}/   (browser extension uses this)"), daemon=True))
    if CERT.exists():
        https = ThreadingHTTPServer(("127.0.0.1", HTTPS_PORT), Handler)
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(CERT, KEY)
        https.socket = ctx.wrap_socket(https.socket, server_side=True)
        threads.append(threading.Thread(
            target=serve, args=(https, f"Web app:  https://localhost:{HTTPS_PORT}/  (Word add-in: /addin/taskpane.html)"),
            daemon=True))
    else:
        print("No certs/ found: HTTPS (needed by the Word add-in) is off. Run make_cert.sh.")
    for t in threads:
        t.start()
    try:
        for t in threads:
            t.join()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
