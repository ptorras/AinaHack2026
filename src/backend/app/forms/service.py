"""Public interface of the forms package: store/download forms, inspect, map, fill."""

import re
import uuid
from pathlib import Path

from app.config import get_settings
from app.schemas import FillPlan, FormField, FormRef

_KINDS = {".pdf": "pdf", ".docx": "docx", ".xlsx": "xlsx"}
_REF = re.compile(r"^[0-9a-f]{32}\.(pdf|docx|xlsx)$")
MAX_UPLOAD = 20 * 1024 * 1024


def _forms_dir() -> Path:
    d = get_settings().data_path / "forms"
    d.mkdir(exist_ok=True)
    return d


def store_upload(filename: str, content: bytes) -> FormRef:
    """Store a form file under data/forms/<uuid><ext>. The ref is that file name."""
    ext = Path(filename).suffix.lower()
    if ext not in _KINDS:
        raise ValueError(f"Unsupported form type '{ext}': use PDF, DOCX or XLSX")
    if len(content) > MAX_UPLOAD:
        raise ValueError("File too large")
    ref = f"{uuid.uuid4().hex}{ext}"
    (_forms_dir() / ref).write_bytes(content)
    return FormRef(kind=_KINDS[ext], ref=ref)


def _path(form: FormRef) -> Path:
    if not _REF.match(form.ref):  # also rules out path traversal
        raise ValueError("Unknown form reference")
    path = _forms_dir() / form.ref
    if not path.is_file():
        raise FileNotFoundError(form.ref)
    return path


def fetch_form(url: str) -> FormRef:
    """Download a form linked from the catalogue (e.g. canal_presencial_formulari_2)."""
    raise NotImplementedError


def inspect(form: FormRef) -> list[FormField]:
    """Fields without values (D6). XFA and flat PDFs give [] here: XFA is read in the browser."""
    if form.kind == "web":
        raise ValueError("Web forms are inspected by the extension")
    path = _path(form)
    if form.kind == "pdf":
        from app.forms.pdf import PdfAdapter

        return PdfAdapter().inspect(path)
    if form.kind == "docx":
        from app.forms.office import DocxAdapter

        return DocxAdapter().inspect(path)
    raise NotImplementedError(f"No adapter for {form.kind} yet")


def propose_plan(form: FormRef, fields: list[FormField]) -> FillPlan:
    """Delegates to agents.mapping. Value-free by construction."""
    from app.agents import mapping

    return mapping.propose_fill_plan(form, fields)


def fill(consent_token: str, answers: dict[str, str] | None = None) -> Path:
    """consent.redeem → vault.resolve_values(grant, action='fill_pdf') → merge `answers` (values the
    user typed for fields the vault could not fill, D7; never logged or stored) → adapter.fill →
    stored output file. See /forms/fill-values for the redeem/resolve part."""
    raise NotImplementedError
