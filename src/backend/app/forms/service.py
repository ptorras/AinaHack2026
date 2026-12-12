"""Public interface of the forms package: store/download forms, inspect, map, fill."""

import os
import re
import ssl
import tempfile
import uuid
from pathlib import Path

import httpx
import truststore

from app.config import get_settings
from app.schemas import FillPlan, FormField, FormRef

_KINDS = {".pdf": "pdf", ".docx": "docx", ".xlsx": "xlsx"}
_REF = re.compile(r"^[0-9a-f]{32}\.(pdf|docx|xlsx)$")
MAX_UPLOAD = 20 * 1024 * 1024
# fetch_form only downloads public forms from these domains (and their subdomains), so the
# backend cannot be used to reach arbitrary or internal hosts.
FETCH_HOSTS = ("gencat.cat",)
FETCH_TIMEOUT = 20.0
_MAX_REDIRECTS = 5


class FetchError(Exception):
    """The remote server failed or is unreachable (the API answers 502)."""


def _forms_dir() -> Path:
    d = get_settings().data_path / "forms"
    d.mkdir(exist_ok=True)
    return d


def store_upload(filename: str, content: bytes) -> FormRef:
    """Store a form file under data/forms/<uuid><ext>. The ref is that file name. PDFs get
    `pdf_kind`, which tells the UI how the form can be filled."""
    ext = Path(filename).suffix.lower()
    if ext not in _KINDS:
        raise ValueError(f"Unsupported form type '{ext}': use PDF, DOCX or XLSX")
    if len(content) > MAX_UPLOAD:
        raise ValueError("File too large")
    if ext == ".pdf" and not content.startswith(b"%PDF"):
        raise ValueError("The file is not a PDF")
    if ext == ".pdf":
        from app.forms.xfa import prepare

        # XFA forms: so that the viewer can save every field (#165).
        content = prepare(content) or content
    ref = f"{uuid.uuid4().hex}{ext}"
    path = _forms_dir() / ref
    path.write_bytes(content)
    form = FormRef(kind=_KINDS[ext], ref=ref)
    if form.kind == "pdf":
        from app.forms.pdf import PdfAdapter

        try:
            form.pdf_kind = PdfAdapter().kind(path)
        except Exception:  # noqa: BLE001 — pypdf raises many types on broken files
            path.unlink()
            raise ValueError("The PDF could not be read") from None
    return form


MEDIA_TYPES = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}


def stored_path(ref: str) -> Path:
    """Path of a stored form. ValueError for a malformed ref, FileNotFoundError if absent."""
    if not _REF.match(ref):  # also rules out path traversal
        raise ValueError("Unknown form reference")
    path = _forms_dir() / ref
    if not path.is_file():
        raise FileNotFoundError(ref)
    return path


_PREPARED: set[str] = set()  # refs checked by prepare_stored in this process


def prepare_stored(path: Path) -> None:
    """Prepare a stored XFA form in place (#165), once: forms stored before preparation existed.
    Idempotent: a prepared form is left as it is."""
    if path.suffix != ".pdf" or path.name in _PREPARED:
        return
    from app.forms.xfa import prepare

    if (prepared := prepare(path.read_bytes())) is not None:
        path.write_bytes(prepared)
    _PREPARED.add(path.name)


def _path(form: FormRef) -> Path:
    return stored_path(form.ref)


def _check_url(url: httpx.URL) -> None:
    host = (url.host or "").lower()
    if url.scheme not in ("http", "https") or not any(
        host == h or host.endswith("." + h) for h in FETCH_HOSTS
    ):
        raise ValueError(f"Only links on {', '.join(FETCH_HOSTS)} can be fetched")


def _client() -> httpx.Client:
    # The OS trust store, not certifi alone (#192): some gencat.cat servers (e.g.
    # agenciahabitatge.gencat.cat) omit their intermediate certificate. Browsers and the OS
    # complete the chain; certifi cannot, and every download failed with CERTIFICATE_VERIFY_FAILED.
    verify = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    return httpx.Client(timeout=FETCH_TIMEOUT, follow_redirects=False, verify=verify)


def fetch_form(url: str) -> FormRef:
    """Download a PDF form linked from the catalogue (canal_presencial_formulari_2). Many of
    those links lead to HTML pages or dead ends: anything that is not a PDF is refused.
    Redirects are followed by hand so each hop is checked against FETCH_HOSTS."""
    target = httpx.URL(url)
    try:
        with _client() as client:
            for _ in range(_MAX_REDIRECTS + 1):
                _check_url(target)
                with client.stream("GET", target) as res:
                    if res.is_redirect:
                        target = target.join(res.headers["location"])
                        continue
                    if res.status_code >= 400:
                        raise ValueError(f"The link returned HTTP {res.status_code}")
                    content = bytearray()
                    for chunk in res.iter_bytes():
                        content += chunk
                        if len(content) > MAX_UPLOAD:
                            raise ValueError("File too large")
                    break
            else:
                raise ValueError("Too many redirects")
    except httpx.InvalidURL:
        raise ValueError("Invalid link") from None
    except httpx.HTTPError as e:
        raise FetchError(f"Could not download the form: {type(e).__name__}") from None
    if not content.startswith(b"%PDF"):
        raise ValueError("The link does not lead to a PDF")
    return store_upload("form.pdf", bytes(content))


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
    """Server-side fill of an AcroForm PDF: consent.redeem → vault.resolve_values → merge the
    user's typed `answers` (they win over a vault value for the same field: latest explicit
    input) → adapter.fill. Returns a temporary file the caller sends and then deletes: filled
    forms hold plaintext personal data and are not kept.

    Raises PermissionError (token), FileNotFoundError, ValueError (not fillable here, unknown
    field) or NotImplementedError (no adapter). Messages never contain values. The token is
    consumed even when the form turns out not to be fillable here: the UI routes by
    `FormRef.pdf_kind` and should only call this for acroform PDFs."""
    from app.vault import consent
    from app.vault import service as vault

    grant = consent.redeem(consent_token)
    form = grant.form
    path = _path(form)
    if form.kind != "pdf":
        raise NotImplementedError(f"No fill adapter for {form.kind} yet")
    from app.forms.pdf import PdfAdapter

    adapter = PdfAdapter()
    if (kind := adapter.kind(path)) != "acroform":
        raise ValueError(f"A {kind} PDF cannot be filled on the server")
    values = vault.resolve_values(grant, action="fill_pdf", purpose=f"form:{form.ref}")
    values.update(answers or {})
    fd, out = tempfile.mkstemp(prefix="filled-", suffix=".pdf")
    os.close(fd)
    out_path = Path(out)
    try:
        return adapter.fill(path, values, out_path)
    except BaseException:
        out_path.unlink(missing_ok=True)
        raise
