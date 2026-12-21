"""ASGI middleware that rejects request bodies larger than a configured limit."""

from starlette.types import ASGIApp, Receive, Scope, Send


class _BodyTooLarge(Exception):
    """Internal signal: the request body exceeded the configured limit."""


class BodySizeLimitMiddleware:
    """Reject oversized request bodies before they are fully spooled to temp disk.

    The limit is enforced twice:
    - up front from the ``Content-Length`` header when the client sends it;
    - while streaming, so chunked requests without that header are still capped.
    """

    def __init__(self, app: ASGIApp, max_bytes: int) -> None:
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Wrap the receive channel with a byte counter and a 413 response."""
        # Only HTTP requests carry a body; let lifespan/websocket pass through.
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        # Fast rejection when the client declares the size up front.
        content_length = dict(scope["headers"]).get(b"content-length")
        if content_length is not None:
            try:
                if int(content_length) > self.max_bytes:
                    await self._send_413(send)
                    return
            except ValueError:
                pass  # Malformed header: rely on the streaming check below.

        received = 0
        response_started = False

        async def limited_receive() -> dict:
            """Count body bytes and abort as soon as the limit is crossed."""
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > self.max_bytes:
                    raise _BodyTooLarge
            return message

        async def limited_send(message: dict) -> None:
            """Track whether the app already started its own response."""
            nonlocal response_started
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, limited_receive, limited_send)
        except _BodyTooLarge:
            # A 413 is only valid before the app started its own response.
            if response_started:
                raise
            await self._send_413(send)

    @staticmethod
    async def _send_413(send: Send) -> None:
        """Send a minimal plain-text 413 response."""
        body = b"Request body too large"
        await send(
            {
                "type": "http.response.start",
                "status": 413,
                "headers": [
                    (b"content-type", b"text/plain; charset=utf-8"),
                    (b"content-length", str(len(body)).encode()),
                ],
            }
        )
        await send({"type": "http.response.body", "body": body})
