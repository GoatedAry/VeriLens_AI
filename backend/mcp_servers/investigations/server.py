"""Investigation Management MCP Server — owner-scoped investigation, evidence, and report tools."""

from __future__ import annotations

import hashlib
import json
import time
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from mcp.server.fastmcp import FastMCP
from sqlalchemy import func, select
from sqlalchemy.orm import selectinload

from app.config import get_settings
from app.db import get_session_factory
from app.models.entities import (
    Claim,
    ClaimEvidence,
    Evidence,
    ImageAnalysis,
    Investigation,
    InvestigationJob,
    Report,
    Verdict,
)
from app.schemas.common import InputType, InvestigationStatus, VerdictLabel
from app.schemas.investigations import CreateInvestigationRequest
from app.services.jobs import JobService
from mcp_servers.common.auth import ScopeAuthorizationError, get_verified_scope
from mcp_servers.common.contracts import error_result, ok_result
from mcp_servers.common.runner import (
    build_http_app,
    build_transport_security_settings,
    run_mcp_cli,
)

SERVER_NAME = "investigations"
mcp = FastMCP(
    name=SERVER_NAME,
    stateless_http=True,
    json_response=True,
    transport_security=build_transport_security_settings("mcp-investigations:8105"),
)


@mcp.tool()
async def create_investigation(
    input_type: str,
    idempotency_key: str,
    text: str | None = None,
    url: str | None = None,
    upload_id: str | None = None,
) -> dict[str, Any]:
    """Idempotently retrieve or create an authorized investigation."""
    started = time.perf_counter()
    settings = get_settings()
    try:
        scope = get_verified_scope(
            expected_server=SERVER_NAME, tool_name="create_investigation", settings=settings
        )
    except ScopeAuthorizationError as exc:
        return error_result(code="forbidden_scope", message=str(exc), started_at=started)

    try:
        req = CreateInvestigationRequest(
            input_type=InputType(input_type),
            text=text,
            url=url,
            upload_id=UUID(upload_id) if upload_id else None,
            idempotency_key=idempotency_key,
        )
    except Exception as exc:
        return error_result(
            code="invalid_input",
            message=str(exc),
            trace_id=scope.trace_id,
            started_at=started,
        )

    factory = get_session_factory(settings)
    with factory() as db:
        svc = JobService(db, settings)
        inv, job = svc.create_investigation_with_job(owner_id=scope.actor_id, payload=req)
        return ok_result(
            data={
                "investigation_id": str(inv.id),
                "job_id": str(job.id),
                "status": inv.status,
            },
            trace_id=scope.trace_id,
            started_at=started,
        )


@mcp.tool()
async def retrieve_investigation(investigation_id: str) -> dict[str, Any]:
    """Retrieve an authorized investigation record matching the current scope."""
    started = time.perf_counter()
    settings = get_settings()
    try:
        scope = get_verified_scope(
            expected_server=SERVER_NAME,
            tool_name="retrieve_investigation",
            requested_investigation_id=investigation_id,
            settings=settings,
        )
    except ScopeAuthorizationError as exc:
        return error_result(code="forbidden_scope", message=str(exc), started_at=started)

    try:
        inv_uuid = UUID(investigation_id)
    except ValueError:
        return error_result(
            code="invalid_uuid",
            message="Invalid investigation_id UUID.",
            trace_id=scope.trace_id,
            started_at=started,
        )

    factory = get_session_factory(settings)
    with factory() as db:
        inv = db.scalar(
            select(Investigation)
            .where(Investigation.id == inv_uuid, Investigation.owner_id == scope.actor_id)
            .options(selectinload(Investigation.claims).selectinload(Claim.verdict))
        )
        if inv is None:
            return error_result(
                code="investigation_not_found",
                message="Investigation not found in caller scope.",
                trace_id=scope.trace_id,
                started_at=started,
            )
        job = db.scalar(
            select(InvestigationJob).where(InvestigationJob.investigation_id == inv_uuid)
        )
        if inv.status == InvestigationStatus.CANCELED.value or (
            job is not None and job.cancel_requested
        ):
            return error_result(
                code="investigation_canceled",
                message="Investigation canceled; refusing to generate report.",
                trace_id=scope.trace_id,
                started_at=started,
            )
        return ok_result(
            data={
                "investigation_id": str(inv.id),
                "input_type": inv.input_type,
                "input_text": inv.input_text,
                "input_url": inv.input_url,
                "upload_id": str(inv.upload_id) if inv.upload_id else None,
                "status": inv.status,
                "stage": inv.stage,
                "mode": inv.mode,
                "version": inv.version,
                "claims_count": len(inv.claims),
            },
            trace_id=scope.trace_id,
            started_at=started,
        )


@mcp.tool()
async def save_verified_evidence(
    investigation_id: str,
    claim_id: str,
    evidence_links: list[dict[str, Any]],
    verdict: dict[str, Any],
    idempotency_key: str,
) -> dict[str, Any]:
    """Persist verified claim-evidence links and verdict only from trusted running workflow."""
    started = time.perf_counter()
    settings = get_settings()
    try:
        scope = get_verified_scope(
            expected_server=SERVER_NAME,
            tool_name="save_verified_evidence",
            requested_investigation_id=investigation_id,
            settings=settings,
        )
    except ScopeAuthorizationError as exc:
        return error_result(code="forbidden_scope", message=str(exc), started_at=started)

    try:
        inv_uuid = UUID(investigation_id)
        claim_uuid = UUID(claim_id)
        label = VerdictLabel(str(verdict["label"]))
    except Exception as exc:
        return error_result(
            code="invalid_payload",
            message=f"Invalid verdict or UUID payload: {exc}",
            trace_id=scope.trace_id,
            started_at=started,
        )

    factory = get_session_factory(settings)
    with factory() as db:
        inv = db.scalar(
            select(Investigation).where(
                Investigation.id == inv_uuid,
                Investigation.owner_id == scope.actor_id,
            )
        )
        if inv is None:
            return error_result(
                code="investigation_not_found",
                message="Investigation not found in caller scope.",
                trace_id=scope.trace_id,
                started_at=started,
            )
        job = db.scalar(
            select(InvestigationJob).where(InvestigationJob.investigation_id == inv_uuid)
        )
        if inv.status == InvestigationStatus.CANCELED.value or (
            job is not None and job.cancel_requested
        ):
            return error_result(
                code="investigation_canceled",
                message="Investigation canceled; refusing to generate report.",
                trace_id=scope.trace_id,
                started_at=started,
            )
        if inv.status not in {InvestigationStatus.RUNNING.value, InvestigationStatus.PARTIAL.value}:
            return error_result(
                code="untrusted_lifecycle_state",
                message="Verified findings may only be saved during active workflow execution.",
                trace_id=scope.trace_id,
                started_at=started,
            )
        job = db.scalar(
            select(InvestigationJob).where(InvestigationJob.investigation_id == inv_uuid)
        )
        if job is not None and job.cancel_requested:
            return error_result(
                code="investigation_canceled",
                message="Investigation canceled; refusing to persist verified findings.",
                trace_id=scope.trace_id,
                started_at=started,
            )

        claim = db.scalar(
            select(Claim).where(Claim.id == claim_uuid, Claim.investigation_id == inv_uuid)
        )
        if claim is None:
            return error_result(
                code="claim_not_found",
                message="Claim does not belong to this investigation.",
                trace_id=scope.trace_id,
                started_at=started,
            )

        owned_ev_ids = {
            str(eid)
            for eid in db.scalars(
                select(Evidence.id).where(Evidence.investigation_id == inv_uuid)
            ).all()
        }

        saved_links: list[str] = []
        for link in evidence_links:
            ev_id_str = str(link.get("evidence_id", ""))
            if ev_id_str not in owned_ev_ids:
                return error_result(
                    code="invalid_evidence_reference",
                    message=f"Evidence {ev_id_str} does not belong to investigation.",
                    trace_id=scope.trace_id,
                    started_at=started,
                )
            ev_uuid = UUID(ev_id_str)
            existing = db.scalar(
                select(ClaimEvidence).where(
                    ClaimEvidence.claim_id == claim_uuid,
                    ClaimEvidence.evidence_id == ev_uuid,
                )
            )
            if existing is None:
                db.add(
                    ClaimEvidence(
                        claim_id=claim_uuid,
                        evidence_id=ev_uuid,
                        stance=str(link.get("stance", "neutral")),
                        nli_model_revision=link.get("nli_model_revision"),
                        nli_probabilities=link.get("nli_probabilities"),
                        relevance=link.get("relevance"),
                        analyst_note=link.get("analyst_note"),
                    )
                )
            else:
                existing.stance = str(link.get("stance", existing.stance))
                existing.nli_model_revision = link.get("nli_model_revision")
                existing.nli_probabilities = link.get("nli_probabilities")
                existing.relevance = link.get("relevance")
                existing.analyst_note = link.get("analyst_note")
            saved_links.append(ev_id_str)

        supporting_ids = [
            str(x) for x in verdict.get("supporting_evidence_ids", []) if str(x) in owned_ev_ids
        ]
        contradictory_ids = [
            str(x) for x in verdict.get("contradictory_evidence_ids", []) if str(x) in owned_ev_ids
        ]
        context_ids = [
            str(x) for x in verdict.get("context_evidence_ids", []) if str(x) in owned_ev_ids
        ]

        existing_verdict = db.scalar(select(Verdict).where(Verdict.claim_id == claim_uuid))
        if existing_verdict is None:
            v_obj = Verdict(
                claim_id=claim_uuid,
                label=label.value,
                rationale=str(verdict.get("rationale", "")),
                supporting_ids=supporting_ids,
                contradictory_ids=contradictory_ids,
                context_ids=context_ids,
                limitations=[str(x) for x in verdict.get("limitations", [])],
                verifier_status=str(verdict.get("verification_status", "verified")),
                revision=1,
            )
            db.add(v_obj)
            revision = 1
        else:
            existing_verdict.label = label.value
            existing_verdict.rationale = str(verdict.get("rationale", ""))
            existing_verdict.supporting_ids = supporting_ids
            existing_verdict.contradictory_ids = contradictory_ids
            existing_verdict.context_ids = context_ids
            existing_verdict.limitations = [str(x) for x in verdict.get("limitations", [])]
            existing_verdict.verifier_status = str(
                verdict.get("verification_status", "verified")
            )
            existing_verdict.revision += 1
            revision = existing_verdict.revision

        db.commit()
        return ok_result(
            data={
                "claim_id": str(claim_uuid),
                "saved_evidence_ids": saved_links,
                "verdict_revision": revision,
                "idempotency_key": idempotency_key,
            },
            trace_id=scope.trace_id,
            started_at=started,
        )


@mcp.tool()
async def generate_report(
    investigation_id: str,
    verdict_revision: int = 1,
    idempotency_key: str = "default",
) -> dict[str, Any]:
    """Assemble persisted verified records into an immutable SHA-256 hashed report."""
    started = time.perf_counter()
    settings = get_settings()
    try:
        scope = get_verified_scope(
            expected_server=SERVER_NAME,
            tool_name="generate_report",
            requested_investigation_id=investigation_id,
            settings=settings,
        )
    except ScopeAuthorizationError as exc:
        return error_result(code="forbidden_scope", message=str(exc), started_at=started)

    try:
        inv_uuid = UUID(investigation_id)
    except ValueError:
        return error_result(
            code="invalid_uuid",
            message="Invalid investigation_id UUID.",
            trace_id=scope.trace_id,
            started_at=started,
        )

    factory = get_session_factory(settings)
    with factory() as db:
        inv = db.scalar(
            select(Investigation)
            .where(Investigation.id == inv_uuid, Investigation.owner_id == scope.actor_id)
            .options(selectinload(Investigation.claims).selectinload(Claim.verdict))
        )
        if inv is None:
            return error_result(
                code="investigation_not_found",
                message="Investigation not found in caller scope.",
                trace_id=scope.trace_id,
                started_at=started,
            )
        job = db.scalar(
            select(InvestigationJob).where(InvestigationJob.investigation_id == inv_uuid)
        )
        if inv.status == InvestigationStatus.CANCELED.value or (
            job is not None and job.cancel_requested
        ):
            return error_result(
                code="investigation_canceled",
                message="Investigation canceled; refusing to generate report.",
                trace_id=scope.trace_id,
                started_at=started,
            )

        ev_map = {
            str(ev.id): ev
            for ev in db.scalars(
                select(Evidence)
                .where(Evidence.investigation_id == inv_uuid)
                .options(selectinload(Evidence.source))
            ).all()
        }
        claim_entries: list[dict[str, Any]] = []
        for claim in sorted(inv.claims, key=lambda c: c.ordinal):
            v = claim.verdict
            cited_ids: list[str] = []
            if v is not None:
                cited_ids = list(
                    dict.fromkeys([*v.supporting_ids, *v.contradictory_ids, *v.context_ids])
                )
            ev_list: list[dict[str, Any]] = []
            for eid in cited_ids:
                ev_obj = ev_map.get(eid)
                if ev_obj is None:
                    continue
                pub_dt = ev_obj.source.published_at
                ev_list.append(
                    {
                        "evidence_id": str(ev_obj.id),
                        "investigation_id": str(inv.id),
                        "source_id": str(ev_obj.source_id),
                        "title": ev_obj.source.title,
                        "canonical_url": ev_obj.source.canonical_url,
                        "source_kind": "web",
                        "published_at": pub_dt.isoformat() if pub_dt is not None else None,
                        "retrieved_at": ev_obj.source.retrieved_at.isoformat(),
                        "content_hash": ev_obj.content_hash,
                        "passage": ev_obj.passage,
                        "locator": ev_obj.locator,
                        "retrieval_score": ev_obj.retrieval_score,
                        "quality_flags": ev_obj.quality_signals,
                        "origin_group": ev_obj.source.origin_group,
                        "fetch_status": ev_obj.source.fetch_status,
                    }
                )
            claim_entries.append(
                {
                    "claim": {
                        "id": str(claim.id),
                        "investigation_id": str(inv.id),
                        "ordinal": claim.ordinal,
                        "original_span": claim.original_span,
                        "normalized_claim": claim.normalized_claim,
                        "temporal_context": claim.temporal_context,
                        "geographic_context": claim.geographic_context,
                        "checkable": claim.checkable,
                        "uncertainty": claim.uncertainty,
                    },
                    "verdict": (
                        {
                            "claim_id": str(claim.id),
                            "label": v.label,
                            "rationale": v.rationale,
                            "supporting_evidence_ids": list(v.supporting_ids),
                            "contradictory_evidence_ids": list(v.contradictory_ids),
                            "context_evidence_ids": list(v.context_ids),
                            "limitations": list(v.limitations),
                            "verification_status": v.verifier_status,
                        }
                        if v is not None
                        else None
                    ),
                    "evidence": ev_list,
                }
            )

        img_row = db.scalar(
            select(ImageAnalysis)
            .where(ImageAnalysis.investigation_id == inv_uuid)
            .order_by(ImageAnalysis.created_at.desc())
            .limit(1)
        )
        image_payload = (
            {
                "id": str(img_row.id),
                "investigation_id": str(inv.id),
                "upload_id": str(img_row.upload_id),
                "metadata_summary": img_row.metadata_summary,
                "ocr_text": img_row.ocr_text,
                "hash_matches": img_row.hash_matches,
                "classifier_status": img_row.classifier_status,
                "signals": img_row.signals,
                "limitations": img_row.limitations,
                "created_at": img_row.created_at.isoformat(),
            }
            if img_row is not None
            else None
        )

        next_version = (
            int(
                db.scalar(
                    select(func.coalesce(func.max(Report.version), 0)).where(
                        Report.investigation_id == inv_uuid
                    )
                )
                or 0
            )
            + 1
        )
        now = datetime.now(UTC)
        limitations = [
            "Findings reflect retrieved sources and model analysis at investigation time, "
            "not absolute truth."
        ]
        if inv.mode == "demo":
            limitations.insert(
                0,
                "DEMO — fixture data mode active; citations refer to controlled fixtures.",
            )

        structured = {
            "investigation_id": str(inv.id),
            "version": next_version,
            "mode": inv.mode,
            "generated_at": now.isoformat(),
            "sha256": "",
            "input_type": inv.input_type,
            "input_summary": (inv.input_text or inv.input_url or f"Upload {inv.upload_id}")[:300],
            "claims": claim_entries,
            "image_analysis": image_payload,
            "methodology": [
                "Atomic claim extraction via LangChain structured output.",
                "Scoped retrieval over ChromaDB & MCP tool servers.",
                "NLI premise-hypothesis evaluation and deterministic citation verification.",
            ],
            "limitations": limitations,
            "demo_watermark": "DEMO — fixture data" if inv.mode == "demo" else None,
        }
        canonical_bytes = json.dumps(structured, sort_keys=True).encode("utf-8")
        digest = hashlib.sha256(canonical_bytes).hexdigest()
        structured["sha256"] = digest

        rep = Report(
            investigation_id=inv_uuid,
            version=next_version,
            structured_json=structured,
            generated_at=now,
            sha256=digest,
        )
        db.add(rep)
        db.commit()
        db.refresh(rep)
        return ok_result(
            data={"report_id": str(rep.id), "version": rep.version, "sha256": rep.sha256},
            trace_id=scope.trace_id,
            started_at=started,
        )


def create_app() -> Any:
    return build_http_app(mcp, server_name=SERVER_NAME)


if __name__ == "__main__":
    run_mcp_cli(mcp, server_name=SERVER_NAME, default_port=8105)
