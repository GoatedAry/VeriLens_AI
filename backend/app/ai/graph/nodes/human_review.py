"""Human Review node using LangGraph persistent interrupt/resume."""

from __future__ import annotations

from typing import Any

from langgraph.types import interrupt

from app.ai.graph.state import GraphRuntimeContext, InvestigationState


async def human_review_node(
    state: InvestigationState, *, ctx: GraphRuntimeContext
) -> dict[str, Any]:
    """Pause execution via LangGraph interrupt until authorized user review resumes it."""
    reason = state.get("review_reason") or "Clarification or review requested."
    origin = state.get("review_origin") or "claim_extraction"

    # Interrupt persists checkpoint and pauses graph execution cleanly (no active worker lease)
    resume_payload = interrupt(
        {
            "investigation_id": state["investigation_id"],
            "reason": reason,
            "origin": origin,
        }
    )

    clarification = ""
    if isinstance(resume_payload, dict):
        clarification = str(resume_payload.get("clarification") or "").strip()
    elif isinstance(resume_payload, str):
        clarification = resume_payload.strip()

    updated_text = state.get("normalized_text", "")
    if origin == "claim_extraction" and clarification:
        updated_text = f"{updated_text}\nClarification: {clarification}".strip()

    next_route = "report" if origin == "verifier" else "claim_extraction"
    return {
        "stage": "human_review",
        "normalized_text": updated_text,
        "user_clarification": clarification,
        "needs_human_review": False,
        "review_completed": True,
        "next_route": next_route,
    }
