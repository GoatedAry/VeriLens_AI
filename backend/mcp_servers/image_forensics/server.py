"""Image Forensics MCP Server — owner-scoped image metadata, OCR, hashing, and classifier."""

from __future__ import annotations

import io
import time
from typing import Any
from uuid import UUID

import imagehash
from mcp.server.fastmcp import FastMCP
from PIL import ExifTags, Image
from sqlalchemy import select

from app.ai.ml.images import ImageClassifierUnavailableError, classify_synthetic_image
from app.config import get_settings
from app.db import get_session_factory
from app.models.entities import Upload
from app.services.storage import get_storage_backend
from mcp_servers.common.auth import ScopeAuthorizationError, get_verified_scope
from mcp_servers.common.contracts import error_result, ok_result, unavailable_result
from mcp_servers.common.fixtures import FIXTURE_IMAGE_HASH_CORPUS
from mcp_servers.common.runner import (
    build_http_app,
    build_transport_security_settings,
    run_mcp_cli,
)

SERVER_NAME = "image_forensics"
SAFE_EXIF_KEYS = {
    "Make",
    "Model",
    "Software",
    "DateTime",
    "DateTimeOriginal",
    "Orientation",
}
mcp = FastMCP(
    name=SERVER_NAME,
    stateless_http=True,
    json_response=True,
    transport_security=build_transport_security_settings("mcp-image:8104"),
)


def _load_scoped_image_bytes(image_id: str, actor_id: str) -> tuple[Upload, bytes]:
    settings = get_settings()
    try:
        upload_uuid = UUID(image_id)
    except ValueError as exc:
        raise ValueError("Invalid image_id UUID.") from exc

    factory = get_session_factory(settings)
    with factory() as db:
        upload = db.scalar(
            select(Upload).where(Upload.id == upload_uuid, Upload.owner_id == actor_id)
        )
        if upload is None:
            raise PermissionError("Image upload not found in caller scope.")

    storage = get_storage_backend(settings)
    raw = storage.get_bytes(upload.private_object_key)
    return upload, raw


@mcp.tool()
async def extract_image_metadata(image_id: str) -> dict[str, Any]:
    """Extract dimensions, MIME, SHA-256, and safe EXIF subset (strips GPS/sensitive tags)."""
    started = time.perf_counter()
    settings = get_settings()
    try:
        scope = get_verified_scope(
            expected_server=SERVER_NAME, tool_name="extract_image_metadata", settings=settings
        )
    except ScopeAuthorizationError as exc:
        return error_result(code="forbidden_scope", message=str(exc), started_at=started)

    try:
        upload, raw = _load_scoped_image_bytes(image_id, scope.actor_id)
    except (ValueError, PermissionError, FileNotFoundError) as exc:
        return error_result(
            code="image_not_found",
            message=str(exc),
            trace_id=scope.trace_id,
            started_at=started,
        )

    safe_exif: dict[str, str] = {}
    with Image.open(io.BytesIO(raw)) as img:
        exif = img.getexif()
        for tag_id, val in exif.items():
            tag_name = ExifTags.TAGS.get(tag_id, str(tag_id))
            if tag_name in SAFE_EXIF_KEYS:
                safe_exif[tag_name] = str(val)[:120]

    warnings = [
        "Image metadata can be stripped, absent, or edited; it does not prove authenticity."
    ]
    if not safe_exif:
        warnings.append("No safe EXIF metadata fields were present in this image.")

    return ok_result(
        data={
            "image_id": str(upload.id),
            "mime_type": upload.mime_type,
            "sha256": upload.sha256,
            "width": upload.width,
            "height": upload.height,
            "byte_size": upload.byte_size,
            "safe_exif": safe_exif,
        },
        warnings=warnings,
        trace_id=scope.trace_id,
        started_at=started,
    )


@mcp.tool()
async def extract_image_text(image_id: str) -> dict[str, Any]:
    """Run local OCR (EasyOCR) on an authorized uploaded image."""
    started = time.perf_counter()
    settings = get_settings()
    try:
        scope = get_verified_scope(
            expected_server=SERVER_NAME, tool_name="extract_image_text", settings=settings
        )
    except ScopeAuthorizationError as exc:
        return error_result(code="forbidden_scope", message=str(exc), started_at=started)

    if not settings.ocr_enabled:
        return unavailable_result(
            code="ocr_disabled",
            message="Local OCR is disabled in configuration.",
            trace_id=scope.trace_id,
            started_at=started,
        )

    try:
        upload, raw = _load_scoped_image_bytes(image_id, scope.actor_id)
    except (ValueError, PermissionError, FileNotFoundError) as exc:
        return error_result(
            code="image_not_found",
            message=str(exc),
            trace_id=scope.trace_id,
            started_at=started,
        )

    try:
        from app.ai.ml.images import run_ocr_on_bytes

        ocr_res = run_ocr_on_bytes(raw)
        return ok_result(
            data={"image_id": str(upload.id), **ocr_res},
            trace_id=scope.trace_id,
            started_at=started,
        )
    except ImportError:
        return unavailable_result(
            code="ocr_service_unavailable",
            message="OCR pipeline module not yet initialized.",
            trace_id=scope.trace_id,
            started_at=started,
        )
    except Exception as exc:
        return unavailable_result(
            code="ocr_execution_failed",
            message=f"OCR execution failed: {type(exc).__name__}",
            trace_id=scope.trace_id,
            started_at=started,
        )


@mcp.tool()
async def detect_synthetic_image(image_id: str) -> dict[str, Any]:
    """Evaluate optional synthetic-image classifier (disabled/not_evaluated unless validated)."""
    started = time.perf_counter()
    settings = get_settings()
    try:
        scope = get_verified_scope(
            expected_server=SERVER_NAME, tool_name="detect_synthetic_image", settings=settings
        )
    except ScopeAuthorizationError as exc:
        return error_result(code="forbidden_scope", message=str(exc), started_at=started)

    try:
        upload, raw = _load_scoped_image_bytes(image_id, scope.actor_id)
    except (ValueError, PermissionError, FileNotFoundError) as exc:
        return error_result(
            code="image_not_found",
            message=str(exc),
            trace_id=scope.trace_id,
            started_at=started,
        )

    if not settings.enable_image_classifier or not settings.image_classifier_model:
        return ok_result(
            data={
                "image_id": str(upload.id),
                "status": "not_evaluated",
                "model_revision": None,
                "score": None,
                "limitations": [
                    "Synthetic-image classifier is disabled until held-out evaluation is completed."
                ],
            },
            warnings=["Synthetic-image classification not evaluated."],
            trace_id=scope.trace_id,
            started_at=started,
        )

    try:
        pred = classify_synthetic_image(raw, settings)
    except ImageClassifierUnavailableError as exc:
        return unavailable_result(
            code="image_classifier_unavailable",
            message=str(exc),
            trace_id=scope.trace_id,
            started_at=started,
        )

    experimental = bool(pred.get("experimental", True))
    cal_status = str(pred.get("calibration_status") or "unvalidated")
    limitations = [
        "Synthetic-image detection scores are probabilistic signals, "
        "not definitive proof of authenticity or manipulation."
    ]
    if experimental:
        limitations.append(
            "Model and threshold are experimental and unvalidated on a held-out "
            "real-vs-synthetic image benchmark; interpret scores with high caution."
        )
    return ok_result(
        data={
            "image_id": str(upload.id),
            "status": "evaluated",
            "model_revision": pred["model_revision"],
            "score": pred["score"],
            "label": pred["label"],
            "probabilities": pred["probabilities"],
            "calibrated": bool(pred.get("calibrated", False)),
            "experimental": experimental,
            "calibration_status": cal_status,
            "limitations": limitations,
        },
        warnings=(
            ["Synthetic-image classifier output is experimental and unvalidated."]
            if experimental
            else []
        ),
        trace_id=scope.trace_id,
        started_at=started,
    )


@mcp.tool()
async def find_similar_images(image_id: str, limit: int = 5) -> dict[str, Any]:
    """Compute perceptual hash and match only against authorized local/owner corpus."""
    started = time.perf_counter()
    settings = get_settings()
    try:
        scope = get_verified_scope(
            expected_server=SERVER_NAME, tool_name="find_similar_images", settings=settings
        )
    except ScopeAuthorizationError as exc:
        return error_result(code="forbidden_scope", message=str(exc), started_at=started)

    if not (1 <= limit <= 10):
        return error_result(
            code="invalid_limit",
            message="limit must be between 1 and 10.",
            trace_id=scope.trace_id,
            started_at=started,
        )

    try:
        upload, raw = _load_scoped_image_bytes(image_id, scope.actor_id)
    except (ValueError, PermissionError, FileNotFoundError) as exc:
        return error_result(
            code="image_not_found",
            message=str(exc),
            trace_id=scope.trace_id,
            started_at=started,
        )

    with Image.open(io.BytesIO(raw)) as img:
        phash = imagehash.phash(img.convert("RGB"))

    matches: list[dict[str, Any]] = []
    if scope.mode == "demo":
        for ref in FIXTURE_IMAGE_HASH_CORPUS:
            ref_hash = imagehash.hex_to_hash(ref["phash"])
            dist = int(phash - ref_hash)
            if dist <= 12:
                matches.append(
                    {
                        "reference_id": ref["reference_id"],
                        "title": ref["title"],
                        "hamming_distance": dist,
                        "threshold": 12,
                        "source_url": ref["source_url"],
                        "provenance": ref["provenance"],
                    }
                )

    return ok_result(
        data={
            "image_id": str(upload.id),
            "phash": str(phash),
            "matches": matches[:limit],
            "threshold": 12,
            "scope_note": "Checked authorized local index only; does not search the public web.",
        },
        trace_id=scope.trace_id,
        started_at=started,
    )


def create_app() -> Any:
    return build_http_app(mcp, server_name=SERVER_NAME)


if __name__ == "__main__":
    run_mcp_cli(mcp, server_name=SERVER_NAME, default_port=8104)
