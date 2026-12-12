# Backend: personal data vault

A password-manager-like store of the user's personal data. The agent can **use** the data (check what exists, map it into forms) without the values ever appearing in its context (D5, D6).

This page describes what is implemented. Keys as an open set, and how new keys are created and found, are in [vault-keys.md](vault-keys.md) and [search.md](search.md) (drafts, #60).

## Storage

The vault lives in the private app database, `DATA_DIR/app.sqlite`, next to cases and the audit log. The public catalogue is in a separate `catalogue.sqlite` (two engines, so no query can join them).

```text
vault_meta      kdf_salt, kdf_params, verifier             -- one row: master password check
vault_entries   id, key (unique), value_type, value_ciphertext,
                description, created_at, updated_at, expires_at, source
vault_audit     at, entry_id, action, purpose              -- every release of a value
```

- **One entry per key:** the vault holds one person's data (D8). Keys are dotted (`namespace.nom`). The seed list is `app/vault/taxonomy.py`; vault-keys.md replaces it with an open catalogue whose ids are Catalan.
- **Value types:** `string`, `date`, `number`, `boolean`, `file`. `file` has no storage behind it yet (#67).
- **Expiry:** `expires_at` covers documents such as a DNI or certificates. The UI shows expired and expiring-soon entries, and the mapping agent treats an expired entry as missing.
- **Source:** free text today (`manual`, `doc:N`, `case:N`). vault-keys.md §8 closes it to `manual` | `snapshot`, because `doc:N` and `case:N` point at nothing yet.
- **No value history:** an update overwrites the value (#66).
- **Single user:** there is no `user_id`.

## Encryption (D9)

The master password goes through Argon2id to produce a key, and each value is encrypted with AES-256-GCM, using the entry's key as associated data so ciphertexts cannot be swapped between rows (`vault/crypto.py`). The derived key lives only in process memory (`vault/session.py`). The first unlock initialises the vault. It locks on request, after `VAULT_IDLE_LOCK_MINUTES` of inactivity, and when the backend restarts.

Only `value_ciphertext` is secret. Keys, descriptions, types, dates and sources are plain metadata that agents may see, so they must never contain personal data.

## API (frontend, trusted)

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/vault/status` | Initialised, unlocked, auto-lock time |
| POST | `/vault/unlock`, `/vault/lock` | Unlock with the master password (first unlock initialises), lock |
| GET | `/vault/taxonomy` | Seed key list (replaced by `/vault/catalog`, vault-keys.md §7) |
| GET | `/vault/keys` | Entry metadata, never values. Works while locked |
| POST | `/vault/entries` | Create an entry (requires unlocked) |
| PATCH / DELETE | `/vault/entries/{id}` | Update or delete (requires unlocked) |
| POST | `/vault/entries/{id}/reveal` | Return one value to the UI. Audited as `reveal` |
| GET / POST | `/dev/vault/snapshots`, `/dev/vault/snapshots/{name}` | Dev mode only: list and load `fixtures/vault/*.json` |

Not implemented yet: consent tokens and `resolve_values` for fills (`vault/consent.py`, #14).

## Agent tools

The agent uses internal function-calling tools (D4), not MCP. Those that touch the vault return metadata only, never values:

- `list_vault_keys(status?, namespace?)`: every active catalogue key with label, description, type, expiry and `status` (`present`, `missing` or `expired`), #103. Never a value.
- `propose_fill_plan(form_ref)`: runs the mapping agent (`agents/mapping.py`). It returns `field_id → key` plus the fields with no usable value.
- `request_missing_values(field_ids, reason)`: a UI action that opens the secure input dialog (D7). Values typed there go straight to the vault.

As a result, the LLM only ever handles key names, descriptions and statuses.
