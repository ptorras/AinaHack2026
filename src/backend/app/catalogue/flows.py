"""Structured procedure flows (D1).

Resolution order for (procedure_id, modality_id):
1. A curated JSON file in `catalogue/curated/{procedure_id}.json` (hero procedures, #10).
2. A cached LLM extraction in the `flows` table (#9, not implemented yet).
3. A fresh LLM extraction from the modality's free text (documentation, requirements, steps,
   channels), validated against `ProcedureFlow` and cached (#9, not implemented yet).
4. Fallback: a `raw` flow built directly from the dataset steps (`raw_flow`).

A raw flow has one node per dataset step, linked in order. Its requirements come only from the
step's channels, never from free text, so it states nothing the dataset does not:
- a channel with a form link: FORM, with the format guessed from the link;
- an online channel with a link and no form: FORM, format `web` (online submission), unless the
  link is a document (.docx, .pdf…): then that format, named after the file (#106);
- an in-person channel without a form: IN_PERSON;
- any other channel (phone, email, post, video, mobile): INFO.
A node is FORM if it has a form, IN_PERSON if all its channels are in person, INFO otherwise.
"""

import re
from pathlib import Path
from urllib.parse import unquote, urlsplit

from app.catalogue.ingest import direct_form_url
from app.schemas import (
    Channel,
    FlowNode,
    ProcedureDetail,
    ProcedureFlow,
    Requirement,
    RequirementKind,
    Step,
)

CURATED_DIR = Path(__file__).resolve().parent / "curated"

# How a channel is used, as shown to the user (Catalan, like the data).
CHANNEL_LABELS = {
    "internet": "En línia",
    "presencial": "Presencialment",
    "videoatencio": "Per videoatenció",
    "telefonic": "Per telèfon",
    "email": "Per correu electrònic",
    "postal": "Per correu postal",
    "mobil": "Amb el mòbil",
}

# File extensions anywhere in a link (path, query or redirect target), e.g.
# `.../downloadFile.html?idDoc=G346NCTC-057-00.pdf` or `.../document.jsp?doc=7_10232.doc`.
_EXTENSION = re.compile(r"\.(pdf|docx?|odt|rtf|xlsx?|ods|html?|do|jsp|cfm|aspx?|php)(?=$|[?&#/=])")
_FORMATS = {"pdf": "pdf", "doc": "docx", "docx": "docx", "odt": "docx", "rtf": "docx",
            "xls": "xlsx", "xlsx": "xlsx", "ods": "xlsx"}


def guess_form_format(url: str) -> str:
    """pdf, docx, xlsx or web from the link; unknown when it does not say.

    A document extension anywhere in the link wins over a page extension, since download
    pages (`downloadFile.html?idDoc=...pdf`) carry both.
    """
    found = _EXTENSION.findall((url or "").lower())
    for ext in found:
        if ext in _FORMATS:
            return _FORMATS[ext]
    return "web" if found else "unknown"


_DOCUMENT_FORMATS = set(_FORMATS.values())


def _file_name(url: str) -> str:
    """The last path segment of a link (`A1316.docx`), or "" for a query-only link."""
    name = urlsplit(url).path.rstrip("/").rsplit("/", 1)[-1]
    return unquote(name) if _EXTENSION.search(name.lower()) else ""


def _requirement(step: Step, n: int, channel: Channel) -> Requirement:
    rid = f"{step.id}.{n}"
    label = CHANNEL_LABELS.get(channel.kind, channel.kind)
    if channel.form_url:
        return Requirement(
            id=rid,
            kind=RequirementKind.FORM,
            title=channel.form_title or "Formulari",
            description=channel.description,
            form_url=direct_form_url(channel.form_url),
            form_format=guess_form_format(channel.form_url),
            submit_to=label,
        )
    if channel.kind == "internet" and channel.url:
        # Many "online" channels link a form to download (e.g. .../A1316.docx), not a portal.
        fmt = guess_form_format(channel.url)
        document = fmt in _DOCUMENT_FORMATS
        return Requirement(
            id=rid,
            kind=RequirementKind.FORM,
            title=_file_name(channel.url) or "Formulari" if document else "Tramitació en línia",
            description=channel.description,
            form_url=channel.url,
            form_format=fmt if document else "web",
            submit_to=label,
        )
    kind = RequirementKind.IN_PERSON if channel.kind == "presencial" else RequirementKind.INFO
    return Requirement(
        id=rid, kind=kind, title=label, description=channel.description, submit_to=channel.url or label
    )


def _node_kind(step: Step, requirements: list[Requirement]) -> RequirementKind:
    if any(r.kind == RequirementKind.FORM for r in requirements):
        return RequirementKind.FORM
    if step.channels and all(c.kind == "presencial" for c in step.channels):
        return RequirementKind.IN_PERSON
    return RequirementKind.INFO


def raw_flow(procedure: ProcedureDetail, modality_id: str) -> ProcedureFlow:
    """Linear flow from dataset steps; each step's form links become FORM requirements."""
    modality = next((m for m in procedure.modalities if m.id == modality_id), None)
    if modality is None:
        raise LookupError(f"procedure {procedure.id} has no modality {modality_id!r}")
    nodes = []
    for i, step in enumerate(modality.steps):
        requirements = [_requirement(step, n, c) for n, c in enumerate(step.channels, start=1)]
        following = modality.steps[i + 1].id if i + 1 < len(modality.steps) else None
        nodes.append(
            FlowNode(
                step_id=step.id,
                title=step.title,
                kind=_node_kind(step, requirements),
                requirements=requirements,
                next=[following] if following else [],
            )
        )
    return ProcedureFlow(procedure_id=procedure.id, modality_id=modality.id, nodes=nodes, source="raw")


def _curated(procedure_id: str, modality_id: str | None) -> ProcedureFlow | None:
    path = CURATED_DIR / f"{procedure_id}.json"
    if not path.is_file():
        return None
    flow = ProcedureFlow.model_validate_json(path.read_text(encoding="utf-8"))
    return flow if modality_id in (None, flow.modality_id) else None


def get_flow(procedure_id: str, modality_id: str | None = None) -> ProcedureFlow:
    """Default modality: the first one. Never raises on LLM failure; falls back to raw_flow.

    Raises LookupError for an unknown procedure or modality.
    """
    from app.catalogue.service import get_procedure

    procedure = get_procedure(procedure_id)
    if procedure is None:
        raise LookupError(f"procedure {procedure_id!r} not found")
    if not procedure.modalities:
        raise LookupError(f"procedure {procedure_id} has no modalities")
    modality_id = modality_id or procedure.modalities[0].id
    curated = _curated(procedure_id, modality_id)
    if curated is not None:
        return curated.model_copy(update={"source": "curated"})
    return raw_flow(procedure, modality_id)
