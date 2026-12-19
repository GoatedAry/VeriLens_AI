"""Claim extraction and neutral research planning built on LangChain chains."""

from __future__ import annotations

import json
import re
from typing import Any

from langchain_core.runnables import RunnableLambda

from app.ai.llm import invoke_structured_chain
from app.ai.prompts.claim_extraction import (
    CLAIM_EXTRACTION_PROMPT,
    ClaimExtractionOutput,
    ExtractedClaimItem,
)
from app.ai.prompts.research_planning import (
    RESEARCH_PLANNING_PROMPT,
    ClaimQueryPlan,
    ResearchPlanOutput,
)
from app.config import Settings

OPINION_MARKERS = (
    "i think",
    "i believe",
    "in my opinion",
    "should ",
    "ought to",
    "probably",
    "might ",
    "best ",
    "worst ",
)

VAGUE_TIME_MARKERS = ("next month", "recently", "soon", "yesterday", "last week")


def _split_sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+|\n+", text.strip())
    return [p.strip() for p in parts if p.strip()]


def _demo_extract_claims(inputs: dict[str, Any]) -> ClaimExtractionOutput:
    """Deterministic LangChain Runnable fallback used only in explicit demo mode without LLM key."""
    raw_text = str(inputs.get("input_text") or "").strip()
    clarification = str(inputs.get("clarification") or "").strip()
    max_claims = int(inputs.get("max_claims") or 5)

    combined = f"{raw_text} {clarification}".strip() if clarification else raw_text
    sentences = _split_sentences(raw_text)
    if not sentences:
        return ClaimExtractionOutput(
            claims=[],
            needs_clarification=True,
            clarification_reason="No factual statement was found in the provided input.",
        )

    items: list[ExtractedClaimItem] = []
    for sent in sentences:
        lower = sent.lower()
        is_question = sent.endswith("?")
        is_opinion = any(marker in lower for marker in OPINION_MARKERS)
        checkable = not (is_question or is_opinion)

        uncertainty_notes: list[str] = []
        if any(marker in lower for marker in VAGUE_TIME_MARKERS) and not clarification:
            uncertainty_notes.append("Relative time expression lacks an explicit calendar date.")
        if re.search(r"\b(a city|the city|a council|they|it)\b", lower) and not clarification:
            uncertainty_notes.append("Subject or geographic location is underspecified.")

        # Detect explicit 4-digit year if present
        year_match = re.search(r"\b(19|20)\d{2}\b", combined)
        temporal = year_match.group(0) if year_match else None

        items.append(
            ExtractedClaimItem(
                original_span=sent[:600],
                normalized_claim=sent[:600],
                temporal_context=temporal,
                geographic_context=None,
                checkable=checkable,
                uncertainty=" ".join(uncertainty_notes) if uncertainty_notes else None,
            )
        )

    truncated = len(items) > max_claims
    kept = items[:max_claims]
    checkable_items = [c for c in kept if c.checkable]
    needs_clarification = False
    clar_reason: str | None = None
    if not checkable_items:
        needs_clarification = True
        clar_reason = "Input appears to be opinion or question without a checkable factual claim."
    elif (
        len(checkable_items) == 1
        and checkable_items[0].uncertainty
        and "underspecified" in checkable_items[0].uncertainty
        and not clarification
    ):
        needs_clarification = True
        clar_reason = checkable_items[0].uncertainty

    return ClaimExtractionOutput(
        claims=kept,
        truncated=truncated,
        needs_clarification=needs_clarification,
        clarification_reason=clar_reason,
    )


def _demo_plan_queries(inputs: dict[str, Any]) -> ResearchPlanOutput:
    claims_raw = json.loads(str(inputs.get("claims_json") or "[]"))
    plans: list[ClaimQueryPlan] = []
    for idx, c in enumerate(claims_raw):
        text = str(c.get("normalized_claim") or "")
        core = re.sub(r"[^\w\s]", "", text)[:120].strip()
        q1 = f"{core} official announcement"[:160]
        q2 = f"{core}"[:160]
        q3 = f"{core} correction OR false OR audit"[:160]
        plans.append(ClaimQueryPlan(claim_index=idx, queries=[q1, q2, q3]))
    return ResearchPlanOutput(plans=plans)


async def extract_claims(
    *,
    input_text: str,
    settings: Settings,
    locale: str = "en",
    clarification: str = "",
) -> ClaimExtractionOutput:
    """Extract up to MAX_CLAIMS atomic claims using LangChain structured output."""
    result = await invoke_structured_chain(
        prompt=CLAIM_EXTRACTION_PROMPT,
        inputs={
            "max_claims": settings.max_claims,
            "locale": locale,
            "clarification": clarification,
            "input_text": input_text,
        },
        schema=ClaimExtractionOutput,
        settings=settings,
        demo_fallback_fn=RunnableLambda(_demo_extract_claims),
    )
    if len(result.claims) > settings.max_claims:
        result.claims = result.claims[: settings.max_claims]
        result.truncated = True
    return result


async def plan_research_queries(
    *,
    claims: list[dict[str, Any]],
    settings: Settings,
) -> ResearchPlanOutput:
    """Plan 2-3 neutral and counter-evidence queries per claim."""
    return await invoke_structured_chain(
        prompt=RESEARCH_PLANNING_PROMPT,
        inputs={"claims_json": json.dumps(claims)},
        schema=ResearchPlanOutput,
        settings=settings,
        demo_fallback_fn=RunnableLambda(_demo_plan_queries),
    )
