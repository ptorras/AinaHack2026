"""Vault tables. `value_ciphertext` is AES-GCM encrypted (D9); nothing else is secret, and
nothing else may contain personal data (key definitions describe the data, not the value)."""

from datetime import date, datetime

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db import AppBase


class VaultMeta(AppBase):
    """Single row: KDF salt/params and a verifier to check the master password."""

    __tablename__ = "vault_meta"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kdf_salt: Mapped[bytes] = mapped_column(LargeBinary)
    kdf_params: Mapped[str] = mapped_column(String)  # JSON: argon2id time/memory/parallelism
    verifier: Mapped[bytes] = mapped_column(LargeBinary)  # encryption of a known constant


class VaultKey(AppBase):
    """A key definition (vault-keys.md §1): what a piece of data is. Exists with or without an
    entry. Label, description and aliases are sent to the models: never a value (lint.py)."""

    __tablename__ = "vault_keys"

    key: Mapped[str] = mapped_column(String, primary_key=True)  # e.g. vehicle.matricula
    label: Mapped[str] = mapped_column(String)  # short Catalan name for the UI
    description: Mapped[str] = mapped_column(Text, default="")  # one Catalan sentence
    value_type: Mapped[str] = mapped_column(String, default="string")
    origin: Mapped[str] = mapped_column(String)  # seed | user | snapshot
    status: Mapped[str] = mapped_column(String, default="active")  # active | merged
    merged_into: Mapped[str | None] = mapped_column(String, ForeignKey("vault_keys.key"), nullable=True)
    user_edited: Mapped[bool] = mapped_column(Boolean, default=False)  # seed upsert keeps user text
    created_at: Mapped[datetime] = mapped_column(DateTime)
    updated_at: Mapped[datetime] = mapped_column(DateTime)


class VaultKeyAlias(AppBase):
    """Another name for a key, in Catalan or Spanish (search.md "Aliases")."""

    __tablename__ = "vault_key_aliases"
    __table_args__ = (UniqueConstraint("key", "norm"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    key: Mapped[str] = mapped_column(String, ForeignKey("vault_keys.key"), index=True)
    text: Mapped[str] = mapped_column(String)
    norm: Mapped[str] = mapped_column(String, index=True)  # keys.normalise(text), for exact matches
    origin: Mapped[str] = mapped_column(String)  # seed | generated | learned | merged


class VaultKeyVector(AppBase):
    """Cached embedding of a key definition (label + description + aliases, key_search.key_text)
    for the vault key search (#85). Recomputed when that text or the model changes."""

    __tablename__ = "vault_key_vectors"

    key: Mapped[str] = mapped_column(String, ForeignKey("vault_keys.key"), primary_key=True)
    model: Mapped[str] = mapped_column(String)
    text_hash: Mapped[str] = mapped_column(String)
    vector: Mapped[bytes] = mapped_column(LargeBinary)  # float16, unit length


class VaultEntry(AppBase):
    __tablename__ = "vault_entries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # A defined key (vault_keys), e.g. identitat.nif. One entry per key: a single person's data.
    key: Mapped[str] = mapped_column(String, ForeignKey("vault_keys.key"), unique=True)
    value_type: Mapped[str] = mapped_column(String, default="string")  # the key's, at write time
    value_ciphertext: Mapped[bytes] = mapped_column(LargeBinary)  # nonce || ciphertext
    created_at: Mapped[datetime] = mapped_column(DateTime)
    updated_at: Mapped[datetime] = mapped_column(DateTime)
    expires_at: Mapped[date | None] = mapped_column(Date, nullable=True)
    source: Mapped[str | None] = mapped_column(String, nullable=True)
    # The stored document the value was taken from (`source = document`, #31, #67).
    source_document_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("vault_documents.id"), nullable=True)


class VaultDocument(AppBase):
    """A file the user keeps in the vault (#67): an upload (DNI scan, certificate) or a filled
    form (#138). The bytes live in DATA_DIR/files/<uuid>.bin, encrypted with the vault key;
    every column here is non-secret. `title` is built from public data (the form's catalogue
    title, a key label), never from the user's filename, which is discarded."""

    __tablename__ = "vault_documents"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    uuid: Mapped[str] = mapped_column(String, unique=True)  # storage name and associated data
    kind: Mapped[str] = mapped_column(String)  # upload | filled_form
    mime_type: Mapped[str] = mapped_column(String)
    size: Mapped[int] = mapped_column(Integer)  # plaintext bytes
    title: Mapped[str] = mapped_column(Text, default="")
    procedure_id: Mapped[str | None] = mapped_column(String, nullable=True)  # public catalogue id
    created_at: Mapped[datetime] = mapped_column(DateTime)
    # crypto.content_mac of the plaintext: exact duplicates (#145). None for files from before it.
    content_mac: Mapped[str | None] = mapped_column(String, nullable=True, index=True)
    # When "Llegeix les dades" last saved this document's data to the vault (#155), or None.
    data_read_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class AuditLog(AppBase):
    """Every release of a value (reveal to UI, fill a document, send to extension) or of a
    stored document (download). Exactly one of `entry_id` and `document_id` is set."""

    __tablename__ = "vault_audit"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    at: Mapped[datetime] = mapped_column(DateTime)
    entry_id: Mapped[int | None] = mapped_column(Integer, index=True, nullable=True)
    document_id: Mapped[int | None] = mapped_column(Integer, index=True, nullable=True)
    action: Mapped[str] = mapped_column(String)  # reveal | fill_pdf | fill_web | ...
    purpose: Mapped[str] = mapped_column(Text, default="")  # e.g. "case:3 form:G346NCTC"
