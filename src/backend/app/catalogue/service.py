"""Public interface of the catalogue package. Routers and agent tools call only these."""

from app.catalogue.search import SearchFilters
from app.schemas import CategoryNode, ProcedureDetail, ProcedureFlow, ProcedureSummary


def search_procedures(
    query: str | None, filters: SearchFilters, limit: int = 20
) -> list[ProcedureSummary]:
    from app.catalogue import search

    return search.search(query, filters, limit)


def category_tree() -> list[CategoryNode]:
    """Tree built from all category paths, with procedure counts per node."""
    raise NotImplementedError


def get_procedure(procedure_id: str) -> ProcedureDetail | None:
    raise NotImplementedError


def get_flow(procedure_id: str, modality_id: str | None = None) -> ProcedureFlow:
    from app.catalogue import flows

    return flows.get_flow(procedure_id, modality_id)
