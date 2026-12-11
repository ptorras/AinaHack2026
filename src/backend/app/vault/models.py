"""Vault tables. `value_ciphertext` is AES-GCM encrypted (D9); nothing else is secret, and
nothing else may contain personal data (descriptions describe the key, not the value)."""

from datetime import date, datetime

from sqlalchemy import Date, DateTime, Integer, LargeBinary, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db import AppBase


class VaultMeta(AppBase):
    """Single row: KDF salt/params and a verifier to check the master password."""

    __tablename__ = "vault_meta"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kdf_salt: Mapped[bytes] = mapped_column(LargeBinary)
    kdf_params: Mapped[str] = mapped_column(String)  # JSON: argon2id time/memory/parallelism
    verifier: Mapped[bytes] = mapped_column(LargeBinary)  # encryption of a known constant


class VaultEntry(AppBase):
    __tablename__ = "vault_entries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    key: Mapped[str] = mapped_column(String, index=True)  # taxonomy key, e.g. identity.nif
    subject: Mapped[str] = mapped_column(String, default="self", index=True)
    value_type: Mapped[str] = mapped_column(String, default="string")
    value_ciphertext: Mapped[bytes] = mapped_column(LargeBinary)  # nonce || ciphertext
    description: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime)
    updated_at: Mapped[datetime] = mapped_column(DateTime)
    expires_at: Mapped[date | None] = mapped_column(Date, nullable=True)
    source: Mapped[str | None] = mapped_column(String, nullable=True)


class AuditLog(AppBase):
    """Every release of a value (reveal to UI, fill a document, send to extension)."""

    __tablename__ = "vault_audit"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    at: Mapped[datetime] = mapped_column(DateTime)
    entry_id: Mapped[int] = mapped_column(Integer, index=True)
    action: Mapped[str] = mapped_column(String)  # reveal | fill_pdf | fill_web | ...
    purpose: Mapped[str] = mapped_column(Text, default="")  # e.g. "case:3 form:G346NCTC"
