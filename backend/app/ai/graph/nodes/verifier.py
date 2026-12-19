"""Verifier node: deterministic citation checks, corroboration policy, and bounded routing."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from app.ai.graph.state import GraphRuntimeContext, InvestigationState
from app.models.entities import Investigation
from app.schemas.common import VerdictLabel
from app.services.jobs import append_event


async def verifier_node(
    state: InvestigationState, *, ctx: GraphRuntimeContext
) -> dict[str, Any]:
    """Deterministically verify citations, enforce abstention, and bound retries."""
    inv_id = state["investigation_id"]
    claims = list(state.get("claims", []))
    evidence_records = list(state.get("evidence_records", []))
    nli_results = state.get("nli_results", {})
    claim_analyses = state.get("claim_analyses", {})
    research_pass = int(state.get("research_pass") or 1)
    max_additional = int(
        state.get("max_additional_research") or ctx.settings.max_additional_research
    )

    with ctx.session_factory() as db:
        inv = db.get(Investigation, UUID(inv_id))
        if inv is not None:
            inv.stage = "verifier"
            inv.version += 1
        append_event(
            db,
            investigation_id=UUID(inv_id),
            stage="verifier",
            event_type="node_stage",
            safe_message="Verifying citation provenance, NLI agreement, and abstention rules.",
        )
        db.commit()

    ev_by_id = {str(ev["evidence_id"]): ev for ev in evidence_records}
    verdicts: dict[str, dict[str, Any]] = {}
    has_unresolved_claim = False
    disputed_claims: list[str] = []

    for c in claims:
        cid = c["id"]
        analysis = claim_analyses.get(cid, {})
        nli_map = {
            row["evidence_id"]: row for row in nli_results.get(cid, [])
        }
        assessments = list(analysis.get("assessments", []))

        # Strip any non-owned / fabricated evidence_id deterministically
        valid_assessments = [a for a in assessments if str(a.get("evidence_id")) in ev_by_id]
        supporting_ids: list[str] = []
        contradictory_ids: list[str] = []
        context_ids: list[str] = []
        links: list[dict[str, Any]] = []

        for a in valid_assessments:
            ev_id = str(a["evidence_id"])
            stance = str(a.get("stance") or "neutral")
            nli_info = nli_map.get(ev_id, {})
            nli_label = str(nli_info.get("label") or "neutral")
            rel = float(a.get("relevance") or 0.0)

            # Enforce NLI consistency: a passage classified as contradiction cannot be supporting
            if stance == "supports" and nli_label == "contradiction":
                stance = "contradicts"
            if stance == "supports" and rel >= 0.20:
                supporting_ids.append(ev_id)
            elif stance == "contradicts" and rel >= 0.20:
                contradictory_ids.append(ev_id)
            else:
                context_ids.append(ev_id)

            links.append(
                {
                    "evidence_id": ev_id,
                    "stance": stance,
                    "nli_model_revision": nli_info.get("model_revision"),
                    "nli_probabilities": nli_info.get("probabilities"),
                    "relevance": rel,
                    "analyst_note": a.get("note"),
                }
            )

        sup_groups = {
            str(ev_by_id[eid].get("origin_group") or "unknown") for eid in supporting_ids
        }
        con_groups = {
            str(ev_by_id[eid].get("origin_group") or "unknown") for eid in contradictory_ids
        }
        limitations: list[str] = list(analysis.get("limitations", []))
        context_conflicts = list(analysis.get("context_conflicts", []))

        if not c.get("checkable", True):
            label = VerdictLabel.INSUFFICIENT_EVIDENCE.value
            v_status = "verified_abstention"
            rationale = "Opinion or non-verifiable statement cannot be established factually."
        elif context_conflicts and (context_ids or contradictory_ids):
            label = VerdictLabel.MISLEADING_CONTEXT.value
            v_status = "verified"
            rationale = str(
                analysis.get("rationale")
                or "Retrieved sources indicate facts/media presented in misleading context."
            )
        elif supporting_ids and contradictory_ids:
            label = VerdictLabel.PARTIALLY_SUPPORTED.value
            v_status = "verified_disputed"
            disputed_claims.append(cid)
            rationale = str(
                analysis.get("rationale")
                or "Retrieved evidence contains both supporting and contradicting records."
            )
            if len(sup_groups) == 1 and len(con_groups) == 1:
                limitations.append("Conflicting single-origin sources retrieved.")
        elif contradictory_ids:
            label = VerdictLabel.CONTRADICTED.value
            v_status = "verified"
            rationale = str(
                analysis.get("rationale") or "Directly relevant evidence contradicts the claim."
            )
            if len(con_groups) == 1:
                limitations.append("Contradiction rests on a single origin group.")
        elif supporting_ids:
            label = VerdictLabel.SUPPORTED.value
            v_status = "verified"
            rationale = str(
                analysis.get("rationale") or "Retrieved evidence supports the claim."
            )
            if len(sup_groups) == 1:
                limitations.append(
                    "Supported by a single origin group; independent multi-source "
                    "corroboration was not retrieved."
                )
        else:
            label = VerdictLabel.INSUFFICIENT_EVIDENCE.value
            v_status = "verified_abstention"
            rationale = (
                "Insufficient relevant, verified evidence was retrieved to support or "
                "refute the claim."
            )
            if not limitations:
                limitations.append("No corroborating or refuting primary record verified.")
            has_unresolved_claim = True

        if state.get("mode") == "demo":
            limitations.append("DEMO — fixture data mode active.")

        verdicts[cid] = {
            "claim_id": cid,
            "label": label,
            "rationale": rationale,
            "supporting_evidence_ids": supporting_ids,
            "contradictory_evidence_ids": contradictory_ids,
            "context_evidence_ids": context_ids,
            "limitations": list(dict.fromkeys(limitations)),
            "verification_status": v_status,
            "evidence_links": links,
        }

    # Check bounded research retry eligibility (max_additional_research passes beyond initial pass)
    additional_passes_used = max(0, research_pass - 1)
    deadline_ok = True
    if state.get("deadline_iso"):
        try:
            deadline_ok = datetime.now(UTC) < datetime.fromisoformat(state["deadline_iso"])
        except ValueError:
            deadline_ok = True

    budget_ok = ctx.toolkit.ctx.tool_calls_used < (ctx.settings.max_tool_calls - 5)
    needs_more = bool(
        has_unresolved_claim
        and additional_passes_used < max_additional
        and deadline_ok
        and budget_ok
    )

    if needs_more:
        next_route = "research"
    elif disputed_claims and not state.get("review_completed") and state.get("mode") == "live":
        next_route = "human_review"
    else:
        next_route = "report"

    return {
        "stage": "verifier",
        "verdicts": verdicts,
        "needs_more_research": needs_more,
        "needs_human_review": next_route == "human_review",
        "review_origin": "verifier" if next_route == "human_review" else state.get("review_origin"),
        "review_reason": (
            "Disputed supporting and contradicting evidence requires human review."
            if next_route == "human_review"
            else None
        ),
        "next_route": next_route,
    }
