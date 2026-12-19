"""Claim Extraction node: extract atomic claims via LangChain and persist idempotently."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy import select

from app.ai.graph.state import GraphRuntimeContext, InvestigationState
from app.ai.llm import LlmOutputError, LlmUnavailableError
from app.models.entities import Claim, Investigation
from app.schemas.common import InputType
from app.services.claims import extract_claims
from app.services.jobs import append_event


async def claim_extraction_node(
    state: InvestigationState, *, ctx: GraphRuntimeContext
) -> dict[str, Any]:
    """Extract atomic factual claims and route to review, research, or image-only report."""
    inv_id = state["investigation_id"]
    normalized_text = str(state.get("normalized_text") or "").strip()
    clarification = str(state.get("user_clarification") or "").strip()
    warnings = list(state.get("warnings", []))
    errors = list(state.get("errors", []))

    with ctx.session_factory() as db:
        inv = db.get(Investigation, UUID(inv_id))
        if inv is not None:
            inv.stage = "claim_extraction"
            inv.version += 1
        append_event(
            db,
            investigation_id=UUID(inv_id),
            stage="claim_extraction",
            event_type="node_stage",
            safe_message="Extracting atomic factual claims and checking ambiguity.",
        )
        db.commit()

    # Image-only investigation with no OCR text or user context: do not fabricate claims
    if not normalized_text and state.get("input_type") == InputType.IMAGE.value:
        warnings.append(
            "No text was extracted from the image; returning image forensics assessment only."
        )
        return {
            "stage": "claim_extraction",
            "claims": [],
            "claims_truncated": False,
            "needs_human_review": False,
            "warnings": warnings,
            "next_route": "report",
        }

    if not normalized_text:
        return {
            "stage": "claim_extraction",
            "claims": [],
            "claims_truncated": False,
            "needs_human_review": False,
            "warnings": warnings,
            "next_route": "report",
        }

    try:
        extracted = await extract_claims(
            input_text=normalized_text,
            settings=ctx.settings,
            locale=state.get("locale", "en"),
            clarification=clarification,
        )
    except (LlmUnavailableError, LlmOutputError) as exc:
        errors.append(str(exc))
        return {
            "stage": "claim_extraction",
            "claims": [],
            "errors": errors,
            "warnings": warnings,
            "next_route": "report",
        }

    if extracted.truncated:
        warnings.append(
            f"Input exceeded maximum of {ctx.settings.max_claims} claims; truncated to top claims."
        )

    persisted_claims: list[dict[str, Any]] = []
    with ctx.session_factory() as db:
        existing_claims = list(
            db.scalars(
                select(Claim)
                .where(Claim.investigation_id == UUID(inv_id))
                .order_by(Claim.ordinal.asc())
            ).all()
        )
        if existing_claims and not clarification:
            for c in existing_claims:
                persisted_claims.append(
                    {
                        "id": str(c.id),
                        "ordinal": c.ordinal,
                        "original_span": c.original_span,
                        "normalized_claim": c.normalized_claim,
                        "temporal_context": c.temporal_context,
                        "geographic_context": c.geographic_context,
                        "checkable": c.checkable,
                        "uncertainty": c.uncertainty,
                    }
                )
        else:
            # Replace pre-clarification claims on resumed clarification pass
            for old in existing_claims:
                db.delete(old)
            db.flush()
            for idx, item in enumerate(extracted.claims, start=1):
                c = Claim(
                    investigation_id=UUID(inv_id),
                    ordinal=idx,
                    original_span=item.original_span,
                    normalized_claim=item.normalized_claim,
                    temporal_context=item.temporal_context,
                    geographic_context=item.geographic_context,
                    checkable=item.checkable,
                    uncertainty=item.uncertainty,
                )
                db.add(c)
                db.flush()
                persisted_claims.append(
                    {
                        "id": str(c.id),
                        "ordinal": c.ordinal,
                        "original_span": c.original_span,
                        "normalized_claim": c.normalized_claim,
                        "temporal_context": c.temporal_context,
                        "geographic_context": c.geographic_context,
                        "checkable": c.checkable,
                        "uncertainty": c.uncertainty,
                    }
                )
            db.commit()

    if extracted.needs_clarification and not state.get("review_completed"):
        return {
            "stage": "claim_extraction",
            "claims": persisted_claims,
            "claims_truncated": extracted.truncated,
            "needs_human_review": True,
            "review_reason": (
                extracted.clarification_reason
                or "Claim requires subject, date, or location clarification."
            ),
            "review_origin": "claim_extraction",
            "warnings": warnings,
            "next_route": "human_review",
        }

    return {
        "stage": "claim_extraction",
        "claims": persisted_claims,
        "claims_truncated": extracted.truncated,
        "needs_human_review": False,
        "review_reason": None,
        "warnings": warnings,
        "next_route": "research" if persisted_claims else "report",
    }
