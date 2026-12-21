"""Tests for the user profile endpoints and repository ID handling."""

import asyncio
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

import pytest
from app.api.user_routes import (
    delete_current_user,
    get_current_user_profile,
    update_current_user_profile,
)
from app.config.settings import settings
from app.depends.security import get_current_user
from app.repo.user import UserRepo
from app.schemas.auth import TokenPayload
from app.schemas.user import UserResponse, UserUpdate
from app.service import user as user_service_module
from app.service.user import UserService
from app.utils.password_utils import hash_password, verify_password
from bson import ObjectId
from fastapi import HTTPException


def run(coro):
    """Run a coroutine without needing pytest-asyncio."""
    return asyncio.run(coro)


def make_user(**overrides: Any) -> dict[str, Any]:
    """Build a user document shaped like the MongoDB one."""
    user: dict[str, Any] = {
        "_id": ObjectId(),
        "email": "user@example.com",
        "full_name": "Test User",
        "is_active": True,
        "created_at": datetime(2026, 1, 1, tzinfo=UTC),
        "password_hash": hash_password("Old-pass-1"),
    }
    user.update(overrides)
    return user


class FakeUserRepo:
    """In-memory UserRepo double for service and route tests."""

    def __init__(self, user: dict[str, Any] | None = None) -> None:
        self.user = user

    async def get_by_id(self, user_id: str) -> dict[str, Any] | None:
        if self.user is None or str(self.user["_id"]) != user_id:
            return None
        return self.user

    async def update(self, user_id: str, update_data: dict[str, Any]) -> dict[str, Any] | None:
        if self.user is None or str(self.user["_id"]) != user_id:
            return None
        self.user.update(update_data)
        return self.user

    async def delete(self, user_id: str) -> bool:
        if self.user is None or str(self.user["_id"]) != user_id:
            return False
        self.user = None
        return True


class FakeCollection:
    """Captures the filter passed to MongoDB so we can assert the type."""

    def __init__(self, doc: dict[str, Any]) -> None:
        self.doc = doc
        self.filters: list[dict[str, Any]] = []
        self.updates: list[dict[str, Any]] = []
        self.delete_filters: list[dict[str, Any]] = []

    async def update_one(self, filter_: dict[str, Any], update: dict[str, Any]):
        self.filters.append(filter_)
        self.updates.append(update)
        matched = 1 if filter_["_id"] == self.doc["_id"] else 0
        return SimpleNamespace(matched_count=matched)

    async def find_one(self, filter_: dict[str, Any]) -> dict[str, Any] | None:
        return self.doc if filter_["_id"] == self.doc["_id"] else None

    async def delete_one(self, filter_: dict[str, Any]):
        self.delete_filters.append(filter_)
        deleted = 1 if filter_["_id"] == self.doc["_id"] else 0
        return SimpleNamespace(deleted_count=deleted)


class FakeDb:
    """Minimal database double exposing one collection."""

    def __init__(self, collection: FakeCollection) -> None:
        self.collection = collection

    def __getitem__(self, name: str) -> FakeCollection:
        return self.collection


# --- token dependency -------------------------------------------------------


def test_get_current_user_uses_token_subject_as_id():
    """The dependency must expose the token subject as the user ID only."""
    payload = TokenPayload(sub="507f1f77bcf86cd799439011", exp=1.0, iat=1.0, type="access")

    current_user = get_current_user(payload)

    assert current_user == {"id": "507f1f77bcf86cd799439011", "is_active": True}
    assert "email" not in current_user


# --- repository -------------------------------------------------------------


def test_to_object_id_converts_valid_id():
    """A valid hex string must become an ObjectId."""
    raw = "507f1f77bcf86cd799439011"

    assert UserRepo._to_object_id(raw) == ObjectId(raw)


@pytest.mark.parametrize("bad_id", ["", "not-an-id", "507f1f77bcf86cd79943901"])
def test_to_object_id_rejects_invalid_id(bad_id):
    """Invalid IDs must not raise; they map to None (route returns 404)."""
    assert UserRepo._to_object_id(bad_id) is None


def test_repo_accepts_real_database_object():
    """A real motor database must not be truth-tested (pymongo forbids it)."""
    from motor.motor_asyncio import AsyncIOMotorClient

    client = AsyncIOMotorClient(settings.mongo_uri)
    db = client[settings.mongo_db]

    repo = UserRepo(db=db)

    assert repo.db is db
    client.close()


def test_update_filters_by_object_id():
    """The update filter must use ObjectId, not the raw string."""
    doc = make_user()
    collection = FakeCollection(doc)
    repo = UserRepo(db=FakeDb(collection))

    result = run(repo.update(str(doc["_id"]), {"full_name": "New Name"}))

    assert isinstance(collection.filters[0]["_id"], ObjectId)
    assert collection.filters[0]["_id"] == doc["_id"]
    assert result is doc


def test_update_unknown_user_returns_none():
    """An unmatched _id must report a missing user."""
    collection = FakeCollection(make_user())
    repo = UserRepo(db=FakeDb(collection))

    assert run(repo.update(str(ObjectId()), {"full_name": "New Name"})) is None


def test_update_invalid_id_returns_none_without_querying():
    """An invalid ID must short-circuit instead of hitting MongoDB."""
    collection = FakeCollection(make_user())
    repo = UserRepo(db=FakeDb(collection))

    assert run(repo.update("not-an-id", {"full_name": "New Name"})) is None
    assert collection.filters == []


# --- service ----------------------------------------------------------------


def test_get_by_id_returns_user():
    """The service must return the document for a known ID."""
    user = make_user()
    service = UserService(repo=FakeUserRepo(user))

    assert run(service.get_by_id(str(user["_id"]))) is user


def test_get_by_id_missing_returns_none():
    """An unknown ID must return None."""
    service = UserService(repo=FakeUserRepo(make_user()))

    assert run(service.get_by_id(str(ObjectId()))) is None


def test_update_hashes_password_and_hides_hash():
    """A password change must be hashed and never returned."""
    user = make_user()
    service = UserService(repo=FakeUserRepo(user))

    result = run(service.update(str(user["_id"]), {"password": "New-pass-2"}))

    assert "password" not in user
    assert "password_hash" not in result
    assert verify_password("New-pass-2", user["password_hash"]) is True
    assert verify_password("Old-pass-1", user["password_hash"]) is False


# --- routes -----------------------------------------------------------------


def test_get_profile_returns_mapped_response():
    """GET /users/me must serialize _id as a string id."""
    user = make_user()
    service = UserService(repo=FakeUserRepo(user))

    response = run(
        get_current_user_profile(current_user={"id": str(user["_id"])}, user_service=service)
    )

    assert isinstance(response, UserResponse)
    assert response.id == str(user["_id"])
    assert response.email == user["email"]
    assert response.created_at == "2026-01-01T00:00:00+00:00"


def test_get_profile_unknown_user_returns_404():
    """A token pointing to a deleted user must return 404."""
    service = UserService(repo=FakeUserRepo(make_user()))

    with pytest.raises(HTTPException) as exc:
        run(
            get_current_user_profile(
                current_user={"id": str(ObjectId())}, user_service=service
            )
        )

    assert exc.value.status_code == 404
    assert exc.value.detail == "User not found"


def test_update_profile_returns_mapped_response():
    """PUT /users/me must return the updated, mapped user."""
    user = make_user()
    service = UserService(repo=FakeUserRepo(user))

    response = run(
        update_current_user_profile(
            update_data=UserUpdate(full_name="New Name"),
            current_user={"id": str(user["_id"])},
            user_service=service,
        )
    )

    assert response.id == str(user["_id"])
    assert response.full_name == "New Name"
    assert user["full_name"] == "New Name"


def test_update_profile_missing_id_returns_400():
    """A token without a subject must be rejected before touching the DB."""
    service = UserService(repo=FakeUserRepo(make_user()))

    with pytest.raises(HTTPException) as exc:
        run(
            update_current_user_profile(
                update_data=UserUpdate(full_name="New Name"),
                current_user={},
                user_service=service,
            )
        )

    assert exc.value.status_code == 400
    assert exc.value.detail == "User ID not found in token"


# --- delete account ---------------------------------------------------------


def test_delete_account_removes_user_and_cache(monkeypatch):
    """DELETE /users/me must remove the document and clear the cache."""
    user = make_user()
    cleared: list[str] = []

    async def fake_delete_cache(user_id: str) -> bool:
        cleared.append(user_id)
        return True

    monkeypatch.setattr(user_service_module, "delete_cached_user_async", fake_delete_cache)
    service = UserService(repo=FakeUserRepo(user))

    result = run(delete_current_user(current_user={"id": str(user["_id"])}, user_service=service))

    assert result is None
    assert service.repo.user is None
    assert cleared == [str(user["_id"])]


def test_delete_unknown_user_returns_404(monkeypatch):
    """Deleting a user that no longer exists must be a 404, not a silent success."""
    cleared: list[str] = []

    async def fake_delete_cache(user_id: str) -> bool:
        cleared.append(user_id)
        return True

    monkeypatch.setattr(user_service_module, "delete_cached_user_async", fake_delete_cache)
    service = UserService(repo=FakeUserRepo(make_user()))

    with pytest.raises(HTTPException) as exc:
        run(delete_current_user(current_user={"id": str(ObjectId())}, user_service=service))

    assert exc.value.status_code == 404
    assert exc.value.detail == "User not found"
    # A failed delete must not evict the cache.
    assert cleared == []


def test_delete_filters_by_object_id():
    """The delete filter must use ObjectId, not the raw string."""
    doc = make_user()
    collection = FakeCollection(doc)
    repo = UserRepo(db=FakeDb(collection))

    assert run(repo.delete(str(doc["_id"]))) is True
    assert isinstance(collection.delete_filters[0]["_id"], ObjectId)


def test_delete_invalid_id_returns_false_without_querying():
    """An invalid ID must short-circuit instead of hitting MongoDB."""
    collection = FakeCollection(make_user())
    repo = UserRepo(db=FakeDb(collection))

    assert run(repo.delete("not-an-id")) is False
    assert collection.delete_filters == []
