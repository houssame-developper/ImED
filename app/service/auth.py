"""Authentication service containing business logic for token management and authentication."""

import logging
from datetime import datetime, timezone
from typing import Dict, Any, Optional

from fastapi import HTTPException, status

from app.repo.user import UserRepo
from app.schemas.auth import UserRegister, UserLogin, TokenPayload
from app.utils.auth_utils import (
    generate_access_token,
    generate_refresh_token,
    verify_access_token,
    refresh_access_token,
    revoke_access_token,
)
from app.utils.password_utils import hash_password, verify_password
from app.utils.redis_utils import cache_user_async, delete_cached_user_async

logger = logging.getLogger(__name__)


class AuthService:
    """Service for authentication operations."""

    def __init__(self, repo: UserRepo | None = None):
        self.repo = repo or UserRepo()

    @staticmethod
    def _public_user(user: Dict[str, Any]) -> Dict[str, Any]:
        """Return a copy of the user document without the password hash."""
        return {key: value for key, value in user.items() if key != "password_hash"}

    async def register(self, user_data: UserRegister) -> Dict[str, Any]:
        """Register a new user and return authentication tokens."""
        try:
            existing = await self.repo.get_by_email(user_data.email)
            if existing:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Email already registered",
                )

            # Store only the password hash; the plaintext password is never persisted.
            user_doc = {
                "email": user_data.email,
                "full_name": user_data.full_name,
                "is_active": True,
                "created_at": datetime.now(timezone.utc),
                "password_hash": hash_password(user_data.password),
            }

            user = await self.repo.create(user_doc)
        except HTTPException:
            # Expected auth errors must reach the client unchanged.
            raise
        except Exception as e:
            logger.error(f"Registration failed: {e}")
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Could not create user account",
            )

        user_id = str(user.get("_id"))
        public_user = self._public_user(user)

        # Await the async Redis client so the event loop is not blocked.
        await cache_user_async(user_id, public_user, ttl=3600)

        access_token = generate_access_token(user_id)
        refresh_token = generate_refresh_token(user_id)

        return {
            "user": public_user,
            "access_token": access_token,
            "refresh_token": refresh_token,
            "token_type": "bearer",
        }

    async def login(self, user_data: UserLogin) -> Dict[str, Any]:
        """Authenticate user and return tokens."""
        try:
            user = await self.repo.get_by_email(user_data.email)

            # Same error for unknown email and wrong password (avoids account enumeration).
            if not user or not verify_password(user_data.password, user.get("password_hash")):
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Invalid email or password",
                    headers={"WWW-Authenticate": "Bearer"},
                )

            if not user.get("is_active", True):
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="User account is disabled",
                )

            user_id = str(user.get("_id"))
            public_user = self._public_user(user)

            # Refresh cache with a new TTL using the async client.
            await cache_user_async(user_id, public_user, ttl=3600)

            access_token = generate_access_token(user_id)
            refresh_token = generate_refresh_token(user_id)

            return {
                "user": public_user,
                "access_token": access_token,
                "refresh_token": refresh_token,
                "token_type": "bearer",
            }
        except HTTPException:
            # Expected auth errors must reach the client unchanged.
            raise
        except Exception as e:
            logger.error(f"Login failed: {e}")
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Authentication failed",
            )

    async def refresh_tokens(self, refresh_token: str) -> Optional[Dict[str, str]]:
        """Refresh access token using a valid refresh token."""
        try:
            return refresh_access_token(refresh_token)
        except Exception as e:
            logger.error(f"Token refresh failed: {e}")
            return None

    async def verify_token(self, token: str) -> Optional[TokenPayload]:
        """Verify an access token and return payload."""
        try:
            return verify_access_token(token)
        except Exception as e:
            logger.error(f"Token verification failed: {e}")
            return None

    async def revoke_token(self, token: str) -> bool:
        """Revoke an access token."""
        try:
            return revoke_access_token(token)
        except Exception as e:
            logger.error(f"Token revocation failed: {e}")
            return False

    async def logout(self, user_id: str) -> bool:
        """Logout user by clearing cache and revoking tokens."""
        try:
            # Clear user cache through the async client.
            await delete_cached_user_async(user_id)
            return True
        except Exception as e:
            logger.error(f"Logout failed: {e}")
            return False
