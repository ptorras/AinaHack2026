"""Encrypted document store (#67): files the user keeps in the vault.

The bytes are encrypted with the vault key (AES-256-GCM, D9) and written to
DATA_DIR/files/<uuid>.bin; the associated data binds each file to its row. The table
(`vault_documents`) holds only non-secret metadata, so listing works while the vault is locked.
Reading or writing bytes needs an unlocked vault, and every download is audited.

UI and forms only: agent tools never call the byte functions here.
"""

import re
import uuid as uuidlib
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import AppSession
from app.schemas import VaultDocumentMeta
from app.vault import crypto, lint, session
from app.vault.keys import fold
from app.vault.models import AuditLog, VaultDocument, VaultEntry

MAX_BYTES = 20 * 1024 * 1024
KINDS = ("upload", "filled_form")
# What the vault accepts, with the extension the download gets.
MIME_TYPES = {
    "application/pdf": "pdf",
    "image/png": "png",
    "image/jpeg": "jpg",
    "image/webp": "webp",
}
MAX_TITLE = 200


class DocumentNotFound(LookupError):
    pass


class InvalidDocument(ValueError):
    """Unsupported type, too large, empty, or a title that seems to hold a value: 422."""


class DocumentInUse(ValueError):
    """A `file` vault entry points at the document: 409."""


def _now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)  # stored naive, always UTC


def files_dir() -> Path:
    path = get_settings().data_path / "files"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _path(row: VaultDocument) -> Path:
    return files_dir() / f"{row.uuid}.bin"


def _ad(doc_uuid: str) -> bytes:
    return f"document:{doc_uuid}".encode()


def download_name(row: VaultDocument) -> str:
    """`<title as ascii words>.<ext>`, or `<uuid>.<ext>` without a title."""
    ext = MIME_TYPES.get(row.mime_type, "bin")
    stem = re.sub(r"[^A-Za-z0-9]+", "_", fold(row.title)).strip("_")[:80] or row.uuid
    return f"{stem}.{ext}"


def _meta(row: VaultDocument) -> VaultDocumentMeta:
    return VaultDocumentMeta(
        id=row.id, kind=row.kind, mime_type=row.mime_type, size=row.size, title=row.title,
        procedure_id=row.procedure_id, created_at=row.created_at.replace(tzinfo=UTC),
        download_name=download_name(row),
    )


def _get(db: Session, document_id: int) -> VaultDocument:
    row = db.get(VaultDocument, document_id)
    if row is None:
        raise DocumentNotFound(document_id)
    return row


def _check(data: bytes, mime_type: str, kind: str, title: str) -> None:
    if kind not in KINDS:
        raise InvalidDocument(f"Tipus de document desconegut: {kind}")
    if mime_type not in MIME_TYPES:
        raise InvalidDocument("Només es poden desar PDF i imatges (PNG, JPEG, WebP)")
    if not data:
        raise InvalidDocument("El fitxer és buit")
    if len(data) > MAX_BYTES:
        raise InvalidDocument(f"El fitxer supera el límit de {MAX_BYTES // (1024 * 1024)} MB")
    if len(title) > MAX_TITLE:
        raise InvalidDocument(f"El títol no pot tenir més de {MAX_TITLE} caràcters")
    if problem := lint.problem({"títol": title}):
        raise InvalidDocument(problem)


def store(data: bytes, mime_type: str, kind: str = "upload", title: str = "",
          procedure_id: str | None = None) -> VaultDocumentMeta:
    """Encrypt and keep a file. The caller passes a title built from public data, never the
    user's file name."""
    title = " ".join(title.split())
    _check(data, mime_type, kind, title)
    key = session.current_key()
    doc_uuid = uuidlib.uuid4().hex
    row = VaultDocument(uuid=doc_uuid, kind=kind, mime_type=mime_type, size=len(data), title=title,
                        procedure_id=procedure_id or None, created_at=_now())
    path = _path(row)
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(crypto.encrypt(key, data, _ad(doc_uuid)))
    tmp.replace(path)  # never a half-written file under the final name
    try:
        with AppSession() as db:
            db.add(row)
            db.commit()
            return _meta(row)
    except Exception:
        path.unlink(missing_ok=True)
        raise


def list_documents() -> list[VaultDocumentMeta]:
    """Metadata only, newest first. Works while locked."""
    with AppSession() as db:
        rows = db.scalars(select(VaultDocument).order_by(VaultDocument.created_at.desc(),
                                                         VaultDocument.id.desc()))
        return [_meta(r) for r in rows]


def get(document_id: int) -> VaultDocumentMeta:
    with AppSession() as db:
        return _meta(_get(db, document_id))


def exists(db: Session, document_id: int) -> bool:
    return db.get(VaultDocument, document_id) is not None


def read(document_id: int, purpose: str = "vault-tab") -> tuple[VaultDocumentMeta, bytes]:
    """Decrypted bytes, audited as `download`."""
    key = session.current_key()
    with AppSession() as db:
        row = _get(db, document_id)
        try:
            blob = _path(row).read_bytes()
        except FileNotFoundError:
            raise DocumentNotFound(document_id) from None
        data = crypto.decrypt(key, blob, _ad(row.uuid))
        db.add(AuditLog(at=_now(), document_id=row.id, action="download", purpose=purpose))
        db.commit()
        return _meta(row), data


def _file_entries_using(db: Session, key: bytes, document_id: int) -> list[str]:
    """Keys of `file` entries whose value is this document's id (values are encrypted)."""
    from app.vault.service import decrypt_value

    rows = db.scalars(select(VaultEntry).where(VaultEntry.value_type == "file")).all()
    return [r.key for r in rows if r.value_ciphertext and decrypt_value(key, r) == str(document_id)]


def delete(document_id: int) -> None:
    """Remove the row and the file. Refused while a `file` entry holds it; entries that were
    only read from it (`source_document_id`) keep their value and lose the reference."""
    key = session.current_key()
    with AppSession() as db:
        row = _get(db, document_id)
        if users := _file_entries_using(db, key, document_id):
            raise DocumentInUse(f"El document és el valor de {', '.join(users)}: esborra o canvia "
                                "primer aquesta dada")
        for entry in db.scalars(select(VaultEntry).where(VaultEntry.source_document_id == document_id)):
            entry.source_document_id = None
        path = _path(row)
        db.delete(row)
        db.commit()
    path.unlink(missing_ok=True)
