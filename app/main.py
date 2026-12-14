"""FastAPI application initialization & router registration."""

import json
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from app.api import auth_router, image_router, user_router
from app.config.settings import settings
from app.middleware import BodySizeLimitMiddleware, RateLimitMiddleware
from fastapi import FastAPI, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan handler."""
    # Startup
    logging.info(f"Starting {settings.app_name} in {settings.app_env} mode")
    yield
    # Shutdown
    logging.info(f"Shutting down {settings.app_name}")


def create_app() -> FastAPI:
    """Create and configure the FastAPI application."""
    app = FastAPI(
        title=settings.app_name,
        version="0.1.0",
        description="Educational image editing backend with FastAPI, Celery, Redis, and MongoDB",
        lifespan=lifespan,
    )

    # Reject oversized bodies early (protects temp disk). Added before CORS so
    # CORS still wraps this response and the client sees the 413, not a CORS error.
    app.add_middleware(BodySizeLimitMiddleware, max_bytes=settings.request_max_bytes)

    # Throttle API calls per route template and client IP (Redis, fails open).
    app.add_middleware(
        RateLimitMiddleware,
        rules=settings.rate_limit_rules,
        window_seconds=settings.rate_limit_window_seconds,
        redis_url=settings.redis_rate_limit_url,
        api_prefix=settings.api_v1_prefix,
    )

    # Add CORS middleware
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_allowed_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Register API routers
    app.include_router(auth_router, prefix=settings.api_v1_prefix)
    app.include_router(user_router, prefix=settings.api_v1_prefix)
    app.include_router(image_router, prefix=settings.api_v1_prefix)

    # Give the browser only the API prefix (from .env); secrets stay server-side.
    # Registered before the /ui mount so it wins over StaticFiles.
    @app.middleware("http")
    async def ui_no_cache(request, call_next):
        """Make browsers revalidate /ui files so UI edits apply on a normal reload."""
        response = await call_next(request)
        if request.url.path.startswith("/ui/") and "Cache-Control" not in response.headers:
            response.headers["Cache-Control"] = "no-cache"
        return response

    @app.get("/ui/config.js", include_in_schema=False)
    async def ui_config() -> Response:
        payload = {"apiPrefix": settings.api_v1_prefix}
        return Response(
            f"window.IMED_CONFIG = {json.dumps(payload)};\n",
            media_type="application/javascript",
            headers={"Cache-Control": "no-store"},
        )

    # Minimal demo UI (plain HTML/JS), served from the same origin.
    static_dir = Path(__file__).parent / "static"
    if static_dir.is_dir():
        app.mount("/ui", StaticFiles(directory=static_dir, html=True), name="ui")

    return app


# Create app instance
app = create_app()


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        app="app.main:app",
        host="0.0.0.0",
        port=8000,
        reload=settings.app_env == "development",
    )
