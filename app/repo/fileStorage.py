"""GridFS-backed storage for uploaded image files."""

from io import BytesIO
from uuid import uuid4

from bson import ObjectId
from gridfs.errors import NoFile
from motor.motor_asyncio import (
    AsyncIOMotorDatabase,
    AsyncIOMotorGridFSBucket,
    AsyncIOMotorGridOut,
)


class FileStorage:
    """Store image binaries in MongoDB GridFS (Developer-owned logic)."""

    def __init__(self, db: AsyncIOMotorDatabase) -> None:
        # The bucket must wrap the async database returned by get_db_async.
        self.bucket = AsyncIOMotorGridFSBucket(db)

    def make_filename_alias(self, content_type: str, filename: str | None = None) -> str:
        """Stable display name; uniqueness lives in `metadata`, not the filename."""
        if filename:
            return filename
        extension = content_type.rsplit("/", 1)[-1]
        return f"upload-{uuid4().hex}.{extension}"

    async def save(
        self, blob: bytes, content_type: str, filename: str | None = None
    ) -> ObjectId:
        """Upload `blob` to GridFS and return the new file id."""
        file_id = await self.bucket.upload_from_stream(
            self.make_filename_alias(content_type, filename),
            BytesIO(blob),
            metadata={"content_type": content_type, "original_filename": filename},
        )
        return file_id

    async def open(self, file_id: ObjectId) -> AsyncIOMotorGridOut:
        """Return a readable stream for `file_id`; raises NoFile when missing."""
        file = await self.bucket.open_download_stream(file_id)
        return file

    async def update(
        self,
        file_id: ObjectId,
        blob: bytes,
        content_type: str,
        filename: str | None = None,
    ) -> ObjectId:
        """Replace the stored file; raises NoFile when `file_id` does not exist."""
        # Call the bucket directly: public delete() is idempotent, but updating a
        # missing id must still raise NoFile instead of silently creating it.
        await self.bucket.delete(file_id)
        await self.bucket.upload_from_stream_with_id(
            file_id,
            self.make_filename_alias(content_type, filename),
            BytesIO(blob),
            metadata={"content_type": content_type, "original_filename": filename},
        )
        return file_id

    async def delete(self, file_id: ObjectId) -> None:
        """Delete the stored file; deleting a missing id is a no-op."""
        try:
            await self.bucket.delete(file_id)
        except NoFile:
            return
