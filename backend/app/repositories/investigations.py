"""Owner-scoped database repository for VeriLens resources."""

from __future__ import annotations

from datetime import datetime
from typing import TypedDict
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.models.entities import (
    ArtifactPurgeTask,
    Claim,
    ClaimEvidence,
    Evidence,
    ImageAnalysis,
    Investigation,
    InvestigationJob,
    JobEvent,
    Report,
    Review,
    Source,
    Upload,
)
from app.schemas.common import InvestigationStatus


class AdminMetricsData(TypedDict):
    total_investigations: int
    status_counts: dict[str, int]
    total_jobs: int
    active_jobs: int
    pending_artifact_purges: int
    failed_artifact_purges: int


class InvestigationRepository:
    """All tenant-scoped queries explicitly filter by owner_id."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def get_upload(self, upload_id: UUID, owner_id: str) -> Upload | None:
        stmt = select(Upload).where(Upload.id == upload_id, Upload.owner_id == owner_id)
        return self.db.scalar(stmt)

    def create_upload(
        self,
        *,
        owner_id: str,
        private_object_key: str,
        mime_type: str,
        sha256: str,
        byte_size: int,
        width: int,
        height: int,
    ) -> Upload:
        upload = Upload(
            owner_id=owner_id,
            private_object_key=private_object_key,
            mime_type=mime_type,
            sha256=sha256,
            byte_size=byte_size,
            width=width,
            height=height,
            status="ready",
        )
        self.db.add(upload)
        self.db.commit()
        self.db.refresh(upload)
        return upload

    def is_upload_referenced(self, upload_id: UUID) -> bool:
        stmt = select(Investigation.id).where(Investigation.upload_id == upload_id).limit(1)
        return self.db.scalar(stmt) is not None

    def delete_upload(self, upload: Upload) -> None:
        self.db.delete(upload)
        self.db.commit()

    def get_investigation(
        self, investigation_id: UUID, owner_id: str, *, include_details: bool = False
    ) -> Investigation | None:
        stmt = select(Investigation).where(
            Investigation.id == investigation_id,
            Investigation.owner_id == owner_id,
        )
        if include_details:
            stmt = stmt.options(
                selectinload(Investigation.claims).selectinload(Claim.verdict),
                selectinload(Investigation.job),
            )
        return self.db.scalar(stmt)

    def list_investigations(
        self,
        owner_id: str,
        *,
        limit: int = 20,
        cursor_created_at: datetime | None = None,
        cursor_id: UUID | None = None,
        status: str | None = None,
        input_type: str | None = None,
    ) -> list[Investigation]:
        stmt = select(Investigation).where(Investigation.owner_id == owner_id)
        if status:
            stmt = stmt.where(Investigation.status == status)
        if input_type:
            stmt = stmt.where(Investigation.input_type == input_type)
        if cursor_created_at is not None and cursor_id is not None:
            stmt = stmt.where(
                (Investigation.created_at < cursor_created_at)
                | (
                    (Investigation.created_at == cursor_created_at)
                    & (Investigation.id < cursor_id)
                )
            )
        stmt = (
            stmt.order_by(Investigation.created_at.desc(), Investigation.id.desc())
            .limit(limit + 1)
        )
        return list(self.db.scalars(stmt).all())

    def list_events(
        self, investigation_id: UUID, owner_id: str, after_sequence: int = 0
    ) -> list[JobEvent] | None:
        inv = self.get_investigation(investigation_id, owner_id)
        if inv is None:
            return None
        stmt = (
            select(JobEvent)
            .where(
                JobEvent.investigation_id == investigation_id,
                JobEvent.sequence > after_sequence,
            )
            .order_by(JobEvent.sequence.asc())
        )
        return list(self.db.scalars(stmt).all())

    def list_claims_with_verdicts(
        self, investigation_id: UUID, owner_id: str
    ) -> list[tuple[Claim, list[Evidence], list[Source]]] | None:
        inv = self.get_investigation(investigation_id, owner_id)
        if inv is None:
            return None
        claims = list(
            self.db.scalars(
                select(Claim)
                .where(Claim.investigation_id == investigation_id)
                .options(selectinload(Claim.verdict))
                .order_by(Claim.ordinal.asc())
            ).all()
        )
        if not claims:
            return []

        links = list(
            self.db.scalars(
                select(ClaimEvidence).where(ClaimEvidence.claim_id.in_([c.id for c in claims]))
            ).all()
        )
        ev_map: dict[UUID, Evidence] = {
            ev.id: ev
            for ev in self.db.scalars(
                select(Evidence)
                .where(Evidence.investigation_id == investigation_id)
                .options(selectinload(Evidence.source))
            ).all()
        }
        result: list[tuple[Claim, list[Evidence], list[Source]]] = []
        for claim in claims:
            claim_ev_ids = [lnk.evidence_id for lnk in links if lnk.claim_id == claim.id]
            evs = [ev_map[eid] for eid in claim_ev_ids if eid in ev_map]
            srcs = [ev.source for ev in evs]
            result.append((claim, evs, srcs))
        return result

    def list_evidence(
        self,
        investigation_id: UUID,
        owner_id: str,
        *,
        claim_id: UUID | None = None,
        stance: str | None = None,
    ) -> list[Evidence] | None:
        inv = self.get_investigation(investigation_id, owner_id)
        if inv is None:
            return None
        stmt = (
            select(Evidence)
            .where(Evidence.investigation_id == investigation_id)
            .options(selectinload(Evidence.source))
        )
        if claim_id is not None or stance is not None:
            stmt = stmt.join(ClaimEvidence, ClaimEvidence.evidence_id == Evidence.id)
            if claim_id is not None:
                stmt = stmt.where(ClaimEvidence.claim_id == claim_id)
            if stance is not None:
                stmt = stmt.where(ClaimEvidence.stance == stance)
        stmt = stmt.order_by(Evidence.retrieval_score.desc(), Evidence.created_at.asc())
        return list(self.db.scalars(stmt).all())

    def list_sources(self, investigation_id: UUID, owner_id: str) -> list[Source] | None:
        inv = self.get_investigation(investigation_id, owner_id)
        if inv is None:
            return None
        stmt = (
            select(Source)
            .where(Source.investigation_id == investigation_id)
            .order_by(Source.published_at.asc().nulls_last(), Source.retrieved_at.asc())
        )
        return list(self.db.scalars(stmt).all())

    def get_latest_image_analysis(
        self, investigation_id: UUID, owner_id: str
    ) -> tuple[Investigation, ImageAnalysis | None] | None:
        inv = self.get_investigation(investigation_id, owner_id)
        if inv is None:
            return None
        stmt = (
            select(ImageAnalysis)
            .where(ImageAnalysis.investigation_id == investigation_id)
            .order_by(ImageAnalysis.created_at.desc())
            .limit(1)
        )
        return inv, self.db.scalar(stmt)

    def get_pending_review(self, investigation_id: UUID, owner_id: str) -> Review | None:
        stmt = (
            select(Review)
            .where(
                Review.investigation_id == investigation_id,
                Review.owner_id == owner_id,
                Review.status == "pending",
            )
            .order_by(Review.created_at.desc())
            .limit(1)
        )
        return self.db.scalar(stmt)

    def get_latest_report(self, investigation_id: UUID, owner_id: str) -> Report | None:
        inv = self.get_investigation(investigation_id, owner_id)
        if inv is None:
            return None
        stmt = (
            select(Report)
            .where(Report.investigation_id == investigation_id)
            .order_by(Report.version.desc())
            .limit(1)
        )
        return self.db.scalar(stmt)

    def delete_investigation(self, inv: Investigation) -> None:
        self.db.delete(inv)
        self.db.commit()

    def get_admin_aggregate_metrics(self) -> AdminMetricsData:
        """Aggregate counts only — never exposes private user content."""
        total_investigations = self.db.scalar(select(func.count(Investigation.id))) or 0
        status_rows = self.db.execute(
            select(Investigation.status, func.count(Investigation.id)).group_by(
                Investigation.status
            )
        ).all()
        status_counts = {str(row[0]): int(row[1]) for row in status_rows}
        total_jobs = self.db.scalar(select(func.count(InvestigationJob.id))) or 0
        active_jobs = (
            self.db.scalar(
                select(func.count(InvestigationJob.id)).where(
                    InvestigationJob.status.in_(
                        [InvestigationStatus.QUEUED.value, InvestigationStatus.RUNNING.value]
                    )
                )
            )
            or 0
        )
        pending_purges = (
            self.db.scalar(
                select(func.count(ArtifactPurgeTask.id)).where(
                    ArtifactPurgeTask.status == "pending"
                )
            )
            or 0
        )
        failed_purges = (
            self.db.scalar(
                select(func.count(ArtifactPurgeTask.id)).where(
                    ArtifactPurgeTask.status == "failed"
                )
            )
            or 0
        )
        return {
            "total_investigations": int(total_investigations),
            "status_counts": status_counts,
            "total_jobs": int(total_jobs),
            "active_jobs": int(active_jobs),
            "pending_artifact_purges": int(pending_purges),
            "failed_artifact_purges": int(failed_purges),
        }
