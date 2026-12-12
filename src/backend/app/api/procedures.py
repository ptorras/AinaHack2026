from fastapi import APIRouter, HTTPException, Query

from app.catalogue import service
from app.catalogue.search import SearchFilters
from app.schemas import CategoryNode, ProcedureDetail, ProcedureFlow, ProcedureSummary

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


@router.get("/categories", response_model=list[CategoryNode])
def categories():
    return service.category_tree()


@router.get("/{procedure_id}", response_model=ProcedureDetail)
def detail(procedure_id: str):
    procedure = service.get_procedure(procedure_id)
    if procedure is None:
        raise HTTPException(404, "Procedure not found")
    return procedure


@router.get("/{procedure_id}/flow", response_model=ProcedureFlow)
def flow(procedure_id: str, modality: str | None = None):
    try:
        return service.get_flow(procedure_id, modality)
    except LookupError as e:
        raise HTTPException(404, str(e)) from None
