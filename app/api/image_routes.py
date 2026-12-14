"""Image API routes."""

import logging
from base64 import b64decode
from io import BytesIO

from app.config.settings import settings
from app.depends.db import get_db_async
from app.depends.security import get_current_user
from app.repo.fileStorage import FileStorage
from app.repo.image import ImageRepo
from app.repo.user import UserRepo
from app.schemas.image import (
    ImageProcessStatus,
    ImageRedeemRequest,
    ImageRedeemResponse,
    ImageResponse,
    ImageShareCodeRequest,
    ImageShareCodeResponse,
    ImageShareInfo,
    ImageShareRequest,
    ImageShareResponse,
    ImageTransformRequest,
)
from app.service.image import ImageService
from app.tasks.tasks import transform_image_task
from app.utils.encryption_utils import decrypt_image as decrypt_bytes
from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile, status
from gridfs.errors import NoFile
from PIL import Image

logger = logging.getLogger(__name__)

# Format detected from the decrypted bytes -> MIME type sent back to the browser.
MEDIA_TYPES = {
    "PNG": "image/png",
    "JPEG": "image/jpeg",
    "WEBP": "image/webp",
    "GIF": "image/gif",
}

router = APIRouter(prefix="/images", tags=["Images"])


async def get_image_service(db=Depends(get_db_async)) -> ImageService:
    """Build the service with request-scoped repositories (needs the event loop)."""
    return ImageService(FileStorage(db), ImageRepo(db), UserRepo(db))


@router.post("/upload", response_model=ImageResponse, status_code=status.HTTP_201_CREATED)
async def upload_image(
    file: UploadFile = File(...),
    current_user: dict = Depends(get_current_user),
    service: ImageService = Depends(get_image_service),
):
    """Upload an image for processing; it expires two days after upload."""
    return await service.upload(file, current_user["id"])


@router.get("", response_model=list[ImageResponse])
async def list_images(
    current_user: dict = Depends(get_current_user),
    service: ImageService = Depends(get_image_service),
):
    """List images owned by the user and images shared with them."""
    return await service.list_images(current_user["id"])


@router.post("/open-encrypted")
async def open_encrypted_image(
    file: UploadFile = File(...),
    current_user: dict = Depends(get_current_user),
):
    """Decrypt an .enc file downloaded from ImED and return the original image."""
    if not settings.encryption_key:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "encryption key is not configured"
        )

    try:
        key = b64decode(settings.encryption_key)
    except Exception as exc:
        # A malformed key is a server problem, not a bad upload.
        raise HTTPException(
            status.HTTP_500_INTERNAL_SERVER_ERROR, "encryption key is misconfigured"
        ) from exc

    blob = await file.read()
    if not blob:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "empty file")

    try:
        # AES-GCM authenticates the bytes, so a tampered file fails here.
        data = decrypt_bytes(blob, key)
    except Exception as exc:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "not a valid ImED encrypted image (or the file was modified)",
        ) from exc

    try:
        # The blob carries no MIME type, so detect it from the decrypted pixels.
        with Image.open(BytesIO(data)) as img:
            image_format = (img.format or "").upper()
    except Exception as exc:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "decrypted file is not an image"
        ) from exc

    return Response(
        content=data,
        media_type=MEDIA_TYPES.get(image_format, "application/octet-stream"),
    )


@router.post("/redeem", response_model=ImageRedeemResponse)
async def redeem_share_code(
    payload: ImageRedeemRequest,
    current_user: dict = Depends(get_current_user),
    service: ImageService = Depends(get_image_service),
):
    """Redeem a one-time share code and gain access to the image."""
    result = await service.redeem_share_code(payload.code, current_user["id"])
    return ImageRedeemResponse(**result)


@router.get("/{image_id}", response_model=ImageResponse)
async def get_image(
    image_id: str,
    current_user: dict = Depends(get_current_user),
    service: ImageService = Depends(get_image_service),
):
    """Get image metadata by id."""
    return await service.get_metadata(image_id, current_user["id"])


@router.get("/{image_id}/content")
async def get_image_content(
    image_id: str,
    current_user: dict = Depends(get_current_user),
    service: ImageService = Depends(get_image_service),
):
    """Download the stored bytes (owner or shared user only)."""
    try:
        data, media_type = await service.get_content(image_id, current_user["id"])
    except NoFile as exc:
        # Metadata exists but the GridFS bytes are gone (e.g. mid-purge).
        raise HTTPException(status.HTTP_404_NOT_FOUND, "image not found") from exc
    return Response(
        content=data,
        media_type=media_type,
        headers={"Content-Disposition": "attachment"},
    )


@router.get("/{image_id}/encrypted")
async def download_encrypted_image(
    image_id: str,
    current_user: dict = Depends(get_current_user),
    service: ImageService = Depends(get_image_service),
):
    """Download the stored ciphertext as <filename>.enc (owner or shared user)."""
    meta = await service.get_metadata(image_id, current_user["id"])
    if not meta.encrypted:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "image is not encrypted")

    try:
        data, _ = await service.get_content(image_id, current_user["id"])
    except NoFile as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "image not found") from exc

    # Quotes/newlines would break the Content-Disposition header.
    safe_name = meta.filename.replace('"', "").replace("\r", "").replace("\n", "")
    return Response(
        content=data,
        media_type="application/octet-stream",
        headers={"Content-Disposition": f'attachment; filename="{safe_name}.enc"'},
    )


@router.post("/{image_id}/share-code", response_model=ImageShareCodeResponse)
async def create_share_code(
    image_id: str,
    payload: ImageShareCodeRequest,
    current_user: dict = Depends(get_current_user),
    service: ImageService = Depends(get_image_service),
):
    """Create a single-use code that grants access to the image (owner only)."""
    result = await service.create_share_code(
        image_id,
        current_user["id"],
        payload.expires_in_hours,
    )
    return ImageShareCodeResponse(**result)


@router.get("/{image_id}/shares", response_model=list[ImageShareInfo])
async def list_image_shares(
    image_id: str,
    current_user: dict = Depends(get_current_user),
    service: ImageService = Depends(get_image_service),
):
    """List users with access to the image (owner only)."""
    return await service.list_shares(image_id, current_user["id"])


@router.post("/{image_id}/share", response_model=ImageShareResponse)
async def share_image(
    image_id: str,
    payload: ImageShareRequest,
    current_user: dict = Depends(get_current_user),
    service: ImageService = Depends(get_image_service),
):
    """Grant another user access to the image (owner only)."""
    share = await service.share(
        image_id,
        current_user["id"],
        payload.user_id,
        payload.expires_in_hours,
    )
    return ImageShareResponse(
        image_id=image_id,
        user_id=share["user_id"],
        expires_at=share["expires_at"],
    )


@router.delete("/{image_id}/share/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_share(
    image_id: str,
    user_id: str,
    current_user: dict = Depends(get_current_user),
    service: ImageService = Depends(get_image_service),
):
    """Remove a previously granted share (owner only)."""
    await service.revoke(image_id, current_user["id"], user_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{image_id}/encrypt", response_model=ImageResponse)
async def encrypt_image(
    image_id: str,
    current_user: dict = Depends(get_current_user),
    service: ImageService = Depends(get_image_service),
):
    """Encrypt the stored bytes with the app key (owner only)."""
    return await service.encrypt(image_id, current_user["id"])


@router.post("/{image_id}/decrypt")
async def decrypt_image(
    image_id: str,
    current_user: dict = Depends(get_current_user),
    service: ImageService = Depends(get_image_service),
):
    """Return the decrypted bytes (owner or shared user only)."""
    try:
        data = await service.decrypt(image_id, current_user["id"])
    except NoFile as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "image not found") from exc
    return Response(content=data, media_type="application/octet-stream")


@router.post(
    "/{image_id}/transform",
    response_model=ImageProcessStatus,
    status_code=status.HTTP_202_ACCEPTED,
)
async def transform_image(
    image_id: str,
    transform: ImageTransformRequest,
    current_user: dict = Depends(get_current_user),
    service: ImageService = Depends(get_image_service),
):
    """Queue a transformation for the Celery worker and return its status."""
    # Fail with 404/403/410 before queueing a job that cannot run.
    await service.get_metadata(image_id, current_user["id"])

    try:
        # delay() only publishes the message; it is not awaitable.
        # model_dump() keeps the payload JSON-serializable for Celery.
        transform_image_task.delay(image_id, transform.model_dump())
    except Exception as exc:
        logger.exception("Could not queue transform for image %s", image_id)
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "could not queue transformation"
        ) from exc

    return ImageProcessStatus(image_id=image_id, status="queued", progress=0.0)


@router.delete("/{image_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_image(
    image_id: str,
    current_user: dict = Depends(get_current_user),
    service: ImageService = Depends(get_image_service),
):
    """Delete an image and its GridFS bytes (owner only)."""
    await service.delete(image_id, current_user["id"])
    return Response(status_code=status.HTTP_204_NO_CONTENT)
