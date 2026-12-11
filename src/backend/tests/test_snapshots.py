"""The dummy vault snapshots (fixtures/vault) are shared with the frontend mock: keep them valid."""

from datetime import date

import pytest

from app.vault import snapshots
from app.vault.taxonomy import BY_KEY


def test_expected_snapshots_exist():
    assert {"empty", "demo", "debug"} <= set(snapshots.names())


@pytest.mark.parametrize("name", snapshots.names())
def test_snapshot_is_valid(name):
    snapshot = snapshots.load(name)
    if snapshot.password is None:
        assert not snapshot.entries, "an uninitialised vault cannot hold entries"
    seen = set()
    for entry in snapshot.entries:
        assert (entry.key, entry.subject) not in seen, f"duplicate {entry.key} for {entry.subject}"
        seen.add((entry.key, entry.subject))
        tax = BY_KEY.get(entry.key)
        if tax is not None:
            assert entry.value_type == tax.value_type, entry.key
        else:
            assert name == "debug", f"{entry.key} is not in the taxonomy"


def test_relative_expiry_is_resolved():
    entry = snapshots.SnapshotEntry(key="identity.nif", value="x", expires_in_days=-1)
    assert entry.resolve(date(2026, 1, 1)).expires_at == date(2025, 12, 31)


def test_unknown_snapshot():
    with pytest.raises(ValueError):
        snapshots.load("nope")
