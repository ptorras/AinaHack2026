from fastapi import APIRouter, UploadFile
from fastapi.responses import FileResponse

from app.forms import service
from app.schemas import ConsentToken, FillConsent, FillPlan, FillRequest, FormField, FormRef
from app.vault import consent

router = APIRouter(prefix="/forms", tags=["forms"])


@router.post("/upload", response_model=FormRef)
async def upload(file: UploadFile):
    return service.store_upload(file.filename or "form", await file.read())


@router.post("/fetch", response_model=FormRef)
def fetch(url: str):
    return service.fetch_form(url)


@router.post("/inspect", response_model=list[FormField])
def inspect(form: FormRef):
    return service.inspect(form)


@router.post("/map", response_model=FillPlan)
def map_fields(form: FormRef, fields: list[FormField]):
    return service.propose_plan(form, fields)


@router.post("/consent", response_model=ConsentToken)
def give_consent(body: FillConsent):
    """Called by the UI when the user approves the list of entries to insert."""
    return consent.issue(body)


@router.post("/fill")
def fill(body: FillRequest):
    path = service.fill(body.consent_token)
    return FileResponse(path, filename=path.name)
