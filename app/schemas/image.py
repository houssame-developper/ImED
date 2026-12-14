"""Image schemas."""

from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class ImageUpload(BaseModel):
    """Validated metadata of an image upload, built after the file is read."""

    filename: str = Field(..., min_length=1, description="Original filename")
    content_type: str = Field(..., min_length=1, description="MIME type of the image")
    size_bytes: int = Field(..., gt=0, description="Size of the image in bytes")


class ImageResponse(BaseModel):
    """Image metadata response model."""

    model_config = ConfigDict(from_attributes=True)

    id: str = Field(..., description="Unique image identifier")
    owner_id: str = Field(..., description="User id of the image owner")
    filename: str = Field(..., description="Original filename")
    content_type: str = Field(..., description="MIME type")
    size_bytes: int = Field(..., description="Size in bytes")
    width: int | None = Field(None, description="Image width in pixels")
    height: int | None = Field(None, description="Image height in pixels")
    status: str = Field(..., description="Processing status (e.g., pending, processed, failed)")
    encrypted: bool = Field(..., description="Whether the stored bytes are encrypted")
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(UTC),
        description="Creation timestamp",
    )
    updated_at: datetime | None = Field(None, description="Last update timestamp")
    expires_at: datetime | None = Field(
        None, description="When the temporary image is purged (upload + 2 days)"
    )


class ImageShareRequest(BaseModel):
    """Request body to grant another user access to an image."""

    user_id: str = Field(..., min_length=1, description="User id (JWT subject) to share with")
    expires_in_hours: int | None = Field(
        None,
        gt=0,
        le=24 * 30,
        description="Optional share expiry; default is the image expiry",
    )


class ImageShareResponse(BaseModel):
    """Result of granting access to an image."""

    image_id: str = Field(..., description="Image unique identifier")
    user_id: str = Field(..., description="User id that received access")
    expires_at: datetime | None = Field(None, description="When the share expires")


class ImageTransformRequest(BaseModel):
    """Request body for image transformation/edits."""

    transformation_type: str = Field(
        ..., description="Type of transformation (e.g., resize, crop, rotate, filter, encrypt)"
    )
    parameters: dict[str, Any] | None = Field(
        default=None, description="Additional parameters for the transformation"
    )


class ImageProcessStatus(BaseModel):
    """Status of image processing."""

    image_id: str = Field(..., description="Image unique identifier")
    status: str = Field(..., description="Current processing status")
    progress: float | None = Field(
        default=0.0, ge=0, le=100, description="Progress percentage (0.0 to 100.0)"
    )
    error: str | None = Field(None, description="Error message if processing failed")
