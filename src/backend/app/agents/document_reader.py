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

També pots incloure dades de la persona que hagin quedat escrites en clar (sense marcador),
com la nacionalitat o el nivell d'estudis: llavors, en lloc de "marker", posa a "text" el valor
copiat exactament del document.

Respon només amb JSON:
{"items": [{"marker": "[DATA_NAIXEMENT_1]", "label": "Data de naixement",
            "field_type": "date", "context": "Certificat d'empadronament, persona inscrita"},
           {"text": "Espanyola", "label": "Nacionalitat", "field_type": "text", "context": "..."}]}

- label: curt, en català, sense cap valor ni marcador (p. ex. "Nom i cognoms", "Adreça del
  domicili", "Lloc de naixement", "Número de la Seguretat Social", "Base imposable").
  Llegeix l'etiqueta impresa al costat del marcador: un mateix lloc pot ser el de naixement o
  el de residència. Dos marcadors diferents no poden tenir la mateixa etiqueta: si una etiqueta
  impresa cobreix diversos marcadors, dona a cada un la seva part (p. ex. "Codi postal" i
  "Municipi").
- field_type: "date", "number" o "text".
- context: el tipus de document i el paper de la persona, sense valors ni marcadors."""


class _Item(BaseModel):
    marker: str = ""
    text: str = Field("", max_length=200)  # a value the model read in clear (not anonymised)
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
_NUMBER = re.compile(r"-?(?:0|[1-9]\d*)(?:[.,]\d+)?")  # "08003" is a code, not a number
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
    labels: set[str] = set()
    readable = 0
    for item in out.items:
        if item.marker:
            field_id, value = item.marker, redacted.values.get(item.marker)
        else:
            # Only text the model was shown, copied verbatim: no value it did not already see.
            literal = " ".join(item.text.split())
            # Models often copy the printed label too: "Nacionalitat Espanyola".
            label = " ".join(item.label.split())
            if literal.casefold().startswith(label.casefold() + " "):
                literal = literal[len(label):].lstrip(" :")
            ok = len(literal) > 1 and not _MARKER.search(literal) and literal in " ".join(redacted.text.split())
            readable += ok
            field_id, value = f"[TEXT_{readable}]", literal if ok else None
        if value is None or field_id in values:
            continue  # an invented or repeated marker, or text that is not in the document
        # A label or context must describe the data, never carry it; and one label, one value
        # (a repeated label is a guess: the first one stays).
        if _mentions_a_value(item.label, redacted.values) or item.label.strip().casefold() in labels:
            continue
        labels.add(item.label.strip().casefold())
        context = "" if _mentions_a_value(item.context, redacted.values) else item.context
        # Models call any string of digits a number (a DNI, a phone): only a real one is.
        kind = item.field_type if item.field_type == "date" else "number" if _NUMBER.fullmatch(value) else "text"
        if field_id.startswith("[NOM_"):
            value = _HONORIFIC.sub("", value)
        fields.append(FormField(field_id=field_id, label=item.label.strip(), field_type=kind, context=context))
        values[field_id] = value
    log.info("document_reader: %d of %d markers identified", len(fields), len(redacted.values))
    return DocumentReading(fields=fields, values=values)


def read_document(document_id: int) -> DocumentReading:
    meta, data = documents.read(document_id, "read-data", "read_data")
    if meta.mime_type not in READABLE:
        raise documents.InvalidDocument("Aquest tipus de document encara no es pot llegir: només PDF i Word")
    return read_text(extract_text(data, meta.mime_type))
