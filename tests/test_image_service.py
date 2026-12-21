"""Tests for app/repo/image.py and app/service/image.py (metadata, sharing, TTL)."""

import asyncio
import base64
from datetime import UTC, datetime, timedelta
from io import BytesIO
from uuid import uuid4

import pytest
from app.config.settings import settings
from app.repo.fileStorage import FileStorage
from app.repo.image import ImageRepo
from app.repo.user import UserRepo
from app.service.image import ImageService
from fastapi import HTTPException
from PIL import Image as PILImage
from starlette.datastructures import UploadFile

# A valid 32-byte AES key, independent from whatever is in .env.
KEY_B64 = base64.b64encode(b"k" * 32).decode()


def run_with_services(scenario):
    """Run `scenario(service, repo, users, db)` against a throwaway Mongo database."""

    async def wrapper():
        from motor.motor_asyncio import AsyncIOMotorClient

        client = AsyncIOMotorClient(settings.mongo_uri, serverSelectionTimeoutMS=2000)
        db_name = f"image_edit_test_{uuid4().hex[:8]}"
        db = client[db_name]
        try:
            await client.admin.command("ping")
        except Exception as exc:
            client.close()
            pytest.skip(f"MongoDB not reachable at {settings.mongo_uri}: {exc}")
        try:
            users = UserRepo(db)
            repo = ImageRepo(db)
            service = ImageService(FileStorage(db), repo, users)
            await scenario(service, repo, users, db)
        finally:
            await client.drop_database(db_name)
            client.close()

    asyncio.run(wrapper())


def png_bytes(size=(8, 4), color=(255, 0, 0)) -> bytes:
    """Build a real PNG in memory so Pillow validation passes."""
    out = BytesIO()
    PILImage.new("RGB", size, color).save(out, format="PNG")
    return out.getvalue()


def make_upload(data: bytes | None = None, filename="photo.png", content_type="image/png"):
    """Build a Starlette UploadFile without going through HTTP."""
    payload = png_bytes() if data is None else data
    return UploadFile(
        file=BytesIO(payload),
        filename=filename,
        headers={"content-type": content_type},
    )


async def make_user(users: UserRepo, email: str) -> str:
    doc = await users.create({"email": email})
    return str(doc["_id"])


# --- upload -------------------------------------------------------------


def test_upload_stores_metadata_and_file():
    """An upload must persist metadata, a 2-day expiry and the GridFS bytes."""

    async def scenario(service, repo, users, db):
        owner_id = await make_user(users, "owner@example.com")
        data = png_bytes(size=(8, 4))

        response = await service.upload(make_upload(data), owner_id)

        assert response.owner_id == owner_id
        assert response.encrypted is False
        assert response.status == "pending"
        assert response.size_bytes == len(data)
        assert (response.width, response.height) == (8, 4)
        assert response.content_type == "image/png"
        hours = (response.expires_at - datetime.now(UTC)).total_seconds() / 3600
        assert 47.9 < hours <= 48.1

        doc = await repo.get_by_id(response.id)
        assert doc["file_id"] is not None
        assert doc["expires_at"] is not None

        grid_out = await service.storage.open(doc["file_id"])
        assert await grid_out.read() == data

    run_with_services(scenario)


def test_upload_rejects_invalid_input():
    """Empty, wrong-type and undecodable files must all be rejected with 422."""

    async def scenario(service, repo, users, db):
        owner_id = await make_user(users, "owner@example.com")

        for upload in (
            make_upload(b""),
            make_upload(png_bytes(), content_type="text/plain"),
            make_upload(b"not-an-image", content_type="image/png"),
        ):
            with pytest.raises(HTTPException) as exc:
                await service.upload(upload, owner_id)
            assert exc.value.status_code == 422

    run_with_services(scenario)


def test_upload_rejects_oversized_file(monkeypatch):
    """Files above settings.upload_max_bytes must return 413."""

    async def scenario(service, repo, users, db):
        owner_id = await make_user(users, "owner@example.com")
        data = png_bytes()
        monkeypatch.setattr(settings, "upload_max_bytes", len(data) - 1)

        with pytest.raises(HTTPException) as exc:
            await service.upload(make_upload(data), owner_id)
        assert exc.value.status_code == 413

    run_with_services(scenario)


def test_list_images_includes_shared_and_hides_expired():
    """The list shows owned + shared images, newest data only, no expired ones."""

    async def scenario(service, repo, users, db):
        owner_id = await make_user(users, "owner@example.com")
        friend_id = await make_user(users, "friend@example.com")
        first = await service.upload(make_upload(), owner_id)
        second = await service.upload(make_upload(), owner_id)
        await service.share(second.id, owner_id, friend_id)

        owned = {image.id for image in await service.list_images(owner_id)}
        assert owned == {first.id, second.id}

        shared = {image.id for image in await service.list_images(friend_id)}
        assert shared == {second.id}

        doc = await repo.get_by_id(first.id)
        await db["images"].update_one(
            {"_id": doc["_id"]},
            {"$set": {"expires_at": datetime.now(UTC) - timedelta(seconds=1)}},
        )
        remaining = {image.id for image in await service.list_images(owner_id)}
        assert first.id not in remaining

    run_with_services(scenario)


# --- access -------------------------------------------------------------


def test_only_owner_reads_without_a_share():
    """A non-owner must get 403 for metadata and content until shared."""

    async def scenario(service, repo, users, db):
        owner_id = await make_user(users, "owner@example.com")
        other_id = await make_user(users, "other@example.com")
        response = await service.upload(make_upload(), owner_id)

        content, content_type = await service.get_content(response.id, owner_id)
        assert content == png_bytes()
        assert content_type == "image/png"

        for call in (
            service.get_metadata(response.id, other_id),
            service.get_content(response.id, other_id),
        ):
            with pytest.raises(HTTPException) as exc:
                await call
            assert exc.value.status_code == 403

    run_with_services(scenario)


def test_share_grants_then_revoke_removes_access():
    """Sharing lets another user read; revoking takes it back."""

    async def scenario(service, repo, users, db):
        owner_id = await make_user(users, "owner@example.com")
        friend_id = await make_user(users, "friend@example.com")
        response = await service.upload(make_upload(), owner_id)

        share = await service.share(response.id, owner_id, friend_id, expires_in_hours=24)
        assert share["user_id"] == friend_id
        assert share["expires_at"] is not None

        assert (await service.get_content(response.id, friend_id))[0] == png_bytes()

        await service.revoke(response.id, owner_id, friend_id)
        with pytest.raises(HTTPException) as exc:
            await service.get_metadata(response.id, friend_id)
        assert exc.value.status_code == 403

        # Revoking twice reports that no share was found.
        with pytest.raises(HTTPException) as exc:
            await service.revoke(response.id, owner_id, friend_id)
        assert exc.value.status_code == 404

    run_with_services(scenario)


def test_share_rejects_self_unknown_user_and_non_owner():
    """Sharing is owner-only and needs a real, different target user."""

    async def scenario(service, repo, users, db):
        owner_id = await make_user(users, "owner@example.com")
        other_id = await make_user(users, "other@example.com")
        response = await service.upload(make_upload(), owner_id)

        with pytest.raises(HTTPException) as exc:
            await service.share(response.id, owner_id, owner_id)
        assert exc.value.status_code == 400

        with pytest.raises(HTTPException) as exc:
            await service.share(response.id, owner_id, "6b18c7c2c2c2c2c2c2c2c2c2")
        assert exc.value.status_code == 404

        with pytest.raises(HTTPException) as exc:
            await service.share(response.id, other_id, other_id)
        assert exc.value.status_code == 403

    run_with_services(scenario)


def test_expired_share_blocks_access():
    """A share past its expiry must not grant access anymore."""

    async def scenario(service, repo, users, db):
        owner_id = await make_user(users, "owner@example.com")
        friend_id = await make_user(users, "friend@example.com")
        response = await service.upload(make_upload(), owner_id)
        doc = await repo.get_by_id(response.id)

        past = datetime.now(UTC) - timedelta(minutes=1)
        assert await repo.grant_access(doc["_id"], owner_id, friend_id, past)

        with pytest.raises(HTTPException) as exc:
            await service.get_metadata(response.id, friend_id)
        assert exc.value.status_code == 403

    run_with_services(scenario)


# --- encryption flag ----------------------------------------------------


def test_encrypt_sets_flag_and_shared_user_can_decrypt(monkeypatch):
    """Encrypting replaces the bytes with ciphertext; owner and sharee decrypt it."""

    async def scenario(service, repo, users, db):
        monkeypatch.setattr(settings, "encryption_key", KEY_B64)
        owner_id = await make_user(users, "owner@example.com")
        friend_id = await make_user(users, "friend@example.com")
        response = await service.upload(make_upload(), owner_id)
        await service.share(response.id, owner_id, friend_id)

        encrypted = await service.encrypt(response.id, owner_id)

        assert encrypted.encrypted is True
        doc = await repo.get_by_id(response.id)
        stored = await (await service.storage.open(doc["file_id"])).read()
        assert stored != png_bytes()  # the stream now holds ciphertext

        assert await service.decrypt(response.id, owner_id) == png_bytes()
        assert await service.decrypt(response.id, friend_id) == png_bytes()

        with pytest.raises(HTTPException) as exc:
            await service.encrypt(response.id, owner_id)
        assert exc.value.status_code == 409

    run_with_services(scenario)


def test_decrypt_plain_image_fails():
    """Decrypting a non-encrypted image must be rejected with 400."""

    async def scenario(service, repo, users, db):
        owner_id = await make_user(users, "owner@example.com")
        response = await service.upload(make_upload(), owner_id)

        with pytest.raises(HTTPException) as exc:
            await service.decrypt(response.id, owner_id)
        assert exc.value.status_code == 400

    run_with_services(scenario)


# --- delete / retention -------------------------------------------------


def test_delete_is_owner_only_and_removes_both_stores():
    """Only the owner can delete; metadata and GridFS bytes both disappear."""

    async def scenario(service, repo, users, db):
        owner_id = await make_user(users, "owner@example.com")
        other_id = await make_user(users, "other@example.com")
        response = await service.upload(make_upload(), owner_id)

        with pytest.raises(HTTPException) as exc:
            await service.delete(response.id, other_id)
        assert exc.value.status_code == 403

        await service.delete(response.id, owner_id)

        assert await db["images"].count_documents({}) == 0
        assert await db["fs.files"].count_documents({}) == 0
        with pytest.raises(HTTPException) as exc:
            await service.get_metadata(response.id, owner_id)
        assert exc.value.status_code == 404

    run_with_services(scenario)


def test_expired_image_is_gone_and_purged():
    """Expired images return 410 and the purge removes bytes + metadata only for them."""

    async def scenario(service, repo, users, db):
        owner_id = await make_user(users, "owner@example.com")
        old = await service.upload(make_upload(), owner_id)
        fresh = await service.upload(make_upload(), owner_id)

        doc = await repo.get_by_id(old.id)
        await db["images"].update_one(
            {"_id": doc["_id"]},
            {"$set": {"expires_at": datetime.now(UTC) - timedelta(seconds=1)}},
        )

        with pytest.raises(HTTPException) as exc:
            await service.get_content(old.id, owner_id)
        assert exc.value.status_code == 410

        assert await service.purge_expired() == 1
        assert await db["images"].count_documents({"_id": doc["_id"]}) == 0
        assert await service.get_metadata(fresh.id, owner_id) is not None
        assert await service.get_content(fresh.id, owner_id) is not None

    run_with_services(scenario)


def test_missing_or_invalid_image_id_returns_404():
    """Unknown and malformed ids must both look like 'not found'."""

    async def scenario(service, repo, users, db):
        owner_id = await make_user(users, "owner@example.com")

        for image_id in ("6b18c7c2c2c2c2c2c2c2c2c2", "not-an-object-id"):
            with pytest.raises(HTTPException) as exc:
                await service.get_metadata(image_id, owner_id)
            assert exc.value.status_code == 404

    run_with_services(scenario)


# --- celery registration ------------------------------------------------


def test_purge_task_is_registered():
    """The beat schedule needs the task importable by its name."""
    from app.tasks.image_tasks import purge_expired_images_task

    assert purge_expired_images_task.name == "images.purge_expired"
