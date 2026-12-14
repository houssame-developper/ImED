"""API route handlers for the image-edit application."""

from app.api.auth_routes import router as auth_router
from app.api.user_routes import router as user_router
from app.api.image_routes import router as image_router

__all__ = ["auth_router", "user_router", "image_router"]