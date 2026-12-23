"""Durable PostgreSQL job queue, lease management, and safe event logging."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import Settings
from app.models.entities import Investigation, InvestigationJob, JobEvent, Review, Upload
from app.schemas.common import InputType, InvestigationStatus, JobStatus
from app.schemas.investigations import CreateInvestigationRequest

TERMINAL_STATUSES = {
    InvestigationStatus.COMPLETED.value,
    InvestigationStatus.PARTIAL.value,
    InvestigationStatus.FAILED.value,
    InvestigationStatus.CANCELED.value,
}


class ActiveConcurrencyLimitError(Exception):
    """Raised when a user exceeds concurrent active jobs."""


class ResourceNotFoundError(Exception):
    """Raised when a scoped resource does not exist for the caller."""


class InvalidStateTransitionError(Exception):
    """Raised when an operation conflicts with the current lifecycle state."""


class LeaseLostError(RuntimeError):
    """Raised when a worker loses ownership of an active job lease."""


def append_event(
    db: Session,
    *,
    investigation_id: UUID,
    stage: str,
    event_type: str,
    safe_message: str,
) -> JobEvent:
    """Append a monotonically sequenced safe event to job_events."""
    current_max = db.scalar(
        select(func.coalesce(func.max(JobEvent.sequence), 0)).where(
            JobEvent.investigation_id == investigation_id
        )
    )
    next_seq = int(current_max or 0) + 1
    event = JobEvent(
        investigation_id=investigation_id,
        sequence=next_seq,
        stage=stage,
        event_type=event_type,
        safe_message=safe_message[:500],
    )
    db.add(event)
    return event


class JobService:
    """Transactional job creation, leasing, heartbeat, recovery, and cancellation."""

    def __init__(self, db: Session, settings: Settings) -> None:
        self.db = db
        self.settings = settings

    def create_investigation_with_job(
        self,
        *,
        owner_id: str,
        payload: CreateInvestigationRequest,
    ) -> tuple[Investigation, InvestigationJob]:
        """Atomically create or return idempotent investigation + durable job."""
        if payload.idempotency_key:
            existing = self.db.scalar(
                select(Investigation).where(
                    Investigation.owner_id == owner_id,
                    Investigation.idempotency_key == payload.idempotency_key,
                )
            )
            if existing is not None and existing.job is not None:
                return existing, existing.job

        if payload.input_type == InputType.IMAGE:
            assert payload.upload_id is not None
            upload = self.db.scalar(
                select(Upload).where(
                    Upload.id == payload.upload_id,
                    Upload.owner_id == owner_id,
                    Upload.status == "ready",
                )
            )
            if upload is None:
                raise ResourceNotFoundError("Uploaded image not found.")

        active_count = (
            self.db.scalar(
                select(func.count(Investigation.id)).where(
                    Investigation.owner_id == owner_id,
                    Investigation.status.in_(
                        [InvestigationStatus.QUEUED.value, InvestigationStatus.RUNNING.value]
                    ),
                )
            )
            or 0
        )
        if active_count >= self.settings.max_user_active_jobs:
            raise ActiveConcurrencyLimitError(
                f"Maximum concurrent active investigations ({self.settings.max_user_active_jobs}) "
                "reached. Please wait for an active job to finish."
            )

        now = datetime.now(UTC)
        inv = Investigation(
            owner_id=owner_id,
            input_type=payload.input_type.value,
            input_text=payload.text,
            input_url=payload.url,
            upload_id=payload.upload_id,
            status=InvestigationStatus.QUEUED.value,
            stage="queued",
            mode=self.settings.app_mode,
            idempotency_key=payload.idempotency_key,
            version=1,
        )
        self.db.add(inv)
        self.db.flush()

        job = InvestigationJob(
            investigation_id=inv.id,
            status=JobStatus.QUEUED.value,
            attempts=0,
            max_attempts=3,
            deadline=now + timedelta(seconds=self.settings.job_timeout_seconds),
            dedup_key=payload.idempotency_key,
        )
        self.db.add(job)
        self.db.flush()

        append_event(
            self.db,
            investigation_id=inv.id,
            stage="queued",
            event_type="job_queued",
            safe_message="Investigation queued for processing.",
        )
        self.db.commit()
        self.db.refresh(inv)
        self.db.refresh(job)
        return inv, job

    def claim_next_job(self, worker_id: str, lease_seconds: int = 30) -> InvestigationJob | None:
        """Atomically claim the oldest eligible queued or expired-lease job."""
        now = datetime.now(UTC)
        stmt = (
            select(InvestigationJob)
            .where(
                (InvestigationJob.status == JobStatus.QUEUED.value)
                | (
                    (InvestigationJob.status == JobStatus.RUNNING.value)
                    & (InvestigationJob.lease_expires_at < now)
                    & (InvestigationJob.attempts < InvestigationJob.max_attempts)
                )
            )
            .where(InvestigationJob.cancel_requested.is_(False))
            .order_by(InvestigationJob.created_at.asc())
            .with_for_update(skip_locked=True)
            .limit(1)
        )
        job = self.db.scalar(stmt)
        if job is None:
            return None

        was_expired = job.status == JobStatus.RUNNING.value
        job.status = JobStatus.RUNNING.value
        job.attempts += 1
        job.worker_id = worker_id
        job.lease_expires_at = now + timedelta(seconds=lease_seconds)
        job.deadline = now + timedelta(seconds=self.settings.job_timeout_seconds)

        inv = self.db.get(Investigation, job.investigation_id)
        if inv is not None:
            inv.status = InvestigationStatus.RUNNING.value
            inv.stage = "planner"
            inv.version += 1

        append_event(
            self.db,
            investigation_id=job.investigation_id,
            stage="planner",
            event_type="job_recovered" if was_expired else "job_started",
            safe_message=(
                "Worker recovered expired job lease and resumed execution."
                if was_expired
                else "Worker claimed job and started investigation."
            ),
        )
        self.db.commit()
        self.db.refresh(job)
        return job

    def renew_job_lease(
        self,
        job_id: UUID,
        worker_id: str,
        lease_seconds: int = 30,
        *,
        expected_attempt: int | None = None,
    ) -> str:
        """Extend lease for active worker; return 'ok', 'canceled', or 'lease_lost'."""
        job = self.db.scalar(
            select(InvestigationJob)
            .where(InvestigationJob.id == job_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if (
            job is None
            or job.worker_id != worker_id
            or job.status != JobStatus.RUNNING.value
            or (expected_attempt is not None and job.attempts != expected_attempt)
        ):
            self.db.rollback()
            return "lease_lost"
        if job.cancel_requested:
            self.db.rollback()
            return "canceled"
        job.lease_expires_at = datetime.now(UTC) + timedelta(seconds=lease_seconds)
        self.db.commit()
        return "ok"

    def heartbeat_job(self, job_id: UUID, worker_id: str, lease_seconds: int = 30) -> bool:
        """Extend lease for active worker; returns False if canceled or lease lost."""
        return self.renew_job_lease(job_id, worker_id, lease_seconds=lease_seconds) == "ok"

    def recover_expired_leases(self) -> int:
        """Re-queue or fail jobs whose worker lease expired."""
        now = datetime.now(UTC)
        expired_jobs = list(
            self.db.scalars(
                select(InvestigationJob)
                .where(
                    InvestigationJob.status == JobStatus.RUNNING.value,
                    InvestigationJob.lease_expires_at < now,
                )
                .with_for_update(skip_locked=True)
            ).all()
        )
        updated = 0
        for job in expired_jobs:
            inv = self.db.get(Investigation, job.investigation_id)
            if job.cancel_requested:
                job.status = JobStatus.CANCELED.value
                job.lease_expires_at = None
                if inv is not None:
                    inv.status = InvestigationStatus.CANCELED.value
                    inv.stage = "canceled"
                    inv.version += 1
            elif job.attempts < job.max_attempts:
                job.status = JobStatus.QUEUED.value
                job.worker_id = None
                job.lease_expires_at = None
                if inv is not None:
                    inv.status = InvestigationStatus.QUEUED.value
                    inv.stage = "queued"
                    inv.version += 1
                append_event(
                    self.db,
                    investigation_id=job.investigation_id,
                    stage="queued",
                    event_type="lease_expired_requeued",
                    safe_message="Worker lease expired; job re-queued for retry.",
                )
            else:
                job.status = JobStatus.FAILED.value
                job.lease_expires_at = None
                if inv is not None:
                    inv.status = InvestigationStatus.FAILED.value
                    inv.stage = "failed"
                    inv.error_code = "max_attempts_exceeded"
                    inv.version += 1
                append_event(
                    self.db,
                    investigation_id=job.investigation_id,
                    stage="failed",
                    event_type="job_failed",
                    safe_message="Job failed after exceeding maximum recovery attempts.",
                )
            updated += 1
        if updated:
            self.db.commit()
        return updated

    def finalize_job(
        self,
        *,
        job_id: UUID,
        worker_id: str,
        final_status: InvestigationStatus,
        stage: str,
        safe_message: str,
        error_code: str | None = None,
        expected_attempt: int | None = None,
    ) -> bool:
        """Finalize a job only if this worker still holds the active fenced lease."""
        job = self.db.scalar(
            select(InvestigationJob)
            .where(InvestigationJob.id == job_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if (
            job is None
            or job.worker_id != worker_id
            or job.status != JobStatus.RUNNING.value
            or (expected_attempt is not None and job.attempts != expected_attempt)
        ):
            self.db.rollback()
            return False
        inv = self.db.get(Investigation, job.investigation_id)
        if inv is None or inv.status in TERMINAL_STATUSES:
            self.db.rollback()
            return False

        if job.cancel_requested:
            final_status = InvestigationStatus.CANCELED
            stage = "canceled"
            safe_message = "Investigation canceled as requested."

        job.status = final_status.value
        job.lease_expires_at = None
        inv.status = final_status.value
        inv.stage = stage
        inv.error_code = error_code
        inv.version += 1

        append_event(
            self.db,
            investigation_id=inv.id,
            stage=stage,
            event_type=f"status_{final_status.value}",
            safe_message=safe_message,
        )
        self.db.commit()
        return True

    def request_cancel(self, investigation_id: UUID, owner_id: str) -> Investigation:
        """Idempotently cancel a queued/needs_review job or mark a running job for cancellation."""
        inv = self.db.scalar(
            select(Investigation)
            .where(Investigation.id == investigation_id, Investigation.owner_id == owner_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if inv is None:
            raise ResourceNotFoundError("Investigation not found.")

        if inv.status in TERMINAL_STATUSES:
            return inv

        job = self.db.scalar(
            select(InvestigationJob)
            .where(InvestigationJob.investigation_id == inv.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if job is not None:
            job.cancel_requested = True
            if inv.status in {
                InvestigationStatus.QUEUED.value,
                InvestigationStatus.NEEDS_REVIEW.value,
            }:
                job.status = JobStatus.CANCELED.value
                job.lease_expires_at = None

        if inv.status in {
            InvestigationStatus.QUEUED.value,
            InvestigationStatus.NEEDS_REVIEW.value,
        }:
            inv.status = InvestigationStatus.CANCELED.value
            inv.stage = "canceled"
            inv.version += 1
            append_event(
                self.db,
                investigation_id=inv.id,
                stage="canceled",
                event_type="job_canceled",
                safe_message="Investigation canceled before execution completed.",
            )
        else:
            inv.version += 1
            append_event(
                self.db,
                investigation_id=inv.id,
                stage=inv.stage,
                event_type="cancel_requested",
                safe_message="Cancellation requested; stopping at next safe checkpoint.",
            )
        self.db.commit()
        self.db.refresh(inv)
        return inv

    def submit_review_and_resume(
        self,
        *,
        investigation_id: UUID,
        owner_id: str,
        clarification: str,
        action: str,
    ) -> tuple[Investigation, Review]:
        """Store human review feedback and re-queue a needs_review investigation."""
        inv = self.db.scalar(
            select(Investigation)
            .where(Investigation.id == investigation_id, Investigation.owner_id == owner_id)
            .with_for_update()
        )
        if inv is None:
            raise ResourceNotFoundError("Investigation not found.")
        if inv.status != InvestigationStatus.NEEDS_REVIEW.value:
            raise InvalidStateTransitionError(
                f"Investigation is '{inv.status}', not awaiting human review."
            )

        review = self.db.scalar(
            select(Review)
            .where(
                Review.investigation_id == inv.id,
                Review.owner_id == owner_id,
                Review.status == "pending",
            )
            .order_by(Review.created_at.desc())
            .limit(1)
        )
        now = datetime.now(UTC)
        if review is None:
            review = Review(
                investigation_id=inv.id,
                owner_id=owner_id,
                reason="User-submitted review clarification",
                status="resolved",
                response={"clarification": clarification, "action": action},
                resolved_at=now,
            )
            self.db.add(review)
            self.db.flush()
        else:
            review.response = {"clarification": clarification, "action": action}
            review.status = "resolved"
            review.resolved_at = now

        job = self.db.scalar(
            select(InvestigationJob)
            .where(InvestigationJob.investigation_id == inv.id)
            .with_for_update()
        )
        if job is not None:
            job.status = JobStatus.QUEUED.value
            job.worker_id = None
            job.lease_expires_at = None
            job.cancel_requested = False

        inv.status = InvestigationStatus.QUEUED.value
        inv.stage = "resumed_from_review"
        inv.version += 1
        append_event(
            self.db,
            investigation_id=inv.id,
            stage="queued",
            event_type="review_resumed",
            safe_message="Human review input recorded; investigation re-queued.",
        )
        self.db.commit()
        self.db.refresh(inv)
        self.db.refresh(review)
        return inv, review
