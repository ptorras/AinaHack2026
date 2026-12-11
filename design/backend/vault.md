# Backend: personal data vault (`vault.db`)

A password-manager-like store of the user's personal data. The agent can **use** the data (check what exists, map it into forms) without the values ever appearing in its context.

## Entries

Each entry is one piece of data addressed by a canonical **key**:

```
vault_entry     id, user_id, key, value (opaque, see Encryption),
                value_type (text|date|number|id_document|address|file),
                label, expires_at (nullable), source (user|form|import),
                created_at, updated_at
vault_history   entry_id, value (opaque), valid_from, valid_to   -- keeps older values (e.g. last year's)
```

- **Keys** are dotted and come from a shared vocabulary, e.g. `person.first_name`, `person.nif`, `person.birth_date`, `address.street`, `address.postal_code`, `contact.email`, `work.iae_epigraph`, `bank.iban`. The same vocabulary is used in `form_schema` fields (`vault_key`), and that's how autofill matches the two. The vocabulary should live in one module (`vault/keys.py`) and be extendable.
- **Expiry**: `expires_at` covers documents such as a DNI or certificates. The API and tools report `expired` or `expires_soon` so the agent can ask the user to update.
- **History** keeps previous values so next year's run can see what was used before.
- Single demo user for now. `user_id` is kept for later.

## API (frontend, trusted)

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/vault/entries` | List entries (metadata). Values are revealed only with `?reveal=true` |
| PUT | `/vault/entries/{key}` | Create or update a value (moves the old one to history) |
| DELETE | `/vault/entries/{key}` | Delete an entry |
| POST | `/vault/resolve` | Body: `{field → vault_key}` mapping. Returns `{field → value}` to fill the form in the UI |

These endpoints return real values and are called **only by the frontend**, never by the agent.

## MCP tools

The tools return metadata only, never values:

- `vault_list_keys()`: keys present, with `value_type`, `label` and expiry status.
- `vault_check(keys[])`: for each key, `present | missing | expired`.
- `vault_propose_mapping(form_schema_id, mapping)`: the agent proposes `{form_field → vault_key}`. The backend validates it and emits a `set_field_mapping` workspace event. The frontend then calls `/vault/resolve` and shows the filled form for the user to confirm.
- `vault_request_input(keys[], reason)`: asks the user (through the UI) to fill missing data, which is then saved to the vault.

As a result, the LLM only ever handles key names and statuses.

Possible stretch: a value-preserving redactor (see the PII links in `design/frontend.md`) for free text the user types into the chat.

## Encryption (open)

Not decided yet. The `vault` module defines a small interface, `encrypt(plaintext) -> blob` and `decrypt(blob) -> plaintext`, so a scheme can be plugged in later. Options:

1. **Server-side, master-password-derived key**: Argon2 key derivation, AES-GCM per value, unlocked per session.
2. **Server-side, key from `.env`**: simplest, protects only against the DB file leaking.
3. **Client-side (zero-knowledge)**: the server stores ciphertext only. `/vault/resolve` would move to the frontend.

For the first implementation, a no-op or option 2 behind the interface is enough.
