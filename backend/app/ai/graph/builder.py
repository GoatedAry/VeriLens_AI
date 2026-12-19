"""LangGraph StateGraph builder compiled with persistent PostgreSQL checkpointer."""

from __future__ import annotations

from functools import partial
from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph

from app.ai.graph.nodes.analysis import analysis_node
from app.ai.graph.nodes.claim_extraction import claim_extraction_node
from app.ai.graph.nodes.human_review import human_review_node
from app.ai.graph.nodes.planner import planner_node
from app.ai.graph.nodes.report import report_node
from app.ai.graph.nodes.research import research_node
from app.ai.graph.nodes.verifier import verifier_node
from app.ai.graph.routing import (
    route_after_claim_extraction,
    route_after_human_review,
    route_after_planner,
    route_after_verifier,
)
from app.ai.graph.state import GraphRuntimeContext, InvestigationState


def build_investigation_graph(
    *,
    ctx: GraphRuntimeContext,
    checkpointer: BaseCheckpointSaver[Any],
) -> Any:
    """Construct and compile the 6-node + human-review LangGraph StateGraph."""
    builder = StateGraph(InvestigationState)

    builder.add_node("planner", partial(planner_node, ctx=ctx))
    builder.add_node("claim_extraction", partial(claim_extraction_node, ctx=ctx))
    builder.add_node("human_review", partial(human_review_node, ctx=ctx))
    builder.add_node("research", partial(research_node, ctx=ctx))
    builder.add_node("analysis", partial(analysis_node, ctx=ctx))
    builder.add_node("verifier", partial(verifier_node, ctx=ctx))
    builder.add_node("report", partial(report_node, ctx=ctx))

    builder.add_edge(START, "planner")
    builder.add_conditional_edges(
        "planner",
        route_after_planner,
        {"claim_extraction": "claim_extraction", "report": "report"},
    )
    builder.add_conditional_edges(
        "claim_extraction",
        route_after_claim_extraction,
        {
            "human_review": "human_review",
            "research": "research",
            "report": "report",
        },
    )
    builder.add_conditional_edges(
        "human_review",
        route_after_human_review,
        {"claim_extraction": "claim_extraction", "report": "report"},
    )
    builder.add_edge("research", "analysis")
    builder.add_edge("analysis", "verifier")
    builder.add_conditional_edges(
        "verifier",
        route_after_verifier,
        {"research": "research", "human_review": "human_review", "report": "report"},
    )
    builder.add_edge("report", END)

    return builder.compile(checkpointer=checkpointer)
