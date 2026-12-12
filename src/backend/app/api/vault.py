from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, File, Form, HTTPException, Query, Response, UploadFile

from app.schemas import (
    DocumentKind,
    DocumentReading,
    KeyCandidate,
    KeySuggestion,
    KeySuggestRequest,
    RevealedValue,
    TaxonomyKey,
    UnlockRequest,
    ValueType,
    VaultDocumentMeta,
    VaultEntryUpdate,
    VaultEntryWrite,
    VaultKeyAliasAdd,
    VaultKeyCreate,
    VaultKeyDef,
    VaultKeyMerge,
    VaultKeyMeta,
    VaultKeyPatch,
    VaultStatus,
)
from app.vault import catalog, documents, service, session

router = APIRouter(prefix="/vault", tags=["vault"])


@router.get("/status", response_model=VaultStatus)
def status():
    initialised, unlocked, expires_at = session.status()
    return VaultStatus(initialised=initialised, unlocked=unlocked, expires_at=expires_at)


@router.post("/unlock", response_model=VaultStatus)
def unlock(body: UnlockRequest):
    try:
        expires_at = session.unlock(body.password)
    except ValueError:
        raise HTTPException(401, "Contrasenya incorrecta") from None
    return VaultStatus(initialised=True, unlocked=True, expires_at=expires_at)


@router.post("/lock", status_code=204)
def lock():
    session.lock()


@router.get("/taxonomy", response_model=list[TaxonomyKey], deprecated=True)
def taxonomy():
    """Pre-#84 shape of the catalogue; use /vault/catalog."""
    return service.taxonomy()


@router.get("/catalog", response_model=list[VaultKeyDef])
def catalog_list(include_merged: bool = False):
    """Key definitions (metadata only), with `has_entry`. Works while locked."""
    return catalog.catalog(include_merged)


@router.post("/catalog", response_model=VaultKeyDef, status_code=201)
def catalog_define(spec: VaultKeyCreate):
    """Add a key definition. 409 `{candidates}` when the id exists; 422 when the label,
    description or an alias seems to contain a value."""
    return catalog.define(spec, origin="user")


@router.get("/catalog/search", response_model=list[KeyCandidate])
def catalog_search(q: str, k: int = Query(5, ge=1, le=50), value_type: list[ValueType] | None = Query(None)):
    """Key definitions that a Catalan or Spanish description or label refers to (#85).
    Metadata only; works while locked. BM25 only when the embeddings API is unavailable."""
    from app.vault.key_search import search_keys

    return search_keys(q, k, set(value_type) if value_type else None)


@router.post("/catalog/suggest", response_model=KeySuggestion)
def catalog_suggest(body: KeySuggestRequest):
    """Key-naming agent (#86): a Catalan description of a piece of data → reuse, new or ask, with
    a proposed definition. Nothing is saved, and no value is ever sent; works while locked.
    422 when the description seems to contain a value."""
    from app.agents.key_naming import suggest

    return suggest(body)


@router.get("/catalog/{key}", response_model=VaultKeyDef)
def catalog_get(key: str):
    return catalog.get(key)


@router.patch("/catalog/{key}", response_model=VaultKeyDef)
def catalog_edit(key: str, patch: VaultKeyPatch):
    return catalog.edit(key, patch)


@router.post("/catalog/{key}/aliases", response_model=VaultKeyDef)
def catalog_add_alias(key: str, body: VaultKeyAliasAdd):
    """Learn another name for a key (#102), e.g. the user's description when they confirm it is
    the same data. Metadata only; 422 if it contains a value, 409 if it names another key."""
    return catalog.add_alias(key, body.text)


@router.post("/catalog/{key}/merge", response_model=VaultKeyDef)
def catalog_merge(key: str, body: VaultKeyMerge):
    """Merge `key` into `body.into`; returns the surviving key. Moving a value needs an
    unlocked vault (423 otherwise)."""
    return catalog.merge(key, body)


@router.get("/keys", response_model=list[VaultKeyMeta])
def keys():
    return service.list_keys()


@router.post("/entries", response_model=VaultKeyMeta, status_code=201)
def create(entry: VaultEntryWrite):
    return service.create(entry)


@router.patch("/entries/{entry_id}", response_model=VaultKeyMeta)
def update(entry_id: int, patch: VaultEntryUpdate):
    return service.update(entry_id, patch)


@router.delete("/entries/{entry_id}", status_code=204)
def delete(entry_id: int):
    service.delete(entry_id)


@router.post("/entries/{entry_id}/reveal", response_model=RevealedValue)
def reveal(entry_id: int):
    return service.reveal(entry_id)


# --- documents (#67) ------------------------------------------------------------------------


@router.get("/documents", response_model=list[VaultDocumentMeta])
def documents_list():
    """Stored documents, newest first. Metadata only (nothing in it is secret); works while locked."""
    return documents.list_documents()


@router.post("/documents", response_model=VaultDocumentMeta, status_code=201)
async def documents_upload(
    file: Annotated[UploadFile, File()],
    kind: Annotated[DocumentKind, Form()] = "upload",
    title: Annotated[str, Form(description="From public data (form title, key label); never the file name")] = "",
    procedure_id: Annotated[str | None, Form()] = None,
):
    """Encrypt and keep a file (PDF, image or office document, up to 20 MB). The uploaded file
    name only helps tell its type, then is discarded. 423 while locked; 422 for an unsupported,
    empty or too large file, or a title with a value."""
    data = await file.read(documents.MAX_BYTES + 1)
    mime = documents.mime_type_of(file.content_type, file.filename)
    return documents.store(data, mime, kind, title, procedure_id)


@router.get("/documents/{document_id}", response_model=VaultDocumentMeta)
def documents_get(document_id: int):
    return documents.get(document_id)


@router.post("/documents/{document_id}/read-text", response_model=DocumentReading)
def documents_read_text(document_id: int):
    """#157: the personal data in a document without form fields (PDF text, Word), for the
    review dialog. The text is anonymised locally; the model sees placeholders only. 422 for a
    scan or an unsupported type, 503 when no model could read it; 423 while locked."""
    from app.agents import document_reader

    try:
        return document_reader.read_document(document_id)
    except RuntimeError as e:
        raise HTTPException(503, str(e)) from None


@router.post("/documents/{document_id}/data-read", response_model=VaultDocumentMeta)
def documents_data_read(document_id: int):
    """#155: mark the document's data as read into the vault (sets `data_read_at`). 423 while locked."""
    return documents.mark_data_read(document_id)


def _file_response(meta: VaultDocumentMeta, data: bytes, disposition: str) -> Response:
    name = meta.download_name
    return Response(data, media_type=meta.mime_type, headers={
        "Content-Disposition": f"{disposition}; filename=\"{name}\"; filename*=UTF-8''{quote(name)}",
        "Cache-Control": "no-store",
    })


@router.get("/documents/{document_id}/content")
def documents_content(document_id: int, purpose: str = "vault-tab"):
    """The decrypted file, as an attachment. Audited as `download`; 423 while locked."""
    return _file_response(*documents.read(document_id, purpose, "download"), "attachment")


@router.get("/documents/{document_id}/view/{name}")
def documents_view(document_id: int, name: str):
    """The decrypted file, inline, for a viewer: a browser tab, or an office app opening the URL
    (`ms-word:ofv|u|…`). The path ends in the file name because office apps take the document's
    name and type from it; `name` is otherwise ignored. Audited as `view`; 423 while locked."""
    return _file_response(*documents.read(document_id, "vault-tab", "view"), "inline")


@router.delete("/documents/{document_id}", status_code=204)
def documents_delete(document_id: int):
    """409 while a `file` vault entry holds the document."""
    documents.delete(document_id)
