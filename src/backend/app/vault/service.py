"""Public interface of the vault package.

Two kinds of functions:
- Metadata functions (`list_keys`, `taxonomy`, and the reads in `catalog`): safe for agent tools.
- Value functions (`create`, `update`, `reveal`, `resolve_values`): UI/extension/forms only.
  These require an unlocked vault and write to the audit log. Agent tools must never call them.

Entries are identified by `id`; `key` is unique (the vault holds one person's data) and must be
defined in the key catalogue (catalog.py, #84). Label and description belong to the key.
"""

from datetime import UTC, date, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import AppSession
from app.schemas import (
    RevealedValue,
    TaxonomyKey,
    VaultEntryUpdate,
    VaultEntryWrite,
    VaultKeyMeta,
    VaultKeyStatus,
)
from app.vault import catalog, consent, crypto, session
from app.vault.models import AuditLog, VaultEntry, VaultKey


class EntryNotFound(LookupError):
    pass


class EntryExists(ValueError):
    pass


class InvalidEntry(ValueError):
    """The entry does not fit its key (undefined key, wrong value type): 422."""


def taxonomy() -> list[TaxonomyKey]:
    """Active key definitions in the pre-#84 shape (`description` = label). Kept for
    `/vault/taxonomy` until every client reads `/vault/catalog`."""
    return [TaxonomyKey(key=d.key, description=d.label, value_type=d.value_type) for d in catalog.catalog()]


def _now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)  # stored naive, always UTC


def _meta(row: VaultEntry, key: VaultKey | None) -> VaultKeyMeta:
    return VaultKeyMeta(
        id=row.id,
        key=row.key,
        value_type=row.value_type,
        label=key.label if key else "",
        description=key.description if key else "",
        created_at=row.created_at.replace(tzinfo=UTC),
        expires_at=row.expires_at,
        source=row.source,
        source_document_id=row.source_document_id,
        has_value=bool(row.value_ciphertext),
    )


def _get(db: Session, entry_id: int) -> VaultEntry:
    row = db.get(VaultEntry, entry_id)
    if row is None:
        raise EntryNotFound(entry_id)
    return row


def _encrypt(key: bytes, row_key: str, value: str) -> bytes:
    return crypto.encrypt(key, value.encode("utf-8"), crypto.entry_ad(row_key))


def decrypt_value(key: bytes, row: VaultEntry) -> str:
    return crypto.decrypt(key, row.value_ciphertext, crypto.entry_ad(row.key)).decode()


_decrypt = decrypt_value


def _check_value(db: Session, value_type: str, value: str) -> None:
    """A `file` value is the id of a stored document (#67)."""
    from app.vault import documents

    if value_type == "file" and not (value.isdigit() and documents.exists(db, int(value))):
        raise InvalidEntry("El valor d'una dada de tipus fitxer ha de ser un document del dipòsit")


def _audit(db: Session, entry_id: int, action: str, purpose: str = "") -> None:
    db.add(AuditLog(at=_now(), entry_id=entry_id, action=action, purpose=purpose))


def list_keys() -> list[VaultKeyMeta]:
    """Metadata only. Works while locked (metadata is not encrypted)."""
    with AppSession() as db:
        rows = db.execute(select(VaultEntry, VaultKey).outerjoin(VaultKey, VaultKey.key == VaultEntry.key)
                          .order_by(VaultEntry.key)).all()
        return [_meta(entry, key) for entry, key in rows]


def key_statuses(status: str | None = None, namespace: str | None = None,
                 today: date | None = None) -> list[VaultKeyStatus]:
    """Every active catalogue key with present / missing / expired (#103). Metadata only, works
    while locked. An entry is expired when its expiry date is before `today`."""
    today = today or date.today()
    with AppSession() as db:
        entries = {e.key: e for e in db.scalars(select(VaultEntry))}
    out = []
    for d in catalog.catalog():
        if namespace and d.key.split(".", 1)[0] != namespace:
            continue
        entry = entries.get(d.key)
        expires = entry.expires_at if entry else None
        state = "missing" if entry is None else "expired" if expires and expires < today else "present"
        if status and state != status:
            continue
        out.append(VaultKeyStatus(key=d.key, label=d.label, description=d.description,
                                  value_type=d.value_type, status=state, expires_at=expires))
    return out


def _key_for(db: Session, entry: VaultEntryWrite) -> VaultKey:
    """The definition the entry is written under: its key (following merges), or the inline
    `define` block, created in the caller's transaction."""
    if entry.define is not None:
        if entry.define.key != entry.key:
            raise InvalidEntry(f"La definició és per a {entry.define.key}, no per a {entry.key}")
        if db.get(VaultKey, entry.key) is None:
            origin = "snapshot" if entry.source == "snapshot" else "user"
            return catalog.define_in(db, entry.define, origin)
    try:
        return catalog.resolve_in(db, entry.key)
    except catalog.KeyNotFound:
        raise InvalidEntry(f"La clau {entry.key} no està definida: defineix-la primer") from None


def _check_document(db: Session, document_id: int | None) -> None:
    if document_id is None:
        return
    from app.vault import documents

    if not documents.exists(db, document_id):
        raise InvalidEntry(f"No hi ha cap document {document_id} al dipòsit")


def create(entry: VaultEntryWrite) -> VaultKeyMeta:
    """Write a value under a defined key (or one defined inline). A key that was merged writes
    to the surviving key. The value type is the key's."""
    key = session.current_key()
    with AppSession() as db:
        definition = _key_for(db, entry)
        if entry.value_type is not None and entry.value_type != definition.value_type:
            raise InvalidEntry(f"La clau {definition.key} és de tipus {definition.value_type}, "
                               f"no {entry.value_type.value}")
        if db.scalars(select(VaultEntry.id).where(VaultEntry.key == definition.key)).first() is not None:
            raise EntryExists(f"Ja hi ha una dada amb la clau {definition.key}")
        _check_value(db, definition.value_type, entry.value)
        _check_document(db, entry.source_document_id)
        now = _now()
        row = VaultEntry(
            key=definition.key,
            value_type=definition.value_type,
            value_ciphertext=_encrypt(key, definition.key, entry.value),
            created_at=now,
            updated_at=now,
            expires_at=entry.expires_at,
            source=entry.source,
            source_document_id=entry.source_document_id,
        )
        db.add(row)
        db.commit()
        return _meta(row, definition)


def update(entry_id: int, patch: VaultEntryUpdate) -> VaultKeyMeta:
    """Only fields present in the request change; an explicit null `expires_at` clears it."""
    key = session.current_key()
    fields = patch.model_fields_set
    with AppSession() as db:
        row = _get(db, entry_id)
        if "value" in fields and patch.value is not None:
            _check_value(db, row.value_type, patch.value)
            row.value_ciphertext = _encrypt(key, row.key, patch.value)
        if patch.source is not None:
            _check_document(db, patch.source_document_id)
            row.source = patch.source
            row.source_document_id = patch.source_document_id
        if "expires_at" in fields:
            row.expires_at = patch.expires_at
        row.updated_at = _now()
        db.commit()
        return _meta(row, db.get(VaultKey, row.key))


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


def move_entry_in(db: Session, entry: VaultEntry, to_key: str, replace: VaultEntry | None = None,
                  drop: bool = False) -> None:
    """Key merge (catalog.merge), inside its transaction: move `entry` to `to_key`, or overwrite
    `replace` (the target's entry) with its value, or just `drop` it. The ciphertext is bound
    to the key (crypto.entry_ad), so moving re-encrypts: the vault must be unlocked."""
    if drop:
        db.delete(entry)
        return
    key = session.current_key()
    value = _decrypt(key, entry)
    if replace is not None:
        replace.value_ciphertext = _encrypt(key, to_key, value)
        replace.expires_at, replace.updated_at = entry.expires_at, _now()
        db.delete(entry)
    else:
        entry.key = to_key
        entry.value_ciphertext = _encrypt(key, to_key, value)
        entry.updated_at = _now()


def keys_with_values(keys: set[str]) -> set[str]:
    """Which of these keys exist and hold a value. Metadata only."""
    with AppSession() as db:
        rows = db.scalars(select(VaultEntry).where(VaultEntry.key.in_(keys)))
        return {row.key for row in rows if row.value_ciphertext}


def _render(item: consent.GrantItem, values: dict[str, str]) -> str | None:
    """The field's value from its keys' plaintexts: the single key of a plain item, or its
    template rendered with deterministic code (#74). None: a required key has no usable value."""
    if item.template is None:
        return values.get(item.keys[0])
    from app.forms.template import render

    return render(item.template, values)


def resolve_values(grant: consent.ConsentGrant, action: str, purpose: str) -> dict[str, str]:
    """field_id → plaintext for the approved items of a redeemed grant (`consent.redeem`).
    Called by forms/ and the extension endpoint, never by agent tools. Each entry is decrypted
    once and audited once. A field whose (required) entry was deleted or emptied since consent,
    or whose template cannot render (#74), is left out: the caller treats it as unfilled."""
    key = session.current_key()
    needed = {k for item in grant.items for k in item.keys}
    with AppSession() as db:
        rows = db.scalars(select(VaultEntry).where(VaultEntry.key.in_(needed))).all()
        values = {row.key: _decrypt(key, row) for row in rows if row.value_ciphertext}
        for row in rows:
            if row.key in values:
                _audit(db, row.id, action, purpose)
        db.commit()
    rendered = {item.field_id: _render(item, values) for item in grant.items}
    return {f: v for f, v in rendered.items() if v is not None}
