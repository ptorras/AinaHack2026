"""Development helpers, served only with DEV_MODE=true (scripts/dev.sh sets it). Otherwise every
route answers 404 as if it did not exist."""

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.config import get_settings
from app.schemas import VaultStatus
from app.vault import session, snapshots


def require_dev_mode() -> None:
    if not get_settings().dev_mode:
        raise HTTPException(404, "Not Found")


router = APIRouter(prefix="/dev", tags=["dev"], dependencies=[Depends(require_dev_mode)])


class SnapshotInfo(BaseModel):
    name: str
    description: str
    password: str | None
    entries: int


@router.get("/vault/snapshots", response_model=list[SnapshotInfo])
def list_snapshots():
    return [
        SnapshotInfo(name=n, description=s.description, password=s.password, entries=len(s.entries))
        for n, s in ((n, snapshots.load(n)) for n in snapshots.names())
    ]


@router.post("/vault/snapshots/{name}", response_model=VaultStatus)
def apply_snapshot(name: str):
    """Wipe the local vault and load fixtures/vault/{name}.json. Leaves the vault locked."""
    try:
        snapshots.apply(name)
    except ValueError as e:
        raise HTTPException(404, str(e)) from None
    initialised, unlocked, expires_at = session.status()
    return VaultStatus(initialised=initialised, unlocked=unlocked, expires_at=expires_at)
