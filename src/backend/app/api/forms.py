from fastapi import APIRouter, HTTPException, UploadFile
from fastapi.responses import FileResponse

from app.forms import service
from app.schemas import (
    ConsentToken,
    ExplainRequest,
    FieldAnswer,
    FieldExplanations,
    FieldQuestion,
    FillConsent,
    FillPlan,
    FormField,
    FormFillRequest,
    FormRef,
)
from app.vault import consent

router = APIRouter(prefix="/forms", tags=["forms"])


@router.post("/upload", response_model=FormRef)
async def upload(file: UploadFile):
    try:
        return service.store_upload(file.filename or "form", await file.read())
    except ValueError as e:
        raise HTTPException(400, str(e)) from None


@router.post("/fetch", response_model=FormRef)
def fetch(url: str):
    return service.fetch_form(url)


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


@router.post("/map", response_model=FillPlan)
def map_fields(form: FormRef, fields: list[FormField]):
    return service.propose_plan(form, fields)


@router.post("/consent", response_model=ConsentToken)
def give_consent(body: FillConsent):
    """Called by the UI when the user approves the list of entries to insert."""
    return consent.issue(body)


@router.post("/fill")
def fill(body: FormFillRequest):
    path = service.fill(body.consent_token, body.answers)
    return FileResponse(path, filename=path.name)
