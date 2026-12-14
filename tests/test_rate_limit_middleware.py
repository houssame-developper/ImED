"""Tests for RateLimitMiddleware (fake Redis, no external service)."""

import pytest
from app.middleware import RateLimitMiddleware
from fastapi import FastAPI
from fastapi.testclient import TestClient


class FakeRedis:
    """Just the two commands the middleware uses."""

    def __init__(self) -> None:
        self.counts: dict[str, int] = {}
        self.expires: dict[str, int] = {}

    async def incr(self, key: str) -> int:
        self.counts[key] = self.counts.get(key, 0) + 1
        return self.counts[key]

    async def expire(self, key: str, ttl: int) -> None:
        self.expires[key] = ttl


class BrokenRedis:
    """Simulates a Redis outage."""

    async def incr(self, key: str) -> int:
        raise ConnectionError("redis is down")

    async def expire(self, key: str, ttl: int) -> None:  # pragma: no cover - never reached
        raise ConnectionError("redis is down")


def make_app(rules: dict[str, int], redis) -> FastAPI:
    app = FastAPI()
    app.add_middleware(
        RateLimitMiddleware,
        rules=rules,
        window_seconds=3600,
        redis_url="redis://unused",
        api_prefix="/api",
    )
    # The middleware would normally lazy-create a real client; inject the fake.
    app.middleware_stack = None
    RateLimitMiddleware._client = lambda self: redis

    @app.get("/api/ping")
    async def ping():
        return {"ok": True}

    @app.get("/api/images/{image_id}/decrypt")
    async def decrypt(image_id: str):
        return {"id": image_id}

    @app.get("/ui/index.html")
    async def ui():
        return {"ui": True}

    return app


@pytest.fixture(autouse=True)
def restore_client():
    original = RateLimitMiddleware._client
    yield
    RateLimitMiddleware._client = original


def test_requests_over_the_wildcard_limit_return_429():
    client = TestClient(make_app({"*": 2}, FakeRedis()))

    assert client.get("/api/ping").status_code == 200
    assert client.get("/api/ping").status_code == 200

    blocked = client.get("/api/ping")
    assert blocked.status_code == 429
    assert blocked.json()["detail"] == "rate limit exceeded"
    assert blocked.headers["X-RateLimit-Limit"] == "2"
    assert blocked.headers["X-RateLimit-Remaining"] == "0"
    assert "Retry-After" in blocked.headers


def test_exact_rule_overrides_the_wildcard():
    redis = FakeRedis()
    client = TestClient(make_app({"/api/ping": 1, "*": 10}, redis))

    assert client.get("/api/ping").status_code == 200
    assert client.get("/api/ping").status_code == 429
    # A different route still has its own budget.
    assert client.get("/api/images/abc/decrypt").status_code == 200


def test_template_rule_groups_ids_the_same_bucket():
    client = TestClient(
        make_app({"*": 100, "/api/images/{image_id}/decrypt": 1}, FakeRedis())
    )

    assert client.get("/api/images/first/decrypt").status_code == 200
    # Same template, different id: the share of the same rule is exhausted.
    assert client.get("/api/images/second/decrypt").status_code == 429


def test_paths_outside_the_api_prefix_are_not_limited():
    client = TestClient(make_app({"*": 0}, FakeRedis()))

    assert client.get("/ui/index.html").status_code == 200


def test_redis_outage_fails_open():
    client = TestClient(make_app({"*": 1}, BrokenRedis()))

    for _ in range(3):
        assert client.get("/api/ping").status_code == 200


def test_expiry_is_set_on_the_first_hit_only():
    redis = FakeRedis()
    client = TestClient(make_app({"*": 100}, redis))

    client.get("/api/ping")
    client.get("/api/ping")

    assert len(redis.expires) == 1  # one bucket key, TTL set once
