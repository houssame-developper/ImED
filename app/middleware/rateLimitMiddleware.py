"""ASGI middleware enforcing per-route Redis rate limits (fixed window).

How it works
------------
For every HTTP request under ``api_prefix`` the middleware:

1. picks the rule that matches the path (exact path, then a templated path such
   as ``/images/{image_id}/decrypt``, then the ``"*"`` fallback);
2. builds a Redis key from that rule, the client IP and the current time
   bucket: ``ratelimit:<template>:<ip>:<bucket>``;
3. atomically increments the counter (``INCR``) and, on the first hit, sets a
   TTL so old windows are cleaned up automatically;
4. lets the request through while adding ``X-RateLimit-*`` headers, or answers
   ``429 Too Many Requests`` with ``Retry-After`` once the limit is exceeded.

A *fixed window* means the counter resets at every multiple of
``window_seconds``. It is cheap and simple, at the cost of allowing a short
burst right after a window boundary.

If Redis is unreachable the middleware **fails open**: the request is allowed
and a warning is logged, because a broken cache must not take the API down.
"""

import logging
import re
import time

import redis.asyncio as redis_async
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

logger = logging.getLogger(__name__)


def _template_regex(template: str) -> re.Pattern[str]:
    """Compile a route template into a regex that matches one concrete path.

    Example: ``/images/{image_id}/decrypt`` becomes
    ``^/images/[^/]+/decrypt$``.
    """
    parts = []
    for part in template.split("/"):
        # A `{name}` placeholder matches exactly one path segment.
        if part.startswith("{") and part.endswith("}"):
            parts.append("[^/]+")
        else:
            # Literal text is escaped so characters like "." stay literal.
            parts.append(re.escape(part))
    # Anchors stop a longer path from matching a shorter template.
    return re.compile("^" + "/".join(parts) + "$")


class RateLimitMiddleware:
    """Fixed-window counter per route template and client IP, stored in Redis.

    Rule precedence when matching a request path:

    1. an exact path rule (``"/auth/login"``);
    2. the first templated rule that matches (``"/images/{image_id}/decrypt"``);
    3. the ``"*"`` fallback, when configured.

    Only paths starting with ``api_prefix`` are limited; the UI, static files
    and docs pass through untouched. When Redis is unavailable the middleware
    fails open and lets the request through.
    """

    def __init__(
        self,
        app: ASGIApp,
        rules: dict[str, int],
        window_seconds: int,
        redis_url: str,
        api_prefix: str = "/api",
    ) -> None:
        # The wrapped ASGI application (the next layer in the stack).
        self.app = app
        # Length of one fixed window, in seconds.
        self.window_seconds = window_seconds
        # Redis connection string; the client itself is created on first use.
        self.redis_url = redis_url
        # Only paths under this prefix are rate limited.
        self.api_prefix = api_prefix

        # Rules are split by shape so each request only pays for the check it needs.
        self._exact: dict[str, int] = {}
        self._templates: list[tuple[re.Pattern[str], str, int]] = []
        self._default_limit: int | None = None
        # Compile the rules once at startup, not on every request.
        for template, limit in rules.items():
            if template == "*":
                # Catch-all for API routes that have no specific rule.
                self._default_limit = limit
            elif "{" in template:
                # Templated path: keep the regex and the original template (the
                # template is used in the Redis key, so counters stay per route).
                self._templates.append((_template_regex(template), template, limit))
            else:
                # Plain path: a direct dictionary lookup is enough.
                self._exact[template] = limit

        # Created lazily so importing the app never opens a connection.
        self._redis = None

    def _client(self):
        """Lazily create the async Redis client shared by all requests.

        The client keeps a connection pool, so reusing one instance avoids a
        new TCP connection per request. ``decode_responses=True`` makes Redis
        return ``str`` instead of ``bytes``.
        """
        if self._redis is None:
            self._redis = redis_async.from_url(self.redis_url, decode_responses=True)
        return self._redis

    async def _hit(self, key: str) -> int:
        """Increment the counter for one window and return the new value.

        ``INCR`` is atomic, so two concurrent requests can never read the same
        count. The TTL is set only when the key is created (count == 1).
        """
        redis = self._client()
        count = await redis.incr(key)
        if count == 1:
            # Two windows of TTL: the key survives its own window and is then
            # removed automatically, so Redis does not fill up with old keys.
            await redis.expire(key, self.window_seconds * 2)
        return count

    def _rule_for(self, path: str) -> tuple[str, int] | None:
        """Return the ``(template, limit)`` that applies to ``path``, if any.

        Returns ``None`` when the path is outside ``api_prefix`` or when no
        rule (including the ``"*"`` fallback) is configured.
        """
        # Never rate limit the UI, static files or OpenAPI docs.
        if not path.startswith(self.api_prefix):
            return None

        # 1) Exact path rules are the cheapest and most specific.
        limit = self._exact.get(path)
        if limit is not None:
            return path, limit

        # 2) Templated rules, in configuration order; the first match wins.
        for regex, template, template_limit in self._templates:
            if regex.match(path):
                return template, template_limit

        # 3) Optional catch-all for every other API route.
        if self._default_limit is not None:
            return "*", self._default_limit
        return None

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Count the request and return 429 once the rule's limit is exceeded."""
        # ASGI also carries WebSocket and lifespan events; only HTTP is limited.
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        # No matching rule (or a non-API path): nothing to count.
        rule = self._rule_for(scope["path"])
        if rule is None:
            await self.app(scope, receive, send)
            return

        template, limit = rule

        # The client address comes from the ASGI server. Behind a proxy this is
        # the proxy's IP unless the server is configured to trust forwarding.
        client = scope.get("client")
        client_ip = client[0] if client else "unknown"

        # Fixed window: integer division groups timestamps into buckets, so
        # every request in the same window shares one counter.
        now = int(time.time())
        bucket = now // self.window_seconds
        key = f"ratelimit:{template}:{client_ip}:{bucket}"

        try:
            count = await self._hit(key)
        except Exception:
            # Fail open: a dead cache must not take the API down with it.
            logger.warning("Rate limit store unavailable; allowing request", exc_info=True)
            await self.app(scope, receive, send)
            return

        # Seconds until the current bucket ends and the counter resets.
        reset_in = (bucket + 1) * self.window_seconds - now

        # Standard rate-limit headers, sent on allowed and rejected requests.
        headers = {
            "X-RateLimit-Limit": str(limit),
            "X-RateLimit-Remaining": str(max(0, limit - count)),
            "X-RateLimit-Reset": str(reset_in),
        }

        if count > limit:
            # Over the limit: answer here instead of calling the application.
            response = JSONResponse(
                {"detail": "rate limit exceeded"},
                status_code=429,
                headers={**headers, "Retry-After": str(reset_in)},
            )
            await response(scope, receive, send)
            return

        async def send_with_headers(message: dict) -> None:
            """Attach the rate limit headers to the app's own response."""
            # Only the response-start message carries the header list.
            if message["type"] == "http.response.start":
                message.setdefault("headers", [])
                message["headers"].extend(
                    (name.lower().encode(), value.encode()) for name, value in headers.items()
                )
            await send(message)

        # Under the limit: run the app, injecting our headers into its response.
        await self.app(scope, receive, send_with_headers)
