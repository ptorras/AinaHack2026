from fastapi import APIRouter, HTTPException

from app.cases import service
from app.schemas import Case, CaseCreate, CaseUpdate

router = APIRouter(prefix="/cases", tags=["cases"])


@router.get("", response_model=list[Case])
def list_cases(procedure_id: str | None = None):
    return service.list_cases(procedure_id)


@router.post("", response_model=Case, status_code=201)
def create(data: CaseCreate):
    return service.create_case(data)


@router.get("/{case_id}", response_model=Case)
def get(case_id: int):
    case = service.get_case(case_id)
    if case is None:
        raise HTTPException(404, "Case not found")
    return case


@router.patch("/{case_id}", response_model=Case)
def update(case_id: int, patch: CaseUpdate):
    return service.update_case(case_id, patch)
