# Vault snapshots

Dummy vault contents for demos and debugging. **All data here is fictitious**; never put real
personal data in this folder.

| Snapshot | Password | Use |
| --- | --- | --- |
| `empty` | (none: first password creates the vault) | First-run flow |
| `demo` | `demo` | Demo persona and her son; one expired and one expiring entry |
| `debug` | `debug` | Edge cases: all expiry states, subjects, value types, provenance, long/unicode text |

Format: `password` (`null` = not initialised) and `entries`, each a `VaultEntryWrite`
(`src/backend/app/schemas.py`) plus optional `expires_in_days`, resolved relative to the day the
snapshot is loaded so "expired" and "expiring soon" stay true over time. `description` defaults to
the taxonomy description.

## Using a snapshot

- **Frontend mock** (works without the backend vault): open `http://localhost:5173/?vault=demo`, or
  set `VITE_VAULT_MOCK=demo` in `src/frontend/.env`. The choice sticks in the browser until you
  pick another one in the Vault tab bar or open `?vault=off` to use the real API. Changes persist
  in localStorage; "Reset" in the bar restores the snapshot.
- **Real backend** (once vault crypto/session/CRUD land, #11–#13): `make vault-snapshot NAME=demo`.
  This wipes the local vault in `data/app.sqlite`. Then lock the vault in the UI or restart the
  backend so the running server drops its old key.

Add a snapshot by dropping a new `<name>.json` here; both the mock and the loader pick it up.
`make test` validates every file.
