"""DOCX/XLSX adapters. DOCX: content controls (`w:sdt`), which is how GenCat Word forms are built
(#18: TEC038 has 25, no tags or titles). XLSX and DOCX fill are still to do (#18).

Fields are described WITHOUT their current values (D6): the `w:sdtContent` text is never read.
Parsing is stdlib only (zipfile + ElementTree), so no `office` extra is needed to inspect."""

import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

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


class XlsxAdapter:
    def inspect(self, path: Path) -> list[FormField]:
        raise NotImplementedError

    def fill(self, path: Path, values: dict[str, str], out: Path) -> Path:
        raise NotImplementedError
