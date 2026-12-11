"""Public interface of the forms package: store/download forms, inspect, map, fill."""

from pathlib import Path

from app.schemas import FillPlan, FormField, FormRef


def store_upload(filename: str, content: bytes) -> FormRef:
    raise NotImplementedError


def fetch_form(url: str) -> FormRef:
    """Download a form linked from the catalogue (e.g. canal_presencial_formulari_2)."""
    raise NotImplementedError


def inspect(form: FormRef) -> list[FormField]:
    raise NotImplementedError


def propose_plan(form: FormRef, fields: list[FormField]) -> FillPlan:
    """Delegates to agents.mapping. Value-free by construction."""
    from app.agents import mapping

    return mapping.propose_fill_plan(form, fields)


def fill(consent_token: str) -> Path:
    """consent.redeem → vault.resolve_values → adapter.fill → stored output file."""
    raise NotImplementedError
