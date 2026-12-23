"""Evaluate analyzer vs deterministic verifier on legacy, dev, and frozen held-out v2 splits."""

from __future__ import annotations

import asyncio
import json
import statistics
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Any
from uuid import uuid4

BACKEND_DIR = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND_DIR))

from app.ai.graph.nodes.analysis import (  # noqa: E402
    MIN_PARTIAL_SUPPORT_RELEVANCE,
    MIN_STANCE_RELEVANCE,
    _demo_analyze_claim,
    _has_misleading_context_signal,
    _is_absence_of_evidence_passage,
)
from app.ai.graph.nodes.verifier import verifier_node  # noqa: E402
from app.ai.graph.state import GraphRuntimeContext, InvestigationState  # noqa: E402
from app.ai.ml.embeddings import embed_passages  # noqa: E402
from app.ai.ml.nli import (  # noqa: E402
    CONTEXT_MISMATCH_HYPOTHESIS,
    PARTIAL_SUPPORT_HYPOTHESIS_TEMPLATE,
    score_nli_pairs,
)
from app.config import Settings  # noqa: E402

VERDICT_LABELS = (
    "supported",
    "contradicted",
    "partially_supported",
    "misleading_context",
    "insufficient_evidence",
)


def _cosine(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b, strict=True))


class _NullSession:
    def __enter__(self) -> _NullSession:
        return self

    def __exit__(self, *_a: Any) -> None:
        return None

    def get(self, *_a: Any) -> None:
        return None

    def scalar(self, *_a: Any) -> int:
        return 0

    def add(self, *_a: Any) -> None:
        return None

    def commit(self) -> None:
        return None


class _FakeToolkitCtx:
    tool_calls_used = 1


class _FakeToolkit:
    ctx = _FakeToolkitCtx()


def _build_legacy_cases() -> list[dict[str, Any]]:
    rows = [
        ("Harbor District launched a 12 MW solar microgrid in April 2026.", "Harbor District Utilities Authority commissioned a 12 MW solar microgrid pilot on April 2, 2026.", "supported"),
        ("Metro Transit extended free bus passes for students under 18.", "Metro Transit Board voted 7-2 to extend free bus passes for students aged 18 and under.", "supported"),
        ("Riverview Clinic opened a 24-hour urgent care wing in May 2025.", "Riverview Clinic inaugurated its 24-hour urgent care wing in May 2025.", "supported"),
        ("The water plant reduced nitrate levels by 18 percent in 2025.", "Municipal Water Quality Report 2025 documents an 18 percent reduction in average nitrate levels.", "supported"),
        ("Northbridge Library added 14,000 digital audiobooks in 2026.", "Northbridge Public Library expanded its digital catalog by 14,000 audiobook titles in Q1 2026.", "supported"),
        ("Greenbelt Rail electrified 42 km of commuter track in November 2025.", "Greenbelt Commuter Rail completed overhead electrification along 42 km of track in November 2025.", "supported"),
        ("Diesel fuel consumption fell by 31 percent after corridor electrification.", "Engineering logs confirm diesel locomotive fuel usage dropped 31 percent after electrification.", "supported"),
        ("Coastal Housing Authority approved 320 affordable rental units in 2026.", "Coastal Housing Authority approved 320 affordable rental units near Central Depot in January 2026.", "supported"),
        ("The Harbor microgrid received $18.4 million in state grant funding.", "State Comptroller bulletin confirms Harbor District received $18.4 million in state resilience grant funds.", "supported"),
        ("The battery array supplies up to 6 hours of backup power.", "Engineering telemetry verifies the battery array delivers up to 6 hours of backup power.", "supported"),
        ("Metro Transit abolished adult bus fares across the city.", "Board Chair confirmed standard adult bus fares remain $2.25 and no citywide free-fare policy was adopted.", "contradicted"),
        ("The battery array provides 72 hours of continuous backup power.", "Engineering logs show the battery array provides up to 6 hours of backup power, not 72 hours.", "contradicted"),
        ("Oak Street Station flooded heavily during May 2026.", "Municipal emergency logs confirm Oak Street underpass remained open and dry throughout May 2026.", "contradicted"),
        ("Coastal Housing Authority rejected all rental housing near Central Depot.", "Coastal Housing Authority approved 320 affordable rental units near Central Depot in January 2026.", "contradicted"),
        ("Greenbelt Rail built an underground subway tunnel instead of overhead lines.", "Greenbelt Commuter Rail installed overhead catenary wires along existing surface track.", "contradicted"),
        ("Northbridge Library removed all digital audiobooks in 2026.", "Northbridge Public Library added 14,000 digital audiobooks during Q1 2026.", "contradicted"),
        ("The Harbor microgrid was privately funded without state grants.", "Official filings confirm the Harbor project was funded through an $18.4 million state grant.", "contradicted"),
        ("Riverview Clinic closed its urgent care wing permanently in 2025.", "Riverview Clinic opened a new 24-hour urgent care wing in May 2025.", "contradicted"),
        ("Water plant nitrate levels doubled in 2025.", "Municipal Water Quality Report 2025 documents an 18 percent reduction in nitrate levels.", "contradicted"),
        ("Diesel fuel use tripled after Greenbelt Rail electrified its corridor.", "Diesel locomotive fuel usage dropped 31 percent following corridor electrification.", "contradicted"),
        ("Viral photo shows Oak Street Station flooded in May 2026.", "Archive clarification: the Oak Street Station flood photo was originally captured during the October 2019 storm, not in May 2026.", "misleading_context"),
        ("Video clip shows 2026 harbor fire erupting yesterday.", "Archive clarification: the harbor warehouse fire footage was originally captured in 2021, not during 2026.", "misleading_context"),
        ("Image depicts 2026 transit strike blockade on Main Street.", "Archive clarification: the Main Street barricade photo resurfaces from a 2018 municipal parade, not a 2026 strike.", "misleading_context"),
        ("Photo proves Central Depot roof collapsed in June 2026.", "Archive clarification: the roof repair photo dates from 2020 construction, not during June 2026.", "misleading_context"),
        ("Screenshot shows 2026 emergency water boil advisory.", "Archive clarification: the advisory notice was originally captured during a 2022 pipe break, not 2026.", "misleading_context"),
        ("Picture shows 2026 snowstorm closing Northbridge Library.", "Archive clarification: the snow photo resurfaces from the January 2017 blizzard, not during 2026.", "misleading_context"),
        ("Photo shows toxic algae bloom at Reservoir B in 2026.", "Archive clarification: the algae photograph was originally captured in August 2019, not 2026.", "misleading_context"),
        ("Clip shows 2026 power grid transformer explosion.", "Archive clarification: the transformer spark video dates from a 2020 storm drill, not during 2026.", "misleading_context"),
        ("Photo shows crowd protesting 2026 clinic closure.", "Archive clarification: the crowd photo resurfaces from a 2021 neighborhood street festival, not a 2026 protest.", "misleading_context"),
        ("Image shows empty shelves after 2026 port shutdown.", "Archive clarification: the supermarket shelf photo was originally captured in March 2020, not during 2026.", "misleading_context"),
        ("Zorgon Lunar Rail opened a helium depot in 2026.", "No verified primary records or retrieved passages mention Zorgon Lunar Rail.", "insufficient_evidence"),
        ("City Hall installed quantum traffic lights on Elm Street.", "Retrieved municipal traffic budgets make no mention of quantum traffic signals.", "insufficient_evidence"),
        ("Harbor District plans a 500 MW offshore fusion barge by 2028.", "Available energy filings contain no mention of an offshore fusion barge.", "insufficient_evidence"),
        ("Metro Transit will launch supersonic underground pods next year.", "No transit authority document mentions supersonic underground pods.", "insufficient_evidence"),
        ("Northbridge Library acquired original medieval scrolls in secret.", "Library catalog updates list digital audiobooks only with no manuscript record.", "insufficient_evidence"),
        ("Riverview Clinic hired 400 robotic surgeons in 2026.", "Clinic staffing announcements do not specify surgical robotics counts.", "insufficient_evidence"),
        ("Coastal Housing built floating apartments on Harbor Bay.", "Housing Authority minutes cover inland Central Depot units only.", "insufficient_evidence"),
        ("State Comptroller audited Martian agricultural subsidies.", "Comptroller bulletins cover domestic municipal resilience grants only.", "insufficient_evidence"),
        ("Greenbelt Rail operates nocturnal hover-trains on Route 9.", "Rail engineering logs document standard electrified commuter trains only.", "insufficient_evidence"),
        ("Water plant added lithium electrolytes to municipal tap water.", "Water quality reports measure nitrate filtration with no mention of lithium.", "insufficient_evidence"),
        ("Three public hospitals receive power from the Harbor microgrid.", "The 12-megawatt Harbor District solar microgrid serves three public hospitals.", "supported"),
        ("Harbor District project cost $18.4 million.", "Official filings confirm the Harbor District microgrid cost $18.4 million.", "supported"),
        ("Student passes are valid through December 2026.", "Metro Transit Board extended free student passes through December 2026.", "supported"),
        ("Central Depot housing includes 320 rental apartments.", "Coastal Housing Authority approved 320 affordable rental units near Central Depot.", "supported"),
        ("Riverview Clinic urgent care operates 24 hours a day.", "Riverview Clinic opened a 24-hour urgent care wing serving patients around the clock.", "supported"),
        ("Metro adult bus fare was raised to $10.00 in 2026.", "Board Chair confirmed standard adult bus fares remain $2.25.", "contradicted"),
        ("Harbor microgrid serves zero hospitals.", "The Harbor District solar microgrid pilot serves three public hospitals.", "contradicted"),
        ("Greenbelt Rail electrified only 2 kilometers of track.", "Greenbelt Commuter Rail electrified 42 kilometers of the east corridor.", "contradicted"),
        ("Nitrate levels increased 50 percent after plant upgrades.", "Nitrate concentrations dropped 18 percent following membrane upgrades.", "contradicted"),
        ("Northbridge Library closed its digital audiobook service.", "Northbridge Public Library added 14,000 digital audiobook titles in 2026.", "contradicted"),
    ]
    return [
        {
            "id": f"case-{idx + 1:02d}",
            "claim": c,
            "passages": [{"id": f"ev-{idx + 1:02d}", "origin_group": "legacy", "text": p}],
            "gold": g,
        }
        for idx, (c, p, g) in enumerate(rows)
    ]


def _compute_metrics(records: list[dict[str, Any]]) -> dict[str, Any]:
    total = len(records)
    cm: dict[str, dict[str, int]] = {g: {p: 0 for p in VERDICT_LABELS} for g in VERDICT_LABELS}
    tp: Counter[str] = Counter()
    fp: Counter[str] = Counter()
    fn: Counter[str] = Counter()
    support: Counter[str] = Counter()

    id_valid = 0
    sem_grounded = 0
    substantive = 0
    false_contra_insuf = 0
    false_contra_total = 0

    for r in records:
        g, p = r["gold"], r["pred"]
        support[g] += 1
        cm[g][p] += 1
        if g == p:
            tp[g] += 1
        else:
            fp[p] += 1
            fn[g] += 1
        if r["citation_id_valid"]:
            id_valid += 1
        if p != "insufficient_evidence":
            substantive += 1
            if r["semantic_grounded"]:
                sem_grounded += 1
        if p == "contradicted" and g != "contradicted":
            false_contra_total += 1
            if g == "insufficient_evidence":
                false_contra_insuf += 1

    per_class: dict[str, dict[str, float]] = {}
    present_f1s: list[float] = []
    weighted_f1 = 0.0
    for lbl in VERDICT_LABELS:
        if support[lbl] == 0 and fp[lbl] == 0:
            continue
        prec = tp[lbl] / (tp[lbl] + fp[lbl]) if (tp[lbl] + fp[lbl]) else 0.0
        rec = tp[lbl] / (tp[lbl] + fn[lbl]) if (tp[lbl] + fn[lbl]) else 0.0
        f1 = (2 * prec * rec / (prec + rec)) if (prec + rec) else 0.0
        present_f1s.append(f1)
        weighted_f1 += f1 * (support[lbl] / max(total, 1))
        per_class[lbl] = {
            "support": support[lbl],
            "precision": round(prec, 4),
            "recall": round(rec, 4),
            "f1": round(f1, 4),
        }

    insuf_sup = support["insufficient_evidence"]
    abs_total = sum(cm[g]["insufficient_evidence"] for g in VERDICT_LABELS)
    lat_sorted = sorted(r["latency_ms"] for r in records)
    p50 = statistics.median(lat_sorted) if lat_sorted else 0.0
    p95 = lat_sorted[max(0, int(0.95 * len(lat_sorted)) - 1)] if lat_sorted else 0.0

    return {
        "total_cases": total,
        "accuracy": round(sum(tp.values()) / max(total, 1), 4),
        "macro_f1": round(sum(present_f1s) / max(len(present_f1s), 1), 4),
        "weighted_f1": round(weighted_f1, 4),
        "citation_id_validity": round(id_valid / max(total, 1), 4),
        "citation_relevance_rate": round(sem_grounded / max(substantive, 1), 4),
        "abstention_rate": round(abs_total / max(total, 1), 4),
        "correct_abstention_rate": round(
            tp["insufficient_evidence"] / max(insuf_sup, 1), 4
        ),
        "false_contradiction_on_insufficient_rate": round(
            false_contra_insuf / max(insuf_sup, 1), 4
        ),
        "false_contradiction_total_count": false_contra_total,
        "latency_ms_p50": round(p50, 2),
        "latency_ms_p95": round(p95, 2),
        "per_class": per_class,
        "confusion_matrix": cm,
    }


async def _evaluate_split(
    name: str,
    cases: list[dict[str, Any]],
    settings: Settings,
) -> dict[str, Any]:
    analyzer_records: list[dict[str, Any]] = []
    verifier_records: list[dict[str, Any]] = []
    model_rev = ""

    v_ctx = GraphRuntimeContext(
        settings=settings,
        session_factory=_NullSession,  # type: ignore[arg-type]
        toolkit=_FakeToolkit(),  # type: ignore[arg-type]
    )

    for case in cases:
        t0 = time.perf_counter()
        passages = case["passages"]
        claim = str(case["claim"])

        # Real MiniLM semantic cosine similarities (never hardcoded 0.85)
        vecs, _ = embed_passages([claim, *[p["text"] for p in passages]], settings)
        c_vec = vecs[0]
        sims = [round(max(0.0, _cosine(c_vec, pv)), 4) for pv in vecs[1:]]

        nli_preds = score_nli_pairs([(p["text"], claim) for p in passages], settings)
        if nli_preds:
            model_rev = nli_preds[0].model_revision

        annotated_ev: list[dict[str, Any]] = []
        nli_rows: list[dict[str, Any]] = []
        ctx_indices: list[int] = []
        neutral_indices: list[int] = []
        ev_records: list[dict[str, Any]] = []
        owned_ids: set[str] = set()

        for idx, (p, pred, sim) in enumerate(zip(passages, nli_preds, sims, strict=True)):
            ev_id = str(p["id"])
            owned_ids.add(ev_id)
            eff_label = pred.label
            if eff_label == "contradiction" and _is_absence_of_evidence_passage(str(p["text"])):
                eff_label = "neutral"
            # Combine semantic score cleanly as retrieval relevance proxy
            if eff_label == "contradiction" and sim >= MIN_STANCE_RELEVANCE:
                ctx_indices.append(idx)
            elif eff_label == "neutral" and sim >= MIN_PARTIAL_SUPPORT_RELEVANCE:
                neutral_indices.append(idx)

            ev_records.append(
                {
                    "evidence_id": ev_id,
                    "passage": p["text"],
                    "origin_group": p.get("origin_group", ev_id),
                    "semantic_score": sim,
                    "retrieval_score": sim,
                }
            )
            nli_rows.append(
                {
                    "evidence_id": ev_id,
                    "label": eff_label,
                    "probabilities": pred.probabilities,
                    "model_revision": pred.model_revision,
                    "truncated": pred.truncated,
                    "semantic_score": sim,
                    "context_mismatch_score": None,
                    "partial_support_score": None,
                }
            )
            annotated_ev.append(
                {
                    "evidence_id": ev_id,
                    "passage": p["text"],
                    "origin_group": p.get("origin_group", ev_id),
                    "nli_label": eff_label,
                    "nli_probabilities": pred.probabilities,
                    "retrieval_score": sim,
                    "semantic_score": sim,
                    "context_mismatch_score": None,
                    "partial_support_score": None,
                }
            )

        has_direct_contra = False
        if ctx_indices:
            ctx_preds = score_nli_pairs(
                [(passages[i]["text"], CONTEXT_MISMATCH_HYPOTHESIS) for i in ctx_indices], settings
            )
            for idx, cp in zip(ctx_indices, ctx_preds, strict=True):
                val = round(float(cp.probabilities.get("entailment", 0.0)), 4)
                nli_rows[idx]["context_mismatch_score"] = val
                annotated_ev[idx]["context_mismatch_score"] = val
                if not _has_misleading_context_signal(
                    claim,
                    str(passages[idx]["text"]),
                    relevance=sims[idx],
                    nli_label="contradiction",
                    context_mismatch_score=val,
                ):
                    has_direct_contra = True

        if has_direct_contra and neutral_indices:
            ps_hyp = PARTIAL_SUPPORT_HYPOTHESIS_TEMPLATE.format(claim=claim)
            ps_preds = score_nli_pairs(
                [(passages[i]["text"], ps_hyp) for i in neutral_indices], settings
            )
            for idx, sp in zip(neutral_indices, ps_preds, strict=True):
                val = round(float(sp.probabilities.get("entailment", 0.0)), 4)
                nli_rows[idx]["partial_support_score"] = val
                annotated_ev[idx]["partial_support_score"] = val

        analysis = _demo_analyze_claim(
            {
                "claim_id": case["id"],
                "claim_text": claim,
                "evidence_json": json.dumps(annotated_ev),
            }
        )
        state: InvestigationState = {
            "investigation_id": str(uuid4()),
            "mode": "demo",
            "claims": [{"id": case["id"], "normalized_claim": claim, "checkable": True}],
            "evidence_records": ev_records,
            "nli_results": {case["id"]: nli_rows},
            "claim_analyses": {case["id"]: analysis.model_dump(mode="json")},
            "research_pass": 3,
            "max_additional_research": 2,
        }
        v_out = await verifier_node(state, ctx=v_ctx)
        verdict = v_out["verdicts"][case["id"]]
        lat_ms = (time.perf_counter() - t0) * 1000.0

        a_cited = {a.evidence_id for a in analysis.assessments}
        v_cited = {
            *verdict["supporting_evidence_ids"],
            *verdict["contradictory_evidence_ids"],
            *verdict["context_evidence_ids"],
        }
        sim_by_id = {ev["evidence_id"]: ev["semantic_score"] for ev in ev_records}
        sem_ok_a = any(sim_by_id.get(eid, 0.0) >= MIN_STANCE_RELEVANCE for eid in a_cited)
        sem_ok_v = any(sim_by_id.get(eid, 0.0) >= MIN_STANCE_RELEVANCE for eid in v_cited)

        analyzer_records.append(
            {
                "gold": case["gold"],
                "pred": analysis.candidate_label,
                "citation_id_valid": a_cited.issubset(owned_ids),
                "semantic_grounded": sem_ok_a,
                "latency_ms": lat_ms,
            }
        )
        verifier_records.append(
            {
                "gold": case["gold"],
                "pred": verdict["label"],
                "citation_id_valid": v_cited.issubset(owned_ids),
                "semantic_grounded": sem_ok_v,
                "latency_ms": lat_ms,
            }
        )

    return {
        "split": name,
        "nli_model_revision": model_rev,
        "demo_analyzer": _compute_metrics(analyzer_records),
        "final_verifier": _compute_metrics(verifier_records),
    }


async def main() -> None:
    ds_dir = Path(__file__).resolve().parent / "datasets"
    settings = Settings(app_env="test", app_mode="demo")
    dev_cases = json.loads((ds_dir / "dev_benchmark.json").read_text(encoding="utf-8"))[
        "verdict_cases"
    ]
    ho_v2_cases = json.loads((ds_dir / "heldout_v2_benchmark.json").read_text(encoding="utf-8"))[
        "verdict_cases"
    ]
    legacy_cases = _build_legacy_cases()

    output = {
        "metric": "verdict_evaluation_v2",
        "legacy_50": await _evaluate_split("legacy_heldout_50", legacy_cases, settings),
        "development_48": await _evaluate_split("development_48", dev_cases, settings),
        "heldout_v2_frozen_60": await _evaluate_split(
            "heldout_v2_frozen_60", ho_v2_cases, settings
        ),
    }
    print(json.dumps(output, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
