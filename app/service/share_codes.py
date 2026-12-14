"""One-time share codes kept in Redis until they expire.

A code is a short, random, human-friendly token that grants any signed-in user
access to one image. Codes are stored as ``share:code:<CODE>`` with a TTL, so
Redis removes them automatically; a successful redemption deletes the code
immediately, which makes every code single-use.
"""

import secrets
from datetime import UTC, datetime
from typing import Any

from app.utils.redis_utils import AsyncRedisClient
from fastapi import HTTPException, status

# 0/O and 1/I are excluded so a code can be read aloud without ambiguity.
CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
CODE_LENGTH = 8
_VALID_CHARS = set(CODE_ALPHABET)


def normalize_code(value: str) -> str:
    """Uppercase a typed code and drop spaces, dashes and invalid characters."""
    return "".join(char for char in value.upper() if char in _VALID_CHARS)


def format_code(code: str) -> str:
    """Group the raw code as ``XXXX-XXXX`` so it is easy to copy by hand."""
    half = CODE_LENGTH // 2
    return f"{code[:half]}-{code[half:]}"


class ShareCodeService:
    """Create and consume one-time share codes stored in Redis."""

    def __init__(self, redis: AsyncRedisClient | None = None) -> None:
        self.redis = redis or AsyncRedisClient()

    @staticmethod
    def _key(code: str) -> str:
        return f"share:code:{code}"

    async def create(
        self, image_id: str, owner_id: str, expires_at: datetime
    ) -> dict[str, Any]:
        """Store a new code for `image_id` and return the raw code and expiry."""
        ttl = int((expires_at - datetime.now(UTC)).total_seconds())
        if ttl < 1:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "image expires too soon to create a share code",
            )

        # A collision is astronomically unlikely, but never overwrite a live code.
        for _ in range(5):
            code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))
            if await self.redis.exists(self._key(code)):
                continue

            stored = await self.redis.set(
                self._key(code),
                {
                    "image_id": image_id,
                    "owner_id": owner_id,
                    "expires_at": expires_at.isoformat(),
                },
                ttl=ttl,
            )
            if stored:
                return {"code": code, "expires_at": expires_at}
            # Redis refused the write (connection problem): stop retrying.
            break

        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "share codes are unavailable"
        )

    async def get(self, code: str) -> dict[str, Any] | None:
        """Return the stored payload for a code, or None when unknown/expired."""
        normalized = normalize_code(code)
        if len(normalized) != CODE_LENGTH:
            return None
        return await self.redis.get(self._key(normalized))

    async def delete(self, code: str) -> None:
        """Consume (or revoke) a code; missing keys are ignored."""
        normalized = normalize_code(code)
        if len(normalized) == CODE_LENGTH:
            await self.redis.delete(self._key(normalized))
