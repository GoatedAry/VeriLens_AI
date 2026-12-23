"""Phase 2 ML regression tests: abstention, verifier fencing, RAG diversity, image honesty."""

from __future__ import annotations

import builtins
import json
import sys
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest
import torch

from app.ai.graph.nodes.analysis import _demo_analyze_claim, _is_absence_of_evidence_passage
from app.ai.graph.nodes.verifier import _independent_source_count, verifier_node
from app.ai.graph.state import GraphRuntimeContext, InvestigationState
from app.ai.ml import images as ml_images
from app.ai.ml.embeddings import resolve_cached_hf_revision
from app.ai.ml.nli import NliModelUnavailableError, score_nli_pairs
from app.ai.rag import (
    _lexical_overlap,
    chunk_text_with_offsets,
    deduplicate_and_rerank_evidence,
)
from app.config import Settings
from app.db import get_session_factory
from app.models.entities import Investigation, Profile
from app.schemas.common import InvestigationStatus, VerdictLabel
from mcp_servers.knowledge import server as knowledge_server


def _analyze(claim: str, evidence: list[dict[str, Any]]) -> Any:
    return _demo_analyze_claim(
        {
            "claim_id": "c-test",
            "claim_text": claim,
            "evidence_json": json.dumps(evidence),
        }
    )


def test_absence_detection_handles_silence_without_suppressing_factual_only_refutations() -> None:
    assert _is_absence_of_evidence_passage(
        "The annual budget summary is silent on autonomous snowplows."
    )
    assert _is_absence_of_evidence_passage(
        "State lobbying totals fall outside the scope of the fiber deployment release."
    )
    assert _is_absence_of_evidence_passage(
        "The published ledger does not address arctic marine mammals."
    )
    # Real factual refutations using 'only' MUST NOT be treated as absence of evidence!
    assert not _is_absence_of_evidence_passage(
        "Ordinance 44 restricts single-use plastic checkout bags only; paper bags remain permitted."
    )
    assert not _is_absence_of_evidence_passage(
        "Official recall notices cover undeclared walnuts only; tests detected no salmonella."
    )
    assert not _is_absence_of_evidence_passage(
        "Municipal policy provides free museum entry on the first Sunday only."
    )
    assert not _is_absence_of_evidence_passage(
        "The benefits plan does not cover dental treatment."
    )


def test_analyzer_abstains_on_low_relevance_low_confidence_and_silence() -> None:
    # 1. Low semantic relevance blocks false contradiction from entity coincidence
    low_rel = _analyze(
        "Maple City approved a subterranean maglev link.",
        [
            {
                "evidence_id": "ev-1",
                "passage": "Maple City updated playground surfacing rules.",
                "nli_label": "contradiction",
                "nli_probabilities": {"entailment": 0.01, "contradiction": 0.98, "neutral": 0.01},
                "retrieval_score": 0.70,
                "semantic_score": 0.18,
            }
        ],
    )
    assert low_rel.candidate_label == "insufficient_evidence"

    # 2. Low NLI confidence abstains honestly with uncertainty limitation
    low_conf = _analyze(
        "Metro Transit expanded bus service.",
        [
            {
                "evidence_id": "ev-1",
                "passage": "Metro Transit reviewed seasonal route adjustments.",
                "nli_label": "contradiction",
                "nli_probabilities": {"entailment": 0.15, "contradiction": 0.48, "neutral": 0.37},
                "retrieval_score": 0.80,
                "semantic_score": 0.80,
            }
        ],
    )
    assert low_conf.candidate_label == "insufficient_evidence"
    assert any("confidence" in lim.lower() for lim in low_conf.limitations)

    # 3. Auxiliary context mismatch separates misleading_context from direct contradiction
    ctx_out = _analyze(
        "Photo shows Harbor fire in 2026.",
        [
            {
                "evidence_id": "ev-1",
                "passage": "Harbor warehouse fire footage was taken in 2021, not 2026.",
                "nli_label": "contradiction",
                "nli_probabilities": {"entailment": 0.0, "contradiction": 0.99, "neutral": 0.01},
                "retrieval_score": 0.72,
                "semantic_score": 0.72,
                "context_mismatch_score": 0.94,
            }
        ],
    )
    assert ctx_out.candidate_label == "misleading_context"
    assert ctx_out.assessments[0].stance == "context"

    # 4. Partial support only fires alongside a direct contradiction, never standalone
    standalone_ps = _analyze(
        "City is testing robotic sorters.",
        [
            {
                "evidence_id": "ev-1",
                "passage": "City is reviewing modernization options without naming equipment.",
                "nli_label": "neutral",
                "nli_probabilities": {"entailment": 0.02, "contradiction": 0.01, "neutral": 0.97},
                "retrieval_score": 0.70,
                "semantic_score": 0.70,
                "partial_support_score": 0.71,
            }
        ],
    )
    assert standalone_ps.candidate_label == "insufficient_evidence"

    conflict_ps = _analyze(
        "Substation finished ahead of schedule in 2025.",
        [
            {
                "evidence_id": "ev-1",
                "passage": "County announced substation finished ahead of schedule.",
                "nli_label": "neutral",
                "nli_probabilities": {"entailment": 0.03, "contradiction": 0.0, "neutral": 0.97},
                "retrieval_score": 0.78,
                "semantic_score": 0.78,
                "partial_support_score": 0.65,
            },
            {
                "evidence_id": "ev-2",
                "passage": "Audit found substation missed its 2025 deadline.",
                "nli_label": "contradiction",
                "nli_probabilities": {"entailment": 0.0, "contradiction": 0.99, "neutral": 0.01},
                "retrieval_score": 0.82,
                "semantic_score": 0.82,
                "context_mismatch_score": 0.08,
            },
        ],
    )
    assert conflict_ps.candidate_label == "partially_supported"


def test_independent_source_count_excludes_syndicated_duplicates() -> None:
    ev_by_id = {
        "e1": {
            "origin_group": "wire-a",
            "content_hash": "hash-same",
            "passage": "Zephyr-4 launched cleanly on March 14, 2025.",
        },
        "e2": {
            "origin_group": "mirror-b",
            "content_hash": "hash-same",
            "passage": "Zephyr-4 launched cleanly on March 14, 2025.",
        },
        "e3": {
            "origin_group": "independent-c",
            "content_hash": "hash-different",
            "passage": "Separate tracking station verified Zephyr-4 orbital insertion.",
        },
    }
    assert _independent_source_count(["e1", "e2"], ev_by_id) == 1
    assert _independent_source_count(["e1", "e3"], ev_by_id) == 2


@pytest.mark.asyncio
async def test_verifier_fences_fabrications_duplicates_and_nli_mismatches(
    pg_test_env: dict[str, str],
    test_settings: Settings,
) -> None:
    factory = get_session_factory(test_settings)
    inv_id = uuid4()
    with factory() as db:
        if db.get(Profile, "p2-ver-user") is None:
            db.add(Profile(user_id="p2-ver-user", display_name="Verifier Test", role="user"))
        db.add(
            Investigation(
                id=inv_id,
                owner_id="p2-ver-user",
                input_type="text",
                input_text="Phase 2 verifier regression claim.",
                status=InvestigationStatus.RUNNING.value,
                stage="verifier",
                mode="demo",
            )
        )
        db.commit()

    class _FakeCtx:
        tool_calls_used = 1

    class _FakeTk:
        ctx = _FakeCtx()

    ctx = GraphRuntimeContext(
        settings=test_settings,
        session_factory=factory,
        toolkit=_FakeTk(),  # type: ignore[arg-type]
    )

    # 1. Context conflict with ONLY fabricated evidence IDs cannot produce misleading_context
    state_fab: InvestigationState = {
        "investigation_id": str(inv_id),
        "mode": "demo",
        "claims": [{"id": "c1", "normalized_claim": "Claim", "checkable": True}],
        "evidence_records": [],
        "nli_results": {},
        "claim_analyses": {
            "c1": {
                "candidate_label": "misleading_context",
                "context_conflicts": ["Forged mismatch"],
                "assessments": [
                    {"evidence_id": "fake-id", "stance": "context", "relevance": 0.9, "note": "x"}
                ],
            }
        },
        "research_pass": 3,
        "max_additional_research": 2,
    }
    res_fab = await verifier_node(state_fab, ctx=ctx)
    assert res_fab["verdicts"]["c1"]["label"] == VerdictLabel.INSUFFICIENT_EVIDENCE.value

    # 2. Symmetric NLI mismatch: 'contradicts' against 'entailment' is downgraded to context
    state_sym: InvestigationState = {
        "investigation_id": str(inv_id),
        "mode": "demo",
        "claims": [{"id": "c2", "normalized_claim": "Claim", "checkable": True}],
        "evidence_records": [
            {
                "evidence_id": "ev-real",
                "origin_group": "src-a",
                "content_hash": "h1",
                "passage": "Supporting passage.",
            }
        ],
        "nli_results": {
            "c2": [
                {
                    "evidence_id": "ev-real",
                    "label": "entailment",
                    "probabilities": {"entailment": 0.95, "contradiction": 0.02, "neutral": 0.03},
                }
            ]
        },
        "claim_analyses": {
            "c2": {
                "candidate_label": "contradicted",
                "assessments": [
                    {
                        "evidence_id": "ev-real",
                        "stance": "contradicts",
                        "relevance": 0.9,
                        "note": "wrong",
                    }
                ],
            }
        },
        "research_pass": 3,
        "max_additional_research": 2,
    }
    res_sym = await verifier_node(state_sym, ctx=ctx)
    assert res_sym["verdicts"]["c2"]["label"] == VerdictLabel.INSUFFICIENT_EVIDENCE.value
    assert res_sym["verdicts"]["c2"]["contradictory_evidence_ids"] == []

    # 3. Syndicated duplicates across different origin_groups still emit single-source limitation
    state_dup: InvestigationState = {
        "investigation_id": str(inv_id),
        "mode": "demo",
        "claims": [{"id": "c3", "normalized_claim": "Claim", "checkable": True}],
        "evidence_records": [
            {"evidence_id": "e1", "origin_group": "wire-1", "content_hash": "same-hash"},
            {"evidence_id": "e2", "origin_group": "mirror-2", "content_hash": "same-hash"},
        ],
        "nli_results": {
            "c3": [
                {
                    "evidence_id": "e1",
                    "label": "entailment",
                    "probabilities": {"entailment": 0.92, "contradiction": 0.01, "neutral": 0.07},
                },
                {
                    "evidence_id": "e2",
                    "label": "entailment",
                    "probabilities": {"entailment": 0.92, "contradiction": 0.01, "neutral": 0.07},
                },
            ]
        },
        "claim_analyses": {
            "c3": {
                "candidate_label": "supported",
                "assessments": [
                    {"evidence_id": "e1", "stance": "supports", "relevance": 0.85, "note": "ok"},
                    {"evidence_id": "e2", "stance": "supports", "relevance": 0.84, "note": "dup"},
                ],
            }
        },
        "research_pass": 3,
        "max_additional_research": 2,
    }
    res_dup = await verifier_node(state_dup, ctx=ctx)
    assert res_dup["verdicts"]["c3"]["label"] == VerdictLabel.SUPPORTED.value
    assert any(
        "single independent source" in lim for lim in res_dup["verdicts"]["c3"]["limitations"]
    )

    with factory() as db:
        leftover = db.get(Investigation, inv_id)
        if leftover is not None:
            db.delete(leftover)
            db.commit()


def test_rag_dedup_stopwords_diversity_and_chunk_offsets() -> None:
    assert _lexical_overlap("the and for with", "the and for with") == 0.0
    assert _lexical_overlap("solar microgrid hospitals", "Solar microgrid serves hospitals.") == 1.0

    records = [
        {
            "evidence_id": "a1",
            "passage": "Solar microgrid serves three hospitals!",
            "origin_group": "origin-a",
            "canonical_url": "https://a.example/1",
            "retrieval_score": 0.90,
        },
        {
            "evidence_id": "a1-dup",
            "passage": "  solar   microgrid\nserves three hospitals!  ",
            "origin_group": "origin-mirror",
            "canonical_url": "https://mirror.example/1",
            "retrieval_score": 0.89,
        },
        {
            "evidence_id": "a2",
            "passage": "Additional battery specs from the same municipal bulletin.",
            "origin_group": "origin-a",
            "canonical_url": "https://a.example/2",
            "retrieval_score": 0.80,
        },
        {
            "evidence_id": "b1",
            "passage": "Independent audit verifies the hospital microgrid cost.",
            "origin_group": "origin-b",
            "canonical_url": "https://b.example/1",
            "retrieval_score": 0.75,
        },
    ]
    ranked = deduplicate_and_rerank_evidence("solar microgrid hospitals", records, max_records=4)
    ids = [r["evidence_id"] for r in ranked]
    assert "a1-dup" not in ids  # near-duplicate collapsed
    assert ids[0] == "a1"
    assert ids[1] == "b1"  # origin diversity promotes independent source ahead of second a-chunk
    assert "semantic_score" in ranked[0]

    repeated = "Repeated paragraph content. " * 20
    chunks = chunk_text_with_offsets(repeated.strip(), chunk_size=120, chunk_overlap=0)
    assert len(chunks) >= 2
    assert chunks[1].start_offset > chunks[0].start_offset

    # Meaning-bearing numeric signs and Unicode must remain distinct during deduplication
    signed_recs = [
        {
            "evidence_id": "neg",
            "passage": "The temperature was -5 degrees.",
            "retrieval_score": 0.9,
        },
        {
            "evidence_id": "pos",
            "passage": "The temperature was 5 degrees.",
            "retrieval_score": 0.8,
        },
    ]
    assert len(deduplicate_and_rerank_evidence("temperature degrees", signed_recs)) == 2


def test_image_classifier_word_boundary_and_honest_unvalidated_calibration(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import io

    from PIL import Image

    assert ml_images._is_synthetic_label("artificial") is True
    assert ml_images._is_synthetic_label("ai-generated") is True
    assert ml_images._is_synthetic_label("portrait") is False
    assert ml_images._is_synthetic_label("plain") is False
    assert ml_images._is_synthetic_label("human") is False

    buf = io.BytesIO()
    Image.new("RGB", (32, 32), color=(20, 40, 60)).save(buf, format="PNG")
    raw_png = buf.getvalue()

    class _FakeProc:
        def __call__(self, images: Any, return_tensors: str = "pt") -> dict[str, torch.Tensor]:
            return {"pixel_values": torch.zeros((1, 3, 32, 32))}

    class _FakeModel:
        def __call__(self, **kwargs: Any) -> Any:
            return SimpleNamespace(logits=torch.tensor([[1.0, 0.0]]))

    ml_images._load_calibration_profile.cache_clear()
    monkeypatch.setattr(
        ml_images,
        "_load_image_classifier",
        lambda model_name, device: (
            _FakeProc(),
            _FakeModel(),
            {0: "artificial", 1: "human"},
            f"{model_name}@c7e223baf11b",
        ),
    )
    cfg = Settings(
        app_env="test",
        app_mode="demo",
        enable_image_classifier=True,
        image_classifier_model="umm-maybe/AI-image-detector",
    )
    pred = ml_images.classify_synthetic_image(raw_png, cfg)
    # Matching placeholder profile MUST NOT claim calibrated=True
    assert pred["calibrated"] is False
    assert pred["experimental"] is True
    assert pred["calibration_status"] == "unvalidated"

    sha = resolve_cached_hf_revision("sentence-transformers/all-MiniLM-L6-v2", fallback="unknown")
    assert sha != "unknown" and len(sha) >= 12


def test_live_and_production_forbid_nli_and_embedding_silent_fallbacks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    live_cfg = Settings(
        app_env="test",
        app_mode="live",
        supabase_jwt_secret="live-hmac-secret-key-at-least-32-bytes-long",
    )
    monkeypatch.setenv("VERILENS_OFFLINE_LEXICAL_NLI", "1")
    with pytest.raises(NliModelUnavailableError):
        score_nli_pairs([("a", "b")], live_cfg)
    monkeypatch.delenv("VERILENS_OFFLINE_LEXICAL_NLI", raising=False)

    # Simulate broken sentence_transformers import inside knowledge._embed_texts
    real_import = builtins.__import__

    def fake_import(name: str, *args: Any, **kwargs: Any) -> Any:
        if name == "app.ai.ml.embeddings":
            raise ImportError("simulated missing embeddings module")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    monkeypatch.delitem(sys.modules, "app.ai.ml.embeddings", raising=False)
    with pytest.raises(ImportError):
        knowledge_server._embed_texts(["test"], live_cfg)
