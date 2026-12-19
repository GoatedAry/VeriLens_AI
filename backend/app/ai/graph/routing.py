"""Conditional routing functions for the VeriLens LangGraph workflow."""

from __future__ import annotations

from app.ai.graph.state import InvestigationState


def route_after_planner(state: InvestigationState) -> str:
    return "report" if state.get("next_route") == "report" else "claim_extraction"


def route_after_claim_extraction(state: InvestigationState) -> str:
    nxt = state.get("next_route", "report")
    if nxt in {"human_review", "research", "report"}:
        return nxt
    return "report"


def route_after_human_review(state: InvestigationState) -> str:
    return "report" if state.get("next_route") == "report" else "claim_extraction"


def route_after_verifier(state: InvestigationState) -> str:
    nxt = state.get("next_route", "report")
    if nxt in {"research", "human_review", "report"}:
        return nxt
    return "report"
