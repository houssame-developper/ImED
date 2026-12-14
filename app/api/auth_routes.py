"""Authentication API routes."""

from fastapi import APIRouter, Depends, HTTPException, Body, status

from app.schemas.auth import UserRegister, UserLogin, Token
from app.service.auth import AuthService
from app.repo.user import UserRepo
from app.depends.security import oauth2_scheme
from app.utils.auth_utils import verify_access_token, refresh_access_token


router = APIRouter(prefix="/auth", tags=["Authentication"])


def get_auth_service() -> AuthService:
    """Dependency to get an AuthService instance."""
    repo = UserRepo()
    return AuthService(repo)


@router.post("/register", response_model=Token, status_code=status.HTTP_201_CREATED)
async def register(
    user_data: UserRegister,
    auth_service: AuthService = Depends(get_auth_service),
):
    """Register a new user."""
    result = await auth_service.register(user_data)
    return {
        "access_token": result["access_token"],
        "refresh_token": result["refresh_token"],
        "token_type": result["token_type"],
    }


@router.post("/login", response_model=Token)
async def login(
    user_data: UserLogin,
    auth_service: AuthService = Depends(get_auth_service),
):
    """Login with email and password."""
    # AuthService raises HTTPException for bad credentials or a disabled account.
    result = await auth_service.login(user_data)
    return {
        "access_token": result["access_token"],
        "refresh_token": result["refresh_token"],
        "token_type": result["token_type"],
    }


@router.post("/refresh", response_model=Token)
async def refresh_tokens(
    refresh_token: str = Body(..., embed=True),
):
    """Refresh access token using a refresh token."""
    result = refresh_access_token(refresh_token)
    if not result:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired refresh token",
        )
    return result


@router.post("/logout", status_code=status.HTTP_200_OK)
async def logout(
    token: str = Depends(oauth2_scheme),
    auth_service: AuthService = Depends(get_auth_service),
):
    """Logout user and revoke token."""
    # oauth2_scheme returns 401 when the Authorization header is missing.
    payload = verify_access_token(token)
    if payload is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired access token",
            headers={"WWW-Authenticate": "Bearer"},
        )

    await auth_service.logout(payload.sub)
    await auth_service.revoke_token(token)
    return {"message": "Logged out successfully"}