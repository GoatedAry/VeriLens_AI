"""Authentication routes (explicit demo login only in non-production demo mode)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.auth.jwt import issue_demo_token
from app.config import Settings, get_settings
from app.db import get_db
from app.models.entities import Profile
from app.schemas.common import UserRole
from app.schemas.investigations import DemoLoginRequest, DemoLoginResponse, MeResponse

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/demo-login", response_model=DemoLoginResponse)
def demo_login(
    payload: DemoLoginRequest,
    settings: Settings = Depends(get_settings),
    db: Session = Depends(get_db),
) -> DemoLoginResponse:
    """Issue a signed demo JWT only when explicitly configured in non-production demo mode."""
    if settings.app_env == "production" or settings.app_mode != "demo":
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Demo login is disabled.",
        )

    profile = db.get(Profile, payload.user_id)
    if profile is None:
        profile = Profile(
            user_id=payload.user_id,
            display_name=payload.display_name,
            role=UserRole.USER.value,
        )
        db.add(profile)
        db.commit()
        db.refresh(profile)

    role = UserRole(profile.role) if profile.role in {r.value for r in UserRole} else UserRole.USER
    token = issue_demo_token(
        user_id=profile.user_id,
        display_name=profile.display_name or payload.display_name,
        settings=settings,
        role=role,
    )
    return DemoLoginResponse(
        access_token=token,
        user=MeResponse(
            user_id=profile.user_id,
            display_name=profile.display_name or payload.display_name,
            role=role,
            mode=settings.app_mode,
            capabilities={
                "ocr_enabled": settings.ocr_enabled,
                "image_classifier_enabled": settings.enable_image_classifier,
                "live_search_configured": bool(settings.tavily_api_key),
                "fact_check_configured": bool(settings.fact_check_api_key),
                "llm_configured": bool(settings.groq_api_key),
            },
        ),
    )
