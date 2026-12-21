"""Security dependencies for the image-edit application."""

import time
import logging
from typing import Optional, Dict, Any

import jwt
from jwt import PyJWTError
from fastapi import HTTPException, Depends
from fastapi.security import OAuth2PasswordBearer

from app.config.settings import settings
from app.schemas.auth import TokenPayload

logger = logging.getLogger(__name__)

oauth2_scheme = OAuth2PasswordBearer(tokenUrl=f"{settings.api_v1_prefix}/auth/login")


def verify_token(token: str = Depends(oauth2_scheme)) -> TokenPayload:
    """Verify and decode a JWT token."""
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret_key,
            algorithms=[settings.jwt_algorithm],
        )
        token_data = TokenPayload(**payload)
        return token_data
    except PyJWTError as e:
        logger.error(f"Token verification failed: {e}")
        raise HTTPException(
            status_code=401,
            detail="Could not validate credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )


def get_current_user(
    token: TokenPayload = Depends(verify_token),
) -> Dict[str, Any]:
    """Get the current user from the decoded token."""
    # The token subject is the user ID, not the email.
    return {
        "id": token.sub,
        "is_active": True,
    }


async def get_current_user_optional(
    token: Optional[str] = Depends(oauth2_scheme),
) -> Optional[Dict[str, Any]]:
    """Get the current user optionally (for endpoints that don't require auth)."""
    if token is None:
        return None
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret_key,
            algorithms=[settings.jwt_algorithm],
        )
        token_data = TokenPayload(**payload)
        if token_data.exp < time.time():
            return None
        return {
            "id": token_data.sub,
            "email": token_data.sub,
            "is_active": True,
        }
    except (PyJWTError, Exception) as e:
        logger.error(f"Optional user verification failed: {e}")
        return None