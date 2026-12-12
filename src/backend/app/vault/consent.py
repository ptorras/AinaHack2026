"""Consent tokens for fills (D6). The UI shows the user the list of entries a FillPlan will
use; on approval the backend issues a short-lived single-use token bound to the approved
plan items. Only a valid token lets `resolve_values` decrypt anything for a fill.

The token is bound to a frozen copy of the approved items, validated against the vault at
issue time, never to the plan the client sends later. It dies on first use, after
`consent_ttl_seconds`, and when the vault session that issued it ends (lock, idle, unlock).
Grants live in process memory only, like the vault key (single local user)."""

import secrets
import threading
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from app.config import get_settings
from app.forms import template
from app.schemas import ConsentToken, FillConsent, FillPlanItem, FormRef
from app.vault import session


class ConsentError(ValueError):
    """The consent request is malformed or names entries that cannot be released."""


@dataclass(frozen=True)
class GrantItem:
    field_id: str
    keys: tuple[str, ...]  # vault keys the field's value is built from; one for a plain item
    template: str | None = None  # composite field (#74), validated at issue; None: keys[0] as is
    required: tuple[str, ...] = ()  # keys that must have a value (all of them for a plain item)


@dataclass(frozen=True)
class ConsentGrant:
    form: FormRef
    items: tuple[GrantItem, ...]
    expires_at: datetime
    epoch: int


_lock = threading.Lock()
_grants: dict[str, ConsentGrant] = {}


def _now() -> datetime:
    return datetime.now(UTC)


def issue(consent: FillConsent) -> ConsentToken:
    """Validate the approval and store a grant for exactly the approved items.
    Raises VaultLocked if locked, ConsentError if the approval is invalid."""
    from app.vault.service import keys_with_values

    session.current_key()  # consent means the user is here, with the vault open
    approved = consent.approved_field_ids
    if not approved:
        raise ConsentError("No s'ha aprovat cap camp")
    if len(set(approved)) != len(approved):
        raise ConsentError("Camps aprovats duplicats")
    by_field = {}
    for item in consent.plan.items:
        by_field.setdefault(item.field_id, item)
    unknown = [f for f in approved if f not in by_field]
    if unknown:
        raise ConsentError(f"Camps aprovats que no són al pla: {', '.join(unknown)}")
    items = tuple(_grant_item(by_field[f]) for f in approved)
    needed = {k for item in items for k in item.required}
    absent = sorted(needed - keys_with_values(needed))
    if absent:
        raise ConsentError(f"Dades inexistents o buides: {', '.join(absent)}")

    now = _now()
    grant = ConsentGrant(
        form=consent.plan.form,
        items=items,
        expires_at=now + timedelta(seconds=get_settings().consent_ttl_seconds),
        epoch=session.epoch(),
    )
    token = secrets.token_urlsafe(32)
    with _lock:
        for t in [t for t, g in _grants.items() if g.expires_at <= now]:
            del _grants[t]
        _grants[token] = grant
    return ConsentToken(token=token, expires_at=grant.expires_at)


def _grant_item(item: FillPlanItem) -> GrantItem:
    """Freeze one approved plan item. A template is re-validated against the key catalogue: the
    plan comes from the client, and only known keys and filters may reach `resolve_values`."""
    from app.vault import catalog

    if not item.template:
        return GrantItem(item.field_id, (item.vault_key,), None, (item.vault_key,))
    try:
        t = template.validate(item.template, {d.key for d in catalog.catalog()})
    except template.TemplateError as e:
        raise ConsentError(f"Plantilla no vàlida per a {item.field_id}: {e}") from None
    return GrantItem(item.field_id, tuple(t.keys), t.source, tuple(t.required_keys))


def redeem(token: str) -> ConsentGrant:
    """Consume the token (single use, even when the check fails). Raises PermissionError if
    it is unknown, used, expired, or from a vault session that has ended."""
    with _lock:
        grant = _grants.pop(token, None)
    if grant is None or grant.expires_at <= _now() or grant.epoch != session.epoch():
        raise PermissionError("Consentiment invàlid o caducat")
    return grant


def clear() -> None:
    """Drop every outstanding grant (tests, shutdown)."""
    with _lock:
        _grants.clear()
