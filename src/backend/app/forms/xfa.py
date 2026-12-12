"""Prepare a blank XFA form so that pdf.js can save every value typed into it (#165).

pdf.js saves an XFA field's value only into the field's node in the form data (the `datasets`
packet). Two things in GenCat forms leave fields without such a node, and pdf.js then drops
their values on save:

- `<bind match="none"/>`: the template says the value is not part of the data. Adobe Reader
  keeps those values in the `form` packet, which pdf.js does not write. On Capitalcoop that is
  48 nodes: street, number, floor, door, postcode, town, phones, e-mails, report texts…
- a partial data tree: pdf.js only creates missing data nodes on an empty merge (no data at
  all), and blank GenCat PDFs ship a skeleton of empty nodes.

So, for an XFA PDF: drop `bind="none"`, turn `dataRef` bindings into ordinary ones (their
target only exists in the skeleton), and empty a data tree that holds no answers yet. pdf.js
then binds every field and saves it. A data tree with answers is kept as it is (a form saved
after this preparation already has a node for every field).

The result is decrypted (GenCat forms only have an owner password) and loses the Reader usage
rights signature, which any change invalidates anyway (pdf.js saves already broke it).
"""

from __future__ import annotations

import io
import logging
import re

from pypdf import PdfReader, PdfWriter
from pypdf.errors import PyPdfError
from pypdf.generic import ArrayObject, NameObject, StreamObject

log = logging.getLogger(__name__)

_UNBOUND = re.compile(r'<bind\s+match="(?:none|dataRef)"[^>]*?/>')
_DATA = re.compile(r"(<xfa:data\b[^>]*>)(.*?)(</xfa:data\s*>)", re.DOTALL)
# Leaf values that a blank form may carry: nothing, or an unticked box.
_BLANK_VALUES = {"", "0"}


def _blank(data_xml: str) -> bool:
    """True when no element of the data tree holds a value beyond the defaults."""
    values = re.findall(r">([^<>]*)<", data_xml)
    return all(v.strip() in _BLANK_VALUES for v in values)


def prepare_template(template: str) -> tuple[str, int]:
    return _UNBOUND.subn("", template)


def prepare_datasets(datasets: str) -> tuple[str, bool]:
    m = _DATA.search(datasets)
    if not m or not m.group(2).strip() or not _blank(m.group(2)):
        return datasets, False
    return datasets[: m.start()] + m.group(1) + m.group(3) + datasets[m.end():], True


def _packets(xfa) -> dict[str, StreamObject]:
    if not isinstance(xfa, ArrayObject):
        return {}  # a single XDP stream: not seen in GenCat forms
    return {str(xfa[i]): xfa[i + 1].get_object() for i in range(0, len(xfa) - 1, 2)}


def prepare(content: bytes) -> bytes | None:
    """The prepared PDF, or None when it is not an XFA form or needs no change."""
    try:
        reader = PdfReader(io.BytesIO(content))
        if reader.is_encrypted:
            reader.decrypt("")
        acro = reader.trailer["/Root"].get("/AcroForm")
        if acro is None or "/XFA" not in acro.get_object():
            return None
        writer = PdfWriter(clone_from=reader)
        root = writer._root_object
        packets = _packets(root["/AcroForm"]["/XFA"])
        changed = 0
        if (t := packets.get("template")) is not None:
            text, n = prepare_template(t.get_data().decode("utf-8"))
            if n:
                t.set_data(text.encode("utf-8"))
                changed += n
        if (d := packets.get("datasets")) is not None:
            text, emptied = prepare_datasets(d.get_data().decode("utf-8"))
            if emptied:
                d.set_data(text.encode("utf-8"))
                changed += 1
        if not changed:
            return None
        if "/Perms" in root:  # the Reader usage rights signature no longer matches
            del root[NameObject("/Perms")]
        out = io.BytesIO()
        writer.write(out)
        log.info("Prepared an XFA form: %d changes", changed)
        return out.getvalue()
    except (PyPdfError, KeyError, ValueError, UnicodeDecodeError) as e:
        log.warning("XFA preparation skipped: %s", type(e).__name__)
        return None
