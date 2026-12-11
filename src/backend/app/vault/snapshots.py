"""Dummy vault snapshots for demos and debugging (fixtures/vault/*.json, see its README).

`apply` wipes the local vault and recreates it from a snapshot through the public service
functions. Use it from the CLI (`make vault-snapshot NAME=demo`, `make dev SNAPSHOT=demo`) or,
with the backend running in dev mode, through `POST /api/dev/vault/snapshots/{name}`.

    uv run python -m app.vault.snapshots --list
    uv run python -m app.vault.snapshots demo
"""

from __future__ import annotations

import argparse
from datetime import date, timedelta

from pydantic import BaseModel, Field

from app.config import BACKEND_DIR
from app.schemas import VaultEntryWrite

SNAPSHOT_DIR = BACKEND_DIR.parents[1] / "fixtures" / "vault"


class SnapshotEntry(VaultEntryWrite):
    expires_in_days: int | None = Field(
        None, description="Expiry relative to the load day; overrides expires_at"
    )

    def resolve(self, today: date) -> VaultEntryWrite:
        data = self.model_dump(exclude={"expires_in_days"})
        data["source"] = "snapshot"  # whatever the file says (vault-keys.md §8)
        if self.expires_in_days is not None:
            data["expires_at"] = today + timedelta(days=self.expires_in_days)
        return VaultEntryWrite(**data)


class Snapshot(BaseModel):
    description: str = ""
    password: str | None = Field(None, description="None: vault not initialised")
    entries: list[SnapshotEntry] = Field(default_factory=list)


def names() -> list[str]:
    return sorted(p.stem for p in SNAPSHOT_DIR.glob("*.json"))


def load(name: str) -> Snapshot:
    path = SNAPSHOT_DIR / f"{name}.json"
    if not path.is_file():
        raise ValueError(f"Unknown snapshot {name!r}; available: {', '.join(names())}")
    return Snapshot.model_validate_json(path.read_text(encoding="utf-8"))


def apply(name: str, today: date | None = None) -> Snapshot:
    """Replace the local vault (entries, master password, audit log) with a snapshot."""
    from app.db import AppBase, app_engine, init_db
    from app.vault import service, session
    from app.vault.models import AuditLog, VaultEntry, VaultMeta

    snapshot = load(name)
    today = today or date.today()
    session.lock()
    # Recreate the vault tables rather than emptying them, so a local DB created by an older
    # schema (e.g. with entry subjects) is brought up to date as well.
    tables = [m.__table__ for m in (VaultEntry, VaultMeta, AuditLog)]
    AppBase.metadata.drop_all(app_engine, tables=tables)
    init_db()
    if snapshot.password is not None:
        session.unlock(snapshot.password)  # first unlock initialises the vault
        try:
            for entry in snapshot.entries:
                service.create(entry.resolve(today))
        finally:
            session.lock()
    return snapshot


def main() -> None:
    parser = argparse.ArgumentParser(description="Reset the local vault to a dummy snapshot.")
    parser.add_argument("name", nargs="?", help=f"one of: {', '.join(names())}")
    parser.add_argument("--list", action="store_true", help="list snapshots and exit")
    args = parser.parse_args()
    if args.list or not args.name:
        for n in names():
            print(f"{n:10} {load(n).description}")
        return
    snapshot = apply(args.name)
    print(f"Vault reset to {args.name!r}: {len(snapshot.entries)} entries.")
    if snapshot.password is not None:
        print(f"Master password: {snapshot.password}")
    print("If the backend is running, lock the vault or restart it so it drops its old key.")


if __name__ == "__main__":
    main()

