"""Shared enums and domain schemas matching PRD §§ 4, 5.1, 6, 7.2."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class InputType(StrEnum):
    TEXT = "text"
    URL = "url"
    IMAGE = "image"


class InvestigationStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    PARTIAL = "partial"
    NEEDS_REVIEW = "needs_review"
    FAILED = "failed"
    CANCELED = "canceled"


class JobStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELED = "canceled"
    NEEDS_REVIEW = "needs_review"


class VerdictLabel(StrEnum):
    SUPPORTED = "supported"
    CONTRADICTED = "contradicted"
    PARTIALLY_SUPPORTED = "partially_supported"
    MISLEADING_CONTEXT = "misleading_context"
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"


class EvidenceStance(StrEnum):
    SUPPORTS = "supports"
    CONTRADICTS = "contradicts"
    NEUTRAL = "neutral"
    CONTEXT = "context"


class UploadStatus(StrEnum):
    READY = "ready"
    DELETED = "deleted"


class UserRole(StrEnum):
    USER = "user"
    ADMIN = "admin"


class ReviewStatus(StrEnum):
    PENDING = "pending"
    RESOLVED = "resolved"


class ToolStatus(StrEnum):
    OK = "ok"
    PARTIAL = "partial"
    UNAVAILABLE = "unavailable"
    ERROR = "error"


class ErrorDetail(BaseModel):
    code: str
    message: str
    trace_id: str


class ToolError(BaseModel):
    code: str
    message: str
    retryable: bool = False


class ToolResult(BaseModel):
    """Common MCP tool response contract (PRD §7.2)."""

    status: ToolStatus
    data: dict[str, Any] = Field(default_factory=dict)
    sources: list[dict[str, Any]] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    error: ToolError | None = None
    trace_id: str
    duration_ms: int = 0


class ClaimSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    investigation_id: UUID
    ordinal: int
    original_span: str
    normalized_claim: str
    temporal_context: str | None = None
    geographic_context: str | None = None
    checkable: bool = True
    uncertainty: str | None = None


class SourceRecord(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    investigation_id: UUID
    title: str
    canonical_url: str | None = None
    publisher: str | None = None
    author: str | None = None
    published_at: datetime | None = None
    retrieved_at: datetime
    origin_group: str
    content_hash: str
    fetch_status: str
    attribution: str | None = None


class EvidenceRecord(BaseModel):
    evidence_id: UUID
    investigation_id: UUID
    source_id: UUID
    title: str
    canonical_url: str | None = None
    source_kind: str = "web"
    published_at: datetime | None = None
    retrieved_at: datetime
    content_hash: str
    passage: str
    locator: str
    retrieval_score: float
    quality_flags: dict[str, Any] = Field(default_factory=dict)
    origin_group: str
    fetch_status: str


class EvidenceRelationship(BaseModel):
    claim_id: UUID
    evidence_id: UUID
    stance: EvidenceStance
    nli_model_revision: str | None = None
    nli_probabilities: dict[str, float] | None = None
    relevance: float | None = None
    analyst_note: str | None = None


class ImageAssessment(BaseModel):
    id: UUID
    investigation_id: UUID
    upload_id: UUID
    metadata_summary: dict[str, Any] = Field(default_factory=dict)
    ocr_text: str | None = None
    hash_matches: list[dict[str, Any]] = Field(default_factory=list)
    classifier_status: str = "not_evaluated"
    signals: dict[str, Any] = Field(default_factory=dict)
    limitations: list[str] = Field(default_factory=list)
    created_at: datetime


class ClaimVerdict(BaseModel):
    claim_id: UUID
    label: VerdictLabel
    rationale: str
    supporting_evidence_ids: list[str] = Field(default_factory=list)
    contradictory_evidence_ids: list[str] = Field(default_factory=list)
    context_evidence_ids: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    verification_status: str


class VerificationResult(BaseModel):
    claim_id: UUID
    verdict: ClaimVerdict
    needs_more_research: bool = False
    needs_human_review: bool = False
    review_reason: str | None = None
