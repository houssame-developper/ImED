"""User schemas."""

from pydantic import BaseModel, EmailStr, Field
from typing import Optional, List


class UserResponse(BaseModel):
    """User response model returned to the client."""
    id: str = Field(..., description="User unique identifier")
    email: EmailStr = Field(..., description="User email address")
    full_name: Optional[str] = Field(None, description="User full name")
    is_active: bool = Field(default=True, description="Whether the user is active")
    created_at: Optional[str] = Field(None, description="Account creation timestamp")

    class Config:
        from_attributes = True


class UserUpdate(BaseModel):
    """Request body for updating user profile."""
    email: Optional[EmailStr] = Field(None, description="User email address")
    full_name: Optional[str] = Field(None, description="User full name")
    password: Optional[str] = Field(None, min_length=8, description="User password")