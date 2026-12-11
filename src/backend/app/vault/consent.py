"""Consent tokens for fills (D6). The UI shows the user the list of entries a FillPlan will
use; on approval the backend issues a short-lived single-use token bound to the approved
plan items. Only a valid token lets `resolve_values` decrypt anything for a fill."""

from app.schemas import ConsentToken, FillConsent


def issue(consent: FillConsent) -> ConsentToken:
    raise NotImplementedError


def redeem(token: str) -> FillConsent:
    """Consume the token (single use). Raises PermissionError if invalid or expired."""
    raise NotImplementedError
