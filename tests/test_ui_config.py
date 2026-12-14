"""The demo UI reads its API prefix from .env through /ui/config.js."""

from app.config.settings import settings
from app.main import create_app
from fastapi.testclient import TestClient


def test_ui_config_exposes_the_configured_api_prefix():
    client = TestClient(create_app())

    response = client.get("/ui/config.js")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/javascript")
    assert response.headers["cache-control"] == "no-store"
    assert f'window.IMED_CONFIG = {{"apiPrefix": "{settings.api_v1_prefix}"}}' in response.text


def test_ui_config_does_not_leak_secrets():
    client = TestClient(create_app())

    body = client.get("/ui/config.js").text.lower()

    # Only the public prefix is exposed; JWT/encryption keys are not settings that
    # belong in the payload, and the secret value must not appear in the file.
    assert settings.jwt_secret_key.lower() not in body
    assert "encryption_key" not in body
    assert "signing_key" not in body
