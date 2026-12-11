import pytest

from app.vault import crypto

# Cheap parameters keep the tests fast; production uses crypto.DEFAULT_KDF.
FAST = crypto.KdfParams(time_cost=1, memory_cost=8 * 1024, parallelism=1)


def test_derive_key_is_deterministic_and_salted():
    salt = crypto.new_salt()
    key = crypto.derive_key("secret", salt, FAST)
    assert len(key) == 32
    assert key == crypto.derive_key("secret", salt, FAST)
    assert key != crypto.derive_key("other", salt, FAST)
    assert key != crypto.derive_key("secret", crypto.new_salt(), FAST)


def test_round_trip_with_fresh_nonce():
    key = crypto.derive_key("secret", crypto.new_salt(), FAST)
    a = crypto.encrypt(key, b"12345678Z", b"ad")
    b = crypto.encrypt(key, b"12345678Z", b"ad")
    assert a != b  # random nonce
    assert b"12345678Z" not in a
    assert crypto.decrypt(key, a, b"ad") == b"12345678Z"


def test_wrong_key_fails():
    salt = crypto.new_salt()
    blob = crypto.encrypt(crypto.derive_key("secret", salt, FAST), b"value")
    with pytest.raises(crypto.DecryptionError):
        crypto.decrypt(crypto.derive_key("wrong", salt, FAST), blob)


def test_swapped_associated_data_fails():
    key = crypto.derive_key("secret", crypto.new_salt(), FAST)
    blob = crypto.encrypt(key, b"value", crypto.entry_ad("identity.nif", "self"))
    with pytest.raises(crypto.DecryptionError):
        crypto.decrypt(key, blob, crypto.entry_ad("identity.nif", "partner"))


def test_tampered_or_truncated_ciphertext_fails():
    key = crypto.derive_key("secret", crypto.new_salt(), FAST)
    blob = bytearray(crypto.encrypt(key, b"value"))
    blob[-1] ^= 1
    with pytest.raises(crypto.DecryptionError):
        crypto.decrypt(key, bytes(blob))
    with pytest.raises(crypto.DecryptionError):
        crypto.decrypt(key, b"short")


def test_kdf_params_round_trip():
    assert crypto.KdfParams.from_json(FAST.to_json()) == FAST
