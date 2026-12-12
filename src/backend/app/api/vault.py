from fastapi import APIRouter, HTTPException, Query

from app.schemas import (
    KeyCandidate,
    KeySuggestion,
    KeySuggestRequest,
    RevealedValue,
    TaxonomyKey,
    UnlockRequest,
    ValueType,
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
from app.vault import catalog, service, session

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
