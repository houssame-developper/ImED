"""Celery task that applies an image transformation stored in GridFS.

The API only queues the job; all heavy work happens here so the request stays
fast. The task owns its Mongo client because it runs in a separate process
from the API (same pattern as ``purge_expired_images_task``).
"""

import asyncio
import logging
from base64 import b64decode

from app.config.celery import celery_app
from app.config.settings import settings
from app.repo.fileStorage import FileStorage
from app.repo.image import ImageRepo
from app.utils.encryption_utils import decrypt_image, encrypt_image
from app.utils.image_utils import transform_image_bytes
from motor.motor_asyncio import AsyncIOMotorClient

logger = logging.getLogger(__name__)

# Stored MIME types mapped to the Pillow format used to re-encode the bytes.
# Unknown types fall back to PNG so the result is always a valid image.
FORMAT_BY_CONTENT_TYPE = {
    "image/png": "PNG",
    "image/jpeg": "JPEG",
    "image/jpg": "JPEG",
    "image/webp": "WEBP",
}


@celery_app.task(name="images.transform", bind=True, max_retries=3)
def transform_image_task(self, image_id: str, transformation: dict) -> None:
    """Run one queued transformation, retrying transient failures.

    ``transformation`` is JSON-safe (the API sends ``model_dump()``), e.g.
    ``{"transformation_type": "resize", "parameters": {"width": 800}}``.
    """
    try:
        asyncio.run(_transform(image_id, transformation))
    except Exception as exc:
        # Marked "failed" by _transform; retry a few times in case it was transient.
        logger.warning("Transform %s failed, scheduling retry: %s", image_id, exc)
        raise self.retry(exc=exc, countdown=5)


async def _transform(image_id: str, transformation: dict) -> None:
    """Load the image, transform its bytes and store the result back in GridFS."""
    client = AsyncIOMotorClient(settings.mongo_uri)
    db = client[settings.mongo_db]
    # Build the repositories once: reusing them is what makes the error path
    # able to record "failed" even when the transform itself raises.
    repo, storage = ImageRepo(db), FileStorage(db)
    try:
        doc = await repo.get_by_id(image_id)
        if doc is None:
            # The TTL purge may have removed it between queueing and running.
            logger.info("Skipping transform, image %s no longer exists", image_id)
            return

        await repo.update_status(image_id, "processing")

        # Read the stored bytes (ciphertext when the image is encrypted).
        grid_out = await storage.open(doc["file_id"])
        data = await grid_out.read()

        key = None
        if doc.get("encrypted"):
            key = _encryption_key()
            # Transform plaintext only; the flag is restored after the edit.
            data = decrypt_image(data, key)

        image_format = FORMAT_BY_CONTENT_TYPE.get(doc["content_type"].lower(), "PNG")
        new_bytes = transform_image_bytes(
            data,
            transformation.get("transformation_type"),
            transformation.get("parameters"),
            image_format,
        )

        if key is not None:
            new_bytes = encrypt_image(new_bytes, key)

        # Replace the GridFS file in place: same file_id, new content.
        await storage.update(
            doc["file_id"], new_bytes, doc["content_type"], doc["filename"]
        )
        await repo.update_status(image_id, "processed")
    except Exception as exc:
        # Record the reason so the API/user can see why the job failed.
        await repo.update_status(image_id, "failed", error=str(exc))
        logger.exception("Transform failed for image %s", image_id)
        raise
    finally:
        client.close()


def _encryption_key() -> bytes:
    """Decode the base64 AES key from settings; fail clearly when unset."""
    if not settings.encryption_key:
        raise RuntimeError("encryption key is not configured")
    return b64decode(settings.encryption_key)
