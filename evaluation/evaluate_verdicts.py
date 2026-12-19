"""Evaluate end-to-end verdict accuracy, citation validity, abstention, and latency on 50 cases."""

from __future__ import annotations

import json
import statistics
import sys
import time
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND_DIR))

from app.ai.graph.nodes.analysis import _demo_analyze_claim  # noqa: E402
from app.ai.ml.nli import score_nli_pairs  # noqa: E402
from app.config import Settings  # noqa: E402


def _build_50_heldout_cases() -> list[dict[str, object]]:
    """Construct 50 deterministic held-out verification cases across all 5 verdict labels."""
    base_cases = [
        # 10 supported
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
        # 10 contradicted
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
        # 10 misleading_context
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
        # 10 insufficient_evidence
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
        # 10 additional supported/contradicted mix to total 50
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
        {"id": f"case-{idx+1:02d}", "claim": c, "passage": p, "gold": g}
        for idx, (c, p, g) in enumerate(base_cases)
    ]


def main() -> None:
    cases = _build_50_heldout_cases()
    settings = Settings(app_env="test", app_mode="demo")
    latencies_ms: list[float] = []
    correct = 0
    citation_valid = 0
    abstentions = 0
    correct_abstentions = 0

    for item in cases:
        t0 = time.perf_counter()
        nli_preds = score_nli_pairs([(str(item["passage"]), str(item["claim"]))], settings)
        ev_id = f"ev-{item['id']}"
        analysis = _demo_analyze_claim(
            {
                "claim_id": item["id"],
                "claim_text": item["claim"],
                "evidence_json": json.dumps(
                    [
                        {
                            "evidence_id": ev_id,
                            "passage": item["passage"],
                            "nli_label": nli_preds[0].label,
                            "retrieval_score": 0.85,
                        }
                    ]
                ),
            }
        )
        pred_label = analysis.candidate_label
        cited = {a.evidence_id for a in analysis.assessments}
        if cited.issubset({ev_id}):
            citation_valid += 1
        if pred_label == item["gold"]:
            correct += 1
        if pred_label == "insufficient_evidence":
            abstentions += 1
            if item["gold"] == "insufficient_evidence":
                correct_abstentions += 1
        latencies_ms.append((time.perf_counter() - t0) * 1000.0)

    lat_sorted = sorted(latencies_ms)
    p50 = statistics.median(lat_sorted)
    p95 = lat_sorted[int(0.95 * len(lat_sorted)) - 1]
    print(
        json.dumps(
            {
                "metric": "end_to_end_verdicts",
                "total_cases": len(cases),
                "accuracy": round(correct / len(cases), 4),
                "citation_validity": round(citation_valid / len(cases), 4),
                "abstention_rate": round(abstentions / len(cases), 4),
                "correct_abstention_rate": round(correct_abstentions / 10, 4),
                "latency_ms_p50": round(p50, 2),
                "latency_ms_p95": round(p95, 2),
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
