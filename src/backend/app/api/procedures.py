from fastapi import APIRouter, HTTPException, Query

from app.catalogue import service
from app.catalogue.search import SearchFilters
from app.schemas import (
    CategoryNode,
    FinderResult,
    FindRequest,
    ProcedureDetail,
    ProcedureFlow,
    ProcedureSummary,
)

router = APIRouter(prefix="/procedures", tags=["procedures"])


@router.get("", response_model=list[ProcedureSummary])
def search(
    q: str | None = None,
    category: list[str] | None = Query(None, description="Category path, repeated"),
    profile: str | None = None,
    online: bool | None = None,
    organism: str | None = None,
    tipus: str | None = Query(None, description="Procedure type, e.g. 'Registres'"),
    limit: int = Query(20, le=200),
):
    filters = SearchFilters(
        category=category, profile=profile, online=online, organism=organism, tipus=tipus
    )
    return service.search_procedures(q, filters, limit)


@router.post("/find", response_model=FinderResult)
def find(body: FindRequest):
    """Procedure finder (#93): a request in the user's own words → up to 3 procedures."""
    from app.agents.procedure_finder import find_procedure

    return find_procedure(body.request)


@router.get("/categories", response_model=list[CategoryNode])
def categories():
    return service.category_tree()


@router.get("/{procedure_id}", response_model=ProcedureDetail)
def detail(procedure_id: str):
    procedure = service.get_procedure(procedure_id)
    if procedure is None:
        raise HTTPException(404, "Procedure not found")
    return procedure


@router.get("/{procedure_id}/flows", response_model=list[ProcedureFlow])
def flows(procedure_id: str):
    """All modalities' flows in one call (#133)."""
    try:
        return service.get_flows(procedure_id)
    except LookupError as e:
        raise HTTPException(404, str(e)) from None


@router.get("/{procedure_id}/flow", response_model=ProcedureFlow)
def flow(procedure_id: str, modality: str | None = None):
    try:
        return service.get_flow(procedure_id, modality)
    except LookupError as e:
        raise HTTPException(404, str(e)) from None
