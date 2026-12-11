"""Generate small test PDFs, stdlib only (ported from src/fill-demo/make_test_pdf.py).

`write_sample` writes an AcroForm with text fields, a date field (Acrobat AFDate format
script), a multi-line field, a combo box, a checkbox and a radio group. Options produce a
prefilled copy (to check that inspect never leaks values), an XFA-flagged copy and a flat one.
"""

from pathlib import Path

PAGE_W, PAGE_H = 595, 842  # A4 in points
LEFT, FIELD_X, FIELD_W, ROW_H = 50, 200, 340, 34

# (field name, label shown on the page / tooltip, kind, extra)
FIELDS = [
    ("nom", "Nom", "text", None),
    ("cognoms", "Cognoms", "text", None),
    ("nif", "NIF / NIE", "text", None),
    ("data_naixement", "Data de naixement", "text", None),
    ("correu", "Adreça electrònica", "text", None),
    ("telefon", "Telèfon", "text", None),
    ("municipi", "Municipi", "text", None),
    ("provincia", "Província", "combo", ["Barcelona", "Girona", "Lleida", "Tarragona"]),
    ("sexe", "Sexe", "radio", ["Dona", "Home", "Altre"]),
    ("observacions", "Observacions", "multiline", None),
    ("declaracio", "Declaro que les dades són certes", "checkbox", None),
]


def pdf_text(s: str) -> bytes:
    """A PDF text string (UTF-16BE with BOM), safe for any characters."""
    return b"<FEFF" + s.encode("utf-16-be").hex().upper().encode() + b">"


def content_text(s: str) -> bytes:
    """Text for a content stream with WinAnsi (latin-1) encoding."""
    return s.encode("latin-1").replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")


class Doc:
    def __init__(self):
        self.objects: list = []

    def add(self, body: bytes) -> int:
        self.objects.append(body)
        return len(self.objects)

    def set(self, num: int, body: bytes):
        self.objects[num - 1] = body

    def stream(self, data: bytes, extra: bytes = b"") -> int:
        return self.add(b"<< /Length %d %s>>\nstream\n" % (len(data), extra) + data + b"\nendstream")

    def write(self, path: Path, root: int):
        out = bytearray(b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n")
        offsets = []
        for i, body in enumerate(self.objects, start=1):
            offsets.append(len(out))
            out += b"%d 0 obj\n" % i + body + b"\nendobj\n"
        xref = len(out)
        out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(self.objects) + 1)
        for off in offsets:
            out += b"%010d 00000 n \n" % off
        out += b"trailer\n<< /Size %d /Root %d 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (
            len(self.objects) + 1, root, xref)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(bytes(out))


def write_sample(path: Path, *, prefill: bool = False, xfa: bool = False,
                 flat: bool = False) -> Path:
    d = Doc()
    font = d.add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
    zadb = d.add(b"<< /Type /Font /Subtype /Type1 /BaseFont /ZapfDingbats >>")
    page = d.add(b"")  # filled in below
    pages = d.add(b"<< /Type /Pages /Kids [%d 0 R] /Count 1 >>" % page)

    # Appearance streams for checkbox / radio "on" and "off" states.
    box = b"0 0 14 14 re S"
    on_check = d.stream(b"q 0 g BT /ZaDb 11 Tf 2 3 Td (4) Tj ET Q " + box,
                        b"/Type /XObject /Subtype /Form /BBox [0 0 14 14] /Resources << /Font << /ZaDb %d 0 R >> >> " % zadb)
    on_radio = d.stream(b"q 0 g 4 4 6 6 re f Q " + box,
                        b"/Type /XObject /Subtype /Form /BBox [0 0 14 14] ")
    off = d.stream(box, b"/Type /XObject /Subtype /Form /BBox [0 0 14 14] ")

    lines = [b"BT /Helv 16 Tf %d %d Td (%s) Tj ET" % (LEFT, PAGE_H - 60, content_text("Formulari de prova: sol·licitud"))]
    lines.append(b"BT /Helv 9 Tf %d %d Td (%s) Tj ET" % (
        LEFT, PAGE_H - 78, content_text("Document de prova per al prototip d'emplenament. No és un formulari oficial.")))

    annots, fields = [], []
    y = PAGE_H - 120
    for name, label, kind, extra in FIELDS:
        h = 70 if kind == "multiline" else 20
        y_field = y - h + 14
        lines.append(b"BT /Helv 10 Tf %d %d Td (%s) Tj ET" % (LEFT, y, content_text(label)))
        common = b"/T (%s) /TU %s " % (name.encode(), pdf_text(label))
        if prefill and kind in ("text", "multiline"):
            common += b"/V %s " % pdf_text(f"SECRET-{name}")
        if name == "data_naixement":
            common += b"/AA << /F << /S /JavaScript /JS (AFDate_FormatEx\\(\"dd/mm/yyyy\"\\);) >> >> "
        if kind in ("text", "multiline"):
            ff = 4096 if kind == "multiline" else 0
            w = d.add(b"<< /Type /Annot /Subtype /Widget /FT /Tx %s/Ff %d /Rect [%d %d %d %d] /P %d 0 R "
                      b"/DA (/Helv 10 Tf 0 g) /MK << /BC [0.6 0.6 0.6] >> /F 4 >>"
                      % (common, ff, FIELD_X, y_field, FIELD_X + FIELD_W, y_field + h, page))
            annots.append(w)
            fields.append(w)
        elif kind == "combo":
            opts = b" ".join(pdf_text(o) for o in extra)
            w = d.add(b"<< /Type /Annot /Subtype /Widget /FT /Ch %s/Ff 131072 /Opt [%s] /Rect [%d %d %d %d] "
                      b"/P %d 0 R /DA (/Helv 10 Tf 0 g) /MK << /BC [0.6 0.6 0.6] >> /F 4 >>"
                      % (common, opts, FIELD_X, y_field, FIELD_X + 160, y_field + h, page))
            annots.append(w)
            fields.append(w)
        elif kind == "checkbox":
            w = d.add(b"<< /Type /Annot /Subtype /Widget /FT /Btn %s/V /Off /AS /Off /Rect [%d %d %d %d] "
                      b"/P %d 0 R /AP << /N << /Yes %d 0 R /Off %d 0 R >> >> /MK << /CA (4) >> "
                      b"/DA (/ZaDb 0 Tf 0 g) /F 4 >>"
                      % (common, FIELD_X, y_field + 3, FIELD_X + 14, y_field + 17, page, on_check, off))
            annots.append(w)
            fields.append(w)
        elif kind == "radio":
            parent = d.add(b"")
            kids = []
            for i, opt in enumerate(extra):
                x = FIELD_X + i * 80
                state = opt.encode()
                k = d.add(b"<< /Type /Annot /Subtype /Widget /Parent %d 0 R /AS /Off /Rect [%d %d %d %d] "
                          b"/P %d 0 R /AP << /N << /%s %d 0 R /Off %d 0 R >> >> /F 4 >>"
                          % (parent, x, y_field + 3, x + 14, y_field + 17, page, state, on_radio, off))
                lines.append(b"BT /Helv 10 Tf %d %d Td (%s) Tj ET" % (x + 18, y_field + 6, content_text(opt)))
                kids.append(k)
                annots.append(k)
            d.set(parent, b"<< /FT /Btn %s/Ff 49152 /V /Off /Kids [%s] >>"
                  % (common, b" ".join(b"%d 0 R" % k for k in kids)))
            fields.append(parent)
        y -= h + (ROW_H - 20)

    content = d.stream("\n".join(l.decode("latin-1") for l in lines).encode("latin-1"))
    d.set(page, b"<< /Type /Page /Parent %d 0 R /MediaBox [0 0 %d %d] /Contents %d 0 R "
                b"/Resources << /Font << /Helv %d 0 R >> >> /Annots [%s] >>"
          % (pages, PAGE_W, PAGE_H, content, font, b" ".join(b"%d 0 R" % a for a in annots)))
    xfa_entry = b""
    if xfa:
        packet = d.stream(b'<xdp:xdp xmlns:xdp="http://ns.adobe.com/xdp/"></xdp:xdp>')
        xfa_entry = b"/XFA %d 0 R " % packet
    acro = d.add(b"<< /Fields [%s] /DA (/Helv 0 Tf 0 g) /DR << /Font << /Helv %d 0 R /ZaDb %d 0 R >> >> "
                 b"%s/NeedAppearances true >>"
                 % (b" ".join(b"%d 0 R" % f for f in fields), font, zadb, xfa_entry))
    if flat:
        d.set(page, b"<< /Type /Page /Parent %d 0 R /MediaBox [0 0 %d %d] /Contents %d 0 R "
                    b"/Resources << /Font << /Helv %d 0 R >> >> >>"
              % (pages, PAGE_W, PAGE_H, content, font))
        root = d.add(b"<< /Type /Catalog /Pages %d 0 R >>" % pages)
    else:
        root = d.add(b"<< /Type /Catalog /Pages %d 0 R /AcroForm %d 0 R >>" % (pages, acro))
    d.write(path, root)
    return path
