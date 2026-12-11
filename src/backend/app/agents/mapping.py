"""Mapping agent (D6): FormField[] + vault key metadata + taxonomy → FillPlan.

Inputs to the model: field labels/context/options and taxonomy + existing key metadata. No
values. Output is validated: unknown keys are dropped, and fields that map to a taxonomy key the
user has no entry for go to `missing`. A deterministic exact-label matcher runs first, so the
LLM only handles the leftovers (cheaper and more predictable).

Model notes (spike #8): `llm.chat_model()` (prelude-9b, 8/8 fields, ~2 s) with
`reasoning_effort="none"`, JSON schema in the system prompt, Pydantic validation, one retry."""

from app.schemas import FillPlan, FormField, FormRef


def propose_fill_plan(form: FormRef, fields: list[FormField]) -> FillPlan:
    raise NotImplementedError
