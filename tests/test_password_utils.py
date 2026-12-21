"""Tests for password hashing and verification."""

import pytest
from app.utils.password_utils import hash_password, verify_password


def test_hash_password_returns_encoded_hash():
    """The stored hash must be encoded and must not contain the plaintext."""
    encoded = hash_password("correct horse battery staple")
    assert encoded.startswith("scrypt$")
    assert "correct horse battery staple" not in encoded


def test_verify_password_accepts_correct_password():
    """A correct password must verify against its own hash."""
    encoded = hash_password("S3cret-pass")
    assert verify_password("S3cret-pass", encoded) is True


def test_verify_password_rejects_wrong_password():
    """A wrong password must not verify."""
    encoded = hash_password("S3cret-pass")
    assert verify_password("S3cret-pas", encoded) is False


def test_hash_password_uses_unique_salt():
    """Equal passwords must produce different hashes (random salt)."""
    assert hash_password("same-password") != hash_password("same-password")


@pytest.mark.parametrize(
    "stored",
    ["", None, "not-a-hash", "scrypt$1$2", "bcrypt$16384$8$1$00$00", "scrypt$16384$8$1$zz$zz"],
)
def test_verify_password_rejects_malformed_hash(stored):
    """Malformed or unsupported hashes must never authenticate."""
    assert verify_password("S3cret-pass", stored) is False


def test_verify_password_rejects_empty_password():
    """An empty password must never authenticate."""
    encoded = hash_password("S3cret-pass")
    assert verify_password("", encoded) is False


def test_verify_password_rejects_tampered_hash():
    """A modified derived key must not verify."""
    encoded = hash_password("S3cret-pass")
    prefix, _key = encoded.rsplit("$", 1)
    tampered = f"{prefix}${'00' * 32}"
    assert verify_password("S3cret-pass", tampered) is False


def test_hash_password_rejects_empty_password():
    """Hashing an empty password must raise instead of storing a weak hash."""
    with pytest.raises(ValueError):
        hash_password("")
