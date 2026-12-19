"""Typed LangGraph shared state and out-of-band runtime context (PRD §9.1)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, TypedDict

from sqlalchemy.orm import Session, sessionmaker

from app.ai.mcp_client import ScopedMcpToolkit
from app.config import Settings


class InvestigationState(TypedDict, total=False):
    # Identifiers
    investigation_id: str
    thread_id: str
    actor_id: str
    mode: str
    input_type: str
    input_ref: str

    # Input
    normalized_text: str
    safe_source_ref: str | None
    image_id: str | None
    locale: str
    user_clarification: str

    # Plan
    requested_routes: list[str]
    per_claim_queries: dict[str, list[str]]
    context_requirements: list[str]

    # Claims
    claims: list[dict[str, Any]]
    claims_truncated: bool

    # Evidence
    evidence_records: list[dict[str, Any]]
    source_groups: list[str]
    search_warnings: list[str]
    search_completed: bool

    # Analysis
    nli_results: dict[str, list[dict[str, Any]]]
    claim_analyses: dict[str, dict[str, Any]]
    image_assessment: dict[str, Any] | None

    # Verification
    verdicts: dict[str, dict[str, Any]]
    missing_requirements: list[str]
    needs_more_research: bool
    needs_human_review: bool
    review_reason: str | None
    review_origin: str | None
    review_completed: bool
    next_route: str

    # Budget
    research_pass: int
    max_additional_research: int
    tool_calls: int
    deadline_iso: str

    # Progress
    stage: str
    errors: list[str]
    warnings: list[str]
    terminal_disposition: str
    report_id: str | None


@dataclass
class GraphRuntimeContext:
    """Out-of-band non-serializable dependencies injected at graph execution time."""

    settings: Settings
    session_factory: sessionmaker[Session]
    toolkit: ScopedMcpToolkit
    cancel_check: Callable[[], bool] | None = None
