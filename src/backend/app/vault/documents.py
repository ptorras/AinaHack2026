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
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "docx",
    "application/msword": "doc",
    "application/vnd.oasis.opendocument.text": "odt",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": "xlsx",
    "application/vnd.ms-excel": "xls",
    "application/vnd.oasis.opendocument.spreadsheet": "ods",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation": "pptx",
}
# Browsers often send no type (or octet-stream) for office files: fall back to the extension.
_BY_EXTENSION = {ext: mime for mime, ext in MIME_TYPES.items()} | {"jpeg": "image/jpeg"}


def mime_type_of(content_type: str | None, filename: str | None) -> str:
    """The upload's type: the declared one, or, when the browser sent none (or a generic one),
    the one its extension names.
    The file name is used for this only, and then discarded."""
    if content_type not in (None, "", "application/octet-stream"):
        return content_type  # checked against MIME_TYPES by store()
    ext = (filename or "").rsplit(".", 1)[-1].lower() if "." in (filename or "") else ""
    return _BY_EXTENSION.get(ext, content_type or "")
MAX_TITLE = 200


class DocumentNotFound(LookupError):
    pass


class InvalidDocument(ValueError):
    """Unsupported type, too large, empty, or a title that seems to hold a value: 422."""


class DocumentInUse(ValueError):
    """A `file` vault entry points at the document: 409."""


class DuplicateDocument(ValueError):
    """The same bytes are already stored (#145): 409 with the existing document."""

    def __init__(self, existing: VaultDocumentMeta):
        super().__init__("Aquest document ja és al dipòsit")
        self.existing = existing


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


def _group(row: VaultDocument) -> tuple | None:
    """Documents in one group are versions of each other; an untitled one stands alone."""
    return (row.kind, row.procedure_id, row.title) if row.title else None


def _versions(db: Session) -> dict[int, tuple[int, int]]:
    """id → (version, versions), numbered by save order within each group."""
    groups: dict[tuple, list[int]] = {}
    for row in db.scalars(select(VaultDocument).order_by(VaultDocument.created_at, VaultDocument.id)):
        if (g := _group(row)) is not None:
            groups.setdefault(g, []).append(row.id)
    return {i: (n, len(ids)) for ids in groups.values() for n, i in enumerate(ids, 1)}


def _meta(row: VaultDocument, versions: dict[int, tuple[int, int]] | None = None) -> VaultDocumentMeta:
    version, count = (versions or {}).get(row.id, (1, 1))
    return VaultDocumentMeta(
        id=row.id, kind=row.kind, mime_type=row.mime_type, size=row.size, title=row.title,
        procedure_id=row.procedure_id, created_at=row.created_at.replace(tzinfo=UTC),
        download_name=download_name(row), version=version, versions=count,
        data_read_at=row.data_read_at.replace(tzinfo=UTC) if row.data_read_at else None,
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
        raise InvalidDocument("Només es poden desar PDF, imatges (PNG, JPEG, WebP) i documents "
                              "d'Office o LibreOffice (Word, Excel, PowerPoint, ODT, ODS)")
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
    mac = crypto.content_mac(key, data)
    with AppSession() as db:
        same = db.scalars(select(VaultDocument).where(VaultDocument.content_mac == mac)).first()
        if same is not None:
            raise DuplicateDocument(_meta(same, _versions(db)))
    doc_uuid = uuidlib.uuid4().hex
    row = VaultDocument(uuid=doc_uuid, kind=kind, mime_type=mime_type, size=len(data), title=title,
                        procedure_id=procedure_id or None, created_at=_now(), content_mac=mac)
    path = _path(row)
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(crypto.encrypt(key, data, _ad(doc_uuid)))
    tmp.replace(path)  # never a half-written file under the final name
    try:
        with AppSession() as db:
            db.add(row)
            db.commit()
            return _meta(row, _versions(db))
    except Exception:
        path.unlink(missing_ok=True)
        raise


def list_documents() -> list[VaultDocumentMeta]:
    """Metadata only, newest first. Works while locked."""
    with AppSession() as db:
        versions = _versions(db)
        rows = db.scalars(select(VaultDocument).order_by(VaultDocument.created_at.desc(),
                                                         VaultDocument.id.desc()))
        return [_meta(r, versions) for r in rows]


def get(document_id: int) -> VaultDocumentMeta:
    with AppSession() as db:
        return _meta(_get(db, document_id), _versions(db))


def mark_data_read(document_id: int) -> VaultDocumentMeta:
    """#155: the user read this document's data into the vault, so the list can show it as done.
    A write: needs an unlocked vault."""
    session.current_key()
    with AppSession() as db:
        row = _get(db, document_id)
        row.data_read_at = _now()
        db.commit()
        return _meta(row, _versions(db))


def exists(db: Session, document_id: int) -> bool:
    return db.get(VaultDocument, document_id) is not None


def read(document_id: int, purpose: str = "vault-tab",
         action: str = "download") -> tuple[VaultDocumentMeta, bytes]:
    """Decrypted bytes, audited as `action` (`download`, or `view` when opened in a viewer)."""
    key = session.current_key()
    with AppSession() as db:
        row = _get(db, document_id)
        try:
            blob = _path(row).read_bytes()
        except FileNotFoundError:
            raise DocumentNotFound(document_id) from None
        data = crypto.decrypt(key, blob, _ad(row.uuid))
        db.add(AuditLog(at=_now(), document_id=row.id, action=action, purpose=purpose))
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
