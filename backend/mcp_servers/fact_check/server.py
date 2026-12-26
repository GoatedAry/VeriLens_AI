"""Fact-Check MCP Server — read-only fact-check search and scoped record lookup."""

from __future__ import annotations

import hashlib
import time
from typing import Any
from uuid import UUID

import httpx
from mcp.server.fastmcp import FastMCP
from sqlalchemy import select

from app.config import Settings, get_settings
from app.db import get_session_factory
from app.models.entities import FactCheckRecord
from mcp_servers.common.auth import McpScope, ScopeAuthorizationError, get_verified_scope
from mcp_servers.common.contracts import error_result, ok_result, unavailable_result
from mcp_servers.common.fixtures import FIXTURE_FACT_CHECKS
from mcp_servers.common.runner import (
    build_http_app,
    build_transport_security_settings,
    run_mcp_cli,
)

SERVER_NAME = "fact_check"
mcp = FastMCP(
    name=SERVER_NAME,
    stateless_http=True,
    json_response=True,
    transport_security=build_transport_security_settings("mcp-factcheck:8102"),
)


def _save_scoped_record(
    scope: McpScope, record_id: str, payload: dict[str, Any], settings: Settings
) -> None:
    """Persist scoped fact-check record in PostgreSQL so it survives restarts."""
    try:
        inv_uuid = UUID(scope.investigation_id)
    except ValueError:
        return
    factory = get_session_factory(settings)
    with factory() as db:
        existing = db.scalar(
            select(FactCheckRecord).where(
                FactCheckRecord.owner_id == scope.actor_id,
                FactCheckRecord.investigation_id == inv_uuid,
                FactCheckRecord.record_id == record_id,
            )
        )
        if existing is None:
            db.add(
                FactCheckRecord(
                    owner_id=scope.actor_id,
                    investigation_id=inv_uuid,
                    record_id=record_id,
                    payload_json=payload,
                )
            )
        else:
            existing.payload_json = payload
        db.commit()


def _get_scoped_record(
    scope: McpScope, record_id: str, settings: Settings
) -> dict[str, Any] | None:
    """Load scoped fact-check record from PostgreSQL."""
    try:
        inv_uuid = UUID(scope.investigation_id)
    except ValueError:
        return None
    factory = get_session_factory(settings)
    with factory() as db:
        row = db.scalar(
            select(FactCheckRecord).where(
                FactCheckRecord.owner_id == scope.actor_id,
                FactCheckRecord.investigation_id == inv_uuid,
                FactCheckRecord.record_id == record_id,
            )
        )
        return dict(row.payload_json) if row is not None else None


def _token_overlap_score(query: str, text: str) -> float:
    q_tokens = {t.lower().strip(".,?!\"'") for t in query.split() if len(t) > 2}
    t_tokens = {t.lower().strip(".,?!\"'") for t in text.split() if len(t) > 2}
    if not q_tokens or not t_tokens:
        return 0.0
    return round(len(q_tokens & t_tokens) / max(len(q_tokens), 1), 3)


@mcp.tool()
async def search_fact_checks(
    claim: str,
    language: str = "en",
    limit: int = 5,
) -> dict[str, Any]:
    """Search configured fact-check database or demo fixtures for claim reviews."""
    started = time.perf_counter()
    settings = get_settings()
    try:
        scope = get_verified_scope(
            expected_server=SERVER_NAME, tool_name="search_fact_checks", settings=settings
        )
    except ScopeAuthorizationError as exc:
        return error_result(code="forbidden_scope", message=str(exc), started_at=started)

    clean_claim = claim.strip()
    if not clean_claim or len(clean_claim) > 500:
        return error_result(
            code="invalid_claim",
            message="claim must be between 1 and 500 characters.",
            trace_id=scope.trace_id,
            started_at=started,
        )
    if not (1 <= limit <= 10):
        return error_result(
            code="invalid_limit",
            message="limit must be between 1 and 10.",
            trace_id=scope.trace_id,
            started_at=started,
        )

    if scope.mode == "demo":
        matches: list[dict[str, Any]] = []
        for item in FIXTURE_FACT_CHECKS:
            score = _token_overlap_score(clean_claim, item["claim_text"])
            if score > 0:
                rec = {**item, "match_score": score}
                _save_scoped_record(scope, str(item["record_id"]), rec, settings)
                matches.append(rec)
        matches.sort(key=lambda r: float(r["match_score"]), reverse=True)
        selected = matches[:limit]
        return ok_result(
            data={"records": selected, "provider": "demo_fixture"},
            sources=selected,
            warnings=[
                "DEMO — fixture fact-check results; third-party ratings require context checks."
            ],
            trace_id=scope.trace_id,
            started_at=started,
        )

    if not settings.fact_check_api_key:
        return unavailable_result(
            code="missing_fact_check_api_key",
            message="Google Fact Check Tools API requires FACT_CHECK_API_KEY configuration.",
            trace_id=scope.trace_id,
            started_at=started,
        )

    try:
        async with httpx.AsyncClient(timeout=settings.http_fetch_timeout_seconds) as client:
            resp = await client.get(
                "https://factchecktools.googleapis.com/v1alpha1/claims:search",
                params={
                    "query": clean_claim,
                    "languageCode": language,
                    "pageSize": limit,
                    "key": settings.fact_check_api_key,
                },
            )
            resp.raise_for_status()
            payload = resp.json()
    except Exception as exc:
        return unavailable_result(
            code="fact_check_provider_error",
            message=f"Fact-check API request failed: {type(exc).__name__}",
            retryable=True,
            trace_id=scope.trace_id,
            started_at=started,
        )

    records: list[dict[str, Any]] = []
    for raw_claim in payload.get("claims", [])[:limit]:
        claim_text = str(raw_claim.get("text") or "")
        for rev in raw_claim.get("claimReview", []):
            review_url = str(rev.get("url") or "")
            rec_id = hashlib.sha256(f"{claim_text}:{review_url}".encode()).hexdigest()[:16]
            rec = {
                "record_id": rec_id,
                "claim_text": claim_text,
                "publisher": str((rev.get("publisher") or {}).get("name") or "Unknown"),
                "review_url": review_url,
                "rating": str(rev.get("textualRating") or "Unrated"),
                "published_at": rev.get("reviewDate"),
                "title": str(rev.get("title") or ""),
            }
            _save_scoped_record(scope, rec_id, rec, settings)
            records.append(rec)

    return ok_result(
        data={"records": records, "provider": "google_fact_check_tools"},
        sources=records,
        warnings=["Third-party ratings are leads and do not bypass evidence verification."],
        trace_id=scope.trace_id,
        started_at=started,
    )


@mcp.tool()
async def retrieve_fact_check(record_id: str) -> dict[str, Any]:
    """Retrieve a previously fetched fact-check record scoped to the current investigation."""
    started = time.perf_counter()
    settings = get_settings()
    try:
        scope = get_verified_scope(
            expected_server=SERVER_NAME, tool_name="retrieve_fact_check", settings=settings
        )
    except ScopeAuthorizationError as exc:
        return error_result(code="forbidden_scope", message=str(exc), started_at=started)

    rec = _get_scoped_record(scope, record_id, settings)
    if rec is None:
        return error_result(
            code="record_not_found",
            message="Fact-check record was not found in the current investigation scope.",
            trace_id=scope.trace_id,
            started_at=started,
        )
    return ok_result(
        data={"record": rec},
        sources=[rec],
        trace_id=scope.trace_id,
        started_at=started,
    )


@mcp.tool()
async def find_related_claims(claim: str, limit: int = 5) -> dict[str, Any]:
    """Return ranked related fact-check claims with match rationale."""
    res: dict[str, Any] = await search_fact_checks(claim=claim, limit=limit)
    if res["status"] != "ok":
        return res
    records = res["data"].get("records", [])
    ranked = [
        {
            **rec,
            "match_rationale": (
                f"Lexical overlap score {rec.get('match_score', 0.0)} with query claim."
            ),
        }
        for rec in records
    ]
    return ok_result(
        data={"related_claims": ranked},
        sources=ranked,
        warnings=res["warnings"],
        trace_id=res["trace_id"],
    )


def create_app() -> Any:
    return build_http_app(mcp, server_name=SERVER_NAME)


if __name__ == "__main__":
    run_mcp_cli(mcp, server_name=SERVER_NAME, default_port=8102)
