"""Endpoints for the browser extension. Requests must carry the pairing token in the
`X-Extension-Token` header (except /pair)."""

from fastapi import APIRouter, Header

from app.schemas import ExtensionFillValues, FillRequest

router = APIRouter(prefix="/extension", tags=["extension"])


@router.post("/pair")
def pair(code: str) -> dict[str, str]:
    """Exchange the one-time code shown in the web UI for a long-lived extension token."""
    raise NotImplementedError


@router.post("/fill-values", response_model=ExtensionFillValues)
def fill_values(body: FillRequest, x_extension_token: str = Header()):
    """consent.redeem → vault.resolve_values(grant, action='fill_web'), as /forms/fill-values
    does, once pairing (#27) checks the extension token."""
    raise NotImplementedError
