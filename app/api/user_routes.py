"""User API routes."""

from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException, status

from app.schemas.user import UserResponse, UserUpdate
from app.service.user import UserService
from app.repo.user import UserRepo
from app.depends.security import get_current_user


router = APIRouter(prefix="/users", tags=["Users"])


def get_user_service() -> UserService:
    """Dependency to get a UserService instance."""
    repo = UserRepo()
    return UserService(repo)


def _to_response(user: Dict[str, Any]) -> UserResponse:
    """Map a MongoDB user document to the API response model."""
    created_at = user.get("created_at")
    return UserResponse(
        id=str(user["_id"]),
        email=user["email"],
        full_name=user.get("full_name"),
        is_active=user.get("is_active", True),
        # Mongo returns a datetime, but the schema expects an ISO string.
        created_at=created_at.isoformat() if created_at else None,
    )


@router.get("/me", response_model=UserResponse)
async def get_current_user_profile(
    current_user: dict = Depends(get_current_user),
    user_service: UserService = Depends(get_user_service),
):
    """Get current user profile."""
    # The token subject is the user ID, so look the user up by _id.
    user = await user_service.get_by_id(current_user.get("id", ""))
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found",
        )
    return _to_response(user)


@router.put("/me", response_model=UserResponse)
async def update_current_user_profile(
    update_data: UserUpdate,
    current_user: dict = Depends(get_current_user),
    user_service: UserService = Depends(get_user_service),
):
    """Update current user profile."""
    user_id = current_user.get("id")
    if not user_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="User ID not found in token",
        )
    updated_user = await user_service.update(user_id, update_data.model_dump(exclude_unset=True))
    if not updated_user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found",
        )
    return _to_response(updated_user)


@router.delete("/me", status_code=status.HTTP_204_NO_CONTENT)
async def delete_current_user(
    current_user: dict = Depends(get_current_user),
    user_service: UserService = Depends(get_user_service),
):
    """Delete current user account."""
    user_id = current_user.get("id")
    if not user_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="User ID not found in token",
        )

    deleted = await user_service.delete(user_id)
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found",
        )

    # 204: the account is gone and no body is returned.
    return None