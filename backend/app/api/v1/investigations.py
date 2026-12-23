"""Owner-scoped investigation lifecycle, evidence, timeline, review, and report routes."""

from __future__ import annotations

import base64
import json
from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response, status
from sqlalchemy.orm import Session

from app.auth.dependencies import AuthenticatedUser, get_current_user
from app.config import Settings, get_settings
from app.db import get_db
from app.repositories.investigations import InvestigationRepository
from app.schemas.common import (
    ClaimSchema,
    ClaimVerdict,
    EvidenceRecord,
    ImageAssessment,
    InputType,
    InvestigationStatus,
    VerdictLabel,
)
from app.schemas.investigations import (
    ClaimWithVerdictResponse,
    CreateInvestigationRequest,
    CreateInvestigationResponse,
    InvestigationDetail,
    InvestigationListResponse,
    InvestigationSummary,
    JobEventResponse,
    JobEventsListResponse,
    ReportSchema,
    ReviewSubmitRequest,
    ReviewSubmitResponse,
    ReviewSummary,
    TimelineEntry,
    TimelineResponse,
)
from app.services.jobs import (
    ActiveConcurrencyLimitError,
    InvalidStateTransitionError,
    JobService,
    ResourceNotFoundError,
)
from app.services.reports import (
    enqueue_artifact_purge,
    execute_artifact_purge_task,
    render_report_html,
    render_report_pdf,
)

router = APIRouter(prefix="/investigations", tags=["investigations"])


def _encode_cursor(created_at: datetime, item_id: UUID) -> str:
    raw = json.dumps({"ts": created_at.isoformat(), "id": str(item_id)}).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii")


def _decode_cursor(cursor: str) -> tuple[datetime, UUID]:
    try:
        raw = base64.urlsafe_b64decode(cursor.encode("ascii"))
        data = json.loads(raw.decode("utf-8"))
        return datetime.fromisoformat(data["ts"]), UUID(data["id"])
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid pagination cursor."
        ) from exc


def _build_preview(inv_type: str, text: str | None, url: str | None) -> str:
    if inv_type == InputType.TEXT.value and text:
        return text[:120] + ("..." if len(text) > 120 else "")
    if inv_type == InputType.URL.value and url:
        return url[:120] + ("..." if len(url) > 120 else "")
    if inv_type == InputType.IMAGE.value:
        return text[:100] if text else "Uploaded image investigation"
    return ""


@router.post("", response_model=CreateInvestigationResponse, status_code=status.HTTP_202_ACCEPTED)
def create_investigation(
    payload: CreateInvestigationRequest,
    idempotency_key_header: str | None = Header(default=None, alias="Idempotency-Key"),
    user: AuthenticatedUser = Depends(get_current_user),
    settings: Settings = Depends(get_settings),
    db: Session = Depends(get_db),
) -> CreateInvestigationResponse:
    """Validate input and enqueue a durable investigation job."""
    if not payload.idempotency_key and idempotency_key_header:
        payload.idempotency_key = idempotency_key_header[:128]

    service = JobService(db, settings)
    try:
        inv, job = service.create_investigation_with_job(owner_id=user.user_id, payload=payload)
    except ResourceNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ActiveConcurrencyLimitError as exc:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=str(exc),
            headers={"Retry-After": "10"},
        ) from exc

    return CreateInvestigationResponse(
        investigation_id=inv.id,
        job_id=job.id,
        status=InvestigationStatus(inv.status),
        stage=inv.stage,
        mode=inv.mode,
        status_url=f"/api/v1/investigations/{inv.id}",
    )


@router.get("", response_model=InvestigationListResponse)
def list_investigations(
    cursor: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=50),
    status_filter: InvestigationStatus | None = Query(default=None, alias="status"),
    input_type: InputType | None = Query(default=None),
    user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> InvestigationListResponse:
    """List user-scoped investigations with stable cursor pagination."""
    cursor_ts: datetime | None = None
    cursor_id: UUID | None = None
    if cursor:
        cursor_ts, cursor_id = _decode_cursor(cursor)

    repo = InvestigationRepository(db)
    rows = repo.list_investigations(
        user.user_id,
        limit=limit,
        cursor_created_at=cursor_ts,
        cursor_id=cursor_id,
        status=status_filter.value if status_filter else None,
        input_type=input_type.value if input_type else None,
    )
    has_more = len(rows) > limit
    page_rows = rows[:limit]
    next_cursor = (
        _encode_cursor(page_rows[-1].created_at, page_rows[-1].id)
        if has_more and page_rows
        else None
    )

    items = [
        InvestigationSummary(
            id=row.id,
            input_type=InputType(row.input_type),
            status=InvestigationStatus(row.status),
            stage=row.stage,
            mode=row.mode,
            error_code=row.error_code,
            created_at=row.created_at,
            updated_at=row.updated_at,
            input_preview=_build_preview(row.input_type, row.input_text, row.input_url),
        )
        for row in page_rows
    ]
    return InvestigationListResponse(items=items, next_cursor=next_cursor)


@router.get("/{investigation_id}", response_model=InvestigationDetail)
def get_investigation(
    investigation_id: UUID,
    user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> InvestigationDetail:
    """Return owner-scoped investigation detail."""
    repo = InvestigationRepository(db)
    inv = repo.get_investigation(investigation_id, user.user_id, include_details=True)
    if inv is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Investigation not found."
        )

    pending_review = repo.get_pending_review(inv.id, user.user_id)
    claims = [ClaimSchema.model_validate(c) for c in sorted(inv.claims, key=lambda x: x.ordinal)]
    limitations: list[str] = []
    if inv.mode == "demo":
        limitations.append("DEMO — fixture data mode active; results use controlled fixtures.")
    if inv.error_code:
        limitations.append(f"Diagnostic status code: {inv.error_code}")

    return InvestigationDetail(
        id=inv.id,
        input_type=InputType(inv.input_type),
        input_text=inv.input_text,
        input_url=inv.input_url,
        upload_id=inv.upload_id,
        status=InvestigationStatus(inv.status),
        stage=inv.stage,
        mode=inv.mode,
        error_code=inv.error_code,
        version=inv.version,
        created_at=inv.created_at,
        updated_at=inv.updated_at,
        claims=claims,
        limitations=limitations,
        pending_review=(
            ReviewSummary(
                id=pending_review.id,
                reason=pending_review.reason,
                status=pending_review.status,
                response=pending_review.response,
                created_at=pending_review.created_at,
                resolved_at=pending_review.resolved_at,
            )
            if pending_review is not None
            else None
        ),
    )


@router.get("/{investigation_id}/events", response_model=JobEventsListResponse)
def get_investigation_events(
    investigation_id: UUID,
    after_sequence: int = Query(default=0, ge=0),
    user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> JobEventsListResponse:
    """Return ordered safe progress events after sequence."""
    repo = InvestigationRepository(db)
    inv = repo.get_investigation(investigation_id, user.user_id)
    if inv is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Investigation not found."
        )
    events = repo.list_events(investigation_id, user.user_id, after_sequence=after_sequence) or []
    return JobEventsListResponse(
        investigation_id=inv.id,
        status=InvestigationStatus(inv.status),
        stage=inv.stage,
        events=[JobEventResponse.model_validate(e) for e in events],
    )


@router.get("/{investigation_id}/claims", response_model=list[ClaimWithVerdictResponse])
def get_investigation_claims(
    investigation_id: UUID,
    user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[ClaimWithVerdictResponse]:
    """Return claims, verdicts, and linked evidence records."""
    repo = InvestigationRepository(db)
    rows = repo.list_claims_with_verdicts(investigation_id, user.user_id)
    if rows is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Investigation not found."
        )
    output: list[ClaimWithVerdictResponse] = []
    for claim, evs, _ in rows:
        verdict_obj = None
        if claim.verdict is not None:
            verdict_obj = ClaimVerdict(
                claim_id=claim.id,
                label=VerdictLabel(claim.verdict.label),
                rationale=claim.verdict.rationale,
                supporting_evidence_ids=list(claim.verdict.supporting_ids),
                contradictory_evidence_ids=list(claim.verdict.contradictory_ids),
                context_evidence_ids=list(claim.verdict.context_ids),
                limitations=list(claim.verdict.limitations),
                verification_status=claim.verdict.verifier_status,
            )
        ev_records = [
            EvidenceRecord(
                evidence_id=ev.id,
                investigation_id=ev.investigation_id,
                source_id=ev.source_id,
                title=ev.source.title,
                canonical_url=ev.source.canonical_url,
                source_kind="web",
                published_at=ev.source.published_at,
                retrieved_at=ev.source.retrieved_at,
                content_hash=ev.content_hash,
                passage=ev.passage,
                locator=ev.locator,
                retrieval_score=ev.retrieval_score,
                quality_flags=ev.quality_signals,
                origin_group=ev.source.origin_group,
                fetch_status=ev.source.fetch_status,
            )
            for ev in evs
        ]
        output.append(
            ClaimWithVerdictResponse(
                claim=ClaimSchema.model_validate(claim),
                verdict=verdict_obj,
                evidence=ev_records,
            )
        )
    return output


@router.get("/{investigation_id}/evidence", response_model=list[EvidenceRecord])
def get_investigation_evidence(
    investigation_id: UUID,
    claim_id: UUID | None = Query(default=None),
    stance: str | None = Query(default=None),
    user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[EvidenceRecord]:
    """Return authorized evidence records for an investigation."""
    repo = InvestigationRepository(db)
    evs = repo.list_evidence(investigation_id, user.user_id, claim_id=claim_id, stance=stance)
    if evs is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Investigation not found."
        )
    return [
        EvidenceRecord(
            evidence_id=ev.id,
            investigation_id=ev.investigation_id,
            source_id=ev.source_id,
            title=ev.source.title,
            canonical_url=ev.source.canonical_url,
            source_kind="web",
            published_at=ev.source.published_at,
            retrieved_at=ev.source.retrieved_at,
            content_hash=ev.content_hash,
            passage=ev.passage,
            locator=ev.locator,
            retrieval_score=ev.retrieval_score,
            quality_flags=ev.quality_signals,
            origin_group=ev.source.origin_group,
            fetch_status=ev.source.fetch_status,
        )
        for ev in evs
    ]


@router.get("/{investigation_id}/timeline", response_model=TimelineResponse)
def get_investigation_timeline(
    investigation_id: UUID,
    user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> TimelineResponse:
    """Return dated sources ordered chronologically alongside unknown-date sources."""
    repo = InvestigationRepository(db)
    sources = repo.list_sources(investigation_id, user.user_id)
    if sources is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Investigation not found."
        )
    dated: list[TimelineEntry] = []
    unknown: list[TimelineEntry] = []
    for src in sources:
        entry = TimelineEntry(
            source_id=src.id,
            title=src.title,
            canonical_url=src.canonical_url,
            publisher=src.publisher,
            origin_group=src.origin_group,
            published_at=src.published_at,
            retrieved_at=src.retrieved_at,
            fetch_status=src.fetch_status,
        )
        if src.published_at is not None:
            dated.append(entry)
        else:
            unknown.append(entry)
    return TimelineResponse(
        investigation_id=investigation_id,
        dated_sources=dated,
        unknown_date_sources=unknown,
    )


@router.get("/{investigation_id}/image", response_model=ImageAssessment | None)
def get_investigation_image(
    investigation_id: UUID,
    user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ImageAssessment | None:
    """Return image analysis signals if present."""
    repo = InvestigationRepository(db)
    res = repo.get_latest_image_analysis(investigation_id, user.user_id)
    if res is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Investigation not found."
        )
    _, analysis = res
    if analysis is None:
        return None
    return ImageAssessment(
        id=analysis.id,
        investigation_id=analysis.investigation_id,
        upload_id=analysis.upload_id,
        metadata_summary=analysis.metadata_summary,
        ocr_text=analysis.ocr_text,
        hash_matches=analysis.hash_matches,
        classifier_status=analysis.classifier_status,
        signals=analysis.signals,
        limitations=analysis.limitations,
        created_at=analysis.created_at,
    )


@router.post(
    "/{investigation_id}/review",
    response_model=ReviewSubmitResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def submit_review(
    investigation_id: UUID,
    payload: ReviewSubmitRequest,
    user: AuthenticatedUser = Depends(get_current_user),
    settings: Settings = Depends(get_settings),
    db: Session = Depends(get_db),
) -> ReviewSubmitResponse:
    """Submit human review clarification and resume investigation if awaiting review."""
    svc = JobService(db, settings)
    try:
        inv, review = svc.submit_review_and_resume(
            investigation_id=investigation_id,
            owner_id=user.user_id,
            clarification=payload.clarification,
            action=payload.action,
        )
    except ResourceNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except InvalidStateTransitionError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return ReviewSubmitResponse(
        investigation_id=inv.id,
        review_id=review.id,
        status=InvestigationStatus(inv.status),
        message="Review accepted; investigation queued to resume.",
    )


@router.post("/{investigation_id}/cancel", status_code=status.HTTP_202_ACCEPTED)
def cancel_investigation(
    investigation_id: UUID,
    user: AuthenticatedUser = Depends(get_current_user),
    settings: Settings = Depends(get_settings),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    """Idempotently cancel an investigation."""
    svc = JobService(db, settings)
    try:
        inv = svc.request_cancel(investigation_id, user.user_id)
    except ResourceNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return {
        "investigation_id": str(inv.id),
        "status": inv.status,
        "stage": inv.stage,
    }


@router.get("/{investigation_id}/report", response_model=ReportSchema)
def get_investigation_report(
    investigation_id: UUID,
    user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ReportSchema:
    """Return persisted report JSON or 409 if not yet generated."""
    repo = InvestigationRepository(db)
    inv = repo.get_investigation(investigation_id, user.user_id)
    if inv is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Investigation not found."
        )
    report = repo.get_latest_report(investigation_id, user.user_id)
    if report is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Report is not ready yet for this investigation.",
        )
    return ReportSchema.model_validate(report.structured_json)


@router.get("/{investigation_id}/report/download")
def download_investigation_report(
    investigation_id: UUID,
    format: str = Query(default="html", pattern="^(html|pdf)$"),
    user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    """Export persisted report as escaped HTML or locally rendered PDF."""
    repo = InvestigationRepository(db)
    inv = repo.get_investigation(investigation_id, user.user_id)
    if inv is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Investigation not found."
        )
    report = repo.get_latest_report(investigation_id, user.user_id)
    if report is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Report is not ready yet for this investigation.",
        )

    short_id = str(inv.id)[:8]
    if format == "pdf":
        pdf_bytes = render_report_pdf(report.structured_json)
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={
                "Content-Disposition": f'attachment; filename="verilens-report-{short_id}.pdf"',
                "X-Content-Type-Options": "nosniff",
            },
        )

    html_text = render_report_html(report.structured_json)
    return Response(
        content=html_text.encode("utf-8"),
        media_type="text/html; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="verilens-report-{short_id}.html"',
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.delete("/{investigation_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_investigation(
    investigation_id: UUID,
    user: AuthenticatedUser = Depends(get_current_user),
    settings: Settings = Depends(get_settings),
    db: Session = Depends(get_db),
) -> Response:
    """Cancel active work, record a durable purge task, and delete investigation records."""
    repo = InvestigationRepository(db)
    inv = repo.get_investigation(investigation_id, user.user_id)
    if inv is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Investigation not found."
        )

    if inv.status in {
        InvestigationStatus.QUEUED.value,
        InvestigationStatus.RUNNING.value,
        InvestigationStatus.NEEDS_REVIEW.value,
    }:
        JobService(db, settings).request_cancel(inv.id, user.user_id)
        inv = repo.get_investigation(investigation_id, user.user_id)
        if inv is None:
            return Response(status_code=status.HTTP_204_NO_CONTENT)
    was_running = inv.status == InvestigationStatus.RUNNING.value

    # Atomically enqueue durable artifact purge in the same transaction as DB deletion.
    # For running jobs, defer other workers' sweep so the owning worker finishes/stops first
    # (the owning worker sweeps immediately in its finally block).
    defer_secs = max(
        settings.http_fetch_timeout_seconds,
        settings.llm_timeout_seconds,
        settings.mcp_tool_timeout_seconds,
        settings.resolved_mcp_web_fetch_timeout_seconds,
        60.0,
    )
    purge_task = enqueue_artifact_purge(
        db, inv.id, defer_seconds=defer_secs if was_running else 0.0
    )
    repo.delete_investigation(inv)

    # For non-running investigations, attempt immediate cleanup when this host owns Chroma.
    # Active investigations are swept by the worker after in-flight nodes exit.
    if not was_running:
        execute_artifact_purge_task(db, purge_task, settings, is_worker=False)

    return Response(status_code=status.HTTP_204_NO_CONTENT)
