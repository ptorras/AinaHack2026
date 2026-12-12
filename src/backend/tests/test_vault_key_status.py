"""list_vault_keys returns the key catalogue with present / missing / expired (#103)."""

import json
from datetime import date

from app.agents.tools import call
from app.vault import catalog, service, snapshots
from app.vault.seed_keys import BY_KEY

TODAY = date(2026, 1, 1)


def statuses(**kw):
    return {k.key: k for k in service.key_statuses(today=TODAY, **kw)}


def test_seed_keys_without_entries_are_missing():
    keys = statuses()
    assert set(BY_KEY) <= set(keys)
    nif = keys["identitat.nif"]
    assert nif.status == "missing" and nif.label == "DNI/NIF o NIE" and nif.expires_at is None


def test_present_and_expired_from_the_demo_snapshot():
    snap = snapshots.apply("demo", today=TODAY)
    keys = statuses()
    with_entry = {e.key for e in snap.entries}
    assert {k for k, v in keys.items() if v.status != "missing"} == with_entry
    expired = [k for k, v in keys.items() if v.status == "expired"]
    assert expired and all(keys[k].expires_at < TODAY for k in expired)
    assert all(v.status == "missing" for k, v in keys.items() if k not in with_entry)


def test_filters():
    snapshots.apply("demo", today=TODAY)
    assert {v.status for v in statuses(status="missing").values()} == {"missing"}
    assert set(statuses(namespace="adreca")) == {k for k in statuses() if k.startswith("adreca.")}
    assert statuses(namespace="no_existeix") == {}


def test_merged_keys_are_hidden():
    from app.schemas import VaultKeyCreate, VaultKeyMerge

    catalog.define(VaultKeyCreate(namespace="altres", name="prova", label="Prova"))
    catalog.merge("altres.prova", VaultKeyMerge(into="identitat.nom"))
    assert "altres.prova" not in statuses()


def test_tool_output_has_no_values():
    snap = snapshots.apply("demo", today=TODAY)
    out = call("list_vault_keys", {}).content  # exactly what the model reads
    assert "identitat.nif" in out
    for entry in snap.entries:
        if len(str(entry.value)) > 3:  # short values (e.g. "1") can appear by chance in dates
            assert str(entry.value) not in out, entry.key
    ns = next(iter(statuses(status="missing").values())).key.split(".")[0]
    filtered = json.loads(call("list_vault_keys", {"status": "missing", "namespace": ns}).content)
    assert filtered and all(k["status"] == "missing" and k["key"].startswith(f"{ns}.") for k in filtered)
