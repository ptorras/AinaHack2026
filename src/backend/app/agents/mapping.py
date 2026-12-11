"""Mapping agent (D6): FormField[] + vault key metadata + taxonomy → FillPlan.

Inputs to the model: field labels/context/options and taxonomy + existing key metadata. No
values. Output is validated: unknown keys are dropped, and fields that map to a taxonomy key the
user has no entry for go to `missing`. A deterministic exact-label matcher runs first, so the
LLM only handles the leftovers (cheaper and more predictable)."""

from app.schemas import FillPlan, FormField, FormRef


def propose_fill_plan(form: FormRef, fields: list[FormField]) -> FillPlan:
    raise NotImplementedError
