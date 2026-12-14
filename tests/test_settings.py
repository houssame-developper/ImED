"""Tests for app/config/settings.py encryption keys."""

import base64

import pytest
from app.config.settings import Settings
from pydantic import ValidationError

VALID_KEY = base64.b64encode(b"k" * 32).decode()


def test_keys_load_from_environment(monkeypatch):
    """ENCRYPTION_KEY / SIGNING_KEY must map to the snake_case settings fields."""
    monkeypatch.setenv("ENCRYPTION_KEY", VALID_KEY)
    monkeypatch.setenv("SIGNING_KEY", VALID_KEY)
    config = Settings(_env_file=None)
    assert config.encryption_key == VALID_KEY
    assert config.signing_key == VALID_KEY


def test_empty_keys_are_allowed(monkeypatch):
    """An unset key must not crash startup (local dev convenience)."""
    monkeypatch.delenv("ENCRYPTION_KEY", raising=False)
    monkeypatch.delenv("SIGNING_KEY", raising=False)
    config = Settings(_env_file=None)
    assert config.encryption_key == ""
    assert config.signing_key == ""


@pytest.mark.parametrize(
    "bad_key",
    [
        "not-base64!!",  # invalid characters
        base64.b64encode(b"short").decode(),  # valid base64, wrong length
    ],
)
def test_invalid_key_is_rejected(monkeypatch, bad_key):
    """Wrong keys must fail at startup, not at request time."""
    monkeypatch.setenv("ENCRYPTION_KEY", bad_key)
    with pytest.raises(ValidationError):
        Settings(_env_file=None)
