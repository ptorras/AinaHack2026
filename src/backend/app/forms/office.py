"""DOCX/XLSX adapters. DOCX: content controls (`w:sdt`), which is how GenCat Word forms are built
(#18: TEC038 has 25, no tags or titles). XLSX and DOCX fill are still to do (#18).

Fields are described WITHOUT their current values (D6): the `w:sdtContent` text is never read.
Parsing is stdlib only (zipfile + ElementTree), so no `office` extra is needed to inspect."""

import io
import re
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape

from app.schemas import FormField

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
W14 = "{http://schemas.microsoft.com/office/word/2010/wordml}"
_CONTEXT_MAX = 200
_LABEL_MAX = 300


def _clean(s: str) -> str:
    return " ".join(s.split())


def _is_label(text: str) -> bool:
    return bool(text.strip(" .…:_-"))


class DocxAdapter:
    def inspect(self, path: Path) -> list[FormField]:
        """Content controls in document order. The label is the control's title (`w:alias`) or
        tag, else the text before it in the same paragraph, else the nearest preceding non-empty
        paragraph. `context` is the paragraph before that (often the section heading)."""
        with zipfile.ZipFile(path) as z:
            root = ET.fromstring(z.read("word/document.xml"))
        body = root.find(f"{W}body")
        fields: list[FormField] = []
        labels: list[str] = []  # non-empty paragraphs seen so far, outside content controls
        para: list[str] = []  # text of the current paragraph before the current position

        def add(sdt: ET.Element) -> None:
            pr = sdt.find(f"{W}sdtPr")
            pr = pr if pr is not None else ET.Element("x")
            sdt_id = pr.find(f"{W}id")
            n = len(fields)
            field_id = f"sdt:{sdt_id.get(f'{W}val')}" if sdt_id is not None else f"sdt#{n}"
            alias, tag = pr.find(f"{W}alias"), pr.find(f"{W}tag")
            here = _clean("".join(para))
            own = alias if alias is not None else tag
            if own is not None and own.get(f"{W}val"):
                label = own.get(f"{W}val")
            elif _is_label(here):
                label = here
            else:
                label = labels[-1] if labels else f"Camp {n + 1}"
            context = [x for x in labels[-2:] if x != label][-1:]

            field_type, options = "text", None
            if pr.find(f"{W}date") is not None:
                field_type = "date"
            elif pr.find(f"{W14}checkbox") is not None:
                field_type = "checkbox"
            else:
                lst = pr.find(f"{W}dropDownList")
                lst = lst if lst is not None else pr.find(f"{W}comboBox")
                if lst is not None:
                    field_type = "select"
                    options = [
                        i.get(f"{W}displayText") or i.get(f"{W}value") or ""
                        for i in lst.findall(f"{W}listItem")
                    ]
            fields.append(
                FormField(
                    field_id=field_id
                    if field_id not in {f.field_id for f in fields}
                    else f"{field_id}#{n}",
                    label=label[:_LABEL_MAX],
                    field_type=field_type,
                    context=" · ".join(context)[:_CONTEXT_MAX],
                    options=options,
                )
            )

        def walk(el: ET.Element) -> None:
            nonlocal para
            for child in el:
                if child.tag == f"{W}sdt":
                    add(child)  # never descend: its content is the (possibly filled) value
                elif child.tag == f"{W}p":
                    outer, para = para, []
                    walk(child)
                    text = _clean("".join(para))
                    if _is_label(text):
                        labels.append(text)
                    para = outer
                elif child.tag == f"{W}t":
                    para.append(child.text or "")
                elif child.tag == f"{W}tab":
                    para.append(" ")
                else:
                    walk(child)

        if body is not None:
            walk(body)
        return fields

    def fill(self, path: Path, values: dict[str, str], out: Path) -> Path:
        raise NotImplementedError


def is_docx(content: bytes) -> bool:
    """A Word (OOXML) package: a zip holding word/document.xml."""
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as z:
            return "word/document.xml" in z.namelist()
    except zipfile.BadZipFile:
        return False


_CUSTOM = "docProps/custom.xml"
_CUSTOM_TYPE = "application/vnd.openxmlformats-officedocument.custom-properties+xml"
_CUSTOM_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/custom-properties"
_CP = "http://schemas.openxmlformats.org/officeDocument/2006/custom-properties"
_VT = "http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes"
_FMTID = "{D5CDD505-2E9C-101B-9397-08002B2CF9AE}"  # the fixed id of user-defined properties
_RELS_EMPTY = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    "</Relationships>"
)
_TYPES_EMPTY = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
    '<Default Extension="xml" ContentType="application/xml"/></Types>'
)


def _custom_xml(existing: bytes | None, props: dict[str, str]) -> bytes:
    """docProps/custom.xml with `props` set as text properties, keeping the document's others."""
    kept: list[tuple[str, str]] = []  # (name, inner xml) of properties not replaced
    if existing:
        ET.register_namespace("vt", _VT)
        for p in ET.fromstring(existing).findall(f"{{{_CP}}}property"):
            name = p.get("name") or ""
            if name not in props:
                kept.append((name, "".join(ET.tostring(c, encoding="unicode") for c in p)))
    items = kept + [
        (name, f"<vt:lpwstr>{escape(value)}</vt:lpwstr>") for name, value in props.items()
    ]
    body = "".join(
        f'<property fmtid="{_FMTID}" pid="{pid}" name="{escape(name, {chr(34): "&quot;"})}">'
        f"{inner}</property>"
        for pid, (name, inner) in enumerate(items, start=2)  # pids start at 2 by spec
    )
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        f'<Properties xmlns="{_CP}" xmlns:vt="{_VT}">{body}</Properties>'
    ).encode()


def tag_docx(content: bytes, props: dict[str, str]) -> bytes:
    """The same Word package with custom document properties set (#106: the Word add-in reads
    AinaProcedure / AinaTitle to open the tràmit the form belongs to). Every other part is copied
    as is; the package's relationship and content-type lists get the custom part if missing (by
    plain insertion, so their XML stays as Word wrote it)."""
    src = zipfile.ZipFile(io.BytesIO(content))
    names = src.namelist()
    rels = src.read("_rels/.rels").decode() if "_rels/.rels" in names else _RELS_EMPTY
    if _CUSTOM_REL not in rels:
        rel = f'<Relationship Id="rIdAina1" Type="{_CUSTOM_REL}" Target="{_CUSTOM}"/>'
        rels = rels.replace("</Relationships>", rel + "</Relationships>")
    types_name = "[Content_Types].xml"
    types = src.read(types_name).decode() if types_name in names else _TYPES_EMPTY
    if f'PartName="/{_CUSTOM}"' not in types:
        override = f'<Override PartName="/{_CUSTOM}" ContentType="{_CUSTOM_TYPE}"/>'
        types = types.replace("</Types>", override + "</Types>")
    custom = _custom_xml(src.read(_CUSTOM) if _CUSTOM in names else None, props)

    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(types_name, types)  # first, as Word writes it
        z.writestr("_rels/.rels", rels)
        z.writestr(_CUSTOM, custom)
        for info in src.infolist():
            if info.filename not in (types_name, "_rels/.rels", _CUSTOM):
                z.writestr(info, src.read(info.filename))
    return out.getvalue()


_FORMS_PROTECTION = re.compile(rb'<w:documentProtection\b[^>]*\bw:edit="forms"[^>]*/>')


def unprotect_forms(content: bytes) -> bytes:
    """The same Word package without "filling in forms" protection (Revisa → Restringeix l'edició),
    which makes Word refuse the add-in's writes into the content controls (#106). Only that
    element of word/settings.xml goes; every other part is copied as is. Other protections
    (read-only, comments, tracked changes) stay."""
    src = zipfile.ZipFile(io.BytesIO(content))
    name = "word/settings.xml"
    if name not in src.namelist():
        return content
    settings = src.read(name)
    stripped = _FORMS_PROTECTION.sub(b"", settings)
    if stripped == settings:
        return content
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for info in src.infolist():
            z.writestr(info, stripped if info.filename == name else src.read(info.filename))
    return out.getvalue()


def read_custom_properties(content: bytes) -> dict[str, str]:
    """Text custom properties of a Word package (tests and debugging)."""
    with zipfile.ZipFile(io.BytesIO(content)) as z:
        if _CUSTOM not in z.namelist():
            return {}
        root = ET.fromstring(z.read(_CUSTOM))
    return {
        p.get("name") or "": "".join(p.itertext()) for p in root.findall(f"{{{_CP}}}property")
    }


class XlsxAdapter:
    def inspect(self, path: Path) -> list[FormField]:
        raise NotImplementedError

    def fill(self, path: Path, values: dict[str, str], out: Path) -> Path:
        raise NotImplementedError
