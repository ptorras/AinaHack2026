from fastapi import APIRouter, HTTPException

from app.schemas import (
    RevealedValue,
    TaxonomyKey,
    UnlockRequest,
    VaultEntryUpdate,
    VaultEntryWrite,
    VaultKeyMeta,
    VaultStatus,
)
from app.vault import service, session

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
        raise HTTPException(401, "Wrong password") from None
    return VaultStatus(initialised=True, unlocked=True, expires_at=expires_at)


@router.post("/lock", status_code=204)
def lock():
    session.lock()


@router.get("/taxonomy", response_model=list[TaxonomyKey])
def taxonomy():
    return service.taxonomy()


@router.get("/keys", response_model=list[VaultKeyMeta])
def keys(subject: str | None = None):
    return service.list_keys(subject)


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
