"""Private file storage and image upload validation."""

from __future__ import annotations

import hashlib
import io
import uuid
from dataclasses import dataclass
from pathlib import Path
from threading import Lock
from typing import Protocol

import httpx
from PIL import Image, UnidentifiedImageError

from app.config import Settings

_PILLOW_LIMIT_LOCK = Lock()

ALLOWED_IMAGE_FORMATS: dict[str, tuple[str, str]] = {
    "JPEG": ("image/jpeg", "jpg"),
    "PNG": ("image/png", "png"),
    "WEBP": ("image/webp", "webp"),
}


class UploadValidationError(Exception):
    """Raised when uploaded file violates size, signature, or decode limits."""

    def __init__(self, code: str, message: str, status_code: int = 422) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


@dataclass(frozen=True)
class ValidatedImage:
    raw_bytes: bytes
    mime_type: str
    extension: str
    sha256: str
    byte_size: int
    width: int
    height: int


def _has_valid_magic_bytes(data: bytes) -> bool:
    if len(data) < 12:
        return False
    is_jpeg = data.startswith(b"\xff\xd8\xff")
    is_png = data.startswith(b"\x89PNG\r\n\x1a\n")
    is_webp = data[:4] == b"RIFF" and data[8:12] == b"WEBP"
    return is_jpeg or is_png or is_webp


def validate_uploaded_image(data: bytes, settings: Settings) -> ValidatedImage:
    """Verify file size, magic bytes, Pillow decode, and pixel limits."""
    byte_size = len(data)
    if byte_size == 0:
        raise UploadValidationError("empty_upload", "Uploaded file is empty.", status_code=422)
    if byte_size > settings.max_upload_bytes:
        raise UploadValidationError(
            "upload_too_large",
            f"Upload exceeds maximum size of {settings.max_upload_bytes} bytes.",
            status_code=413,
        )
    if not _has_valid_magic_bytes(data):
        raise UploadValidationError(
            "unsupported_media_type",
            "Only valid JPEG, PNG, and WebP images are accepted.",
            status_code=422,
        )

    with _PILLOW_LIMIT_LOCK:
        previous_max = Image.MAX_IMAGE_PIXELS
        Image.MAX_IMAGE_PIXELS = settings.max_image_pixels
        try:
            with Image.open(io.BytesIO(data)) as img:
                img.verify()
            with Image.open(io.BytesIO(data)) as img:
                fmt = (img.format or "").upper()
                if fmt not in ALLOWED_IMAGE_FORMATS:
                    raise UploadValidationError(
                        "unsupported_media_type",
                        "Image format must be JPEG, PNG, or WebP.",
                        status_code=422,
                    )
                width, height = img.size
                if width <= 0 or height <= 0 or (width * height) > settings.max_image_pixels:
                    raise UploadValidationError(
                        "image_too_large",
                        f"Image pixel count exceeds limit of {settings.max_image_pixels} pixels.",
                        status_code=422,
                    )
                img.load()
        except UploadValidationError:
            raise
        except (UnidentifiedImageError, Image.DecompressionBombError, OSError) as exc:
            raise UploadValidationError(
                "corrupt_image",
                "Uploaded file could not be decoded as a valid image.",
                status_code=422,
            ) from exc
        finally:
            Image.MAX_IMAGE_PIXELS = previous_max

    mime_type, ext = ALLOWED_IMAGE_FORMATS[fmt]
    digest = hashlib.sha256(data).hexdigest()
    return ValidatedImage(
        raw_bytes=data,
        mime_type=mime_type,
        extension=ext,
        sha256=digest,
        byte_size=byte_size,
        width=width,
        height=height,
    )


class StorageBackend(Protocol):
    """Abstract private object storage backend."""

    def put_bytes(self, object_key: str, data: bytes, content_type: str) -> None: ...

    def get_bytes(self, object_key: str) -> bytes: ...

    def delete_object(self, object_key: str) -> None: ...


class LocalPrivateStorage:
    """Private filesystem storage root with strict path containment."""

    def __init__(self, root: Path) -> None:
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def _safe_path(self, object_key: str) -> Path:
        clean_key = object_key.replace("\\", "/").lstrip("/")
        if not clean_key or ".." in Path(clean_key).parts:
            raise ValueError("Invalid object key.")
        target = (self.root / clean_key).resolve()
        if not target.is_relative_to(self.root):
            raise ValueError("Object key escapes storage root.")
        return target

    def put_bytes(self, object_key: str, data: bytes, content_type: str) -> None:
        path = self._safe_path(object_key)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    def get_bytes(self, object_key: str) -> bytes:
        path = self._safe_path(object_key)
        if not path.is_file():
            raise FileNotFoundError(object_key)
        return path.read_bytes()

    def delete_object(self, object_key: str) -> None:
        path = self._safe_path(object_key)
        if path.is_file():
            path.unlink()


class SupabaseStorageBackend:
    """Private Supabase Storage bucket client using server-side key."""

    def __init__(self, supabase_url: str, server_key: str, bucket: str) -> None:
        self.base_url = supabase_url.rstrip("/")
        self.bucket = bucket
        self.headers = {
            "Authorization": f"Bearer {server_key}",
            "apikey": server_key,
        }

    def _validate_key(self, object_key: str) -> str:
        clean = object_key.replace("\\", "/")
        if not clean or clean.startswith("/") or ".." in Path(clean).parts or "\x00" in clean:
            raise ValueError("Invalid object key.")
        return clean

    def put_bytes(self, object_key: str, data: bytes, content_type: str) -> None:
        safe_key = self._validate_key(object_key)
        url = f"{self.base_url}/storage/v1/object/{self.bucket}/{safe_key}"
        resp = httpx.post(
            url,
            headers={**self.headers, "Content-Type": content_type, "x-upsert": "false"},
            content=data,
            timeout=20.0,
        )
        resp.raise_for_status()

    def get_bytes(self, object_key: str) -> bytes:
        safe_key = self._validate_key(object_key)
        url = f"{self.base_url}/storage/v1/object/{self.bucket}/{safe_key}"
        resp = httpx.get(url, headers=self.headers, timeout=20.0)
        if resp.status_code == 404:
            raise FileNotFoundError(object_key)
        resp.raise_for_status()
        return resp.content

    def delete_object(self, object_key: str) -> None:
        safe_key = self._validate_key(object_key)
        url = f"{self.base_url}/storage/v1/object/{self.bucket}"
        resp = httpx.request(
            "DELETE",
            url,
            headers=self.headers,
            json={"prefixes": [safe_key]},
            timeout=20.0,
        )
        resp.raise_for_status()


def generate_private_object_key(owner_id: str, extension: str) -> str:
    """Generate a non-guessable, owner-scoped object key."""
    safe_owner = hashlib.sha256(owner_id.encode("utf-8")).hexdigest()[:16]
    return f"uploads/{safe_owner}/{uuid.uuid4()}.{extension}"


def get_storage_backend(settings: Settings) -> StorageBackend:
    """Return configured private storage backend."""
    if settings.storage_backend == "supabase":
        return SupabaseStorageBackend(
            supabase_url=settings.supabase_url,
            server_key=settings.supabase_server_key,
            bucket=settings.supabase_storage_bucket,
        )
    return LocalPrivateStorage(settings.storage_root)
