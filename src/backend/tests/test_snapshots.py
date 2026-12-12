"""The dummy vault snapshots (fixtures/vault) must stay loadable."""

from datetime import date

import pytest

from app.vault import snapshots
from app.vault.seed_keys import BY_KEY


def test_expected_snapshots_exist():
    assert {"empty", "demo", "debug"} <= set(snapshots.names())


@pytest.mark.parametrize("name", snapshots.names())
def test_snapshot_is_valid(name):
    snapshot = snapshots.load(name)
    if snapshot.password is None:
        assert not snapshot.entries, "an uninitialised vault cannot hold entries"
    seen = set()
    for entry in snapshot.entries:
        assert entry.key not in seen, f"duplicate {entry.key}"
        seen.add(entry.key)
        # Keys are validated by VaultEntryWrite (naming rules); seed keys must keep their type.
        seed = BY_KEY.get(entry.key)
        if seed is not None:
            assert entry.value_type in (None, seed.value_type), entry.key
            assert entry.label is None and entry.description is None, "seed keys define themselves"
        else:
            assert name == "debug", f"{entry.key} is not in the seed list"
            assert entry.definition() is not None, f"{entry.key} needs an inline label"
        assert entry.value_type != "file", "no file storage yet (#67)"


def test_relative_expiry_is_resolved():
    entry = snapshots.SnapshotEntry(key="identitat.nif", value="x", expires_in_days=-1)
    assert entry.resolve(date(2026, 1, 1)).expires_at == date(2025, 12, 31)


def test_unknown_snapshot():
    with pytest.raises(ValueError):
        snapshots.load("nope")


def test_apply_loads_entries_locked():
    from app.vault import service, session

    snapshot = snapshots.apply("demo", today=date(2026, 1, 1))
    assert session.status()[:2] == (True, False)
    keys = service.list_keys()
    assert len(keys) == len(snapshot.entries)
    nif = next(k for k in keys if k.key == "identitat.nif")
    assert nif.label == "DNI/NIF o NIE" and nif.description == BY_KEY["identitat.nif"].description
    assert {k.source for k in keys} == {"snapshot"}
    session.unlock(snapshot.password)
    assert service.reveal(nif.id).value == "12345678Z"


def test_apply_empty_leaves_vault_uninitialised():
    snapshots.apply("demo")
    snapshots.apply("empty")
    from app.vault import service, session

    assert session.status() == (False, False, None)
    assert service.list_keys() == []


def test_dev_endpoints_only_in_dev_mode(monkeypatch):
    from fastapi.testclient import TestClient

    from app.config import get_settings
    from app.main import app

    with TestClient(app) as client:
        monkeypatch.setattr(get_settings(), "dev_mode", False)
        assert client.get("/api/dev/vault/snapshots").status_code == 404
        assert client.post("/api/dev/vault/snapshots/demo").status_code == 404

        monkeypatch.setattr(get_settings(), "dev_mode", True)
        names = {s["name"] for s in client.get("/api/dev/vault/snapshots").json()}
        assert {"empty", "demo", "debug"} <= names
        assert client.post("/api/dev/vault/snapshots/nope").status_code == 404
        assert client.post("/api/dev/vault/snapshots/debug").json()["initialised"]
        assert client.post("/api/vault/unlock", json={"password": "debug"}).status_code == 200
        assert len(client.get("/api/vault/keys").json()) == len(snapshots.load("debug").entries)


def test_debug_snapshot_defines_its_own_key():
    from app.vault import catalog, service

    snapshots.apply("debug")
    key = catalog.get("altres.referencia_antiga")
    assert key.origin == "snapshot" and key.label == "Referència antiga" and key.has_entry
    assert key.value_type == "number"
    meta = next(k for k in service.list_keys() if k.key == "altres.referencia_antiga")
    assert meta.label == "Referència antiga"
