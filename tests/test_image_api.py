"""API-level tests for the image routes, using a fake ImageService."""

from base64 import b64encode
from datetime import UTC, datetime, timedelta
from io import BytesIO
from types import SimpleNamespace
from typing import Any

import pytest
from app.api.image_routes import get_image_service, router
from app.depends.security import get_current_user
from app.schemas.image import ImageResponse
from fastapi import FastAPI
from fastapi.testclient import TestClient
from gridfs.errors import NoFile
from PIL import Image

USER_ID = "user-1"


def make_image(**overrides: Any) -> ImageResponse:
    """Build a valid ImageResponse with sensible defaults."""
    data: dict[str, Any] = {
        "id": "64b000000000000000000001",
        "owner_id": USER_ID,
        "filename": "photo.png",
        "content_type": "image/png",
        "size_bytes": 4,
        "width": 2,
        "height": 2,
        "status": "pending",
        "encrypted": False,
        "created_at": datetime.now(UTC),
        "updated_at": None,
        "expires_at": datetime.now(UTC) + timedelta(days=2),
    }
    data.update(overrides)
    return ImageResponse(**data)


class FakeService:
    """Records calls and returns canned results (no Mongo/GridFS needed)."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple]] = []
        self.content_error: Exception | None = None
        self.metadata: ImageResponse | None = None

    async def upload(self, file, owner_id):
        self.calls.append(("upload", (file.filename, owner_id)))
        return make_image(filename=file.filename)

    async def list_images(self, user_id):
        self.calls.append(("list_images", (user_id,)))
        return [make_image(), make_image(id="64b000000000000000000002", owner_id="other")]

    async def get_metadata(self, image_id, user_id):
        self.calls.append(("get_metadata", (image_id, user_id)))
        return self.metadata or make_image(id=image_id)

    async def get_content(self, image_id, user_id):
        self.calls.append(("get_content", (image_id, user_id)))
        if self.content_error:
            raise self.content_error
        return b"image-bytes", "image/png"

    async def share(self, image_id, owner_id, target_user_id, expires_in_hours=None):
        self.calls.append(("share", (image_id, owner_id, target_user_id, expires_in_hours)))
        return {"user_id": target_user_id, "expires_at": None}

    async def create_share_code(self, image_id, owner_id, expires_in_hours=None):
        self.calls.append(("create_share_code", (image_id, owner_id, expires_in_hours)))
        return {
            "image_id": image_id,
            "code": "K7F2-9QXM",
            "expires_at": datetime.now(UTC) + timedelta(hours=24),
        }

    async def redeem_share_code(self, code, user_id):
        self.calls.append(("redeem_share_code", (code, user_id)))
        return {
            "image_id": "abc",
            "expires_at": datetime.now(UTC) + timedelta(hours=24),
        }

    async def list_shares(self, image_id, owner_id):
        self.calls.append(("list_shares", (image_id, owner_id)))
        return [
            {
                "user_id": "user-2",
                "email": "user2@example.com",
                "granted_at": None,
                "expires_at": None,
                "active": True,
            }
        ]

    async def revoke(self, image_id, owner_id, target_user_id):
        self.calls.append(("revoke", (image_id, owner_id, target_user_id)))

    async def encrypt(self, image_id, owner_id):
        self.calls.append(("encrypt", (image_id, owner_id)))
        return make_image(id=image_id, encrypted=True)

    async def decrypt(self, image_id, user_id):
        self.calls.append(("decrypt", (image_id, user_id)))
        if self.content_error:
            raise self.content_error
        return b"plain-bytes"

    async def delete(self, image_id, owner_id):
        self.calls.append(("delete", (image_id, owner_id)))


@pytest.fixture
def service():
    return FakeService()


@pytest.fixture
def client(service):
    app = FastAPI()
    app.include_router(router, prefix="/api/v1")
    app.dependency_overrides[get_image_service] = lambda: service
    app.dependency_overrides[get_current_user] = lambda: {"id": USER_ID, "is_active": True}
    return TestClient(app)


IMAGE_URL = "/api/v1/images"


def test_upload_returns_created_image(client, service):
    response = client.post(
        f"{IMAGE_URL}/upload",
        files={"file": ("cat.png", b"\x89PNG-data", "image/png")},
    )

    assert response.status_code == 201
    assert response.json()["filename"] == "cat.png"
    assert service.calls == [("upload", ("cat.png", USER_ID))]


def test_list_images_returns_owned_and_shared(client, service):
    response = client.get(IMAGE_URL)

    assert response.status_code == 200
    assert len(response.json()) == 2
    assert service.calls == [("list_images", (USER_ID,))]


def test_get_image_metadata(client, service):
    response = client.get(f"{IMAGE_URL}/64b000000000000000000009")

    assert response.status_code == 200
    assert response.json()["id"] == "64b000000000000000000009"
    assert service.calls == [("get_metadata", ("64b000000000000000000009", USER_ID))]


def test_download_returns_bytes(client, service):
    response = client.get(f"{IMAGE_URL}/abc/content")

    assert response.status_code == 200
    assert response.content == b"image-bytes"
    assert response.headers["content-type"] == "image/png"
    assert response.headers["content-disposition"] == "attachment"


def test_download_returns_404_when_gridfs_file_is_missing(client, service):
    service.content_error = NoFile("gone")

    response = client.get(f"{IMAGE_URL}/abc/content")

    assert response.status_code == 404


def test_share_and_revoke(client, service):
    share = client.post(
        f"{IMAGE_URL}/abc/share",
        json={"user_id": "user-2", "expires_in_hours": 24},
    )
    assert share.status_code == 200
    assert share.json() == {"image_id": "abc", "user_id": "user-2", "expires_at": None}

    revoke = client.delete(f"{IMAGE_URL}/abc/share/user-2")
    assert revoke.status_code == 204
    assert service.calls == [
        ("share", ("abc", USER_ID, "user-2", 24)),
        ("revoke", ("abc", USER_ID, "user-2")),
    ]


def test_create_share_code_returns_a_code(client, service):
    response = client.post(f"{IMAGE_URL}/abc/share-code", json={"expires_in_hours": 24})

    assert response.status_code == 200
    body = response.json()
    assert body["image_id"] == "abc"
    assert body["code"] == "K7F2-9QXM"
    assert service.calls == [("create_share_code", ("abc", USER_ID, 24))]


def test_redeem_share_code_grants_access(client, service):
    response = client.post(f"{IMAGE_URL}/redeem", json={"code": "k7f2-9qxm"})

    assert response.status_code == 200
    assert response.json()["image_id"] == "abc"
    assert service.calls == [("redeem_share_code", ("k7f2-9qxm", USER_ID))]


def test_list_shares_returns_recipients(client, service):
    response = client.get(f"{IMAGE_URL}/abc/shares")

    assert response.status_code == 200
    assert response.json() == [
        {
            "user_id": "user-2",
            "email": "user2@example.com",
            "granted_at": None,
            "expires_at": None,
            "active": True,
        }
    ]
    assert service.calls == [("list_shares", ("abc", USER_ID))]


def test_encrypt_returns_updated_metadata(client, service):
    response = client.post(f"{IMAGE_URL}/abc/encrypt")

    assert response.status_code == 200
    assert response.json()["encrypted"] is True
    assert service.calls == [("encrypt", ("abc", USER_ID))]


def test_decrypt_returns_plain_bytes(client, service):
    response = client.post(f"{IMAGE_URL}/abc/decrypt")

    assert response.status_code == 200
    assert response.content == b"plain-bytes"
    assert response.headers["content-type"] == "application/octet-stream"


def test_decrypt_returns_404_when_gridfs_file_is_missing(client, service):
    service.content_error = NoFile("gone")

    response = client.post(f"{IMAGE_URL}/abc/decrypt")

    assert response.status_code == 404


def test_delete_returns_no_content(client, service):
    response = client.delete(f"{IMAGE_URL}/abc")

    assert response.status_code == 204
    assert service.calls == [("delete", ("abc", USER_ID))]


def test_transform_queues_a_job(client, service, monkeypatch):
    """The route enqueues a JSON-safe payload and returns the queued status."""
    calls = []

    def fake_delay(image_id, payload):
        calls.append((image_id, payload))
        return SimpleNamespace(id="task-1")

    import app.api.image_routes as routes

    monkeypatch.setattr(routes, "transform_image_task", SimpleNamespace(delay=fake_delay))

    response = client.post(
        f"{IMAGE_URL}/abc/transform",
        json={"transformation_type": "resize", "parameters": {"width": 10}},
    )

    assert response.status_code == 202
    assert response.json() == {
        "image_id": "abc",
        "status": "queued",
        "progress": 0.0,
        "error": None,
    }
    assert calls == [
        ("abc", {"transformation_type": "resize", "parameters": {"width": 10}})
    ]
    # Access is checked before queueing, so unknown/forbidden ids never enqueue.
    assert service.calls == [("get_metadata", ("abc", USER_ID))]


def _png_bytes(size=(4, 2)) -> bytes:
    """A tiny real PNG so the decrypt route can detect the format with Pillow."""
    out = BytesIO()
    Image.new("RGB", size, (10, 20, 30)).save(out, format="PNG")
    return out.getvalue()


def test_download_encrypted_returns_ciphertext_file(client, service):
    service.metadata = make_image(id="abc", encrypted=True, filename="photo.png")

    response = client.get(f"{IMAGE_URL}/abc/encrypted")

    assert response.status_code == 200
    assert response.content == b"image-bytes"  # the stored (encrypted) blob
    assert response.headers["content-type"] == "application/octet-stream"
    assert response.headers["content-disposition"] == 'attachment; filename="photo.png.enc"'
    assert service.calls == [
        ("get_metadata", ("abc", USER_ID)),
        ("get_content", ("abc", USER_ID)),
    ]


def test_download_encrypted_rejects_plain_image(client, service):
    response = client.get(f"{IMAGE_URL}/abc/encrypted")

    assert response.status_code == 400
    assert service.calls == [("get_metadata", ("abc", USER_ID))]


def test_download_encrypted_returns_404_when_bytes_are_missing(client, service):
    service.metadata = make_image(id="abc", encrypted=True)
    service.content_error = NoFile("gone")

    response = client.get(f"{IMAGE_URL}/abc/encrypted")

    assert response.status_code == 404


def test_open_encrypted_returns_the_original_image(client, monkeypatch):
    import app.api.image_routes as routes
    from app.utils.encryption_utils import encrypt_image

    key = b"k" * 32
    monkeypatch.setattr(routes.settings, "encryption_key", b64encode(key).decode())
    png = _png_bytes()
    blob = encrypt_image(png, key)

    response = client.post(
        f"{IMAGE_URL}/open-encrypted",
        files={"file": ("photo.png.enc", blob, "application/octet-stream")},
    )

    assert response.status_code == 200
    assert response.content == png
    assert response.headers["content-type"] == "image/png"


def test_open_encrypted_rejects_plain_or_tampered_files(client, monkeypatch):
    import app.api.image_routes as routes
    from app.utils.encryption_utils import encrypt_image

    key = b"k" * 32
    monkeypatch.setattr(routes.settings, "encryption_key", b64encode(key).decode())
    tampered = encrypt_image(_png_bytes(), key)[:-1] + b"x"

    plain = client.post(
        f"{IMAGE_URL}/open-encrypted",
        files={"file": ("plain.png", _png_bytes(), "image/png")},
    )
    modified = client.post(
        f"{IMAGE_URL}/open-encrypted",
        files={"file": ("bad.enc", tampered, "application/octet-stream")},
    )

    assert plain.status_code == 400
    assert modified.status_code == 400


def test_open_encrypted_rejects_empty_file(client, monkeypatch):
    import app.api.image_routes as routes

    monkeypatch.setattr(routes.settings, "encryption_key", b64encode(b"k" * 32).decode())

    response = client.post(
        f"{IMAGE_URL}/open-encrypted",
        files={"file": ("empty.enc", b"", "application/octet-stream")},
    )

    assert response.status_code == 422
