from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response
from starlette.background import BackgroundTask

from app.forms import service
from app.schemas import (
    ConsentToken,
    ExplainRequest,
    ExtensionFillValues,
    FieldAnswer,
    FieldExplanations,
    FieldQuestion,
    FillConsent,
    FillOverview,
    FillOverviewRequest,
    FillPlan,
    FillRequest,
    FormField,
    FormFillRequest,
    FormRef,
)
from app.vault import consent
from app.vault import service as vault

router = APIRouter(prefix="/forms", tags=["forms"])


@router.post("/upload", response_model=FormRef)
async def upload(file: UploadFile):
    try:
        return service.store_upload(file.filename or "form", await file.read())
    except ValueError as e:
        raise HTTPException(400, str(e)) from None


@router.post("/prepare", response_class=Response)
async def prepare(file: UploadFile):
    """#165: a PDF for the workspace viewer with XFA forms prepared so pdf.js can save every
    field (forms/xfa.py). For PDFs not served by /files (a demo copy, a file from the user's
    disk): nothing is stored, the bytes only pass through. Other PDFs come back unchanged."""
    from app.forms.xfa import prepare as prepare_xfa

    data = await file.read(service.MAX_UPLOAD + 1)
    if len(data) > service.MAX_UPLOAD:
        raise HTTPException(400, "File too large")
    if not data.startswith(b"%PDF"):
        raise HTTPException(400, "The file is not a PDF")
    return Response(prepare_xfa(data) or data, media_type="application/pdf")


@router.get("/files/{ref}", response_class=FileResponse)
def stored_file(ref: str):
    """A stored form (from /upload or /fetch) for the workspace viewer (#23). Blank forms only:
    filled copies are never stored."""
    try:
        path = service.stored_path(ref)
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    except FileNotFoundError:
        raise HTTPException(404, "Form not found") from None
    service.prepare_stored(path)  # forms stored before #165
    return FileResponse(path, media_type=service.MEDIA_TYPES[path.suffix])


@router.get("/files/{ref}/word")
def word_file(ref: str, procedure: str | None = None, title: str | None = None):
    """A stored DOCX as a download to open in Word (#106), tagged with its tràmit (custom
    properties AinaProcedure / AinaTitle) so the Word add-in opens the same procedure."""
    try:
        data, name = service.word_download(ref, procedure, title)
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    except FileNotFoundError:
        raise HTTPException(404, "Form not found") from None
    ascii_name = name.encode("ascii", "ignore").decode().replace('"', "") or "formulari.docx"
    return Response(
        data,
        media_type=service.MEDIA_TYPES[".docx"],
        headers={
            "Content-Disposition": f'attachment; filename="{ascii_name}"; '
            f"filename*=UTF-8''{quote(name)}"
        },
    )


@router.post("/fetch", response_model=FormRef)
def fetch(url: str):
    """Download a PDF or Word form from a catalogue link (gencat.cat only)."""
    try:
        return service.fetch_form(url)
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    except service.FetchError as e:
        raise HTTPException(502, str(e)) from None


@router.post("/inspect", response_model=list[FormField])
def inspect(form: FormRef):
    try:
        return service.inspect(form)
    except FileNotFoundError:
        raise HTTPException(404, "Form not found") from None
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    except NotImplementedError as e:
        raise HTTPException(501, str(e)) from None


@router.post("/explain", response_model=FieldExplanations)
def explain(body: ExplainRequest):
    """Plain-language Catalan help per field for the fill panel (#78). Value-free."""
    from app.agents import field_help

    return FieldExplanations(
        explanations=field_help.explain(body.form, body.fields, body.procedure_title)
    )


@router.post("/ask", response_model=FieldAnswer)
def ask(body: FieldQuestion):
    """Single-turn question about one field (#80), until the chat loop (#20) handles it."""
    from app.agents import field_help

    return field_help.ask(body)


@router.post("/overview", response_model=FillOverview)
def overview(body: FillOverviewRequest):
    """The chat's opening guide for the open form (#69): blanks grouped, never values."""
    from app.agents import fill_overview

    return fill_overview.overview(body.fill, body.procedure_title)


@router.post("/map", response_model=FillPlan)
def map_fields(form: FormRef, fields: list[FormField]):
    return service.propose_plan(form, fields)


@router.post("/consent", response_model=ConsentToken)
def give_consent(body: FillConsent):
    """Called by the UI when the user approves the list of entries to insert."""
    try:
        return consent.issue(body)
    except consent.ConsentError as e:
        raise HTTPException(400, str(e)) from None


@router.post("/fill-values", response_model=ExtensionFillValues)
def fill_values(body: FillRequest):
    """Values for the approved fields, for the in-browser PDF viewer (pdf.js applies them).
    Redeems the consent token: a second call with the same token is refused."""
    try:
        grant = consent.redeem(body.consent_token)
    except PermissionError as e:
        raise HTTPException(403, str(e)) from None
    values = vault.resolve_values(grant, action="fill_pdf", purpose=f"form:{grant.form.ref}")
    return ExtensionFillValues(values=values)


@router.post("/fill", response_class=FileResponse)
def fill(body: FormFillRequest):
    """Filled AcroForm PDF for the approved fields plus the user's typed `answers`. Redeems the
    consent token. The file is deleted once sent: nothing filled is kept on the server."""
    try:
        path = service.fill(body.consent_token, body.answers)
    except PermissionError as e:
        raise HTTPException(403, str(e)) from None
    except FileNotFoundError:
        raise HTTPException(404, "Form not found") from None
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    except NotImplementedError as e:
        raise HTTPException(501, str(e)) from None
    return FileResponse(
        path,
        media_type="application/pdf",
        filename="formulari-emplenat.pdf",
        headers={"Cache-Control": "no-store"},
        background=BackgroundTask(Path(path).unlink, missing_ok=True),
    )
