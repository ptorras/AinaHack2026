"""The vault key catalogue (#84, design/backend/vault-keys.md): key definitions and their aliases.

Metadata only: nothing here reads or writes a value, except `merge`, which moves an entry
from one key to another (a re-encryption under the new key's associated data, not a release).
Safe for agent tools apart from the write functions.

- `seed()` runs at startup: upserts SEED_KEYS (keeping rows the user edited), refreshes seed
  aliases, and defines any key that has an entry but no definition (databases from before #84).
- Merged keys stay as rows with `status = merged` and `merged_into`; `resolve()` follows them,
  so writes and lookups addressed to an old id land on the surviving key.
"""

from datetime import UTC, datetime

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.db import AppSession
from app.schemas import VaultKeyCreate, VaultKeyDef, VaultKeyMerge, VaultKeyPatch
from app.vault import lint
from app.vault.keys import normalise
from app.vault.models import VaultEntry, VaultKey, VaultKeyAlias


class KeyNotFound(LookupError):
    pass


class KeyCollision(ValueError):
    """The id already exists: shown to the user as an `ask` with these candidates (§5.3)."""

    def __init__(self, key: str, candidates: list[str]):
        super().__init__(f"Ja existeix una clau amb l'identificador {key}")
        self.candidates = candidates


class KeyConflict(ValueError):
    """The change needs a decision or is not allowed in the current state (409)."""


class MetadataLeak(ValueError):
    """A label, description or alias seems to contain a value (lint.py, 422)."""


def _now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def _check_metadata(label: str | None = None, description: str | None = None,
                    aliases: list[str] | None = None) -> None:
    texts = {"etiqueta": label or "", "descripció": description or ""}
    texts |= {f"àlies {n + 1}": a for n, a in enumerate(aliases or [])}
    if (msg := lint.problem(texts)) is not None:
        raise MetadataLeak(msg)


def _add_alias(db: Session, key: str, alias: str, origin: str) -> None:
    norm = normalise(alias)
    if not norm:
        return
    exists = db.scalars(select(VaultKeyAlias.id).where(
        VaultKeyAlias.key == key, VaultKeyAlias.norm == norm)).first()
    if exists is None:
        db.add(VaultKeyAlias(key=key, text=alias.strip(), norm=norm, origin=origin))


def resolve_in(db: Session, key: str) -> VaultKey:
    row = db.get(VaultKey, key)
    seen = set()
    while row is not None and row.status == "merged" and row.merged_into and row.key not in seen:
        seen.add(row.key)
        row = db.get(VaultKey, row.merged_into)
    if row is None:
        raise KeyNotFound(key)
    return row


def _def(db: Session, row: VaultKey, with_entry: set[str] | None = None) -> VaultKeyDef:
    aliases = db.scalars(select(VaultKeyAlias.text).where(VaultKeyAlias.key == row.key)
                         .order_by(VaultKeyAlias.id)).all()
    if with_entry is None:
        with_entry = set(db.scalars(select(VaultEntry.key).where(VaultEntry.key == row.key)))
    return VaultKeyDef(
        key=row.key, label=row.label, description=row.description, value_type=row.value_type,
        origin=row.origin, status=row.status, merged_into=row.merged_into,
        aliases=list(aliases), has_entry=row.key in with_entry,
    )


# --- startup -------------------------------------------------------------------------------


def _drop_entry_description(db: Session) -> None:
    """Databases from before #84 have vault_entries.description (NOT NULL): drop it."""
    cols = {r[1] for r in db.execute(text("PRAGMA table_info(vault_entries)"))}
    if "description" in cols:
        db.execute(text("ALTER TABLE vault_entries DROP COLUMN description"))


def seed() -> None:
    """Upsert the seed keys and their aliases; define orphan entry keys. Idempotent."""
    from app.vault.seed_keys import SEED_KEYS

    now = _now()
    with AppSession() as db:
        _drop_entry_description(db)
        for s in SEED_KEYS:
            row = db.get(VaultKey, s.key)
            if row is None:
                db.add(VaultKey(key=s.key, label=s.label, description=s.description,
                                value_type=s.value_type.value, origin="seed",
                                created_at=now, updated_at=now))
            elif row.origin == "seed" and not row.user_edited:
                changed = (row.label, row.description, row.value_type) != (
                    s.label, s.description, s.value_type.value)
                if changed:
                    row.label, row.description, row.value_type = s.label, s.description, s.value_type.value
                    row.updated_at = now
            db.flush()
            wanted = {normalise(a): a for a in (s.label, *s.aliases)}
            current = db.scalars(select(VaultKeyAlias).where(
                VaultKeyAlias.key == s.key, VaultKeyAlias.origin == "seed")).all()
            for alias in current:
                if alias.norm not in wanted:
                    db.delete(alias)
            for a in wanted.values():
                _add_alias(db, s.key, a, "seed")
            db.flush()
        defined = set(db.scalars(select(VaultKey.key)))
        for e in db.scalars(select(VaultEntry).where(VaultEntry.key.not_in(defined))):
            name = e.key.split(".", 1)[-1].replace("_", " ")
            db.add(VaultKey(key=e.key, label=name[:1].upper() + name[1:], description="",
                            value_type=e.value_type, origin="user", created_at=now, updated_at=now))
        db.commit()


# --- reads (metadata, safe for agents) -----------------------------------------------------


def catalog(include_merged: bool = False) -> list[VaultKeyDef]:
    """All key definitions, active first by id; merged ones only when asked."""
    with AppSession() as db:
        stmt = select(VaultKey).order_by(VaultKey.key)
        if not include_merged:
            stmt = stmt.where(VaultKey.status == "active")
        with_entry = set(db.scalars(select(VaultEntry.key)))
        return [_def(db, row, with_entry) for row in db.scalars(stmt)]


def get(key: str) -> VaultKeyDef:
    """The definition `key` resolves to (following merges). Raises KeyNotFound."""
    with AppSession() as db:
        return _def(db, resolve_in(db, key))


def resolve(key: str) -> str | None:
    """The active key that `key` names (itself, or where it was merged), or None."""
    with AppSession() as db:
        try:
            return resolve_in(db, key).key
        except KeyNotFound:
            return None


def by_alias(text_: str) -> list[str]:
    """Active keys with an alias (or label) equal to `text_` after normalisation."""
    norm = normalise(text_)
    with AppSession() as db:
        keys = db.scalars(select(VaultKeyAlias.key).where(VaultKeyAlias.norm == norm)).all()
        return sorted({resolve_in(db, k).key for k in keys})


# --- writes ---------------------------------------------------------------------------------


def define_in(db: Session, spec: VaultKeyCreate, origin: str) -> VaultKey:
    """Add a definition inside the caller's transaction. Raises KeyCollision or MetadataLeak."""
    _check_metadata(spec.label, spec.description, spec.aliases)
    key = spec.key
    existing = db.get(VaultKey, key)
    if existing is not None:
        raise KeyCollision(key, [resolve_in(db, key).key])
    now = _now()
    row = VaultKey(key=key, label=spec.label.strip(), description=spec.description.strip(),
                   value_type=spec.value_type.value, origin=origin, created_at=now, updated_at=now)
    db.add(row)
    db.flush()
    for a in (spec.label, *spec.aliases):
        _add_alias(db, key, a, "seed" if origin == "seed" else "generated")
    return row


def define(spec: VaultKeyCreate, origin: str = "user") -> VaultKeyDef:
    with AppSession() as db:
        row = define_in(db, spec, origin)
        db.commit()
        return _def(db, row, set())


def edit(key: str, patch: VaultKeyPatch) -> VaultKeyDef:
    """Change label or description (marks the row as user-edited); the value type only while
    the key has no entry."""
    _check_metadata(patch.label, patch.description)
    with AppSession() as db:
        row = db.get(VaultKey, key)
        if row is None or row.status != "active":
            raise KeyNotFound(key)
        fields = patch.model_fields_set
        if "value_type" in fields and patch.value_type is not None and patch.value_type != row.value_type:
            if db.scalars(select(VaultEntry.id).where(VaultEntry.key == key)).first() is not None:
                raise KeyConflict("No es pot canviar el tipus d'una clau que ja té una dada")
            row.value_type = patch.value_type.value
        if "label" in fields and patch.label is not None:
            row.label = patch.label.strip()
            _add_alias(db, key, row.label, "learned")
        if "description" in fields and patch.description is not None:
            row.description = patch.description.strip()
        row.user_edited = True
        row.updated_at = _now()
        db.commit()
        return _def(db, row)


def add_alias(key: str, text_: str, origin: str = "learned") -> VaultKeyDef:
    """Another way to name `key` (merges followed), e.g. the user's description when they confirm
    it is the same data (search.md, "Aliases"). The text goes through the metadata lint; an alias
    already on the key is ignored; one that names a different key is a conflict, so an exact match
    never becomes ambiguous."""
    _check_metadata(aliases=[text_])
    norm = normalise(text_)
    if not norm:
        raise MetadataLeak("L'àlies és buit")
    with AppSession() as db:
        row = resolve_in(db, key)
        others = {resolve_in(db, k).key for k in db.scalars(
            select(VaultKeyAlias.key).where(VaultKeyAlias.norm == norm)).all()} - {row.key}
        if others:
            raise KeyConflict(f"«{text_.strip()}» ja és un nom de {', '.join(sorted(others))}")
        _add_alias(db, row.key, text_, origin)
        row.updated_at = _now()
        db.commit()
        return _def(db, row)


def merge(key: str, body: VaultKeyMerge) -> VaultKeyDef:
    """Merge `key` into `body.into` (vault-keys.md §5.4). The entry moves when only `key` has
    one; when both do, `body.keep` picks the surviving value. `key` becomes an alias of the
    target, and its aliases and earlier merges follow. Returns the target."""
    from app.vault import service

    with AppSession() as db:
        src = db.get(VaultKey, key)
        if src is None or src.status != "active":
            raise KeyNotFound(key)
        dst = resolve_in(db, body.into)
        if dst.key == src.key:
            raise KeyConflict("Una clau no es pot fusionar amb ella mateixa")
        if dst.value_type != src.value_type:
            raise KeyConflict(f"Els tipus no coincideixen ({src.value_type} i {dst.value_type})")
        src_e = db.scalars(select(VaultEntry).where(VaultEntry.key == src.key)).first()
        dst_e = db.scalars(select(VaultEntry).where(VaultEntry.key == dst.key)).first()
        if src_e is not None and dst_e is not None and body.keep is None:
            raise KeyConflict("Totes dues claus tenen una dada: tria quina es conserva (keep)")
        if src_e is not None:
            service.move_entry_in(db, src_e, dst.key, replace=dst_e if body.keep == "source" else None,
                                  drop=body.keep == "target")
        for alias in db.scalars(select(VaultKeyAlias).where(VaultKeyAlias.key == src.key)).all():
            db.delete(alias)
            db.flush()
            _add_alias(db, dst.key, alias.text, "merged")
        _add_alias(db, dst.key, src.label, "merged")
        _add_alias(db, dst.key, src.key, "merged")
        for earlier in db.scalars(select(VaultKey).where(VaultKey.merged_into == src.key)):
            earlier.merged_into = dst.key
        src.status, src.merged_into, src.updated_at = "merged", dst.key, _now()
        dst.updated_at = _now()
        db.commit()
        return _def(db, dst)

