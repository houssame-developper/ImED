"""Password hashing utilities based on the standard library scrypt."""

import hashlib
import hmac
import secrets
from typing import Optional

from app.config.settings import settings

# Scheme marker stored in the hash, so future changes stay backwards compatible.
SCHEME = "scrypt"


def _derive_key(password: str, salt: bytes, n: int, r: int, p: int, length: int) -> bytes:
    """Derive a scrypt key from the plaintext password and salt."""
    return hashlib.scrypt(password.encode("utf-8"), salt=salt, n=n, r=r, p=p, dklen=length)


def hash_password(password: str) -> str:
    """Hash a plaintext password into a self-contained encoded string."""
    if not password:
        raise ValueError("Password must not be empty")

    # Fresh random salt for every password, so equal passwords get different hashes.
    salt = secrets.token_bytes(settings.password_scrypt_salt_bytes)
    key = _derive_key(
        password,
        salt,
        settings.password_scrypt_n,
        settings.password_scrypt_r,
        settings.password_scrypt_p,
        settings.password_scrypt_length,
    )

    # Store the scrypt params with the hash, so tuning settings keeps old hashes valid.
    return (
        f"{SCHEME}${settings.password_scrypt_n}${settings.password_scrypt_r}"
        f"${settings.password_scrypt_p}${salt.hex()}${key.hex()}"
    )


def verify_password(password: str, encoded: Optional[str]) -> bool:
    """Check a plaintext password against a stored hash in constant time."""
    if not password or not encoded:
        return False

    try:
        scheme, n, r, p, salt_hex, key_hex = encoded.split("$")
        if scheme != SCHEME:
            return False
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(key_hex)
        derived = _derive_key(password, salt, int(n), int(r), int(p), len(expected))
    except (ValueError, TypeError):
        # A malformed or unsupported hash must never authenticate the user.
        return False

    # Constant-time comparison prevents timing attacks on the hash.
    return hmac.compare_digest(derived, expected)
