"""Integration tests for the Celery transform worker, on a throwaway Mongo DB."""

import asyncio
import base64
from io import BytesIO
from uuid import uuid4

import pytest
from app.config.settings import settings
from app.repo.fileStorage import FileStorage
from app.repo.image import ImageRepo
from app.repo.user import UserRepo
from app.service.image import ImageService
from app.tasks.tasks import _transform
from motor.motor_asyncio import AsyncIOMotorClient
from PIL import Image
from starlette.datastructures import UploadFile

# A valid 32-byte AES key, independent from whatever is in .env.
KEY_B64 = base64.b64encode(b"k" * 32).decode()


def png_bytes(size=(8, 4), color=(255, 0, 0)) -> bytes:
    """Build a real PNG so upload validation and Pillow both accept it."""
    out = BytesIO()
    Image.new("RGB", size, color).save(out, format="PNG")
    return out.getvalue()


def make_upload() -> UploadFile:
    return UploadFile(
        file=BytesIO(png_bytes()),
        filename="photo.png",
        headers={"content-type": "image/png"},
    )


class Services:
    """Small bundle so scenarios do not repeat the repository wiring."""

    def __init__(self, db) -> None:
        self.db = db
        self.users = UserRepo(db)
        self.repo = ImageRepo(db)
        self.service = ImageService(FileStorage(db), self.repo, self.users)

    async def owner(self) -> str:
        doc = await self.users.create({"email": "owner@example.com"})
        return str(doc["_id"])


def run_scenario(monkeypatch, scenario):
    """Point the worker at a fresh DB, skip cleanly when Mongo is offline."""

    async def wrapper():
        client = AsyncIOMotorClient(settings.mongo_uri, serverSelectionTimeoutMS=2000)
        try:
            await client.admin.command("ping")
        except Exception as exc:  # pragma: no cover - only when Mongo is down
            client.close()
            pytest.skip(f"MongoDB not reachable at {settings.mongo_uri}: {exc}")

        db_name = f"image_transform_test_{uuid4().hex[:8]}"
        # _transform builds its own client from settings, so patch the DB name.
        monkeypatch.setattr(settings, "mongo_db", db_name)
        try:
            await scenario(Services(client[db_name]))
        finally:
            await client.drop_database(db_name)
            client.close()

    asyncio.run(wrapper())


def test_transform_resizes_the_stored_bytes(monkeypatch):
    async def scenario(services: Services):
        owner_id = await services.owner()
        image = await services.service.upload(make_upload(), owner_id)

        await _transform(
            image.id,
            {"transformation_type": "resize", "parameters": {"width": 4, "height": 4}},
        )

        doc = await services.repo.get_by_id(image.id)
        assert doc["status"] == "processed"

        content, _ = await services.service.get_content(image.id, owner_id)
        with Image.open(BytesIO(content)) as img:
            assert img.size == (4, 2)  # 8x4 keeps its ratio inside 4x4

    run_scenario(monkeypatch, scenario)


def test_transform_decrypts_and_reencrypts(monkeypatch):
    monkeypatch.setattr(settings, "encryption_key", KEY_B64)

    async def scenario(services: Services):
        owner_id = await services.owner()
        image = await services.service.upload(make_upload(), owner_id)
        await services.service.encrypt(image.id, owner_id)

        await _transform(
            image.id,
            {"transformation_type": "rotate", "parameters": {"degrees": 90}},
        )

        doc = await services.repo.get_by_id(image.id)
        assert doc["status"] == "processed"
        assert doc["encrypted"] is True  # the flag must survive the round trip

        plain = await services.service.decrypt(image.id, owner_id)
        with Image.open(BytesIO(plain)) as img:
            assert img.size == (4, 8)  # 8x4 rotated by 90 degrees

    run_scenario(monkeypatch, scenario)


def test_transform_marks_the_image_as_failed_on_bad_parameters(monkeypatch):
    async def scenario(services: Services):
        owner_id = await services.owner()
        image = await services.service.upload(make_upload(), owner_id)

        with pytest.raises(ValueError):
            await _transform(
                image.id,
                {"transformation_type": "pixelate", "parameters": {}},
            )

        doc = await services.repo.get_by_id(image.id)
        assert doc["status"] == "failed"
        assert "Unsupported transformation" in doc["error"]

    run_scenario(monkeypatch, scenario)
