# Vault snapshots

Dummy vault contents for demos and debugging. **All data here is fictitious**; never put real
personal data in this folder.

| Snapshot | Password | Use |
| --- | --- | --- |
| `empty` | (none: the first password typed creates the vault) | First-run flow |
| `demo` | `demo` | Demo persona and her son; one expired and one expiring entry |
| `debug` | `debug` | Edge cases: all expiry states, subjects, value types, provenance, long/unicode text |

Format: `password` (`null` = not initialised) and `entries`, each a `VaultEntryWrite`
(`src/backend/app/schemas.py`) plus an optional `expires_in_days`, resolved relative to the day the
snapshot is loaded so "expired" and "expiring soon" stay true over time. `description` defaults to
the taxonomy description.

## Loading a snapshot

Loading **wipes the local vault** (`data/app.sqlite`: entries, master password, audit log) and
leaves it locked.

- At start-up: `make dev SNAPSHOT=demo`.
- Any time, with the backend stopped: `make vault-snapshot NAME=demo` (no `NAME` lists them).
- With the backend running in dev mode (`make dev` turns on `DEV_MODE`):
  `curl -X POST localhost:8000/api/dev/vault/snapshots/demo`, or the switcher in the Vault tab.
  `GET /api/dev/vault/snapshots` lists them. Without `DEV_MODE` these routes return 404.

Add a snapshot by dropping a new `<name>.json` here. `make test` validates every file.
