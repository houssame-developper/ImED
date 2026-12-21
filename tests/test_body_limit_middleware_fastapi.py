"""Integration tests: BodySizeLimitMiddleware inside a real FastAPI app."""

from app.middleware import BodySizeLimitMiddleware
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.testclient import TestClient

MAX_BYTES = 1024


def make_app() -> FastAPI:
    """Build a small app with the middleware and an echo route."""
    app = FastAPI()
    app.add_middleware(BodySizeLimitMiddleware, max_bytes=MAX_BYTES)

    @app.post("/echo")
    async def echo(request: Request):
        body = await request.body()
        return {"size": len(body), "content_length": request.headers.get("content-length")}

    @app.get("/ping")
    async def ping():
        return {"ok": True}

    return app


def make_cors_app() -> FastAPI:
    """Build an app where CORS wraps the size limit (same order as app/main.py)."""
    app = FastAPI()
    app.add_middleware(BodySizeLimitMiddleware, max_bytes=MAX_BYTES)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    return app


def test_small_request_reaches_the_route():
    """A normal body must reach the endpoint untouched."""
    client = TestClient(make_app())
    response = client.post("/echo", content=b"x" * 10)
    assert response.status_code == 200
    assert response.json()["size"] == 10


def test_oversized_body_is_rejected_with_413():
    """A body over the limit must return 413, not reach the route."""
    client = TestClient(make_app())
    response = client.post("/echo", content=b"x" * (MAX_BYTES + 1))
    assert response.status_code == 413
    assert response.text == "Request body too large"


def test_body_exactly_at_limit_passes():
    """The limit is inclusive."""
    client = TestClient(make_app())
    response = client.post("/echo", content=b"x" * MAX_BYTES)
    assert response.status_code == 200
    assert response.json()["size"] == MAX_BYTES


def test_chunked_request_over_limit_is_rejected():
    """A chunked body without Content-Length must also be capped."""
    client = TestClient(make_app())
    chunks = iter([b"x" * 600, b"x" * 600])
    response = client.post("/echo", content=chunks)
    assert response.status_code == 413


def test_chunked_request_under_limit_passes():
    """A small chunked body must work and really be sent without Content-Length."""
    client = TestClient(make_app())
    chunks = iter([b"x" * 100, b"x" * 100])
    response = client.post("/echo", content=chunks)
    assert response.status_code == 200
    assert response.json()["size"] == 200
    # Proves this request took the streaming path, not the Content-Length path.
    assert response.json()["content_length"] is None


def test_413_still_has_cors_headers():
    """CORS must wrap the middleware so browsers can read the 413."""
    client = TestClient(make_cors_app())
    response = client.post(
        "/anything",
        content=b"x" * (MAX_BYTES + 1),
        headers={"Origin": "http://example.com"},
    )
    assert response.status_code == 413
    assert response.headers["access-control-allow-origin"] == "*"


def test_lifespan_is_not_blocked():
    """Lifespan events must pass through the middleware untouched."""
    with TestClient(make_app()) as client:
        assert client.get("/ping").json() == {"ok": True}
