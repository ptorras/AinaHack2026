"""AcroForm PDF adapter (pypdf).

Most GenCat PDFs are dynamic XFA (encrypted, Reader-extended), which pypdf cannot fill. Those
are filled in the browser with pdf.js instead. `kind()` tells the two apart so the forms
service can route each one. `inspect` returns an empty list for XFA and flat (non-fillable)
PDFs, and `fill` refuses them.

Fields are described WITHOUT their current values (D6): `/V` is never read.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from pypdf import PdfReader, PdfWriter
from pypdf.errors import PyPdfError
from pypdf.generic import DictionaryObject

from app.schemas import FormField

PdfKind = Literal["acroform", "xfa", "flat"]

# Field flags (PDF 32000-1, tables 226, 228, 230). Bit n is 1 << (n - 1).
_FF_PASSWORD = 1 << 13
_FF_FILE_SELECT = 1 << 20
_FF_RADIO = 1 << 15
_FF_PUSHBUTTON = 1 << 16

_TRUTHY = {"true", "1", "yes", "y", "on", "sí", "si", "x", "checked"}
_CONTEXT_MAX = 200


@dataclass
class _Field:
    field_id: str
    label: str
    field_type: str
    options: list[str] | None = None
    on_states: list[str] = field(default_factory=list)  # checkbox/radio appearance state names
    page: int = 0
    rect: tuple[float, float, float, float] | None = None


def _open(path: Path) -> PdfReader:
    reader = PdfReader(path)
    if reader.is_encrypted:
        # GenCat forms are often encrypted with an owner password only (empty user password).
        reader.decrypt("")
    return reader


def _acroform(reader: PdfReader) -> DictionaryObject | None:
    acro = reader.trailer["/Root"].get("/AcroForm")
    return acro.get_object() if acro is not None else None


def _kind(reader: PdfReader) -> PdfKind:
    root = reader.trailer["/Root"]
    acro = _acroform(reader)
    if root.get("/NeedsRendering") or (acro is not None and "/XFA" in acro):
        return "xfa"
    if acro is None or not acro.get("/Fields"):
        return "flat"
    return "acroform"


def _inherited(obj: DictionaryObject, key: str):
    """Value of an inheritable field attribute (/FT, /Ff, /Opt...), walking up /Parent."""
    while obj is not None:
        if key in obj:
            return obj[key]
        parent = obj.get("/Parent")
        obj = parent.get_object() if parent is not None else None
    return None


def _terminal(widget: DictionaryObject) -> DictionaryObject:
    """The field a widget belongs to: itself if merged (has /T), else its parent."""
    if "/T" in widget or "/Parent" not in widget:
        return widget
    return widget["/Parent"].get_object()


def _qualified_name(fld: DictionaryObject) -> str:
    parts = []
    obj = fld
    while obj is not None:
        if "/T" in obj:
            parts.append(str(obj["/T"]))
        parent = obj.get("/Parent")
        obj = parent.get_object() if parent is not None else None
    return ".".join(reversed(parts))


def _states(widget: DictionaryObject) -> list[str]:
    ap = widget.get("/AP")
    normal = ap.get_object().get("/N") if ap is not None else None
    normal = normal.get_object() if normal is not None else None
    if not isinstance(normal, DictionaryObject):
        return []
    return [str(k)[1:] for k in normal if k != "/Off"]


def _choice_options(fld: DictionaryObject) -> list[str]:
    out = []
    for opt in _inherited(fld, "/Opt") or []:
        opt = opt.get_object()
        # Either a string or an [export value, display text] pair.
        out.append(str(opt[0].get_object()) if isinstance(opt, list) else str(opt))
    return out


def _text_type(fld: DictionaryObject) -> str:
    """Detect date and number fields from Acrobat's format scripts (AFDate_/AFNumber_)."""
    aa = fld.get("/AA")
    fmt = aa.get_object().get("/F") if aa is not None else None
    js = fmt.get_object().get("/JS") if fmt is not None else None
    if js is None:
        return "text"
    js = js.get_object()
    script = js.get_data().decode("latin-1") if hasattr(js, "get_data") else str(js)
    if "AFDate_" in script:
        return "date"
    if re.search(r"AF(Number|Percent)_", script):
        return "number"
    return "text"


def _collect(reader: PdfReader) -> list[_Field]:
    """Fields in reading order (page by page, in annotation order)."""
    fields: dict[str, _Field] = {}
    for page_no, page in enumerate(reader.pages):
        for ref in page.get("/Annots") or []:
            widget = ref.get_object()
            if widget.get("/Subtype") != "/Widget":
                continue
            fld = _terminal(widget)
            ft = _inherited(fld, "/FT")
            ff = int(_inherited(fld, "/Ff") or 0)
            fid = _qualified_name(fld)
            if not fid or ft not in ("/Tx", "/Btn", "/Ch"):
                continue  # signatures and nameless widgets are not fillable
            if fid in fields:  # another widget of the same field (radio kid, repeated field)
                fields[fid].on_states += [s for s in _states(widget)
                                          if s not in fields[fid].on_states]
                continue
            if ft == "/Btn" and ff & _FF_PUSHBUTTON:
                continue
            if ft == "/Tx" and ff & (_FF_PASSWORD | _FF_FILE_SELECT):
                continue

            if ft == "/Tx":
                ftype, options = _text_type(fld), None
            elif ft == "/Ch":
                ftype, options = "select", _choice_options(fld)
            elif ff & _FF_RADIO:
                ftype, options = "radio", None
            else:
                ftype, options = "checkbox", None

            label = str(fld.get("/TU") or fld.get("/T") or fid)
            rect = widget.get("/Rect")
            fields[fid] = _Field(
                field_id=fid,
                label=label.strip(),
                field_type=ftype,
                options=options,
                on_states=_states(widget),
                page=page_no,
                rect=tuple(float(v) for v in rect) if rect is not None else None,
            )
    for f in fields.values():
        if f.field_type == "radio":
            f.options = list(f.on_states)
    return list(fields.values())


def _page_text(page) -> list[tuple[float, float, str]]:
    """Text snippets on a page with their (x, y) position in default user space."""
    snippets: list[tuple[float, float, str]] = []

    def visit(text, cm, tm, _font, _size):
        text = text.strip()
        if not text:
            return
        x, y = tm[4], tm[5]
        snippets.append((cm[0] * x + cm[2] * y + cm[4], cm[1] * x + cm[3] * y + cm[5], text))

    try:
        page.extract_text(visitor_text=visit)
    except (PyPdfError, KeyError, ValueError, TypeError, AttributeError):
        # Text extraction is best effort: never fail inspect because of it.
        return []
    return snippets


def _context(f: _Field, snippets: list[tuple[float, float, str]]) -> str:
    """Printed text just left of the field on the same line, or right above it."""
    if f.rect is None:
        return ""
    x1, y1, x2, y2 = min(f.rect[0], f.rect[2]), min(f.rect[1], f.rect[3]), \
        max(f.rect[0], f.rect[2]), max(f.rect[1], f.rect[3])
    left = [(x1 - x, t) for x, y, t in snippets if x < x1 and y1 - 2 <= y <= y2 + 2]
    above = [(y - y2, t) for x, y, t in snippets if x1 - 5 <= x <= x2 and y2 < y <= y2 + 14]
    picked = [t for _, t in sorted(above)[:1]] + [t for _, t in sorted(left)[:1]]
    text = " ".join(t for t in picked if t.casefold() != f.label.casefold())
    return text[:_CONTEXT_MAX]


class PdfAdapter:
    def kind(self, path: Path) -> PdfKind:
        """acroform: fillable here. xfa: fill in the browser (pdf.js). flat: fill by hand."""
        return _kind(_open(path))

    def inspect(self, path: Path) -> list[FormField]:
        reader = _open(path)
        if _kind(reader) != "acroform":
            return []
        fields = _collect(reader)
        texts: dict[int, list] = {}
        out = []
        for f in fields:
            if f.page not in texts:
                texts[f.page] = _page_text(reader.pages[f.page])
            out.append(FormField(
                field_id=f.field_id,
                label=f.label,
                field_type=f.field_type,
                context=_context(f, texts[f.page]),
                options=f.options,
            ))
        return out

    def fill(self, path: Path, values: dict[str, str], out: Path) -> Path:
        reader = _open(path)
        kind = _kind(reader)
        if kind != "acroform":
            raise ValueError(f"Cannot fill a {kind} PDF server-side")
        fields = {f.field_id: f for f in _collect(reader)}
        unknown = sorted(set(values) - set(fields))
        if unknown:
            raise ValueError(f"Unknown fields: {', '.join(unknown)}")

        prepared: dict[str, str] = {}
        for fid, value in values.items():
            f = fields[fid]
            if f.field_type == "checkbox":
                on = f.on_states[0] if f.on_states else "Yes"
                prepared[fid] = f"/{on}" if str(value).strip().casefold() in _TRUTHY else "/Off"
            elif f.field_type == "radio":
                if value not in f.on_states:
                    # Never echo the value: it is personal data and error messages reach logs and HTTP.
                    raise ValueError(f"{fid}: the value is not one of {f.on_states}")
                prepared[fid] = f"/{value}"
            else:
                prepared[fid] = str(value)

        writer = PdfWriter(clone_from=reader)
        for page in writer.pages:
            writer.update_page_form_field_values(page, prepared, auto_regenerate=False)
        # Viewers rebuild appearances from the values, and the output stays editable.
        writer.set_need_appearances_writer(True)
        out.parent.mkdir(parents=True, exist_ok=True)
        with out.open("wb") as fh:
            writer.write(fh)
        return out
