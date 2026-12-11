"""Structured procedure flows (D1).

Resolution order for (procedure_id, modality_id):
1. A curated JSON file in `catalogue/curated/{procedure_id}.json` (hero procedures).
2. A cached LLM extraction in the `flows` table.
3. A fresh LLM extraction from the modality's free text (documentation, requirements, steps,
   channels), validated against `ProcedureFlow` and cached.
4. Fallback: a `raw` flow built directly from the dataset steps without requirements.
"""

from app.schemas import ProcedureDetail, ProcedureFlow


def raw_flow(procedure: ProcedureDetail, modality_id: str) -> ProcedureFlow:
    """Linear flow from dataset steps; each step's form links become FORM requirements."""
    raise NotImplementedError


def get_flow(procedure_id: str, modality_id: str | None = None) -> ProcedureFlow:
    """Default modality: the first one. Never raises on LLM failure; falls back to raw_flow."""
    raise NotImplementedError
