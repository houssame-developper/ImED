"""Image business logic: validation, storage, sharing and retention."""

from base64 import b64decode
from datetime import UTC, datetime, timedelta
from io import BytesIO
from typing import Any

from app.config.settings import settings
from app.repo.fileStorage import FileStorage
from app.repo.image import ImageRepo
from app.repo.user import UserRepo
from app.schemas.image import ImageResponse
from app.service.encryption import EncryptionService
from app.service.share_codes import ShareCodeService, format_code
from fastapi import HTTPException, UploadFile, status
from PIL import Image

# Images are temporary: the purge task removes them two days after upload.
IMAGE_TTL = timedelta(days=2)


def _as_utc(value: datetime) -> datetime:
    """Mongo returns naive datetimes; treat them as UTC before comparing."""
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


class ImageService:
    """Create, read, share and purge images; enforce ownership and expiry."""

    def __init__(
        self,
        storage: FileStorage,
        repo: ImageRepo,
        users: UserRepo,
        share_codes: ShareCodeService | None = None,
    ) -> None:
        self.storage = storage
        self.repo = repo
        self.users = users
        self.crypto = EncryptionService()
        self.share_codes = share_codes or ShareCodeService()

    # --- upload / read ---------------------------------------------------

    def _validate(self, data: bytes, content_type: str) -> tuple[int, int]:
        """Reject empty/oversized/wrong-type images; return (width, height)."""
        if not data:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "empty file")
        if len(data) > settings.upload_max_bytes:
            raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "file too large")

        allowed = {ext.strip().lower() for ext in settings.allowed_image_types.split(",")}
        if content_type.rsplit("/", 1)[-1].lower() not in allowed:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                f"unsupported image type: {content_type}",
            )

        try:
            with Image.open(BytesIO(data)) as img:
                width, height = img.size
        except Exception as exc:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT, "not a valid image"
            ) from exc

        if width * height > settings.image_max_pixels:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT, "image dimensions too large"
            )
        return width, height

    async def upload(self, file: UploadFile, owner_id: str) -> ImageResponse:
        """Validate, store in GridFS and record metadata with a 2-day TTL."""
        data = await file.read()
        content_type = file.content_type or "application/octet-stream"
        width, height = self._validate(data, content_type)

        file_id = await self.storage.save(data, content_type, file.filename)
        doc = await self.repo.create(
            {
                "owner_id": owner_id,
                "file_id": file_id,
                "filename": file.filename or "upload",
                "content_type": content_type,
                "size_bytes": len(data),
                "width": width,
                "height": height,
                "encrypted": False,
                "expires_at": datetime.now(UTC) + IMAGE_TTL,
            }
        )
        return self._to_response(doc)

    async def list_images(self, user_id: str) -> list[ImageResponse]:
        """Owned images plus images shared with `user_id`; expired ones are hidden."""
        docs = await self.repo.list_for_user(user_id)
        return [self._to_response(doc) for doc in docs if not self._is_expired(doc)]

    async def get_metadata(self, image_id: str, user_id: str) -> ImageResponse:
        """Metadata is visible to the owner and to users the image is shared with."""
        doc = await self._get_doc(image_id)
        self._require_access(doc, user_id)
        self._ensure_not_expired(doc)
        return self._to_response(doc)

    async def get_content(self, image_id: str, user_id: str) -> tuple[bytes, str]:
        """Return the stored bytes and MIME type for an authorised user."""
        doc = await self._get_doc(image_id)
        self._require_access(doc, user_id)
        self._ensure_not_expired(doc)
        return await self._read_blob(doc), doc["content_type"]

    # --- sharing ---------------------------------------------------------

    async def share(
        self,
        image_id: str,
        owner_id: str,
        target_user_id: str,
        expires_in_hours: int | None = None,
    ) -> dict[str, Any]:
        """Owner grants another existing user access, optionally time-limited."""
        doc = await self._get_doc(image_id)
        self._require_owner(doc, owner_id)
        self._ensure_not_expired(doc)

        if target_user_id == owner_id:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST, "cannot share an image with yourself"
            )
        if await self.users.get_by_id(target_user_id) is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "target user not found")

        expires_at = None
        if expires_in_hours is not None:
            expires_at = datetime.now(UTC) + timedelta(hours=expires_in_hours)
            image_expires = doc.get("expires_at")
            # A share can never outlive the temporary image itself.
            if image_expires is not None and expires_at > _as_utc(image_expires):
                expires_at = _as_utc(image_expires)

        if not await self.repo.grant_access(doc["_id"], owner_id, target_user_id, expires_at):
            raise HTTPException(status.HTTP_404_NOT_FOUND, "image not found")
        return {"user_id": target_user_id, "expires_at": expires_at}

    async def revoke(self, image_id: str, owner_id: str, target_user_id: str) -> None:
        """Owner removes a previously granted share."""
        doc = await self._get_doc(image_id)
        self._require_owner(doc, owner_id)
        if not await self.repo.revoke_access(doc["_id"], owner_id, target_user_id):
            raise HTTPException(status.HTTP_404_NOT_FOUND, "share not found")

    async def create_share_code(
        self,
        image_id: str,
        owner_id: str,
        expires_in_hours: int | None = None,
    ) -> dict[str, Any]:
        """Owner creates a single-use code that grants access to this image."""
        doc = await self._get_doc(image_id)
        self._require_owner(doc, owner_id)
        self._ensure_not_expired(doc)

        hours = expires_in_hours or settings.share_code_default_hours
        hours = min(hours, settings.share_code_max_hours)
        expires_at = datetime.now(UTC) + timedelta(hours=hours)

        # A code can never outlive the temporary image itself.
        image_expires = doc.get("expires_at")
        if image_expires is not None:
            expires_at = min(expires_at, _as_utc(image_expires))

        created = await self.share_codes.create(image_id, owner_id, expires_at)
        return {
            "image_id": image_id,
            "code": format_code(created["code"]),
            "expires_at": created["expires_at"],
        }

    async def redeem_share_code(self, code: str, user_id: str) -> dict[str, Any]:
        """Redeem a code atomically: only one caller can ever consume it."""
        # Atomic GETDEL: from here on, this request alone owns the code.
        payload = await self.share_codes.consume(code)
        if payload is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "invalid or expired share code")

        expires_at = datetime.fromisoformat(payload["expires_at"])
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=UTC)
        if expires_at <= datetime.now(UTC):
            raise HTTPException(status.HTTP_404_NOT_FOUND, "invalid or expired share code")

        if payload["owner_id"] == user_id:
            # Owner already has access; give the code back for a real recipient.
            await self.share_codes.restore(code, payload)
            raise HTTPException(status.HTTP_409_CONFLICT, "you already own this image")

        try:
            doc = await self._get_doc(payload["image_id"])  # 404 if deleted: code stays consumed
            if self._is_expired(doc):
                raise HTTPException(status.HTTP_410_GONE, "image expired")
            granted = await self.repo.grant_access(
                doc["_id"], payload["owner_id"], user_id, expires_at
            )
        except HTTPException:
            raise
        except Exception:
            # Infrastructure failure (e.g. MongoDB down): the code was not used.
            await self.share_codes.restore(code, payload)
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "try again later")

        if not granted:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "image not found")
        return {"image_id": payload["image_id"], "expires_at": expires_at}

    async def list_shares(self, image_id: str, owner_id: str) -> list[dict[str, Any]]:
        """Owner lists everyone with access, including expired entries."""
        doc = await self._get_doc(image_id)
        self._require_owner(doc, owner_id)

        now = datetime.now(UTC)
        rows: list[dict[str, Any]] = []
        for share in doc.get("shared_with") or []:
            user = await self.users.get_by_id(share.get("user_id", ""))
            expires_at = share.get("expires_at")
            rows.append(
                {
                    "user_id": share.get("user_id", ""),
                    "email": (user or {}).get("email"),
                    "granted_at": share.get("granted_at"),
                    "expires_at": expires_at,
                    "active": expires_at is None or _as_utc(expires_at) > now,
                }
            )
        return rows

    # --- encryption ------------------------------------------------------

    async def encrypt(self, image_id: str, owner_id: str) -> ImageResponse:
        """Encrypt the stored bytes with the app key and flag the image."""
        doc = await self._get_doc(image_id)
        self._require_owner(doc, owner_id)
        self._ensure_not_expired(doc)
        if doc.get("encrypted"):
            raise HTTPException(status.HTTP_409_CONFLICT, "image is already encrypted")

        blob = self.crypto.encrypt_image(await self._read_blob(doc), self._app_key())
        # Replacing the stream keeps the GridFS id, so only the bytes change.
        await self.storage.update(
            doc["file_id"], blob, "application/octet-stream", doc["filename"]
        )
        await self.repo.set_encrypted(doc["_id"], True)
        doc["encrypted"] = True
        doc["updated_at"] = datetime.now(UTC)
        return self._to_response(doc)

    async def decrypt(self, image_id: str, user_id: str) -> bytes:
        """Owner or shared user decrypts the stored bytes with the app key."""
        doc = await self._get_doc(image_id)
        self._require_access(doc, user_id)
        self._ensure_not_expired(doc)
        if not doc.get("encrypted"):
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "image is not encrypted")
        return self.crypto.decrypt_image(await self._read_blob(doc), self._app_key())

    # --- delete / retention ----------------------------------------------

    async def delete(self, image_id: str, owner_id: str) -> None:
        """Owner deletes the GridFS file and its metadata."""
        doc = await self._get_doc(image_id)
        self._require_owner(doc, owner_id)
        await self.storage.delete(doc["file_id"])
        await self.repo.delete(doc["_id"])

    async def purge_expired(self, limit: int = 100) -> int:
        """Delete expired images (GridFS + metadata); returns how many were removed."""
        removed = 0
        for doc in await self.repo.list_expired(limit=limit):
            await self.storage.delete(doc["file_id"])  # idempotent for missing files
            if await self.repo.delete(doc["_id"]):
                removed += 1
        return removed

    # --- helpers ---------------------------------------------------------

    def _app_key(self) -> bytes:
        """Decode the base64 app-wide AES key from settings."""
        if not settings.encryption_key:
            raise HTTPException(
                status.HTTP_500_INTERNAL_SERVER_ERROR, "encryption key is not configured"
            )
        return b64decode(settings.encryption_key)

    async def _get_doc(self, image_id: str) -> dict[str, Any]:
        doc = await self.repo.get_by_id(image_id)
        if doc is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "image not found")
        return doc

    async def _read_blob(self, doc: dict[str, Any]) -> bytes:
        grid_out = await self.storage.open(doc["file_id"])
        return await grid_out.read()

    def _require_owner(self, doc: dict[str, Any], user_id: str) -> None:
        if doc.get("owner_id") != user_id:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "only the owner can do this")

    def _require_access(self, doc: dict[str, Any], user_id: str) -> None:
        if not self._has_access(doc, user_id):
            raise HTTPException(
                status.HTTP_403_FORBIDDEN, "you do not have access to this image"
            )

    def _has_access(self, doc: dict[str, Any], user_id: str) -> bool:
        """True for the owner and for unexpired shares."""
        if doc.get("owner_id") == user_id:
            return True
        now = datetime.now(UTC)
        for share in doc.get("shared_with") or []:
            if share.get("user_id") != user_id:
                continue
            expires_at = share.get("expires_at")
            if expires_at is None or _as_utc(expires_at) > now:
                return True
        return False

    def _is_expired(self, doc: dict[str, Any]) -> bool:
        expires_at = doc.get("expires_at")
        return expires_at is not None and _as_utc(expires_at) <= datetime.now(UTC)

    def _ensure_not_expired(self, doc: dict[str, Any]) -> None:
        """Expired images are gone even before the purge task runs."""
        if self._is_expired(doc):
            raise HTTPException(status.HTTP_410_GONE, "image expired")

    def _to_response(self, doc: dict[str, Any]) -> ImageResponse:
        updated_at = doc.get("updated_at")
        expires_at = doc.get("expires_at")
        return ImageResponse(
            id=str(doc["_id"]),
            owner_id=doc["owner_id"],
            filename=doc["filename"],
            content_type=doc["content_type"],
            size_bytes=doc["size_bytes"],
            width=doc.get("width"),
            height=doc.get("height"),
            encrypted=doc.get("encrypted", False),
            status=doc["status"],
            created_at=_as_utc(doc["created_at"]),
            updated_at=_as_utc(updated_at) if updated_at else None,
            expires_at=_as_utc(expires_at) if expires_at else None,
        )
