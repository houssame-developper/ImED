"""Tests for app/service/encryption.py."""

import pytest
from app.service.encryption import EncryptionService
from fastapi import HTTPException

SERVICE = EncryptionService()
KEY = b"k" * 32


def test_encrypt_decrypt_roundtrip():
    """The service must delegate both operations correctly."""
    blob = SERVICE.encrypt_image(b"hello", KEY)
    assert SERVICE.decrypt_image(blob, KEY) == b"hello"


def test_encrypt_empty_data_returns_422():
    """Empty input is a client error (422), not a server error (500)."""
    with pytest.raises(HTTPException) as exc:
        SERVICE.encrypt_image(b"", KEY)
    assert exc.value.status_code == 422


def test_encrypt_empty_key_returns_422():
    """An empty key must be rejected with 422."""
    with pytest.raises(HTTPException) as exc:
        SERVICE.encrypt_image(b"data", b"")
    assert exc.value.status_code == 422


def test_encrypt_bad_key_length_returns_422():
    """An unsupported key size must be rejected with 422."""
    with pytest.raises(HTTPException) as exc:
        SERVICE.encrypt_image(b"data", b"short")
    assert exc.value.status_code == 422


def test_decrypt_empty_blob_returns_422():
    """An empty blob must be rejected with 422."""
    with pytest.raises(HTTPException) as exc:
        SERVICE.decrypt_image(b"", KEY)
    assert exc.value.status_code == 422


def test_decrypt_wrong_key_returns_generic_500():
    """Crypto details must not leak; only a fixed message is returned."""
    blob = SERVICE.encrypt_image(b"secret", KEY)
    with pytest.raises(HTTPException) as exc:
        SERVICE.decrypt_image(blob, b"z" * 32)
    assert exc.value.status_code == 500
    assert exc.value.detail == "image decryption failed: invalid or tampered data"


def test_decrypt_tampered_blob_returns_generic_500():
    """A tampered blob must fail with the same generic message."""
    blob = SERVICE.encrypt_image(b"secret", KEY)
    tampered = blob[:-1] + bytes([blob[-1] ^ 0x01])
    with pytest.raises(HTTPException) as exc:
        SERVICE.decrypt_image(tampered, KEY)
    assert exc.value.status_code == 500
    assert "AESGCM" not in exc.value.detail


def test_create_and_verify_signature():
    """A created signature must verify through the service."""
    signature = SERVICE.create_signature(b"payload", KEY)
    assert SERVICE.verify_signature(b"payload", signature, KEY) is True


def test_verify_bad_signature_returns_false():
    """A wrong signature is a normal False result, not an HTTP error."""
    signature = SERVICE.create_signature(b"payload", KEY)
    assert SERVICE.verify_signature(b"other", signature, KEY) is False


def test_verify_empty_signature_returns_422():
    """An empty signature must be rejected with 422."""
    with pytest.raises(HTTPException) as exc:
        SERVICE.verify_signature(b"payload", "", KEY)
    assert exc.value.status_code == 422


def test_create_signature_empty_data_returns_422():
    """An empty payload must be rejected with 422."""
    with pytest.raises(HTTPException) as exc:
        SERVICE.create_signature(b"", KEY)
    assert exc.value.status_code == 422
