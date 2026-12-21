"""Phase 3 unit tests: LangChain claim extraction, research planning, chunk offsets, dedup."""

from __future__ import annotations

import pytest

from app.ai.llm import LlmUnavailableError
from app.ai.rag import chunk_text_with_offsets, deduplicate_and_rerank_evidence
from app.config import Settings
from app.services.claims import extract_claims, plan_research_queries


def test_chunk_text_with_offsets_preserves_exact_spans() -> None:
    text = ("Sentence one about municipal transit policy. " * 30).strip()
    chunks = chunk_text_with_offsets(text, chunk_size=300, chunk_overlap=50)
    assert len(chunks) >= 3
    for chunk in chunks:
        assert text[chunk.start_offset : chunk.end_offset] == chunk.text
        assert chunk.locator.startswith(f"chunk:{chunk.ordinal};chars:")
        assert len(chunk.content_hash) == 64


def test_deduplicate_and_rerank_evidence() -> None:
    records = [
        {
            "evidence_id": "1",
            "passage": "Adult bus fares remain $2.25 according to Metro Board.",
            "canonical_url": "https://example.org/a",
            "retrieval_score": 0.85,
            "fetch_status": "ok",
        },
        {
            "evidence_id": "2",
            "passage": "Adult bus fares remain $2.25 according to Metro Board.",
            "canonical_url": "https://example.org/a",
            "retrieval_score": 0.80,
            "fetch_status": "ok",
        },
        {
            "evidence_id": "3",
            "passage": "Unrelated weather forecast for coastal region.",
            "canonical_url": "https://example.org/b",
            "retrieval_score": 0.70,
            "fetch_status": "ok",
        },
    ]
    ranked = deduplicate_and_rerank_evidence("adult bus fares Metro Board", records)
    assert len(ranked) == 2
    assert ranked[0]["evidence_id"] == "1"


@pytest.mark.asyncio
async def test_claim_extraction_and_live_mode_fail_closed() -> None:
    demo_settings = Settings(app_env="test", app_mode="demo", max_claims=5)
    multi = (
        "Harbor District built a 12 MW solar microgrid in April 2026. "
        "The battery array provides 6 hours of backup power. "
        "I think this is the best energy project ever. "
        "Claim four happened in 2025. "
        "Claim five happened in 2024. "
        "Claim six happened in 2023. "
        "Claim seven happened in 2022."
    )
    extracted = await extract_claims(input_text=multi, settings=demo_settings)
    assert len(extracted.claims) == 5
    assert extracted.truncated is True
    assert extracted.claims[0].checkable is True
    assert extracted.claims[2].checkable is False  # Opinion separated

    plan = await plan_research_queries(
        claims=[c.model_dump() for c in extracted.claims if c.checkable][:2],
        settings=demo_settings,
    )
    assert len(plan.plans) == 2
    assert 2 <= len(plan.plans[0].queries) <= 3

    # Live mode without GROQ_API_KEY must raise LlmUnavailableError (no silent demo fallback)
    live_settings = Settings(
        app_env="test",
        app_mode="live",
        supabase_jwt_secret="live-hmac-secret-key-at-least-32-bytes-long",
        groq_api_key="",
    )
    with pytest.raises(LlmUnavailableError):
        await extract_claims(input_text="Test claim.", settings=live_settings)


def test_explicit_offline_embedding_fallback_and_live_guard(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.ai.ml.embeddings import EmbeddingModelUnavailableError, embed_passages

    monkeypatch.setenv("VERILENS_OFFLINE_HASH_EMBEDDINGS", "1")
    demo_settings = Settings(app_env="test", app_mode="demo")
    vecs, rev = embed_passages(["Transit board extended youth passes."], demo_settings)
    assert rev == "offline-hash-64"
    assert len(vecs) == 1
    assert len(vecs[0]) == 64

    live_settings = Settings(
        app_env="test",
        app_mode="live",
        supabase_jwt_secret="live-hmac-secret-key-at-least-32-bytes-long",
    )
    with pytest.raises(EmbeddingModelUnavailableError):
        embed_passages(["Transit board extended youth passes."], live_settings)
