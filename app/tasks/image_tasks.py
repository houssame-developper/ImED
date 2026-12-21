"""Celery tasks for image retention (temporary images expire after 2 days)."""

import asyncio
import logging

from app.config.celery import celery_app
from app.config.settings import settings
from app.repo.fileStorage import FileStorage
from app.repo.image import ImageRepo
from app.repo.user import UserRepo
from app.service.image import ImageService
from motor.motor_asyncio import AsyncIOMotorClient

logger = logging.getLogger(__name__)


@celery_app.task(name="images.purge_expired")
def purge_expired_images_task(limit: int = 100) -> int:
    """Delete images whose `expires_at` has passed (GridFS bytes + metadata)."""
    return asyncio.run(_purge_expired_images(limit))


async def _purge_expired_images(limit: int) -> int:
    # A worker task runs outside the API loop, so it owns its Mongo client.
    client = AsyncIOMotorClient(settings.mongo_uri)
    try:
        db = client[settings.mongo_db]
        repo = ImageRepo(db)
        await repo.ensure_indexes()  # idempotent, safe to run on every tick
        service = ImageService(FileStorage(db), repo, UserRepo(db))
        removed = await service.purge_expired(limit)
        logger.info("Purged %s expired image(s)", removed)
        return removed
    finally:
        client.close()
