"""Redis utility functions for caching with TTL support."""

import json
import logging
from typing import Optional, Any

import redis
import redis.asyncio as redis_async

from app.config.settings import settings


logger = logging.getLogger(__name__)


class RedisClient:
    """Redis client wrapper for caching user data and tokens."""

    def __init__(self):
        self._client = None

    @property
    def client(self) -> redis.Redis:
        """Get or create Redis client connection."""
        if self._client is None:
            self._client = redis.from_url(settings.redis_auth_url, decode_responses=True)
        return self._client

    def set(self, key: str, value: Any, ttl: int | None = None) -> bool:
        """Set a key-value pair with optional TTL in seconds."""
        try:
            # default=str keeps datetime/ObjectId values serializable.
            serialized = json.dumps(value, default=str)
            if ttl is not None:
                return bool(self.client.setex(key, ttl, serialized))
            return bool(self.client.set(key, serialized))
        except Exception as e:
            logger.error(f"Redis SET error: {e}")
            return False

    def get(self, key: str) -> Optional[Any]:
        """Get a value by key. Returns None if not found."""
        try:
            value = self.client.get(key)
            if value is None:
                return None
            return json.loads(value)
        except Exception as e:
            logger.error(f"Redis GET error: {e}")
            return None

    def delete(self, key: str) -> bool:
        """Delete a key from Redis."""
        try:
            self.client.delete(key)
            return True
        except Exception as e:
            logger.error(f"Redis DELETE error: {e}")
            return False
        
    
 
    def exists(self, key: str) -> bool:
        """Check if a key exists in Redis."""
        try:
            return bool(self.client.exists(key))
        except Exception as e:
            logger.error(f"Redis EXISTS error: {e}")
            return False

    def get_ttl(self, key: str) -> int:
        """Get remaining TTL for a key in seconds. Returns -1 if no TTL, -2 if key doesn't exist."""
        try:
            return self.client.ttl(key)
        except Exception as e:
            logger.error(f"Redis TTL error: {e}")
            return -2


class AsyncRedisClient:
    """Async Redis client wrapper for FastAPI request paths (non-blocking)."""

    def __init__(self):
        self._client = None

    @property
    def client(self) -> redis_async.Redis:
        """Get or create the async Redis client connection."""
        if self._client is None:
            self._client = redis_async.from_url(settings.redis_auth_url, decode_responses=True)
        return self._client

    async def set(self, key: str, value: Any, ttl: int | None = None) -> bool:
        """Set a key-value pair with optional TTL in seconds."""
        try:
            serialized = json.dumps(value, default=str)
            if ttl is not None:
                return bool(await self.client.setex(key, ttl, serialized))
            return bool(await self.client.set(key, serialized))
        except Exception as e:
            logger.error(f"Redis async SET error: {e}")
            return False

    async def get(self, key: str) -> Optional[Any]:
        """Get a value by key. Returns None if not found."""
        try:
            value = await self.client.get(key)
            if value is None:
                return None
            return json.loads(value)
        except Exception as e:
            logger.error(f"Redis async GET error: {e}")
            return None

    async def delete(self, key: str) -> bool:
        """Delete a key from Redis."""
        try:
            await self.client.delete(key)
            return True
        except Exception as e:
            logger.error(f"Redis async DELETE error: {e}")
            return False

    async def getdel(self, key: str) -> Optional[Any]:
        """Atomically read and delete a key (Redis >= 6.2)."""
        try:
            value = await self.client.getdel(key)
            return None if value is None else json.loads(value)
        except Exception as e:
            logger.error(f"Redis async GETDEL error: {e}")
            return None

    async def set_if_absent(self, key: str, value: Any, ttl: int) -> bool:
        """SET NX EX: write only if the key does not exist. True if written."""
        try:
            serialized = json.dumps(value, default=str)
            return bool(await self.client.set(key, serialized, ex=ttl, nx=True))
        except Exception as e:
            logger.error(f"Redis async SET NX error: {e}")
            return False

<<<<<<< HEAD
=======

>>>>>>> 90830a9 (edit share)
    async def exists(self, key: str) -> bool:
        """Check if a key exists in Redis."""
        try:
            return bool(await self.client.exists(key))
        except Exception as e:
            logger.error(f"Redis async EXISTS error: {e}")
            return False


# Singleton instances
redis_client = RedisClient()
async_redis_client = AsyncRedisClient()


async def cache_user_async(user_id: str, user_data: dict, ttl: int = 3600) -> bool:
    """Cache user data in Redis from async code (default TTL 1 hour)."""
    key = f"user:{user_id}"
    return await async_redis_client.set(key, user_data, ttl=ttl)


async def get_cached_user_async(user_id: str) -> Optional[dict]:
    """Read cached user data from Redis in async code."""
    key = f"user:{user_id}"
    return await async_redis_client.get(key)


async def delete_cached_user_async(user_id: str) -> bool:
    """Delete cached user data in Redis from async code."""
    key = f"user:{user_id}"
    return await async_redis_client.delete(key)


def cache_user(user_id: str, user_data: dict, ttl: int = 3600) -> bool:
    """Cache user data in Redis with TTL (default 1 hour)."""
    key = f"user:{user_id}"
    return redis_client.set(key, user_data, ttl=ttl)


def get_cached_user(user_id: str) -> Optional[dict]:
    """Get cached user data from Redis by user ID."""
    key = f"user:{user_id}"
    return redis_client.get(key)


def delete_cached_user(user_id: str) -> bool:
    """Delete cached user data from Redis."""
    key = f"user:{user_id}"
    return redis_client.delete(key)


def cache_token(token_id: str, token_data: dict, ttl: int = 600) -> bool:
    """Cache token data in Redis with TTL (default 10 minutes for access token)."""
    key = f"token:{token_id}"
    return redis_client.set(key, token_data, ttl=ttl)


def get_cached_token(token_id: str) -> Optional[dict]:
    """Get cached token data from Redis by token ID."""
    key = f"token:{token_id}"
    return redis_client.get(key)


def revoke_token(token_id: str) -> bool:
    """Revoke a token by deleting it from Redis cache."""
    key = f"token:{token_id}"
    return redis_client.delete(key)


def is_token_revoked(token_id: str) -> bool:
    """Check if a token is revoked (marked in Redis)."""
    key = f"revoked:{token_id}"
    return redis_client.exists(key)


def revoke_token_permanently(token_id: str, ttl: int = 86400) -> bool:
    """Revoke a token permanently with TTL (default 24 hours)."""
    key = f"revoked:{token_id}"
    return redis_client.set(key, True, ttl=ttl)
