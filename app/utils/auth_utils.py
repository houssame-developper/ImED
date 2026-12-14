"""Authentication utilities for token generation, verification, and refresh."""

import time
import logging
from typing import Optional, Dict, Any

import jwt
from jwt import PyJWTError as JWTError

from app.config.settings import settings
from app.schemas.auth import TokenPayload
from app.utils.redis_utils import cache_token, get_cached_token, revoke_token, revoke_token_permanently, is_token_revoked


logger = logging.getLogger(__name__)


def generate_access_token(user_id: str, ttl_minutes: int | None = None) -> str:
    """Generate a JWT access token for a user."""
    if ttl_minutes is None:
        ttl_minutes = settings.jwt_access_token_expire_minutes

    now = time.time()
    expire = now + (ttl_minutes * 60)

    payload = {
        "sub": str(user_id),
        "exp": expire,
        "iat": now,
        "type": "access",
    }

    token = jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)

    # Cache token in Redis with TTL
    token_id = str(jwt.get_unverified_header(token).get("kid", now))
    cache_token(token_id, {"user_id": str(user_id), "type": "access", "exp": expire}, ttl=int(ttl_minutes * 60))

    return token


def generate_refresh_token(user_id: str) -> str:
    """Generate a JWT refresh token for a user."""
    now = time.time()
    expire = now + (settings.jwt_refresh_token_expire_days * 24 * 60 * 60)

    payload = {
        "sub": str(user_id),
        "exp": expire,
        "iat": now,
        "type": "refresh",
    }

    token = jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)

    # Cache refresh token in Redis with longer TTL
    token_id = str(jwt.get_unverified_header(token).get("kid", now))
    cache_token(token_id, {"user_id": str(user_id), "type": "refresh", "exp": expire}, ttl=int(settings.jwt_refresh_token_expire_days * 24 * 60 * 60))

    return token


def verify_access_token(token: str) -> Optional[TokenPayload]:
    """Verify and decode an access token. Returns TokenPayload or None if invalid."""
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret_key,
            algorithms=[settings.jwt_algorithm],
        )

        token_type = payload.get("type", "access")
        if token_type != "access":
            logger.warning(f"Token is not an access token (type={token_type})")
            return None

        # Check if token is revoked in Redis
        token_id = str(jwt.get_unverified_header(token).get("kid", ""))
        if token_id and is_token_revoked(token_id):
            logger.warning("Token is revoked")
            return None

        return TokenPayload(**payload)

    except JWTError as e:
        logger.error(f"Token verification failed: {e}")
        return None


def verify_refresh_token(token: str) -> Optional[TokenPayload]:
    """Verify and decode a refresh token. Returns TokenPayload or None if invalid."""
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret_key,
            algorithms=[settings.jwt_algorithm],
        )

        token_type = payload.get("type", "refresh")
        if token_type != "refresh":
            logger.warning(f"Token is not a refresh token (type={token_type})")
            return None

        return TokenPayload(**payload)

    except JWTError as e:
        logger.error(f"Refresh token verification failed: {e}")
        return None


def refresh_access_token(refresh_token: str) -> Optional[Dict[str, str]]:
    """Generate a new access token using a valid refresh token."""
    payload = verify_refresh_token(refresh_token)
    if payload is None:
        return None

    user_id = payload.sub

    # Revoke old refresh token
    token_id = str(jwt.get_unverified_header(refresh_token).get("kid", ""))
    if token_id:
        revoke_token_permanently(token_id)

    # Generate new tokens
    new_access_token = generate_access_token(user_id)
    new_refresh_token = generate_refresh_token(user_id)

    return {
        "access_token": new_access_token,
        "refresh_token": new_refresh_token,
        "token_type": "bearer",
    }


def revoke_access_token(token: str) -> bool:
    """Revoke an access token."""
    try:
        unverified = jwt.get_unverified_header(token)
        token_id = str(unverified.get("kid", ""))
        if token_id:
            return revoke_token(token_id)
        return False
    except Exception as e:
        logger.error(f"Token revocation failed: {e}")
        return False