"""Analysis node: DeBERTa NLI inference and grounded LangChain evidence comparison."""

from __future__ import annotations

import json
import re
from typing import Any
from uuid import UUID

from langchain_core.runnables import RunnableLambda

from app.ai.graph.state import GraphRuntimeContext, InvestigationState
from app.ai.llm import invoke_structured_chain
from app.ai.ml.nli import NliModelUnavailableError, score_nli_pairs
from app.ai.prompts.analysis import (
    ANALYSIS_PROMPT,
    ClaimAnalysisOutput,
    EvidenceStanceAssessment,
)
from app.models.entities import Investigation
from app.services.jobs import append_event


def _has_misleading_context_signal(
    claim_text: str, passage: str, *, relevance: float, nli_label: str
) -> bool:
    """Detect temporal/origin context mismatch only on genuinely claim-relevant passages."""
    c_toks = {t.strip(".,?!\"'") for t in claim_text.lower().split() if len(t) > 3}
    p_toks = {t.strip(".,?!\"'") for t in passage.lower().split() if len(t) > 3}
    overlap = len(c_toks & p_toks) / max(len(c_toks), 1)
    if relevance < 0.25 and overlap < 0.20 and nli_label == "neutral":
        return False

    p_low = passage.lower()
    c_low = claim_text.lower()
    old_context_phrases = (
        "originally captured",
        "resurfaces",
        "not during",
        "wrong date",
        "misleading context",
        "archive clarification",
    )
    if any(phrase in p_low for phrase in old_context_phrases) and overlap >= 0.20:
        return True
    claim_years = set(re.findall(r"\b(?:19|20)\d{2}\b", c_low))
    passage_years = set(re.findall(r"\b(?:19|20)\d{2}\b", p_low))
    return bool(
        overlap >= 0.25 and claim_years and passage_years and not (claim_years & passage_years)
    )


_ABSENCE_PATTERNS = (
    re.compile(r"\b(?:make|makes|contain|contains)\s+no\s+mention\b"),
    re.compile(r"\bno\s+mention\s+of\b"),
    re.compile(r"\bdo(?:es)?\s+not\s+(?:specify|mention|cover|include)\b"),
    re.compile(r"\bno\s+\w+(?:\s+\w+){0,3}\s+mentions?\b"),
    re.compile(r"\bwith\s+no\s+\w+(?:\s+\w+){0,2}\s+record\b"),
    re.compile(r"\b(?:cover|covers|document|documents|list|lists|measure|measures)\b.*\bonly\b"),
)


def _is_absence_of_evidence_passage(passage: str) -> bool:
    """Return True when a passage reports absence/scope-limitation rather than refutation."""
    p_low = " ".join(passage.lower().split())
    return any(pat.search(p_low) for pat in _ABSENCE_PATTERNS)


def _demo_analyze_claim(inputs: dict[str, Any]) -> ClaimAnalysisOutput:
    """Deterministic grounded analyzer for demo mode without live LLM key."""
    claim_id = str(inputs["claim_id"])
    claim_text = str(inputs["claim_text"])
    ev_list: list[dict[str, Any]] = json.loads(str(inputs["evidence_json"]))

    assessments: list[EvidenceStanceAssessment] = []
    context_conflicts: list[str] = []
    sup_count = 0
    con_count = 0
    misleading = False

    for ev in ev_list:
        ev_id = str(ev["evidence_id"])
        passage = str(ev["passage"])
        nli_label = str(ev.get("nli_label") or "neutral")
        if nli_label == "contradiction" and _is_absence_of_evidence_passage(passage):
            nli_label = "neutral"
        relevance = float(ev.get("retrieval_score") or 0.0)

        if _has_misleading_context_signal(
            claim_text, passage, relevance=relevance, nli_label=nli_label
        ):
            misleading = True
            context_conflicts.append(
                f"Evidence {ev_id} indicates the cited event belongs to a different context/date."
            )
            assessments.append(
                EvidenceStanceAssessment(
                    evidence_id=ev_id,
                    stance="contradicts" if nli_label == "contradiction" else "context",
                    relevance=relevance,
                    note="Context/date mismatch detected in retrieved source.",
                )
            )
            if nli_label == "contradiction":
                con_count += 1
        elif nli_label == "entailment" and relevance >= 0.25:
            sup_count += 1
            assessments.append(
                EvidenceStanceAssessment(
                    evidence_id=ev_id,
                    stance="supports",
                    relevance=relevance,
                    note="NLI entailment aligns with retrieved passage.",
                )
            )
        elif nli_label == "contradiction" and relevance >= 0.25:
            con_count += 1
            assessments.append(
                EvidenceStanceAssessment(
                    evidence_id=ev_id,
                    stance="contradicts",
                    relevance=relevance,
                    note="NLI contradiction detected against retrieved passage.",
                )
            )
        else:
            assessments.append(
                EvidenceStanceAssessment(
                    evidence_id=ev_id,
                    stance="neutral",
                    relevance=relevance,
                    note="Retrieved passage is neutral or insufficiently relevant.",
                )
            )

    if misleading:
        label = "misleading_context"
        rationale = (
            "Retrieved sources indicate real underlying facts/media presented with "
            "inaccurate temporal or event context."
        )
    elif sup_count > 0 and con_count > 0:
        label = "partially_supported"
        rationale = (
            "Retrieved sources support part of the claim while contradicting other elements."
        )
    elif con_count > 0:
        label = "contradicted"
        rationale = "Directly relevant retrieved evidence contradicts the stated claim."
    elif sup_count > 0:
        label = "supported"
        rationale = "Retrieved evidence materially supports the stated claim."
    else:
        label = "insufficient_evidence"
        rationale = "Retrieved passages do not establish or refute the claim."

    return ClaimAnalysisOutput(
        claim_id=claim_id,
        candidate_label=label,
        rationale=rationale,
        assessments=assessments,
        context_conflicts=context_conflicts,
        limitations=[],
    )


async def analysis_node(
    state: InvestigationState, *, ctx: GraphRuntimeContext
) -> dict[str, Any]:
    """Run DeBERTa NLI inference and structured evidence analysis for each claim."""
    inv_id = state["investigation_id"]
    claims = list(state.get("claims", []))
    evidence_records = list(state.get("evidence_records", []))
    warnings = list(state.get("warnings", []))

    with ctx.session_factory() as db:
        inv = db.get(Investigation, UUID(inv_id))
        if inv is not None:
            inv.stage = "analysis"
            inv.version += 1
        append_event(
            db,
            investigation_id=UUID(inv_id),
            stage="analysis",
            event_type="node_stage",
            safe_message=(
                "Evaluating retrieved evidence against claims using NLI and context analysis."
            ),
        )
        db.commit()

    nli_results: dict[str, list[dict[str, Any]]] = {}
    claim_analyses: dict[str, dict[str, Any]] = {}

    for c in claims:
        claim_id = c["id"]
        if not c.get("checkable", True):
            claim_analyses[claim_id] = ClaimAnalysisOutput(
                claim_id=claim_id,
                candidate_label="insufficient_evidence",
                rationale="Statement is an opinion, question, or non-verifiable forecast.",
                assessments=[],
                limitations=["Non-factual statements cannot be verified."],
            ).model_dump(mode="json")
            continue

        if not evidence_records:
            claim_analyses[claim_id] = ClaimAnalysisOutput(
                claim_id=claim_id,
                candidate_label="insufficient_evidence",
                rationale="No retrieved evidence passages were available for this claim.",
                assessments=[],
                limitations=["No corroborating or refuting records retrieved."],
            ).model_dump(mode="json")
            continue

        top_ev = evidence_records[:10]
        pairs = [(str(ev["passage"]), str(c["normalized_claim"])) for ev in top_ev]
        try:
            preds = score_nli_pairs(pairs, ctx.settings)
        except NliModelUnavailableError as exc:
            warnings.append(str(exc))
            claim_analyses[claim_id] = ClaimAnalysisOutput(
                claim_id=claim_id,
                candidate_label="insufficient_evidence",
                rationale="NLI inference service unavailable; abstaining.",
                assessments=[],
                limitations=[str(exc)],
            ).model_dump(mode="json")
            continue

        annotated_ev: list[dict[str, Any]] = []
        nli_rows: list[dict[str, Any]] = []
        for ev, pred in zip(top_ev, preds, strict=True):
            effective_label = pred.label
            if effective_label == "contradiction" and _is_absence_of_evidence_passage(
                str(ev["passage"])
            ):
                effective_label = "neutral"
            nli_rows.append(
                {
                    "evidence_id": ev["evidence_id"],
                    "label": effective_label,
                    "probabilities": pred.probabilities,
                    "model_revision": pred.model_revision,
                    "truncated": pred.truncated,
                }
            )
            annotated_ev.append(
                {
                    "evidence_id": ev["evidence_id"],
                    "title": ev.get("title"),
                    "canonical_url": ev.get("canonical_url"),
                    "published_at": ev.get("published_at"),
                    "origin_group": ev.get("origin_group"),
                    "retrieval_score": ev.get("rerank_score", ev.get("retrieval_score", 0.0)),
                    "nli_label": effective_label,
                    "nli_probabilities": pred.probabilities,
                    "passage": ev["passage"],
                }
            )
        nli_results[claim_id] = nli_rows

        analysis_out = await invoke_structured_chain(
            prompt=ANALYSIS_PROMPT,
            inputs={
                "claim_id": claim_id,
                "claim_text": c["normalized_claim"],
                "temporal_context": c.get("temporal_context") or "unspecified",
                "geographic_context": c.get("geographic_context") or "unspecified",
                "evidence_json": json.dumps(annotated_ev),
            },
            schema=ClaimAnalysisOutput,
            settings=ctx.settings,
            demo_fallback_fn=RunnableLambda(_demo_analyze_claim),
        )
        claim_analyses[claim_id] = analysis_out.model_dump(mode="json")

    return {
        "stage": "analysis",
        "nli_results": nli_results,
        "claim_analyses": claim_analyses,
        "warnings": warnings,
    }
