"""Tests for one-time share codes and the image-sharing service logic."""

import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from app.service.image import ImageService
from app.service.share_codes import (
    CODE_LENGTH,
    ShareCodeService,
    format_code,
    normalize_code,
)
from fastapi import HTTPException


class FakeRedis:
    """Minimal in-memory stand-in for AsyncRedisClient."""

    def __init__(self) -> None:
        self.data: dict[str, dict] = {}
        self.ttls: dict[str, int | None] = {}
        self.fail_set = False

    async def set(self, key, value, ttl=None):
        if self.fail_set:
            return False
        self.data[key] = value
        self.ttls[key] = ttl
        return True

    async def get(self, key):
        return self.data.get(key)

    async def delete(self, key):
        self.data.pop(key, None)
        self.ttls.pop(key, None)
        return True

    async def exists(self, key):
        return key in self.data


class FakeCodes:
    """Share-code store with explicit contents, for ImageService tests."""

    def __init__(self) -> None:
        self.entries: dict[str, dict] = {}
        self.deleted: list[str] = []
        self.created: list[tuple] = []

    async def get(self, code):
        return self.entries.get(normalize_code(code))

    async def create(self, image_id, owner_id, expires_at):
        self.created.append((image_id, owner_id, expires_at))
        return {"code": "K7F29QXM", "expires_at": expires_at}

    async def delete(self, code):
        normalized = normalize_code(code)
        self.deleted.append(normalized)
        self.entries.pop(normalized, None)


class FakeImageRepo:
    def __init__(self, doc=None) -> None:
        self.doc = doc
        self.grants: list[tuple] = []

    async def get_by_id(self, image_id):
        return self.doc

    async def grant_access(self, image_id, owner_id, user_id, expires_at):
        self.grants.append((image_id, owner_id, user_id, expires_at))
        return self.doc is not None


class FakeUserRepo:
    def __init__(self, users=None) -> None:
        self.users = users or {}

    async def get_by_id(self, user_id):
        return self.users.get(user_id)


def image_doc(owner_id="owner-1", expires_in=timedelta(days=1), shared_with=None):
    return {
        "_id": "64b000000000000000000001",
        "owner_id": owner_id,
        "expires_at": datetime.now(UTC) + expires_in,
        "shared_with": shared_with or [],
    }


def make_service(doc=None, codes=None, users=None):
    repo = FakeImageRepo(doc)
    service = ImageService(
        storage=None,
        repo=repo,
        users=FakeUserRepo(users),
        share_codes=codes or FakeCodes(),
    )
    return service, repo


# --- code formatting ----------------------------------------------------


def test_normalize_code_ignores_case_spaces_and_dashes():
    assert normalize_code("k7f2-9qxm") == "K7F29QXM"
    assert normalize_code(" K7F2 9QXM ") == "K7F29QXM"
    assert normalize_code("K7F2_9QXM!") == "K7F29QXM"


def test_format_code_groups_the_raw_code():
    assert format_code("K7F29QXM") == "K7F2-9QXM"


# --- ShareCodeService ---------------------------------------------------


def test_create_stores_a_code_with_a_ttl():
    async def scenario():
        redis = FakeRedis()
        service = ShareCodeService(redis)
        expires_at = datetime.now(UTC) + timedelta(hours=2)

        created = await service.create("image-1", "owner-1", expires_at)

        assert len(created["code"]) == CODE_LENGTH
        key = f"share:code:{created['code']}"
        assert redis.data[key] == {
            "image_id": "image-1",
            "owner_id": "owner-1",
            "expires_at": expires_at.isoformat(),
        }
        assert 7000 < redis.ttls[key] <= 7200

    asyncio.run(scenario())


def test_create_rejects_an_expiry_in_the_past():
    async def scenario():
        service = ShareCodeService(FakeRedis())
        with pytest.raises(HTTPException) as exc:
            await service.create(
                "image-1", "owner-1", datetime.now(UTC) - timedelta(seconds=1)
            )
        assert exc.value.status_code == 422

    asyncio.run(scenario())


def test_create_reports_redis_failures():
    async def scenario():
        redis = FakeRedis()
        redis.fail_set = True
        service = ShareCodeService(redis)
        with pytest.raises(HTTPException) as exc:
            await service.create(
                "image-1", "owner-1", datetime.now(UTC) + timedelta(hours=1)
            )
        assert exc.value.status_code == 503

    asyncio.run(scenario())


def test_get_and_delete_normalize_the_code():
    async def scenario():
        redis = FakeRedis()
        service = ShareCodeService(redis)
        expires_at = datetime.now(UTC) + timedelta(hours=1)
        raw = "K7F29QXM"
        redis.data[f"share:code:{raw}"] = {
            "image_id": "image-1",
            "owner_id": "owner-1",
            "expires_at": expires_at.isoformat(),
        }

        assert await service.get("k7f2-9qxm") is not None
        assert await service.get("nope") is None

        await service.delete("K7F2-9QXM")
        assert await service.get(raw) is None

    asyncio.run(scenario())


# --- ImageService.create_share_code -------------------------------------


def test_create_share_code_caps_the_expiry_at_the_image_expiry():
    async def scenario():
        doc = image_doc(expires_in=timedelta(hours=1))
        codes = FakeCodes()
        service, _ = make_service(doc, codes)

        result = await service.create_share_code("image-1", "owner-1", 48)

        assert result["code"] == "K7F2-9QXM"
        _, _, created_expires = codes.created[0]
        # The share can never outlive the image itself.
        assert created_expires == doc["expires_at"]

    asyncio.run(scenario())


def test_create_share_code_requires_the_owner():
    async def scenario():
        service, _ = make_service(image_doc(owner_id="someone-else"))
        with pytest.raises(HTTPException) as exc:
            await service.create_share_code("image-1", "owner-1")
        assert exc.value.status_code == 403

    asyncio.run(scenario())


# --- ImageService.redeem_share_code -------------------------------------


def test_redeem_grants_access_and_consumes_the_code():
    async def scenario():
        doc = image_doc()
        expires_at = datetime.now(UTC) + timedelta(hours=2)
        codes = FakeCodes()
        codes.entries["K7F29QXM"] = {
            "image_id": "image-1",
            "owner_id": "owner-1",
            "expires_at": expires_at.isoformat(),
        }
        service, repo = make_service(doc, codes)

        result = await service.redeem_share_code("k7f2-9qxm", "user-2")

        assert result["image_id"] == "image-1"
        assert repo.grants == [("64b000000000000000000001", "owner-1", "user-2", expires_at)]
        assert codes.deleted == ["K7F29QXM"]

    asyncio.run(scenario())


def test_redeem_rejects_an_unknown_or_used_code():
    async def scenario():
        service, _ = make_service(image_doc())
        with pytest.raises(HTTPException) as exc:
            await service.redeem_share_code("K7F2-9QXM", "user-2")
        assert exc.value.status_code == 404

    asyncio.run(scenario())


def test_redeem_rejects_an_expired_code_and_deletes_it():
    async def scenario():
        codes = FakeCodes()
        codes.entries["K7F29QXM"] = {
            "image_id": "image-1",
            "owner_id": "owner-1",
            "expires_at": (datetime.now(UTC) - timedelta(minutes=1)).isoformat(),
        }
        service, repo = make_service(image_doc(), codes)

        with pytest.raises(HTTPException) as exc:
            await service.redeem_share_code("K7F2-9QXM", "user-2")

        assert exc.value.status_code == 404
        assert repo.grants == []
        assert codes.deleted == ["K7F29QXM"]

    asyncio.run(scenario())


def test_redeem_rejects_the_owner_without_consuming_the_code():
    async def scenario():
        codes = FakeCodes()
        codes.entries["K7F29QXM"] = {
            "image_id": "image-1",
            "owner_id": "owner-1",
            "expires_at": (datetime.now(UTC) + timedelta(hours=1)).isoformat(),
        }
        service, repo = make_service(image_doc(owner_id="owner-1"), codes)

        with pytest.raises(HTTPException) as exc:
            await service.redeem_share_code("K7F2-9QXM", "owner-1")

        assert exc.value.status_code == 409
        assert repo.grants == []
        assert codes.deleted == []

    asyncio.run(scenario())


def test_redeem_deletes_the_code_when_the_image_is_gone_or_expired():
    async def scenario():
        codes = FakeCodes()
        codes.entries["K7F29QXM"] = {
            "image_id": "image-1",
            "owner_id": "owner-1",
            "expires_at": (datetime.now(UTC) + timedelta(hours=1)).isoformat(),
        }
        service, _ = make_service(None, codes)

        with pytest.raises(HTTPException) as exc:
            await service.redeem_share_code("K7F2-9QXM", "user-2")
        assert exc.value.status_code == 404
        assert codes.deleted == ["K7F29QXM"]

        expired = FakeCodes()
        expired.entries["K7F29QXM"] = {
            "image_id": "image-1",
            "owner_id": "owner-1",
            "expires_at": (datetime.now(UTC) + timedelta(hours=1)).isoformat(),
        }
        service, _ = make_service(
            image_doc(expires_in=timedelta(seconds=-1)), expired
        )

        with pytest.raises(HTTPException) as exc:
            await service.redeem_share_code("K7F2-9QXM", "user-2")
        assert exc.value.status_code == 410
        assert expired.deleted == ["K7F29QXM"]

    asyncio.run(scenario())


# --- ImageService.list_shares -------------------------------------------


def test_list_shares_marks_expired_grants():
    async def scenario():
        active_expiry = datetime.now(UTC) + timedelta(hours=5)
        past_expiry = datetime.now(UTC) - timedelta(hours=5)
        doc = image_doc(
            shared_with=[
                {
                    "user_id": "user-2",
                    "granted_at": datetime.now(UTC),
                    "expires_at": active_expiry,
                },
                {
                    "user_id": "user-3",
                    "granted_at": datetime.now(UTC),
                    "expires_at": past_expiry,
                },
            ]
        )
        service, _ = make_service(
            doc, users={"user-2": {"email": "two@example.com"}}
        )

        rows = await service.list_shares("image-1", "owner-1")

        assert rows[0]["email"] == "two@example.com"
        assert rows[0]["active"] is True
        assert rows[1]["email"] is None
        assert rows[1]["active"] is False

    asyncio.run(scenario())
