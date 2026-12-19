"""Report node: persist verified verdicts and assemble immutable report via MCP."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from app.ai.graph.state import GraphRuntimeContext, InvestigationState
from app.models.entities import Investigation
from app.schemas.common import InvestigationStatus, ToolStatus
from app.services.jobs import append_event


async def report_node(
    state: InvestigationState, *, ctx: GraphRuntimeContext
) -> dict[str, Any]:
    """Persist verified claim evidence/verdicts and generate report via Investigation MCP."""
    inv_id = state["investigation_id"]
    verdicts = state.get("verdicts", {})
    warnings = list(state.get("warnings", []))
    errors = list(state.get("errors", []))

    with ctx.session_factory() as db:
        inv = db.get(Investigation, UUID(inv_id))
        if inv is not None:
            inv.stage = "report"
            inv.version += 1
        append_event(
            db,
            investigation_id=UUID(inv_id),
            stage="report",
            event_type="node_stage",
            safe_message="Persisting verified verdicts and generating structured report.",
        )
        db.commit()

    for claim_id, v_data in verdicts.items():
        links = list(v_data.get("evidence_links", []))
        save_res = await ctx.toolkit.call_tool(
            "investigations",
            "save_verified_evidence",
            {
                "investigation_id": inv_id,
                "claim_id": claim_id,
                "evidence_links": links,
                "verdict": {
                    "label": v_data["label"],
                    "rationale": v_data["rationale"],
                    "supporting_evidence_ids": v_data.get("supporting_evidence_ids", []),
                    "contradictory_evidence_ids": v_data.get("contradictory_evidence_ids", []),
                    "context_evidence_ids": v_data.get("context_evidence_ids", []),
                    "limitations": v_data.get("limitations", []),
                    "verification_status": v_data.get("verification_status", "verified"),
                },
                "idempotency_key": f"save-{inv_id}-{claim_id}",
            },
        )
        if save_res.status != ToolStatus.OK and save_res.error:
            errors.append(f"Failed saving verdict for {claim_id}: {save_res.error.message}")

    rep_res = await ctx.toolkit.call_tool(
        "investigations",
        "generate_report",
        {
            "investigation_id": inv_id,
            "verdict_revision": 1,
            "idempotency_key": f"report-{inv_id}",
        },
    )
    report_id: str | None = None
    if rep_res.status == ToolStatus.OK:
        report_id = str(rep_res.data.get("report_id") or "")
    elif rep_res.error:
        errors.append(f"Report generation failed: {rep_res.error.message}")

    has_claims = bool(state.get("claims"))
    has_image = state.get("image_assessment") is not None
    if errors and not (has_claims or has_image):
        terminal = InvestigationStatus.FAILED.value
    elif errors or state.get("search_warnings") or (has_image and not has_claims):
        terminal = InvestigationStatus.PARTIAL.value
    else:
        terminal = InvestigationStatus.COMPLETED.value

    return {
        "stage": "report",
        "report_id": report_id,
        "terminal_disposition": terminal,
        "warnings": warnings,
        "errors": errors,
    }
