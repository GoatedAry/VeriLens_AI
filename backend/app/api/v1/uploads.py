"""Owner-scoped private image upload routes."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile, status
from sqlalchemy.orm import Session

from app.auth.dependencies import AuthenticatedUser, get_current_user
from app.config import Settings, get_settings
from app.db import get_db
from app.repositories.investigations import InvestigationRepository
from app.schemas.investigations import UploadResponse
from app.services.storage import (
    UploadValidationError,
    generate_private_object_key,
    get_storage_backend,
    validate_uploaded_image,
)

router = APIRouter(prefix="/uploads", tags=["uploads"])


@router.post("", response_model=UploadResponse, status_code=status.HTTP_201_CREATED)
async def upload_image(
    file: UploadFile = File(...),
    user: AuthenticatedUser = Depends(get_current_user),
    settings: Settings = Depends(get_settings),
    db: Session = Depends(get_db),
) -> UploadResponse:
    """Validate and store a private image upload."""
    raw = await file.read(settings.max_upload_bytes + 1)
    if len(raw) > settings.max_upload_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=f"Upload exceeds maximum size of {settings.max_upload_bytes} bytes.",
        )
    try:
        validated = validate_uploaded_image(raw, settings)
    except UploadValidationError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    object_key = generate_private_object_key(user.user_id, validated.extension)
    storage = get_storage_backend(settings)
    storage.put_bytes(object_key, validated.raw_bytes, validated.mime_type)

    repo = InvestigationRepository(db)
    upload = repo.create_upload(
        owner_id=user.user_id,
        private_object_key=object_key,
        mime_type=validated.mime_type,
        sha256=validated.sha256,
        byte_size=validated.byte_size,
        width=validated.width,
        height=validated.height,
    )
    return UploadResponse(
        id=upload.id,
        mime_type=upload.mime_type,
        sha256=upload.sha256,
        byte_size=upload.byte_size,
        width=upload.width,
        height=upload.height,
        status=upload.status,
        created_at=upload.created_at,
        view_url=f"/api/v1/uploads/{upload.id}/content",
    )


@router.get("/{upload_id}", response_model=UploadResponse)
def get_upload(
    upload_id: UUID,
    user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> UploadResponse:
    """Return owner-scoped upload metadata."""
    repo = InvestigationRepository(db)
    upload = repo.get_upload(upload_id, user.user_id)
    if upload is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Upload not found.")
    return UploadResponse(
        id=upload.id,
        mime_type=upload.mime_type,
        sha256=upload.sha256,
        byte_size=upload.byte_size,
        width=upload.width,
        height=upload.height,
        status=upload.status,
        created_at=upload.created_at,
        view_url=f"/api/v1/uploads/{upload.id}/content",
    )


@router.get("/{upload_id}/content")
def get_upload_content(
    upload_id: UUID,
    user: AuthenticatedUser = Depends(get_current_user),
    settings: Settings = Depends(get_settings),
    db: Session = Depends(get_db),
) -> Response:
    """Stream private upload bytes only to its verified owner."""
    repo = InvestigationRepository(db)
    upload = repo.get_upload(upload_id, user.user_id)
    if upload is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Upload not found.")
    storage = get_storage_backend(settings)
    try:
        content = storage.get_bytes(upload.private_object_key)
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Upload content missing."
        ) from exc
    return Response(
        content=content,
        media_type=upload.mime_type,
        headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "private, max-age=60"},
    )


@router.delete("/{upload_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_upload(
    upload_id: UUID,
    user: AuthenticatedUser = Depends(get_current_user),
    settings: Settings = Depends(get_settings),
    db: Session = Depends(get_db),
) -> Response:
    """Delete an unreferenced upload owned by the caller."""
    repo = InvestigationRepository(db)
    upload = repo.get_upload(upload_id, user.user_id)
    if upload is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Upload not found.")
    if repo.is_upload_referenced(upload.id):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Upload is referenced by an existing investigation.",
        )
    storage = get_storage_backend(settings)
    storage.delete_object(upload.private_object_key)
    repo.delete_upload(upload)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
