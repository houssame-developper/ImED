"""Application settings using Pydantic-settings."""

from base64 import b64decode
from binascii import Error as BinasciiError

from pydantic import field_validator
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """Application configuration settings."""

    # Application info
    app_name: str = "image-edit"
    app_env: str = "development"
    app_log_level: str = "DEBUG"

    # API settings
    api_v1_prefix: str = "/api/v1"

    # Security settings
    jwt_secret_key: str = "replace-with-a-random-secret-before-use"
    jwt_algorithm: str = "HS256"
    jwt_access_token_expire_minutes: int = 10
    jwt_refresh_token_expire_days: int = 30
    password_scrypt_salt_bytes: int = 16
    password_scrypt_length: int = 32
    password_scrypt_n: int = 16384
    password_scrypt_r: int = 8
    password_scrypt_p: int = 1

    # Encryption settings: base64 of exactly 32 random bytes each
    encryption_key: str = ""  # AES-256 key for image encryption
    signing_key: str = ""  # HMAC-SHA256 key for image signatures

    # Database settings
    mongo_uri: str = "mongodb://localhost:27017"
    mongo_db: str = "image_edit_dev"

    # Redis settings
    redis_auth_url: str = "redis://localhost:6379/3"
    redis_rate_limit_url: str = "redis://localhost:6379/2"
    celery_broker_url: str = "redis://localhost:6379/0"

    # File settings
    upload_max_bytes: int = 10485760
    image_max_pixels: int = 25000000
    allowed_image_types: str = "jpg,jpeg,png,webp"
    request_max_bytes: int = 12582912

    # Share codes (one-time, stored in Redis with a TTL)
    share_code_default_hours: int = 24
    share_code_max_hours: int = 720

    # CORS settings
    cors_allowed_origins: list[str] = [
        "http://localhost:3000",
        "http://127.0.0.1:3000",
    ]

    # Rate limiting
    rate_limit_window_seconds: int = 60
    rate_limit_rules: dict[str, int] = {
        "*": 120,
        "/api/v1/auth/login": 10,
        "/api/v1/auth/register": 5,
        "/api/v1/images/{image_id}/decrypt": 5,
        # Codes are short, so throttle redemption attempts against guessing.
        "/api/v1/images/redeem": 10,
    }

    # Logging
    log_file_path: str = "logs/app.log"
    log_file_max_bytes: int = 10485760
    log_file_backup_count: int = 5

    # Gzip
    gzip_minimum_size: int = 500

    @field_validator("encryption_key", "signing_key")
    @classmethod
    def _validate_base64_key(cls, value: str) -> str:
        """Reject keys that are not base64 of exactly 32 bytes; empty means unset."""
        if not value:
            return value
        try:
            decoded = b64decode(value, validate=True)
        except (BinasciiError, ValueError) as exc:
            raise ValueError("must be a valid base64 string") from exc
        if len(decoded) != 32:
            raise ValueError("must decode to exactly 32 bytes")
        return value

    class Config:
        """Pydantic config for settings."""
        env_file = ".env"


# Singleton instance
settings = Settings()  # type: ignore[valid-type]
