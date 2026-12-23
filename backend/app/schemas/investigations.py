"""API request and response schemas for investigations, uploads, auth, and reports."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from urllib.parse import urlparse
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas.common import (
    ClaimSchema,
    ClaimVerdict,
    EvidenceRecord,
    ImageAssessment,
    InputType,
    InvestigationStatus,
    UserRole,
)


class InvestigationOptions(BaseModel):
    include_image_analysis: bool = False


class CreateInvestigationRequest(BaseModel):
    input_type: InputType
    text: str | None = None
    url: str | None = None
    upload_id: UUID | None = None
    options: InvestigationOptions = Field(default_factory=InvestigationOptions)
    idempotency_key: str | None = Field(default=None, max_length=128)

    @model_validator(mode="after")
    def validate_exclusive_inputs(self) -> CreateInvestigationRequest:
        """Validate input_type and enforce PRD §4.1 input boundaries."""
        if self.input_type == InputType.TEXT:
            if self.url is not None or self.upload_id is not None:
                raise ValueError("url and upload_id must be omitted when input_type is 'text'.")
            if self.text is None:
                raise ValueError("text is required when input_type is 'text'.")
            trimmed = self.text.strip()
            if not (1 <= len(trimmed) <= 12_000):
                raise ValueError("text must be between 1 and 12,000 characters after trimming.")
            self.text = trimmed
        elif self.input_type == InputType.URL:
            if self.text is not None or self.upload_id is not None:
                raise ValueError("text and upload_id must be omitted when input_type is 'url'.")
            if self.url is None:
                raise ValueError("url is required when input_type is 'url'.")
            trimmed_url = self.url.strip()
            if not (1 <= len(trimmed_url) <= 2048):
                raise ValueError("url must be between 1 and 2,048 characters.")
            parsed = urlparse(trimmed_url)
            if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
                raise ValueError("url must use http or https scheme with a valid host.")
            if parsed.username or parsed.password:
                raise ValueError("url must not contain embedded credentials.")
            self.url = trimmed_url
        elif self.input_type == InputType.IMAGE:
            if self.url is not None:
                raise ValueError("url must be omitted when input_type is 'image'.")
            if self.upload_id is None:
                raise ValueError("upload_id is required when input_type is 'image'.")
            if self.text is not None:
                trimmed = self.text.strip()
                if len(trimmed) > 12_000:
                    raise ValueError("contextual text must not exceed 12,000 characters.")
                self.text = trimmed or None
        return self


class CreateInvestigationResponse(BaseModel):
    investigation_id: UUID
    job_id: UUID
    status: InvestigationStatus
    stage: str
    mode: str
    status_url: str


class InvestigationSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    input_type: InputType
    status: InvestigationStatus
    stage: str
    mode: str
    error_code: str | None = None
    created_at: datetime
    updated_at: datetime
    input_preview: str = ""


class InvestigationListResponse(BaseModel):
    items: list[InvestigationSummary]
    next_cursor: str | None = None


class ReviewSummary(BaseModel):
    id: UUID
    reason: str
    status: str
    response: dict[str, Any] | None = None
    created_at: datetime
    resolved_at: datetime | None = None


class InvestigationDetail(BaseModel):
    id: UUID
    input_type: InputType
    input_text: str | None = None
    input_url: str | None = None
    upload_id: UUID | None = None
    status: InvestigationStatus
    stage: str
    mode: str
    error_code: str | None = None
    version: int
    created_at: datetime
    updated_at: datetime
    claims: list[ClaimSchema] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    pending_review: ReviewSummary | None = None


class JobEventResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    sequence: int
    stage: str
    event_type: str
    safe_message: str
    created_at: datetime


class JobEventsListResponse(BaseModel):
    investigation_id: UUID
    status: InvestigationStatus
    stage: str
    events: list[JobEventResponse]


class ClaimWithVerdictResponse(BaseModel):
    claim: ClaimSchema
    verdict: ClaimVerdict | None = None
    evidence: list[EvidenceRecord] = Field(default_factory=list)


class TimelineEntry(BaseModel):
    source_id: UUID
    title: str
    canonical_url: str | None = None
    publisher: str | None = None
    origin_group: str
    published_at: datetime | None = None
    retrieved_at: datetime
    fetch_status: str


class TimelineResponse(BaseModel):
    investigation_id: UUID
    dated_sources: list[TimelineEntry] = Field(default_factory=list)
    unknown_date_sources: list[TimelineEntry] = Field(default_factory=list)
    qualification: str = (
        "Earliest retrieved or published date shown reflects available sources only, "
        "not the guaranteed origin of a claim."
    )


class ReviewSubmitRequest(BaseModel):
    clarification: str = Field(..., min_length=1, max_length=2000)
    action: str = Field(default="provide_context", pattern="^(provide_context|approve_review)$")


class ReviewSubmitResponse(BaseModel):
    investigation_id: UUID
    review_id: UUID
    status: InvestigationStatus
    message: str


class UploadResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    mime_type: str
    sha256: str
    byte_size: int
    width: int
    height: int
    status: str
    created_at: datetime
    view_url: str | None = None


class ReportSchema(BaseModel):
    investigation_id: UUID
    version: int
    mode: str
    generated_at: datetime
    sha256: str
    input_type: InputType
    input_summary: str
    claims: list[ClaimWithVerdictResponse] = Field(default_factory=list)
    image_analysis: ImageAssessment | None = None
    methodology: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    demo_watermark: str | None = None


class MeResponse(BaseModel):
    user_id: str
    display_name: str
    role: UserRole
    mode: str
    capabilities: dict[str, Any]


class DemoLoginRequest(BaseModel):
    user_id: str = Field(default="demo-analyst-1", min_length=3, max_length=64)
    display_name: str = Field(default="Demo Analyst", min_length=1, max_length=100)


class DemoLoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"  # noqa: S105
    user: MeResponse


class AdminMetricsResponse(BaseModel):
    service_status: str
    db_ready: bool
    mode: str
    total_investigations: int
    status_counts: dict[str, int]
    total_jobs: int
    active_jobs: int
    pending_artifact_purges: int = 0
    failed_artifact_purges: int = 0
