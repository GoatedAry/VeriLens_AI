"""Targeted regression tests for Phase 5 security hardening fixes."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.auth.jwt import AuthVerificationError, verify_bearer_token
from app.config import Settings
from app.main import create_app
from app.services.reports import _safe_report_url, render_report_html
from app.services.storage import SupabaseStorageBackend
from mcp_servers.knowledge.server import _get_chroma_client


def test_html_report_blocks_dangerous_href_schemes() -> None:
    assert _safe_report_url("javascript:alert(1)") is None
    assert _safe_report_url("data:text/html,<script>alert(1)</script>") is None
    assert _safe_report_url("vbscript:msgbox(1)") is None
    assert _safe_report_url("https://user:pass@example.com/a") is None
    assert _safe_report_url("https://example.com/report") == "https://example.com/report"

    html_out = render_report_html(
        {
            "investigation_id": "00000000-0000-0000-0000-000000000001",
            "version": 1,
            "generated_at": "2026-12-23T00:00:00Z",
            "input_type": "text",
            "sha256": "abc",
            "input_summary": "summary",
            "claims": [
                {
                    "claim": {"ordinal": 1, "normalized_claim": "test"},
                    "verdict": {"label": "supported", "rationale": "ok", "limitations": []},
                    "evidence": [
                        {
                            "title": "Bad link",
                            "origin_group": "bad",
                            "locator": "c0",
                            "passage": "p",
                            "canonical_url": "javascript:alert(1)",
                        }
                    ],
                }
            ],
            "methodology": [],
            "limitations": [],
        }
    )
    assert "javascript:" not in html_out.lower()
    assert 'href="' not in html_out.lower()


def test_rate_limiter_not_bypassed_by_rotating_auth_headers_and_security_headers() -> None:
    cfg = Settings(
        app_env="test",
        app_mode="demo",
        rate_limit_requests_per_minute=5,
        demo_auth_secret="test-demo-secret-32-bytes-minimum-key",
        mcp_internal_auth_secret="test-mcp-secret-32-bytes-minimum-key",
    )
    from app.db import get_db

    app = create_app(cfg)
    app.dependency_overrides[get_db] = lambda: iter([None])
    client = TestClient(app)
    statuses = []
    for i in range(6):
        resp = client.get(
            "/api/v1/investigations",
            headers={"Authorization": f"Bearer bogus-{i}"},
        )
        statuses.append(resp.status_code)
        if i == 0:
            assert resp.headers.get("X-Content-Type-Options") == "nosniff"
            assert resp.headers.get("X-Frame-Options") == "DENY"
            assert resp.headers.get("Referrer-Policy") == "no-referrer"
    assert statuses[-1] == 429


def test_supabase_storage_rejects_traversal_keys() -> None:
    backend = SupabaseStorageBackend("https://example.supabase.co", "key", "bucket")
    for bad in ("", "../secret", "uploads/../other", "/abs", "a\\..\\b", "a\x00b"):
        with pytest.raises(ValueError):
            backend._validate_key(bad)
    assert backend._validate_key("uploads/abc/file.png") == "uploads/abc/file.png"


def test_jwt_production_requires_issuer_and_rejects_unexpected_alg() -> None:
    import jwt

    cfg = Settings(
        app_env="production",
        app_mode="live",
        database_url="postgresql://u:p@localhost/db",
        demo_auth_secret="prod-demo-secret-not-default-32bytes",
        mcp_internal_auth_secret="prod-mcp-secret-not-default-32bytes",
        supabase_jwt_secret="prod-supabase-hs256-secret-32bytes",
        supabase_url="",
        supabase_jwt_issuer="",
        supabase_jwks_url="",
    )
    tok = jwt.encode({"sub": "u1", "exp": 4102444800}, cfg.supabase_jwt_secret, algorithm="HS256")
    with pytest.raises(AuthVerificationError, match="issuer"):
        verify_bearer_token(tok, cfg)

    tok_bad_alg = jwt.encode(
        {"sub": "u1", "exp": 4102444800},
        "test-hs384-secret-key-at-least-forty-eight-bytes-long",
        algorithm="HS384",
    )
    cfg_with_iss = cfg.model_copy(update={"supabase_jwt_issuer": "https://example.supabase.co/auth/v1"})
    with pytest.raises(AuthVerificationError):
        verify_bearer_token(tok_bad_alg, cfg_with_iss)


def test_knowledge_chroma_http_preserves_ssl(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, object] = {}

    class _FakeHttpClient:
        def __init__(self, *, host: str, port: int, ssl: bool = False) -> None:
            captured["host"] = host
            captured["port"] = port
            captured["ssl"] = ssl

    import mcp_servers.knowledge.server as ks

    monkeypatch.setattr(ks.chromadb, "HttpClient", _FakeHttpClient)
    cfg = Settings(
        app_env="test",
        app_mode="demo",
        chroma_mode="http",
        chroma_endpoint="https://chroma.internal:8443",
    )
    _get_chroma_client(cfg)
    assert captured == {"host": "chroma.internal", "port": 8443, "ssl": True}


def test_is_synthetic_label_handles_underscores() -> None:
    from app.ai.ml.images import _is_synthetic_label

    assert _is_synthetic_label("ai_generated") is True
    assert _is_synthetic_label("fake-image") is True
    assert _is_synthetic_label("human_portrait") is False
    assert _is_synthetic_label("main_street") is False


async def test_verifier_drops_auxiliary_support_without_direct_contradiction(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from contextlib import nullcontext
    from types import SimpleNamespace

    import app.ai.graph.nodes.verifier as verifier_mod
    from app.ai.graph.nodes.verifier import verifier_node

    class _DummyDB:
        def get(self, *_args: object, **_kwargs: object) -> None:
            return None

        def commit(self) -> None:
            return None

    monkeypatch.setattr(verifier_mod, "append_event", lambda *args, **kwargs: None)
    ctx = SimpleNamespace(
        settings=SimpleNamespace(max_additional_research=0, max_tool_calls=60),
        session_factory=lambda: nullcontext(_DummyDB()),
        toolkit=SimpleNamespace(ctx=SimpleNamespace(tool_calls_used=0)),
    )
    state = {
        "investigation_id": "00000000-0000-0000-0000-000000000001",
        "claims": [{"id": "c1", "normalized_claim": "Claim", "checkable": True}],
        "evidence_records": [
            {
                "evidence_id": "e1",
                "origin_group": "org-a",
                "content_hash": "h1",
                "passage": "Some related text.",
            }
        ],
        "claim_analyses": {
            "c1": {
                "candidate_label": "partially_supported",
                "rationale": "r",
                "context_conflicts": [],
                "limitations": [],
                "assessments": [
                    {"evidence_id": "e1", "stance": "supports", "relevance": 0.7, "note": "n"}
                ],
            }
        },
        "nli_results": {
            "c1": [
                {
                    "evidence_id": "e1",
                    "label": "neutral",
                    "probabilities": {"neutral": 0.8},
                    "semantic_score": 0.7,
                    "partial_support_score": 0.85,
                }
            ]
        },
        "research_pass": 1,
        "max_additional_research": 0,
    }
    out = await verifier_node(state, ctx=ctx)  # type: ignore[arg-type]
    assert out["verdicts"]["c1"]["label"] == "insufficient_evidence"
    assert out["verdicts"]["c1"]["supporting_evidence_ids"] == []

