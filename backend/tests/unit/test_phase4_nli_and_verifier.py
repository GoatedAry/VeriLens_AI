"""Phase 4 unit tests: NLI label mapping, verifier citation stripping, and routing bounds."""

from __future__ import annotations

from uuid import uuid4

import pytest

from app.ai.graph.nodes.verifier import verifier_node
from app.ai.graph.state import GraphRuntimeContext, InvestigationState
from app.ai.ml.nli import _canonical_nli_label
from app.config import Settings
from app.db import get_session_factory
from app.models.entities import Investigation, Profile
from app.schemas.common import InvestigationStatus, VerdictLabel


def test_nli_canonical_label_mapping() -> None:
    assert _canonical_nli_label("ENTAILMENT") == "entailment"
    assert _canonical_nli_label("LABEL_0") == "neutral"
    assert _canonical_nli_label("contradiction") == "contradiction"
    assert _canonical_nli_label("not_entailment") == "neutral"
    assert _canonical_nli_label("entailment") == "entailment"
    assert _canonical_nli_label("neutral") == "neutral"


@pytest.mark.asyncio
async def test_verifier_strips_invented_citations_and_enforces_retry_bound(
    pg_test_env: dict[str, str],
    test_settings: Settings,
) -> None:
    factory = get_session_factory(test_settings)
    inv_id = uuid4()
    with factory() as db:
        if db.get(Profile, "v-unit-user") is None:
            db.add(Profile(user_id="v-unit-user", display_name="v-unit-user", role="user"))
        db.add(
            Investigation(
                id=inv_id,
                owner_id="v-unit-user",
                input_type="text",
                input_text="Test claim",
                status=InvestigationStatus.RUNNING.value,
                stage="verifier",
                mode="demo",
            )
        )
        db.commit()

    class _FakeCtx:
        tool_calls_used = 5

    class _FakeToolkit:
        ctx = _FakeCtx()

    ctx = GraphRuntimeContext(
        settings=test_settings,
        session_factory=factory,
        toolkit=_FakeToolkit(),  # type: ignore[arg-type]
    )
    state: InvestigationState = {
        "investigation_id": str(inv_id),
        "mode": "demo",
        "claims": [{"id": "c1", "normalized_claim": "Test claim", "checkable": True}],
        "evidence_records": [],
        "nli_results": {},
        "claim_analyses": {
            "c1": {
                "candidate_label": "supported",
                "rationale": "Hallucinated ID",
                "assessments": [
                    {
                        "evidence_id": "invented-ev-id-999",
                        "stance": "supports",
                        "relevance": 0.99,
                        "note": "fake",
                    }
                ],
            }
        },
        "research_pass": 3,
        "max_additional_research": 2,
    }

    res = await verifier_node(state, ctx=ctx)
    verdict = res["verdicts"]["c1"]
    assert verdict["label"] == VerdictLabel.INSUFFICIENT_EVIDENCE.value
    assert verdict["supporting_evidence_ids"] == []
    assert res["needs_more_research"] is False
    assert res["next_route"] == "report"
