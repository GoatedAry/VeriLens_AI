"""Analysis node: DeBERTa NLI inference and grounded LangChain evidence comparison."""

from __future__ import annotations

import json
import re
from typing import Any
from uuid import UUID

from langchain_core.runnables import RunnableLambda

from app.ai.graph.state import GraphRuntimeContext, InvestigationState
from app.ai.llm import invoke_structured_chain
from app.ai.ml.nli import (
    CONTEXT_MISMATCH_HYPOTHESIS,
    PARTIAL_SUPPORT_HYPOTHESIS_TEMPLATE,
    NliModelUnavailableError,
    score_nli_pairs,
)
from app.ai.prompts.analysis import (
    ANALYSIS_PROMPT,
    ClaimAnalysisOutput,
    EvidenceStanceAssessment,
)
from app.models.entities import Investigation
from app.services.jobs import append_event

MIN_STANCE_RELEVANCE = 0.25
MIN_NLI_PROBABILITY = 0.55
CONTEXT_MISMATCH_THRESHOLD = 0.60
PARTIAL_SUPPORT_THRESHOLD = 0.60
MIN_PARTIAL_SUPPORT_RELEVANCE = 0.45

_STOPWORDS = frozenset(
    {
        "the", "and", "for", "with", "that", "this", "from", "are", "was", "were",
        "been", "have", "has", "had", "not", "but", "into", "over", "after", "before",
        "about", "under", "between", "their", "they", "its", "all", "any", "per",
    }
)


def _content_tokens(text: str) -> set[str]:
    return {
        tok
        for tok in re.findall(r"[a-z0-9]+", text.lower())
        if len(tok) > 2 and tok not in _STOPWORDS
    }


def _has_misleading_context_signal(
    claim_text: str,
    passage: str,
    *,
    relevance: float,
    nli_label: str,
    context_mismatch_score: float | None = None,
) -> bool:
    """Detect temporal/origin context mismatch via auxiliary NLI or conservative fallback."""
    if nli_label == "neutral" and relevance < MIN_STANCE_RELEVANCE:
        return False

    if context_mismatch_score is not None:
        # Require claim-side media framing or a distinct year in evidence so ordinary
        # same-event policy contradictions cannot be mislabeled as misleading_context.
        c_toks = _content_tokens(claim_text)
        p_toks = _content_tokens(passage)
        overlap = len(c_toks & p_toks) / max(len(c_toks), 1)
        claim_years = set(re.findall(r"\b(?:19|20)\d{2}\b", claim_text))
        passage_years = set(re.findall(r"\b(?:19|20)\d{2}\b", passage))
        has_other_year = bool(claim_years and (passage_years - claim_years))
        has_media_subject = bool(
            re.search(
                r"\b(?:photo|photograph|image|video|clip|footage|screenshot|"
                r"picture|chart|audio|recording)\b",
                claim_text.lower(),
            )
        )
        return bool(
            nli_label == "contradiction"
            and relevance >= MIN_STANCE_RELEVANCE
            and overlap >= 0.15
            and (has_media_subject or has_other_year)
            and context_mismatch_score >= CONTEXT_MISMATCH_THRESHOLD
        )

    # Conservative structural fallback when auxiliary NLI score is unavailable.
    c_toks = _content_tokens(claim_text)
    p_toks = _content_tokens(passage)
    overlap = len(c_toks & p_toks) / max(len(c_toks), 1)
    if overlap < 0.20:
        return False
    claim_years = set(re.findall(r"\b(?:19|20)\d{2}\b", claim_text))
    passage_years = set(re.findall(r"\b(?:19|20)\d{2}\b", passage))
    other_years = passage_years - claim_years
    has_media_subject = bool(
        re.search(
            r"\b(?:photo|photograph|image|video|clip|footage|screenshot|picture|chart|audio|recording)\b",
            claim_text.lower(),
        )
    )
    return bool(has_media_subject and claim_years and other_years)


# Unambiguous epistemic-silence markers (avoids matching factual 'X only' refutations).
_ABSENCE_PATTERNS = (
    re.compile(r"\b(?:make|makes|made|contain|contains|contained)\s+no\s+mention\b"),
    re.compile(r"\bno\s+mention\s+of\b"),
    re.compile(
        r"\bdo(?:es)?\s+not\s+(?:specify|mention|address|examine|report|discuss|state)\b"
    ),
    re.compile(
        r"\bdid\s+not\s+(?:specify|mention|address|examine|report|discuss|state)\b"
    ),
    re.compile(r"\bsilent\s+(?:on|regarding|about)\b"),
    re.compile(r"\boutside\s+the\s+scope\b"),
    re.compile(r"\b(?:omit|omits|omitted)\b"),
    re.compile(r"\bno\s+(?:public|verified|available)\b[^.]{0,40}\b(?:available|found|record)\b"),
    re.compile(r"\bdeclined\s+to\s+comment\b"),
    re.compile(r"\bnot\s+yet\s+published\b"),
)


def _is_absence_of_evidence_passage(passage: str) -> bool:
    """Return True when a passage reports epistemic silence rather than direct refutation."""
    p_low = " ".join(passage.lower().split())
    return any(pat.search(p_low) for pat in _ABSENCE_PATTERNS)


def _top_nli_prob(probs: Any) -> float | None:
    if isinstance(probs, dict) and probs:
        try:
            return max(float(v) for v in probs.values())
        except (TypeError, ValueError):
            return None
    return None


def _demo_analyze_claim(inputs: dict[str, Any]) -> ClaimAnalysisOutput:
    """Deterministic grounded analyzer using real NLI outputs and principled abstention."""
    claim_id = str(inputs["claim_id"])
    claim_text = str(inputs["claim_text"])
    ev_list: list[dict[str, Any]] = json.loads(str(inputs["evidence_json"]))

    assessments: list[EvidenceStanceAssessment] = []
    context_conflicts: list[str] = []
    sup_count = 0
    con_count = 0
    misleading = False
    has_direct_contradiction = False
    limitations: list[str] = []

    # First pass: determine whether any passage directly contradicts (non-context-mismatch)
    normalized_items: list[dict[str, Any]] = []
    for ev in ev_list:
        ev_id = str(ev["evidence_id"])
        passage = str(ev["passage"])
        nli_label = str(ev.get("nli_label") or "neutral")
        nli_probs = ev.get("nli_probabilities")
        top_prob = _top_nli_prob(nli_probs)
        relevance = float(ev.get("retrieval_score") or 0.0)
        semantic_score = ev.get("semantic_score")
        effective_rel = (
            min(relevance, float(semantic_score)) if semantic_score is not None else relevance
        )
        ctx_score = ev.get("context_mismatch_score")
        ps_score = ev.get("partial_support_score")

        if nli_label == "contradiction" and _is_absence_of_evidence_passage(passage):
            nli_label = "neutral"
        if nli_label in {"entailment", "contradiction"} and (
            effective_rel < MIN_STANCE_RELEVANCE
            or (top_prob is not None and top_prob < MIN_NLI_PROBABILITY)
        ):
            nli_label = "neutral"

        is_ctx_mismatch = _has_misleading_context_signal(
            claim_text,
            passage,
            relevance=effective_rel,
            nli_label=nli_label,
            context_mismatch_score=float(ctx_score) if ctx_score is not None else None,
        )
        if nli_label == "contradiction" and not is_ctx_mismatch:
            has_direct_contradiction = True

        normalized_items.append(
            {
                "ev_id": ev_id,
                "nli_label": nli_label,
                "relevance": relevance,
                "effective_rel": effective_rel,
                "is_ctx_mismatch": is_ctx_mismatch,
                "partial_support_score": float(ps_score) if ps_score is not None else None,
                "top_prob": top_prob,
            }
        )

    # Second pass: assign grounded stances
    for item in normalized_items:
        ev_id = item["ev_id"]
        nli_label = item["nli_label"]
        rel = item["relevance"]
        eff_rel = item["effective_rel"]
        ps_score = item["partial_support_score"]

        if item["is_ctx_mismatch"]:
            misleading = True
            context_conflicts.append(
                f"Evidence {ev_id} indicates the cited media/event belongs to a "
                "different context or date."
            )
            assessments.append(
                EvidenceStanceAssessment(
                    evidence_id=ev_id,
                    stance="context",
                    relevance=rel,
                    note="Auxiliary NLI or temporal provenance indicates context/date mismatch.",
                )
            )
        elif nli_label == "entailment" and eff_rel >= MIN_STANCE_RELEVANCE:
            sup_count += 1
            assessments.append(
                EvidenceStanceAssessment(
                    evidence_id=ev_id,
                    stance="supports",
                    relevance=rel,
                    note="NLI entailment aligns with retrieved passage.",
                )
            )
        elif nli_label == "contradiction" and eff_rel >= MIN_STANCE_RELEVANCE:
            con_count += 1
            assessments.append(
                EvidenceStanceAssessment(
                    evidence_id=ev_id,
                    stance="contradicts",
                    relevance=rel,
                    note="NLI contradiction detected against retrieved passage.",
                )
            )
        elif (
            has_direct_contradiction
            and nli_label == "neutral"
            and eff_rel >= MIN_PARTIAL_SUPPORT_RELEVANCE
            and ps_score is not None
            and ps_score >= PARTIAL_SUPPORT_THRESHOLD
        ):
            sup_count += 1
            assessments.append(
                EvidenceStanceAssessment(
                    evidence_id=ev_id,
                    stance="supports",
                    relevance=rel,
                    note=(
                        "Auxiliary NLI indicates partial or attributed support alongside "
                        "conflicting evidence."
                    ),
                )
            )
        else:
            assessments.append(
                EvidenceStanceAssessment(
                    evidence_id=ev_id,
                    stance="neutral",
                    relevance=rel,
                    note="Retrieved passage is neutral, silent, or insufficiently relevant.",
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
        if any(
            it["top_prob"] is not None and it["top_prob"] < MIN_NLI_PROBABILITY
            for it in normalized_items
        ):
            limitations.append("NLI prediction confidence was too low for a substantive verdict.")

    return ClaimAnalysisOutput(
        claim_id=claim_id,
        candidate_label=label,
        rationale=rationale,
        assessments=assessments,
        context_conflicts=context_conflicts,
        limitations=limitations,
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
        ctx_candidate_indices: list[int] = []
        neutral_candidate_indices: list[int] = []
        for idx, (ev, pred) in enumerate(zip(top_ev, preds, strict=True)):
            effective_label = pred.label
            if effective_label == "contradiction" and _is_absence_of_evidence_passage(
                str(ev["passage"])
            ):
                effective_label = "neutral"
            rel_score = float(ev.get("rerank_score", ev.get("retrieval_score", 0.0)))
            sem_score = ev.get("semantic_score")
            eff_rel = min(rel_score, float(sem_score)) if sem_score is not None else rel_score
            if effective_label == "contradiction" and eff_rel >= MIN_STANCE_RELEVANCE:
                ctx_candidate_indices.append(idx)
            elif effective_label == "neutral" and eff_rel >= MIN_PARTIAL_SUPPORT_RELEVANCE:
                neutral_candidate_indices.append(idx)
            nli_rows.append(
                {
                    "evidence_id": ev["evidence_id"],
                    "label": effective_label,
                    "probabilities": pred.probabilities,
                    "model_revision": pred.model_revision,
                    "truncated": pred.truncated,
                    "semantic_score": float(sem_score) if sem_score is not None else None,
                    "context_mismatch_score": None,
                    "partial_support_score": None,
                }
            )
            annotated_ev.append(
                {
                    "evidence_id": ev["evidence_id"],
                    "title": ev.get("title"),
                    "canonical_url": ev.get("canonical_url"),
                    "published_at": ev.get("published_at"),
                    "origin_group": ev.get("origin_group"),
                    "retrieval_score": rel_score,
                    "semantic_score": float(sem_score) if sem_score is not None else None,
                    "nli_label": effective_label,
                    "nli_probabilities": pred.probabilities,
                    "context_mismatch_score": None,
                    "partial_support_score": None,
                    "passage": ev["passage"],
                }
            )

        # Auxiliary zero-shot DeBERTa check separates misleading context from direct refutation.
        has_direct_contra = False
        if ctx_candidate_indices:
            try:
                ctx_preds = score_nli_pairs(
                    [
                        (str(top_ev[i]["passage"]), CONTEXT_MISMATCH_HYPOTHESIS)
                        for i in ctx_candidate_indices
                    ],
                    ctx.settings,
                )
                for idx, cp in zip(ctx_candidate_indices, ctx_preds, strict=True):
                    score_val = round(float(cp.probabilities.get("entailment", 0.0)), 4)
                    nli_rows[idx]["context_mismatch_score"] = score_val
                    annotated_ev[idx]["context_mismatch_score"] = score_val
                    if not _has_misleading_context_signal(
                        str(c["normalized_claim"]),
                        str(top_ev[idx]["passage"]),
                        relevance=float(annotated_ev[idx]["semantic_score"])
                        if annotated_ev[idx]["semantic_score"] is not None
                        else float(annotated_ev[idx]["retrieval_score"]),
                        nli_label="contradiction",
                        context_mismatch_score=score_val,
                    ):
                        has_direct_contra = True
            except NliModelUnavailableError as exc:
                warnings.append(str(exc))
                has_direct_contra = True

        # Auxiliary partial-support check runs only when another passage directly contradicts.
        if has_direct_contra and neutral_candidate_indices:
            ps_hyp = PARTIAL_SUPPORT_HYPOTHESIS_TEMPLATE.format(claim=c["normalized_claim"])
            try:
                ps_preds = score_nli_pairs(
                    [(str(top_ev[i]["passage"]), ps_hyp) for i in neutral_candidate_indices],
                    ctx.settings,
                )
                for idx, sp in zip(neutral_candidate_indices, ps_preds, strict=True):
                    score_val = round(float(sp.probabilities.get("entailment", 0.0)), 4)
                    nli_rows[idx]["partial_support_score"] = score_val
                    annotated_ev[idx]["partial_support_score"] = score_val
            except NliModelUnavailableError as exc:
                warnings.append(str(exc))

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
