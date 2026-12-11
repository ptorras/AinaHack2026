"""Public interface of the vault package.

Two kinds of functions:
- Metadata functions (`list_keys`, `taxonomy`): safe for agent tools.
- Value functions (`create`, `update`, `reveal`, `resolve_values`): UI/extension/forms only.
  These require an unlocked vault and write to the audit log. Agent tools must never call them.

Entries are identified by `id`; `key` is unique (the vault holds one person's data).
"""

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import AppSession
from app.schemas import (
    RevealedValue,
    TaxonomyKey,
    VaultEntryUpdate,
    VaultEntryWrite,
    VaultKeyMeta,
)
from app.vault import consent, crypto, session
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


def _encrypt(key: bytes, row_key: str, value: str) -> bytes:
    return crypto.encrypt(key, value.encode("utf-8"), crypto.entry_ad(row_key))


def _decrypt(key: bytes, row: VaultEntry) -> str:
    return crypto.decrypt(key, row.value_ciphertext, crypto.entry_ad(row.key)).decode()


def _audit(db: Session, entry_id: int, action: str, purpose: str = "") -> None:
    db.add(AuditLog(at=_now(), entry_id=entry_id, action=action, purpose=purpose))


def list_keys() -> list[VaultKeyMeta]:
    """Metadata only. Works while locked (metadata is not encrypted)."""
    with AppSession() as db:
        return [_meta(row) for row in db.scalars(select(VaultEntry).order_by(VaultEntry.key))]


def create(entry: VaultEntryWrite) -> VaultKeyMeta:
    """Default `description` to the taxonomy description when not given."""
    from app.vault.taxonomy import BY_KEY

    key = session.current_key()
    with AppSession() as db:
        if db.scalars(select(VaultEntry.id).where(VaultEntry.key == entry.key)).first() is not None:
            raise EntryExists(f"Ja hi ha una dada amb la clau {entry.key}")
        description = entry.description
        if description is None:
            description = BY_KEY[entry.key].description if entry.key in BY_KEY else ""
        now = _now()
        row = VaultEntry(
            key=entry.key,
            value_type=entry.value_type,
            value_ciphertext=_encrypt(key, entry.key, entry.value),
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
            row.value_ciphertext = _encrypt(key, row.key, patch.value)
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


def keys_with_values(keys: set[str]) -> set[str]:
    """Which of these keys exist and hold a value. Metadata only."""
    with AppSession() as db:
        rows = db.scalars(select(VaultEntry).where(VaultEntry.key.in_(keys)))
        return {row.key for row in rows if row.value_ciphertext}


def _render(item: consent.GrantItem, values: dict[str, str]) -> str:
    """The field's value from its keys' plaintexts. Plain items use their single key; #74
    replaces this with `forms.template.render` for composite fields."""
    return values[item.keys[0]]


def resolve_values(grant: consent.ConsentGrant, action: str, purpose: str) -> dict[str, str]:
    """field_id → plaintext for the approved items of a redeemed grant (`consent.redeem`).
    Called by forms/ and the extension endpoint, never by agent tools. Each entry is decrypted
    once and audited once. A field whose entry was deleted or emptied since consent is left
    out: the caller treats it as unfilled."""
    key = session.current_key()
    needed = {k for item in grant.items for k in item.keys}
    with AppSession() as db:
        rows = db.scalars(select(VaultEntry).where(VaultEntry.key.in_(needed))).all()
        values = {row.key: _decrypt(key, row) for row in rows if row.value_ciphertext}
        for row in rows:
            if row.key in values:
                _audit(db, row.id, action, purpose)
        db.commit()
    return {
        item.field_id: _render(item, values)
        for item in grant.items
        if all(k in values for k in item.keys)
    }
