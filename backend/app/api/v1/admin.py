"""Admin operational health and aggregate metrics route (no private user content)."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.auth.dependencies import AuthenticatedUser, require_admin
from app.config import Settings, get_settings
from app.db import check_db_ready, get_db
from app.repositories.investigations import InvestigationRepository
from app.schemas.investigations import AdminMetricsResponse

router = APIRouter(prefix="/admin", tags=["admin"])


@router.get("/metrics", response_model=AdminMetricsResponse)
def get_admin_metrics(
    _admin: AuthenticatedUser = Depends(require_admin),
    settings: Settings = Depends(get_settings),
    db: Session = Depends(get_db),
) -> AdminMetricsResponse:
    """Return aggregate service counts only; zero access to private investigation content."""
    repo = InvestigationRepository(db)
    metrics = repo.get_admin_aggregate_metrics()
    db_ok = check_db_ready(settings)
    return AdminMetricsResponse(
        service_status="ok" if db_ok else "degraded",
        db_ready=db_ok,
        mode=settings.app_mode,
        total_investigations=metrics["total_investigations"],
        status_counts=metrics["status_counts"],
        total_jobs=metrics["total_jobs"],
        active_jobs=metrics["active_jobs"],
        pending_artifact_purges=metrics["pending_artifact_purges"],
        failed_artifact_purges=metrics["failed_artifact_purges"],
    )
