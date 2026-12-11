"""Public interface of the cases package."""

from app.schemas import Case, CaseCreate, CaseUpdate


def list_cases(procedure_id: str | None = None) -> list[Case]:
    raise NotImplementedError


def create_case(data: CaseCreate) -> Case:
    """Title defaults to the procedure title + year. With previous_case_id, copy the modality."""
    raise NotImplementedError


def get_case(case_id: int) -> Case | None:
    raise NotImplementedError


def update_case(case_id: int, patch: CaseUpdate) -> Case:
    raise NotImplementedError
