"""Tests for AuthService registration, login, and logout logic."""

import asyncio
from typing import Any

import jwt
import pytest
from app.config.settings import settings
from app.schemas.auth import UserLogin, UserRegister
from app.service import auth as auth_service_module
from app.service.auth import AuthService
from app.utils import auth_utils
from app.utils.password_utils import verify_password
from bson import ObjectId
from fastapi import HTTPException

EMAIL = "user@example.com"
PASSWORD = "S3cret-pass"


class FakeUserRepo:
    """In-memory UserRepo double, so tests need no MongoDB."""

    def __init__(self) -> None:
        self.users: dict[str, dict[str, Any]] = {}
        self.fail_with: Exception | None = None

    async def get_by_email(self, email: str) -> dict[str, Any] | None:
        if self.fail_with is not None:
            raise self.fail_with
        return self.users.get(email)

    async def create(self, user_doc: dict[str, Any]) -> dict[str, Any]:
        doc = dict(user_doc)
        doc["_id"] = ObjectId()
        self.users[doc["email"]] = doc
        return doc


class FakeCache:
    """Records async Redis calls instead of contacting Redis."""

    def __init__(self) -> None:
        self.cached: list[tuple[str, dict, int]] = []
        self.deleted: list[str] = []

    async def cache_user_async(self, user_id: str, user_data: dict, ttl: int = 3600) -> bool:
        self.cached.append((user_id, user_data, ttl))
        return True

    async def delete_cached_user_async(self, user_id: str) -> bool:
        self.deleted.append(user_id)
        return True


@pytest.fixture
def repo() -> FakeUserRepo:
    return FakeUserRepo()


@pytest.fixture
def cache() -> FakeCache:
    return FakeCache()


@pytest.fixture
def service(repo: FakeUserRepo, cache: FakeCache, monkeypatch) -> AuthService:
    # Replace every Redis call so the tests stay offline and deterministic.
    monkeypatch.setattr(auth_service_module, "cache_user_async", cache.cache_user_async)
    monkeypatch.setattr(
        auth_service_module, "delete_cached_user_async", cache.delete_cached_user_async
    )
    # Token generation caches in Redis too; make it a no-op.
    monkeypatch.setattr(auth_utils, "cache_token", lambda *args, **kwargs: True)
    return AuthService(repo=repo)


def run(coro):
    """Run a coroutine without needing pytest-asyncio."""
    return asyncio.run(coro)


def register(
    service: AuthService, email: str = EMAIL, password: str = PASSWORD
) -> dict[str, Any]:
    """Helper that registers a user through the service."""
    return run(
        service.register(UserRegister(email=email, password=password, full_name="Test User"))
    )


def login(service: AuthService, email: str = EMAIL, password: str = PASSWORD) -> dict[str, Any]:
    """Helper that logs a user in through the service."""
    return run(service.login(UserLogin(email=email, password=password)))


def decode(token: str) -> dict[str, Any]:
    """Decode a token with the app secret to inspect its claims."""
    return jwt.decode(token, settings.jwt_secret_key, algorithms=[settings.jwt_algorithm])


def test_register_hashes_password_and_returns_tokens(service, repo, cache):
    """Registration must store a hash, hide it, and return valid tokens."""
    result = register(service)
    stored = repo.users[EMAIL]

    assert result["token_type"] == "bearer"
    assert decode(result["access_token"])["sub"] == str(stored["_id"])
    assert decode(result["refresh_token"])["sub"] == str(stored["_id"])

    # The plaintext password is never stored, only a verifiable hash.
    assert stored["password_hash"] != PASSWORD
    assert verify_password(PASSWORD, stored["password_hash"]) is True
    assert "password_salt" not in stored

    # The hash never leaks into the response or the cache.
    assert "password_hash" not in result["user"]
    assert "password_hash" not in cache.cached[0][1]
    assert cache.cached[0][0] == str(stored["_id"])
    assert cache.cached[0][2] == 3600


def test_register_duplicate_email_returns_409(service):
    """A second registration with the same email must be a conflict."""
    register(service)
    with pytest.raises(HTTPException) as exc:
        register(service)

    assert exc.value.status_code == 409
    assert exc.value.detail == "Email already registered"


def test_register_unexpected_error_returns_500(service, repo):
    """Database failures must surface as 500, not leak the raw exception."""
    repo.fail_with = RuntimeError("mongo down")
    with pytest.raises(HTTPException) as exc:
        register(service)

    assert exc.value.status_code == 500
    assert "mongo down" not in exc.value.detail


def test_login_returns_tokens_and_refreshes_cache(service, repo, cache):
    """A correct password must authenticate and refresh the cache."""
    register(service)
    cache.cached.clear()

    result = login(service)

    assert decode(result["access_token"])["sub"] == str(repo.users[EMAIL]["_id"])
    assert "password_hash" not in result["user"]
    assert cache.cached[0][0] == str(repo.users[EMAIL]["_id"])
    assert cache.cached[0][2] == 3600


def test_login_wrong_password_returns_401(service):
    """A wrong password must be rejected."""
    register(service)
    with pytest.raises(HTTPException) as exc:
        login(service, password="Wrong-pass")

    assert exc.value.status_code == 401
    assert exc.value.headers == {"WWW-Authenticate": "Bearer"}


def test_login_unknown_email_matches_wrong_password_detail(service):
    """Unknown email and wrong password must look identical (no enumeration)."""
    register(service)

    with pytest.raises(HTTPException) as unknown:
        login(service, email="nobody@example.com")
    with pytest.raises(HTTPException) as wrong:
        login(service, password="Wrong-pass")

    assert unknown.value.status_code == wrong.value.status_code == 401
    assert unknown.value.detail == wrong.value.detail


def test_login_inactive_account_returns_403(service, repo):
    """A disabled account must not be able to log in."""
    register(service)
    repo.users[EMAIL]["is_active"] = False

    with pytest.raises(HTTPException) as exc:
        login(service)

    assert exc.value.status_code == 403
    assert exc.value.detail == "User account is disabled"


def test_login_user_without_password_hash_returns_401(service, repo):
    """A legacy user with an empty hash must not authenticate."""
    repo.users[EMAIL] = {
        "_id": ObjectId(),
        "email": EMAIL,
        "is_active": True,
        "password_hash": "",
    }

    with pytest.raises(HTTPException) as exc:
        login(service)

    assert exc.value.status_code == 401


def test_login_unexpected_error_returns_500(service, repo):
    """Unexpected failures must become a 500, not a silent None."""
    repo.fail_with = RuntimeError("mongo down")

    with pytest.raises(HTTPException) as exc:
        login(service)

    assert exc.value.status_code == 500
    assert exc.value.detail == "Authentication failed"


def test_logout_clears_user_cache(service, repo, cache):
    """Logout must delete the cached user entry."""
    register(service)
    user_id = str(repo.users[EMAIL]["_id"])

    assert run(service.logout(user_id)) is True
    assert cache.deleted == [user_id]
