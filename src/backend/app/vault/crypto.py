"""Key derivation and field encryption (D9). Pure functions, no DB or global state, so they are
easy to unit test.

- derive_key: Argon2id (argon2-cffi low-level API) → 32-byte key.
- encrypt/decrypt: AES-256-GCM (cryptography), output = 12-byte nonce || ciphertext+tag.
  Use the entry's key as associated data so ciphertexts cannot be swapped between rows.
"""

import hashlib
import hmac
import json
import os
from dataclasses import asdict, dataclass

from argon2.low_level import Type, hash_secret_raw
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

VERIFIER_PLAINTEXT = b"aina-vault-v1"
SALT_BYTES = 16
KEY_BYTES = 32
NONCE_BYTES = 12


@dataclass(frozen=True)
class KdfParams:
    """Argon2id cost parameters, stored next to the salt so they can be raised later without
    breaking existing vaults. Defaults follow the RFC 9106 second recommended option."""

    time_cost: int = 3
    memory_cost: int = 64 * 1024  # KiB
    parallelism: int = 4

    def to_json(self) -> str:
        return json.dumps(asdict(self))

    @classmethod
    def from_json(cls, raw: str) -> "KdfParams":
        return cls(**json.loads(raw))


DEFAULT_KDF = KdfParams()


class DecryptionError(ValueError):
    """Wrong key, tampered ciphertext or mismatched associated data."""


def new_salt() -> bytes:
    return os.urandom(SALT_BYTES)


def derive_key(password: str, salt: bytes, params: KdfParams = DEFAULT_KDF) -> bytes:
    return hash_secret_raw(
        secret=password.encode("utf-8"),
        salt=salt,
        time_cost=params.time_cost,
        memory_cost=params.memory_cost,
        parallelism=params.parallelism,
        hash_len=KEY_BYTES,
        type=Type.ID,
    )


def encrypt(key: bytes, plaintext: bytes, associated_data: bytes = b"") -> bytes:
    nonce = os.urandom(NONCE_BYTES)
    return nonce + AESGCM(key).encrypt(nonce, plaintext, associated_data)


def decrypt(key: bytes, blob: bytes, associated_data: bytes = b"") -> bytes:
    if len(blob) < NONCE_BYTES + 16:
        raise DecryptionError("Ciphertext too short")
    try:
        return AESGCM(key).decrypt(blob[:NONCE_BYTES], blob[NONCE_BYTES:], associated_data)
    except InvalidTag:
        raise DecryptionError("Cannot decrypt: wrong key or tampered data") from None


def content_mac(key: bytes, data: bytes) -> str:
    """Keyed fingerprint of a stored document's plaintext (#145): finds exact duplicates without
    letting anyone who reads the database confirm a guessed file. Hex HMAC-SHA256."""
    return hmac.new(key, b"document-content-v1\0" + data, hashlib.sha256).hexdigest()


def entry_ad(key: str) -> bytes:
    """Associated data binding a ciphertext to its vault entry."""
    return f"entry:{key}".encode()
