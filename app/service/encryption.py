"""Encryption service: input validation and HTTP error mapping for image crypto."""

import logging

from app.utils import encryption_utils as crypto
from fastapi import HTTPException, status

logger = logging.getLogger(__name__)

VALID_KEY_LENGTHS = (16, 24, 32)  # One key policy for AES-128 / 192 / 256


class EncryptionService:
    """Validate inputs, then delegate the crypto work to app.utils.encryption_utils."""

    @staticmethod
    def _validate(data: bytes, key: bytes, signature: str | None = None) -> None:
        """Reject bad inputs with 422 before any crypto work starts."""
        if not data:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="image data is empty",
            )
        if not key:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="key is empty",
            )
        if len(key) not in VALID_KEY_LENGTHS:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="key must be 16, 24, or 32 bytes",
            )
        if signature is not None and not signature:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="signature is empty",
            )

    def encrypt_image(self, data: bytes, key: bytes) -> bytes:
        """Encrypt raw image bytes; returns nonce + ciphertext."""
        self._validate(data, key)
        try:
            return crypto.encrypt_image(data, key)
        except Exception as e:
            # Log the real error; never send crypto details to the client.
            logger.exception("Image encryption failed")
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="image encryption failed",
            ) from e

    def decrypt_image(self, blob: bytes, key: bytes) -> bytes:
        """Decrypt a stored blob; a tampered blob becomes a generic 500."""
        self._validate(blob, key)
        try:
            return crypto.decrypt_image(blob, key)
        except Exception as e:
            logger.exception("Image decryption failed")
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="image decryption failed: invalid or tampered data",
            ) from e

    def create_signature(self, data: bytes, key: bytes) -> str:
        """Create an HMAC-SHA256 signature (base64) over the stored bytes."""
        self._validate(data, key)
        try:
            return crypto.create_signature(data, key)
        except Exception as e:
            logger.exception("Signature creation failed")
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="signature operation failed",
            ) from e

    def verify_signature(self, data: bytes, signature: str, key: bytes) -> bool:
        """Verify a signature; False means invalid, not an HTTP error."""
        self._validate(data, key, signature)
        try:
            return crypto.verify_signature(data, signature, key)
        except Exception as e:
            logger.exception("Signature verification failed")
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="signature operation failed",
            ) from e
