"""Read the data in a stored document without form fields (#157): certificates, flat PDFs, Word.

1. Extract the text: the PDF text layer (pypdf) or the paragraphs and tables of a .docx.
   Scans have no text: that needs OCR (#159).
2. Anonymise it locally (#156): every personal value becomes a typed placeholder.
3. The LLM reads the redacted text only and says, for each placeholder that is data of the
   person the document is about, what it is: a short form-like label ("Data de naixement"), a
   type and a short value-free context. Placeholders of other people (signatories, officials)
   are left out.
4. The values are put back here and the result goes to the browser as pseudo form fields
   (`field_id` = the placeholder), so the same mapping agent and review dialog as for PDF forms
   (#155) decide where each value goes. Nothing is saved here.

No value reaches the model, and none is logged.
"""

from __future__ import annotations

import io
import logging
import re

from pydantic import BaseModel, Field, ValidationError

from app.agents.anonymiser import anonymise
from app.schemas import DocumentReading, FormField
from app.vault import documents

log = logging.getLogger(__name__)

MAX_CHARS = 12_000  # of redacted text sent to the model
MIN_TEXT = 20  # fewer non-space characters: no text layer (a scan)
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
READABLE = ("application/pdf", DOCX)

_SYSTEM = """Ets un assistent que llegeix documents administratius catalans o espanyols.
Al text, cada dada personal s'ha substituït per un marcador entre claudàtors, com [NOM_1],
[DNI_1], [ADRECA_1] o [DATA_NAIXEMENT_1]. No en veuràs mai el valor.

Per a cada marcador que sigui una dada de la persona de qui tracta el document (la persona
interessada, titular o sol·licitant), digues què és, com ho diria l'etiqueta d'un formulari.
Omet els marcadors de dades d'altres persones o entitats (qui signa, funcionaris, l'òrgan
que l'emet, empreses) i els que no sàpigues identificar.

Respon només amb JSON:
{"items": [{"marker": "[DATA_NAIXEMENT_1]", "label": "Data de naixement",
            "field_type": "date", "context": "Certificat d'empadronament, persona inscrita"}]}

- label: curt, en català, sense cap valor ni marcador (p. ex. "Nom i cognoms", "Adreça del
  domicili", "Lloc de naixement", "Número de la Seguretat Social", "Base imposable").
- field_type: "date", "number" o "text".
- context: el tipus de document i el paper de la persona, sense valors ni marcadors."""


class _Item(BaseModel):
    marker: str
    label: str = Field(..., min_length=1, max_length=80)
    field_type: str = "text"
    context: str = Field("", max_length=160)


class _Out(BaseModel):
    items: list[_Item]


def extract_text(data: bytes, mime_type: str) -> str:
    if mime_type == "application/pdf":
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(data))
        return "\n".join((page.extract_text() or "") for page in reader.pages)
    if mime_type == DOCX:
        try:
            from docx import Document
        except ImportError:
            raise documents.InvalidDocument(
                "Per llegir documents de Word cal el paquet opcional 'office' (uv sync --extra office)"
            ) from None
        doc = Document(io.BytesIO(data))
        cells = [c.text for t in doc.tables for row in t.rows for c in row.cells]
        return "\n".join([p.text for p in doc.paragraphs] + cells)
    raise documents.InvalidDocument("Aquest tipus de document encara no es pot llegir: només PDF i Word")


def _parse(text: str) -> _Out:
    text = text or ""
    start, end = text.find("{"), text.rfind("}")
    return _Out.model_validate_json(text[start : end + 1] if 0 <= start < end else text)


def _ask(redacted: str) -> _Out | None:
    from app.agents import llm

    messages = [
        {"role": "system", "content": _SYSTEM},
        {"role": "user", "content": redacted[:MAX_CHARS]},
    ]
    for attempt in range(2):
        resp = llm.client().chat.completions.create(
            model=llm.extraction_model(), messages=messages, temperature=0
        )
        content = resp.choices[0].message.content or ""
        try:
            return _parse(content)
        except (ValidationError, ValueError) as e:
            log.warning("document_reader: invalid LLM output (attempt %d): %s", attempt + 1, type(e).__name__)
            messages = [
                *messages,
                {"role": "assistant", "content": content},
                {"role": "user", "content": f"JSON invàlid per a l'esquema: {e}. Torna-ho a provar."},
            ]
    return None


_MARKER = re.compile(r"\[[A-Z_]+_\d+\]")
_NUMBER = re.compile(r"-?\d+(?:[.,]\d+)?")
_HONORIFIC = re.compile(r"^(?:(?:D|Dª|Dña|Sr|Sra|Srta|Don|Doña|En|Na)\.?\s+)+", re.IGNORECASE)


def _mentions_a_value(text: str, values: dict[str, str]) -> bool:
    folded = text.casefold()
    return bool(_MARKER.search(text)) or any(v.casefold() in folded for v in values.values() if len(v) > 2)


def read_text(text: str) -> DocumentReading:
    """The text's personal data, as pseudo form fields and their values."""
    if sum(not c.isspace() for c in text) < MIN_TEXT:
        raise documents.InvalidDocument(
            "El document no té text: sembla escanejat. Llegir escanejos encara no és possible."
        )
    redacted = anonymise(text)
    if not redacted.values:
        return DocumentReading(fields=[], values={})
    from app.config import get_settings

    if not get_settings().llm_api_key:
        raise RuntimeError("No hi ha cap model configurat per llegir documents (LLM_API_KEY)")
    out = _ask(redacted.text)
    if out is None:
        raise RuntimeError("El model no ha pogut llegir el document")
    fields: list[FormField] = []
    values: dict[str, str] = {}
    for item in out.items:
        value = redacted.values.get(item.marker)
        if value is None or item.marker in values:
            continue  # an invented or repeated marker
        # A label or context must describe the data, never carry it.
        if _mentions_a_value(item.label, redacted.values):
            continue
        context = "" if _mentions_a_value(item.context, redacted.values) else item.context
        # Models call any string of digits a number (a DNI, a phone): only a real one is.
        kind = item.field_type if item.field_type == "date" else "number" if _NUMBER.fullmatch(value) else "text"
        if item.marker.startswith("[NOM_"):
            value = _HONORIFIC.sub("", value)
        fields.append(FormField(field_id=item.marker, label=item.label.strip(), field_type=kind, context=context))
        values[item.marker] = value
    log.info("document_reader: %d of %d markers identified", len(fields), len(redacted.values))
    return DocumentReading(fields=fields, values=values)


def read_document(document_id: int) -> DocumentReading:
    meta, data = documents.read(document_id, "read-data", "read_data")
    if meta.mime_type not in READABLE:
        raise documents.InvalidDocument("Aquest tipus de document encara no es pot llegir: només PDF i Word")
    return read_text(extract_text(data, meta.mime_type))
