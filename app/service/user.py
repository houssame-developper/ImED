"""User service containing business logic for user management."""

from typing import Optional, Dict, Any
from datetime import datetime, timezone

from fastapi import HTTPException, status

from app.repo.user import UserRepo
from app.schemas.auth import UserRegister
from app.utils.password_utils import hash_password, verify_password
from app.utils.redis_utils import delete_cached_user_async


class UserService:
    """Service for managing user operations."""

    def __init__(self, repo: UserRepo | None = None):
        self.repo = repo or UserRepo()

    @staticmethod
    def _public_user(user: Dict[str, Any]) -> Dict[str, Any]:
        """Return a copy of the user document without the password hash."""
        return {key: value for key, value in user.items() if key != "password_hash"}

    async def get_by_email(self, email: str) -> Optional[Dict[str, Any]]:
        """Get a user by email address."""
        return await self.repo.get_by_email(email)

    async def get_by_id(self, user_id: str) -> Optional[Dict[str, Any]]:
        """Get a user by ID."""
        return await self.repo.get_by_id(user_id)

    async def create(self, user_data: UserRegister) -> Dict[str, Any]:
        """Create a new user."""
        # Check if user already exists
        existing = await self.repo.get_by_email(user_data.email)
        if existing:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Email already registered",
            )

        # Create user document with a hashed password (plaintext is never stored).
        user_doc = {
            "email": user_data.email,
            "full_name": user_data.full_name,
            "is_active": True,
            "created_at": datetime.now(timezone.utc),
            "password_hash": hash_password(user_data.password),
        }

        user = await self.repo.create(user_doc)
        return self._public_user(user)

    async def authenticate(self, email: str, password: str) -> Optional[Dict[str, Any]]:
        """Authenticate a user with email and password."""
        user = await self.repo.get_by_email(email)

        # Return None for both unknown email and wrong password.
        if not user or not verify_password(password, user.get("password_hash")):
            return None

        if not user.get("is_active", True):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="User account is disabled",
            )

        return self._public_user(user)

    async def update(self, user_id: str, update_data: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Update a user document."""
        # Hash the new password if the update contains one.
        if "password" in update_data:
            update_data["password_hash"] = hash_password(update_data.pop("password"))
            update_data.pop("password_salt", None)

        update_data["updated_at"] = datetime.now(timezone.utc)
        updated_user = await self.repo.update(user_id, update_data)
        # Never return the password hash to the caller.
        return self._public_user(updated_user) if updated_user else None

    async def delete(self, user_id: str) -> bool:
        """Delete a user and drop its cached copy."""
        deleted = await self.repo.delete(user_id)
        if deleted:
            # Clear Redis so a deleted user is not served from the cache.
            await delete_cached_user_async(user_id)
        return deleted
