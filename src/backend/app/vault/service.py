"""Public interface of the vault package.

Two kinds of functions:
- Metadata functions (`list_keys`, `taxonomy`): safe for agent tools.
- Value functions (`create`, `update`, `reveal`, `resolve_values`): UI/extension/forms only.
  These require an unlocked vault and write to the audit log. Agent tools must never call them.
"""

from app.schemas import (
    FillConsent,
    RevealedValue,
    TaxonomyKey,
    VaultEntryUpdate,
    VaultEntryWrite,
    VaultKeyMeta,
)


def taxonomy() -> list[TaxonomyKey]:
    from app.vault.taxonomy import TAXONOMY

    return TAXONOMY


def list_keys(subject: str | None = None) -> list[VaultKeyMeta]:
    """Metadata only. Works while locked (metadata is not encrypted)."""
    raise NotImplementedError


def create(entry: VaultEntryWrite) -> VaultKeyMeta:
    """Default `description` to the taxonomy description when not given."""
    raise NotImplementedError


def update(entry_id: int, patch: VaultEntryUpdate) -> VaultKeyMeta:
    raise NotImplementedError


def delete(entry_id: int) -> None:
    raise NotImplementedError


def reveal(entry_id: int) -> RevealedValue:
    """User explicitly asked to see a value in the Vault tab. Audited as 'reveal'."""
    raise NotImplementedError


def resolve_values(consent: FillConsent, action: str, purpose: str) -> dict[str, str]:
    """field_id → plaintext, only for approved items. Called by forms/ and the extension
    endpoint after consent.redeem(). Audited once per entry."""
    raise NotImplementedError
