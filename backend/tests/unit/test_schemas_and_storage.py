"""Unit tests for input schemas, security settings, and image/storage validation."""

from __future__ import annotations

import io
from pathlib import Path
from uuid import uuid4

import pytest
from PIL import Image
from pydantic import ValidationError

from app.config import Settings
from app.schemas.common import InputType
from app.schemas.investigations import CreateInvestigationRequest
from app.services.storage import (
    LocalPrivateStorage,
    UploadValidationError,
    validate_uploaded_image,
)


def _make_png_bytes(width: int = 32, height: int = 32) -> bytes:
    buf = io.BytesIO()
    img = Image.new("RGB", (width, height), color=(20, 60, 120))
    img.save(buf, format="PNG")
    return buf.getvalue()


def test_create_investigation_request_validation() -> None:
    req = CreateInvestigationRequest(input_type=InputType.TEXT, text="  Claim text here.  ")
    assert req.text == "Claim text here."

    with pytest.raises(ValidationError):
        CreateInvestigationRequest(input_type=InputType.TEXT, text="   ")

    with pytest.raises(ValidationError):
        CreateInvestigationRequest(
            input_type=InputType.TEXT,
            text="Valid",
            url="https://example.com",
        )

    with pytest.raises(ValidationError):
        CreateInvestigationRequest(
            input_type=InputType.URL,
            url="ftp://example.com/file",
        )

    with pytest.raises(ValidationError):
        CreateInvestigationRequest(
            input_type=InputType.URL,
            url="https://user:pass@example.com/article",
        )

    img_req = CreateInvestigationRequest(input_type=InputType.IMAGE, upload_id=uuid4())
    assert img_req.upload_id is not None


def test_production_config_rejects_demo_and_default_secrets() -> None:
    with pytest.raises(ValidationError):
        Settings(
            app_env="production",
            app_mode="demo",
            database_url="postgresql://user:pass@localhost/db",
        )

    with pytest.raises(ValidationError):
        Settings(
            app_env="production",
            app_mode="live",
            database_url="postgresql://user:pass@localhost/db",
            supabase_jwt_secret="super-secret",
            demo_auth_secret="dev-only-demo-secret-change-me-32b",
        )


def test_image_validation_and_storage_containment(tmp_path: Path) -> None:
    settings = Settings(app_env="test", app_mode="demo", max_upload_bytes=1024 * 1024)
    png_bytes = _make_png_bytes()
    validated = validate_uploaded_image(png_bytes, settings)
    assert validated.mime_type == "image/png"
    assert validated.width == 32
    assert validated.height == 32

    with pytest.raises(UploadValidationError) as exc_info:
        validate_uploaded_image(b"not-an-image-at-all-1234", settings)
    assert exc_info.value.status_code == 422

    small_limit_settings = Settings(app_env="test", app_mode="demo", max_upload_bytes=1024)
    with pytest.raises(UploadValidationError) as size_exc:
        validate_uploaded_image(b"\x89PNG\r\n\x1a\n" + b"0" * 2048, small_limit_settings)
    assert size_exc.value.status_code == 413

    storage = LocalPrivateStorage(tmp_path)
    storage.put_bytes("uploads/u1/sample.png", png_bytes, "image/png")
    assert storage.get_bytes("uploads/u1/sample.png") == png_bytes
    with pytest.raises(ValueError):
        storage.put_bytes("../escape.png", png_bytes, "image/png")
