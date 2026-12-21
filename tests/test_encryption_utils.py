"""Tests for app/utils/encryption_utils.py."""

import pytest
from app.utils import encryption_utils
from cryptography.exceptions import InvalidTag

KEY = b"k" * 32  # 32-byte key for AES-256


def test_encrypt_decrypt_roundtrip():
    """Encrypting then decrypting must return the original bytes."""
    blob = encryption_utils.encrypt_image(b"hello image", KEY)
    assert encryption_utils.decrypt_image(blob, KEY) == b"hello image"


def test_encrypt_uses_unique_nonce():
    """Two encryptions of the same data must not produce the same blob."""
    first = encryption_utils.encrypt_image(b"same", KEY)
    second = encryption_utils.encrypt_image(b"same", KEY)
    assert first != second


def test_decrypt_with_wrong_key_raises_invalid_tag():
    """A wrong key must fail authentication instead of returning garbage."""
    blob = encryption_utils.encrypt_image(b"secret", KEY)
    with pytest.raises(InvalidTag):
        encryption_utils.decrypt_image(blob, b"z" * 32)


def test_decrypt_tampered_blob_raises_invalid_tag():
    """Flipping one ciphertext byte must be detected by the GCM tag."""
    blob = encryption_utils.encrypt_image(b"secret", KEY)
    tampered = blob[:-1] + bytes([blob[-1] ^ 0x01])
    with pytest.raises(InvalidTag):
        encryption_utils.decrypt_image(tampered, KEY)


def test_create_and_verify_signature():
    """A signature must verify against the same data and key."""
    signature = encryption_utils.create_signature(b"payload", KEY)
    assert isinstance(signature, str)
    assert encryption_utils.verify_signature(b"payload", signature, KEY) is True


def test_verify_signature_rejects_other_data():
    """Changing the data must invalidate the signature."""
    signature = encryption_utils.create_signature(b"payload", KEY)
    assert encryption_utils.verify_signature(b"payloaD", signature, KEY) is False


def test_verify_signature_rejects_other_key():
    """A signature made with another key must not verify."""
    signature = encryption_utils.create_signature(b"payload", KEY)
    assert encryption_utils.verify_signature(b"payload", signature, b"z" * 32) is False


@pytest.mark.parametrize("bad_key", [b"", b"short", b"x" * 20])
def test_encrypt_rejects_bad_key_length(bad_key):
    """Only 16/24/32-byte AES keys are accepted."""
    with pytest.raises(ValueError):
        encryption_utils.encrypt_image(b"data", bad_key)


@pytest.mark.parametrize("bad_key", [b"", b"short", b"x" * 20])
def test_decrypt_rejects_bad_key_length(bad_key):
    """Decryption must reject unsupported key sizes before touching the data."""
    with pytest.raises(ValueError):
        encryption_utils.decrypt_image(b"data", bad_key)
