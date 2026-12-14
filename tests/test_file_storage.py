"""Tests for app/repo/fileStorage.py (GridFS image storage)."""

import asyncio
from uuid import uuid4

import pytest
from app.config.settings import settings
from app.repo.fileStorage import FileStorage
from bson import ObjectId
from gridfs.errors import NoFile
from motor.motor_asyncio import AsyncIOMotorClient


def run(coro):
    """Run a coroutine without needing pytest-asyncio."""
    return asyncio.run(coro)


def run_with_storage(scenario):
    """Run `scenario(storage, db)` against a throwaway Mongo database.

    Skips the test when MongoDB is not reachable so unit CI stays green.
    """

    async def wrapper():
        client = AsyncIOMotorClient(settings.mongo_uri, serverSelectionTimeoutMS=2000)
        db_name = f"image_edit_test_{uuid4().hex[:8]}"
        db = client[db_name]
        try:
            await client.admin.command("ping")
        except Exception as exc:
            client.close()
            pytest.skip(f"MongoDB not reachable at {settings.mongo_uri}: {exc}")
        try:
            await scenario(FileStorage(db), db)
        finally:
            # Never leave test files behind in GridFS.
            await client.drop_database(db_name)
            client.close()

    run(wrapper())


# --- filename alias (no database needed) ---------------------------------


def test_make_filename_alias_keeps_given_name():
    """An explicit filename must be stored unchanged."""
    storage = FileStorage.__new__(FileStorage)  # alias logic needs no bucket
    assert storage.make_filename_alias("image/png", "photo.png") == "photo.png"


def test_make_filename_alias_builds_unique_name_from_content_type():
    """Without a filename, a unique name with the extension is generated."""
    storage = FileStorage.__new__(FileStorage)
    first = storage.make_filename_alias("image/png")
    second = storage.make_filename_alias("image/png")

    assert first.startswith("upload-")
    assert first.endswith(".png")
    assert first != second  # uniqueness must come from the uuid


# --- GridFS round trip ---------------------------------------------------


def test_save_and_open_roundtrip():
    """save() must store the bytes and metadata; open() must return them."""

    async def scenario(storage, db):
        payload = b"\x89PNG\r\n\x1a\nreal-image-bytes"
        file_id = await storage.save(payload, "image/png", "photo.png")

        assert isinstance(file_id, ObjectId)
        stored = await db["fs.files"].find_one({"_id": file_id})
        assert stored["filename"] == "photo.png"
        assert stored["metadata"] == {
            "content_type": "image/png",
            "original_filename": "photo.png",
        }

        grid_out = await storage.open(file_id)
        assert await grid_out.read() == payload
        assert grid_out.length == len(payload)
        assert grid_out.filename == "photo.png"
        assert grid_out.metadata["content_type"] == "image/png"

    run_with_storage(scenario)


def test_save_without_filename_generates_one():
    """save() without a filename must still produce an upload-*.ext name."""

    async def scenario(storage, db):
        file_id = await storage.save(b"raw", "image/jpeg")

        grid_out = await storage.open(file_id)
        assert grid_out.filename.startswith("upload-")
        # The extension is the MIME subtype as-is: image/jpeg -> .jpeg.
        assert grid_out.filename.endswith(".jpeg")
        assert grid_out.metadata["original_filename"] is None

    run_with_storage(scenario)


def test_update_replaces_content_with_same_id():
    """update() must keep the id, replace the bytes and leave no stale chunks."""

    async def scenario(storage, db):
        file_id = await storage.save(b"first-version", "image/png", "old.png")

        returned_id = await storage.update(file_id, b"second-version", "image/jpeg", "new.jpg")

        assert returned_id == file_id
        grid_out = await storage.open(file_id)
        assert await grid_out.read() == b"second-version"
        assert grid_out.filename == "new.jpg"
        assert grid_out.metadata["content_type"] == "image/jpeg"

        # Reusing the id must not duplicate the files document or the chunks.
        assert await db["fs.files"].count_documents({"_id": file_id}) == 1
        assert await db["fs.chunks"].count_documents({"files_id": file_id}) == 1

    run_with_storage(scenario)


def test_update_on_missing_id_raises_nofile():
    """Current behaviour: update() deletes first, so a missing id raises NoFile."""

    async def scenario(storage, db):
        with pytest.raises(NoFile):
            await storage.update(ObjectId(), b"orphan", "image/png")

    run_with_storage(scenario)


def test_open_unknown_id_raises_nofile():
    """Opening a missing id must raise gridfs NoFile for the service layer."""

    async def scenario(storage, db):
        with pytest.raises(NoFile):
            await storage.open(ObjectId())

    run_with_storage(scenario)


def test_delete_removes_file_and_is_idempotent():
    """delete() must remove the file; deleting a missing id must not raise."""

    async def scenario(storage, db):
        file_id = await storage.save(b"to-delete", "image/png", "gone.png")

        await storage.delete(file_id)

        assert await db["fs.files"].count_documents({"_id": file_id}) == 0
        assert await db["fs.chunks"].count_documents({"files_id": file_id}) == 0
        with pytest.raises(NoFile):
            await storage.open(file_id)

        await storage.delete(file_id)  # second delete is a no-op
        await storage.delete(ObjectId())  # unknown id is a no-op too

    run_with_storage(scenario)


def test_saved_files_are_isolated_per_database():
    """Each test database starts empty so tests cannot leak into each other."""

    async def scenario(storage, db):
        assert await db["fs.files"].count_documents({}) == 0

    run_with_storage(scenario)
