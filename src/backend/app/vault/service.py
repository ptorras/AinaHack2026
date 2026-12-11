"""Public interface of the vault package.

Two kinds of functions:
- Metadata functions (`list_keys`, `taxonomy`): safe for agent tools.
- Value functions (`create`, `update`, `reveal`, `resolve_values`): UI/extension/forms only.
  These require an unlocked vault and write to the audit log. Agent tools must never call them.

Entries are identified by `id`; (`key`, `subject`) is unique.
"""

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import AppSession
from app.schemas import (
    FillConsent,
    RevealedValue,
    TaxonomyKey,
    VaultEntryUpdate,
    VaultEntryWrite,
    VaultKeyMeta,
)
from app.vault import crypto, session
from app.vault.models import AuditLog, VaultEntry


class EntryNotFound(LookupError):
    pass


class EntryExists(ValueError):
    pass


def taxonomy() -> list[TaxonomyKey]:
    from app.vault.taxonomy import TAXONOMY

    return TAXONOMY


def _now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)  # stored naive, always UTC


def _meta(row: VaultEntry) -> VaultKeyMeta:
    return VaultKeyMeta(
        id=row.id,
        key=row.key,
        subject=row.subject,
        value_type=row.value_type,
        description=row.description,
        created_at=row.created_at.replace(tzinfo=UTC),
        expires_at=row.expires_at,
        source=row.source,
        has_value=bool(row.value_ciphertext),
    )


def _get(db: Session, entry_id: int) -> VaultEntry:
    row = db.get(VaultEntry, entry_id)
    if row is None:
        raise EntryNotFound(entry_id)
    return row


def _encrypt(key: bytes, row_key: str, subject: str, value: str) -> bytes:
    return crypto.encrypt(key, value.encode("utf-8"), crypto.entry_ad(row_key, subject))


def _decrypt(key: bytes, row: VaultEntry) -> str:
    return crypto.decrypt(key, row.value_ciphertext, crypto.entry_ad(row.key, row.subject)).decode()


def _audit(db: Session, entry_id: int, action: str, purpose: str = "") -> None:
    db.add(AuditLog(at=_now(), entry_id=entry_id, action=action, purpose=purpose))


def list_keys(subject: str | None = None) -> list[VaultKeyMeta]:
    """Metadata only. Works while locked (metadata is not encrypted)."""
    query = select(VaultEntry).order_by(VaultEntry.key, VaultEntry.subject)
    if subject is not None:
        query = query.where(VaultEntry.subject == subject)
    with AppSession() as db:
        return [_meta(row) for row in db.scalars(query)]


def create(entry: VaultEntryWrite) -> VaultKeyMeta:
    """Default `description` to the taxonomy description when not given."""
    from app.vault.taxonomy import BY_KEY

    key = session.current_key()
    with AppSession() as db:
        exists = db.scalars(
            select(VaultEntry.id).where(VaultEntry.key == entry.key, VaultEntry.subject == entry.subject)
        ).first()
        if exists is not None:
            raise EntryExists(f"{entry.key} already exists for {entry.subject}")
        description = entry.description
        if description is None:
            description = BY_KEY[entry.key].description if entry.key in BY_KEY else ""
        now = _now()
        row = VaultEntry(
            key=entry.key,
            subject=entry.subject,
            value_type=entry.value_type,
            value_ciphertext=_encrypt(key, entry.key, entry.subject, entry.value),
            description=description,
            created_at=now,
            updated_at=now,
            expires_at=entry.expires_at,
            source=entry.source,
        )
        db.add(row)
        db.commit()
        return _meta(row)


def update(entry_id: int, patch: VaultEntryUpdate) -> VaultKeyMeta:
    """Only fields present in the request change; an explicit null `expires_at` clears it."""
    key = session.current_key()
    fields = patch.model_fields_set
    with AppSession() as db:
        row = _get(db, entry_id)
        if "value" in fields and patch.value is not None:
            row.value_ciphertext = _encrypt(key, row.key, row.subject, patch.value)
        if "description" in fields and patch.description is not None:
            row.description = patch.description
        if "expires_at" in fields:
            row.expires_at = patch.expires_at
        row.updated_at = _now()
        db.commit()
        return _meta(row)


def delete(entry_id: int) -> None:
    session.current_key()  # deleting is a write: require an unlocked vault
    with AppSession() as db:
        db.delete(_get(db, entry_id))
        db.commit()


def reveal(entry_id: int) -> RevealedValue:
    """User explicitly asked to see a value in the Vault tab. Audited as 'reveal'."""
    key = session.current_key()
    with AppSession() as db:
        row = _get(db, entry_id)
        value = _decrypt(key, row)
        _audit(db, row.id, "reveal", "vault-tab")
        db.commit()
    return RevealedValue(id=entry_id, value=value)


def resolve_values(consent: FillConsent, action: str, purpose: str) -> dict[str, str]:
    """field_id → plaintext, only for approved items. Called by forms/ and the extension
    endpoint after consent.redeem(). Audited once per entry."""
    raise NotImplementedError
