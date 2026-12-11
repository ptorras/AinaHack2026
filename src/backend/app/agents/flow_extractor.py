"""Flow extraction (D1): free-text modality fields → validated ProcedureFlow.

Use `llm.extraction_model()` with `reasoning_effort="none"`. Put the JSON schema in the prompt
(prelude-9b: strict `response_format=json_schema` yields malformed JSON; alia-40b: strict
`json_schema` works but ~9 s). Bare `json_object` invents keys: don't. Validate with Pydantic, retry
once on validation error, and return None on failure (catalogue.flows then falls back to the raw flow). Only public
catalogue text goes into this prompt."""

from app.schemas import Modality, ProcedureDetail, ProcedureFlow


def extract_flow(procedure: ProcedureDetail, modality: Modality) -> ProcedureFlow | None:
    raise NotImplementedError
