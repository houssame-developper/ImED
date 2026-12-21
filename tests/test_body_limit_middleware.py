"""Tests for the request body size limit middleware."""

import asyncio

from app.middleware import BodySizeLimitMiddleware


def run(coro):
    """Run a coroutine without needing pytest-asyncio."""
    return asyncio.run(coro)


def make_receive(chunks):
    """Build an ASGI receive callable that yields the given body chunks."""
    messages = [
        {"type": "http.request", "body": chunk, "more_body": index < len(chunks) - 1}
        for index, chunk in enumerate(chunks)
    ]
    messages.append({"type": "http.request", "body": b"", "more_body": False})

    async def receive():
        return messages.pop(0)

    return receive


class ReadBodyApp:
    """Minimal ASGI app that consumes the body and returns 200."""

    def __init__(self):
        self.called = False

    async def __call__(self, scope, receive, send):
        self.called = True
        while True:
            message = await receive()
            if message["type"] != "http.request" or not message.get("more_body"):
                break
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})


def call(middleware, headers=None, chunks=(b"",)):
    """Run one request through the middleware and return the sent messages."""
    sent = []

    async def send(message):
        sent.append(message)

    scope = {"type": "http", "headers": headers or []}
    run(middleware(scope, make_receive(list(chunks)), send))
    return sent


def status_of(sent):
    """Extract the response status from the recorded ASGI messages."""
    return next(m["status"] for m in sent if m["type"] == "http.response.start")


def test_small_body_passes():
    """A normal request must reach the app unchanged."""
    app = ReadBodyApp()
    sent = call(BodySizeLimitMiddleware(app, max_bytes=10), chunks=(b"hello",))
    assert app.called is True
    assert status_of(sent) == 200


def test_content_length_over_limit_is_rejected_early():
    """A declared oversized body must be rejected before the app runs."""
    app = ReadBodyApp()
    sent = call(
        BodySizeLimitMiddleware(app, max_bytes=10),
        headers=[(b"content-length", b"100")],
    )
    assert app.called is False
    assert status_of(sent) == 413


def test_streamed_body_over_limit_is_rejected():
    """A body without Content-Length must be rejected while streaming."""
    app = ReadBodyApp()
    sent = call(BodySizeLimitMiddleware(app, max_bytes=10), chunks=(b"x" * 8, b"x" * 8))
    assert status_of(sent) == 413


def test_body_exactly_at_limit_passes():
    """The limit is inclusive: a body equal to max_bytes is allowed."""
    app = ReadBodyApp()
    sent = call(BodySizeLimitMiddleware(app, max_bytes=10), chunks=(b"x" * 10,))
    assert status_of(sent) == 200


def test_invalid_content_length_is_ignored():
    """A malformed Content-Length must not crash the middleware."""
    app = ReadBodyApp()
    sent = call(
        BodySizeLimitMiddleware(app, max_bytes=10),
        headers=[(b"content-length", b"not-a-number")],
        chunks=(b"ok",),
    )
    assert status_of(sent) == 200


def test_non_http_scope_passes_through():
    """Lifespan and websocket scopes must not be touched."""
    seen = []

    async def lifespan_app(scope, receive, send):
        seen.append(scope["type"])

    middleware = BodySizeLimitMiddleware(lifespan_app, max_bytes=10)
    run(middleware({"type": "lifespan", "headers": []}, None, None))
    assert seen == ["lifespan"]
