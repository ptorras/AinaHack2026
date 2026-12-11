"""Key derivation and field encryption (D9). Pure functions, no DB or global state, so they are
easy to unit test.

- derive_key: Argon2id (argon2-cffi low-level API) → 32-byte key.
- encrypt/decrypt: AES-256-GCM (cryptography), output = 12-byte nonce || ciphertext+tag.
  Use the entry's key+subject as associated data so ciphertexts cannot be swapped between rows.
"""

VERIFIER_PLAINTEXT = b"aina-vault-v1"


def new_salt() -> bytes:
    raise NotImplementedError


def derive_key(password: str, salt: bytes) -> bytes:
    raise NotImplementedError


def encrypt(key: bytes, plaintext: bytes, associated_data: bytes = b"") -> bytes:
    raise NotImplementedError


def decrypt(key: bytes, blob: bytes, associated_data: bytes = b"") -> bytes:
    raise NotImplementedError
