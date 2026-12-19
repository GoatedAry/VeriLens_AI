"""Health, readiness, and profile routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Response, status

from app.auth.dependencies import AuthenticatedUser, get_current_user
from app.config import Settings, get_settings
from app.db import check_db_ready
from app.schemas.investigations import MeResponse

router = APIRouter(tags=["health"])


@router.get("/health")
def health(settings: Settings = Depends(get_settings)) -> dict[str, str]:
    """Liveness check."""
    return {
        "status": "ok",
        "mode": settings.app_mode,
        "env": settings.app_env,
    }


@router.get("/ready")
def ready(response: Response, settings: Settings = Depends(get_settings)) -> dict[str, object]:
    """Readiness check verifying database connectivity without leaking secrets."""
    db_ok = check_db_ready(settings)
    if not db_ok:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return {
        "status": "ready" if db_ok else "unavailable",
        "database": "ok" if db_ok else "unavailable",
        "mode": settings.app_mode,
    }


@router.get("/me", response_model=MeResponse)
def me(
    user: AuthenticatedUser = Depends(get_current_user),
    settings: Settings = Depends(get_settings),
) -> MeResponse:
    """Return authenticated user profile and runtime capabilities."""
    return MeResponse(
        user_id=user.user_id,
        display_name=user.display_name,
        role=user.role,
        mode=settings.app_mode,
        capabilities={
            "ocr_enabled": settings.ocr_enabled,
            "image_classifier_enabled": settings.enable_image_classifier,
            "live_search_configured": bool(settings.tavily_api_key),
            "fact_check_configured": bool(settings.fact_check_api_key),
            "llm_configured": bool(settings.groq_api_key),
        },
    )
