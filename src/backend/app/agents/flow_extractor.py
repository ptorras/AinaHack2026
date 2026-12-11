"""Flow extraction (D1): free-text modality fields → validated ProcedureFlow.

Use JSON-mode / a strict schema in the prompt, validate with Pydantic, retry once on validation
error, and return None on failure (catalogue.flows then falls back to the raw flow). Only public
catalogue text goes into this prompt."""

from app.schemas import Modality, ProcedureDetail, ProcedureFlow


def extract_flow(procedure: ProcedureDetail, modality: Modality) -> ProcedureFlow | None:
    raise NotImplementedError
