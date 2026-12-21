"""Cryptographic helpers for image encryption and integrity signatures."""

import base64
import hashlib
import hmac
import os

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

NONCE_SIZE = 12  # 96-bit GCM nonce; must be unique for every encryption
VALID_KEY_LENGTHS = (16, 24, 32)  # AES-128 / AES-192 / AES-256 key sizes


def _check_key(key: bytes) -> None:
    """Fail fast on an unsupported AES key size."""
    if len(key) not in VALID_KEY_LENGTHS:
        raise ValueError("key must be 16, 24, or 32 bytes")


def encrypt_image(data: bytes, key: bytes) -> bytes:
    """Encrypt bytes with AES-GCM and return nonce + ciphertext."""
    _check_key(key)
    nonce = os.urandom(NONCE_SIZE)
    # The nonce is stored with the ciphertext because decryption needs it.
    return nonce + AESGCM(key).encrypt(nonce, data, None)


def decrypt_image(blob: bytes, key: bytes) -> bytes:
    """Decrypt nonce + ciphertext; raises InvalidTag if the blob was tampered with."""
    _check_key(key)
    # Split the stored blob back into nonce and ciphertext + auth tag.
    nonce, ciphertext = blob[:NONCE_SIZE], blob[NONCE_SIZE:]
    return AESGCM(key).decrypt(nonce, ciphertext, None)


def create_signature(data: bytes, key: bytes) -> str:
    """Sign bytes with HMAC-SHA256; base64 keeps the signature DB-friendly."""
    return base64.b64encode(hmac.new(key, data, hashlib.sha256).digest()).decode()


def verify_signature(data: bytes, signature: str, key: bytes) -> bool:
    """Check a signature in constant time to avoid timing attacks."""
    return hmac.compare_digest(create_signature(data, key), signature)
