"""Public interface of the catalogue package. Routers and agent tools call only these."""

from app.catalogue.search import SearchFilters
from app.schemas import CategoryNode, ProcedureDetail, ProcedureFlow, ProcedureSummary
from app.search.text import fold


def search_procedures(
    query: str | None, filters: SearchFilters, limit: int = 20
) -> list[ProcedureSummary]:
    from app.catalogue import search

    return search.search(query, filters, limit)


def category_tree() -> list[CategoryNode]:
    """Tree built from all category paths, with procedure counts per node.

    A procedure counts once per node, even when two of its paths share that node. Older editions
    of a yearly call are not counted, as search shows only the latest one. Nodes are sorted by
    name (accents ignored).
    """
    from app.catalogue.models import Procedure
    from app.db import CatalogueSession

    members: dict[tuple[str, ...], set[str]] = {}
    with CatalogueSession() as db:
        rows = db.query(Procedure.id, Procedure.categories, Procedure.latest_edition).all()
    for pid, paths, latest in rows:
        if latest and latest != pid:
            continue
        for path in paths or []:
            for depth in range(1, len(path) + 1):
                members.setdefault(tuple(path[:depth]), set()).add(pid)

    def children_of(prefix: tuple[str, ...]) -> list[CategoryNode]:
        keys = [k for k in members if len(k) == len(prefix) + 1 and k[: len(prefix)] == prefix]
        return [
            CategoryNode(name=k[-1], path=list(k), count=len(members[k]), children=children_of(k))
            for k in sorted(keys, key=lambda k: fold(k[-1]))
        ]

    return children_of(())


def get_procedure(procedure_id: str) -> ProcedureDetail | None:
    """The stored detail of one procedure, or None if the id is not in the catalogue."""
    from app.catalogue.models import Procedure
    from app.db import CatalogueSession

    with CatalogueSession() as db:
        row = db.get(Procedure, procedure_id)
        detail = row.detail if row is not None else None
    if detail is None:
        return None
    from app.catalogue.ingest import normalise

    return normalise(ProcedureDetail.model_validate(detail))


def get_flow(procedure_id: str, modality_id: str | None = None) -> ProcedureFlow:
    """Raises LookupError for an unknown procedure or modality."""
    from app.catalogue import flows

    return flows.get_flow(procedure_id, modality_id)


def get_flows(procedure_id: str) -> list[ProcedureFlow]:
    """Every modality's flow, in the procedure's order (#133: the graph shows them as branches).

    Raises LookupError for an unknown procedure.
    """
    procedure = get_procedure(procedure_id)
    if procedure is None:
        raise LookupError(f"unknown procedure {procedure_id!r}")
    return [get_flow(procedure_id, m.id) for m in procedure.modalities]
