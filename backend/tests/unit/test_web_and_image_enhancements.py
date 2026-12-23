"""Unit tests for Tavily extract fallback and synthetic-image classifier."""

from __future__ import annotations

import io
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest
import torch
from PIL import Image

from app.ai.graph.nodes.analysis import _demo_analyze_claim
from app.ai.ml import images as ml_images
from app.config import Settings
from app.services.url_safety import UnsafeUrlError, safe_fetch_public_url
from mcp_servers.common.auth import McpScope
from mcp_servers.image_forensics import server as image_server
from mcp_servers.web_research import server as web_server


@pytest.mark.asyncio
async def test_fetch_article_uses_tavily_fallback_on_403(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    live_settings = Settings(
        app_env="test",
        app_mode="live",
        tavily_api_key="test-tavily-key",
        supabase_jwt_secret="test-jwt-secret-1234567890-extra-bytes",
    )
    monkeypatch.setattr(web_server, "get_settings", lambda: live_settings)
    monkeypatch.setattr(
        web_server,
        "get_verified_scope",
        lambda **_: McpScope(
            actor_id="user-1",
            investigation_id=str(uuid4()),
            allowed_server="web_research",
            allowed_tools=("fetch_article",),
            trace_id="trace-1",
            mode="live",
        ),
    )
    monkeypatch.setattr(
        web_server,
        "assert_safe_public_url",
        lambda url, allow_demo_local=False: url,
    )

    async def fake_fetch(url: str, **_kwargs: Any) -> Any:
        return SimpleNamespace(
            requested_url=url,
            final_url=url,
            status_code=403,
            content_type="text/html",
            text="Forbidden",
            truncated=False,
        )

    monkeypatch.setattr(web_server, "safe_fetch_public_url", fake_fetch)

    class FakeTavilyClient:
        def __init__(self, api_key: str) -> None:
            self.api_key = api_key

        def extract(
            self, urls: list[str], format: str = "text", **_kwargs: Any
        ) -> dict[str, Any]:
            return {
                "results": [
                    {
                        "url": urls[0],
                        "title": "Public Report",
                        "raw_content": "Extracted public article body via Tavily.",
                    }
                ]
            }

    monkeypatch.setattr(web_server, "TavilyClient", FakeTavilyClient)

    res = await web_server.fetch_article("https://protected.example/report")
    assert res["status"] == "ok"
    assert res["data"]["text"] == "Extracted public article body via Tavily."
    assert any("Tavily extract fallback" in w for w in res["warnings"])


@pytest.mark.asyncio
async def test_fetch_article_still_blocks_unsafe_url_before_tavily(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    live_settings = Settings(
        app_env="test",
        app_mode="live",
        tavily_api_key="test-tavily-key",
        supabase_jwt_secret="test-jwt-secret-1234567890-extra-bytes",
    )
    monkeypatch.setattr(web_server, "get_settings", lambda: live_settings)
    monkeypatch.setattr(
        web_server,
        "get_verified_scope",
        lambda **_: McpScope(
            actor_id="user-1",
            investigation_id=str(uuid4()),
            allowed_server="web_research",
            allowed_tools=("fetch_article",),
            trace_id="trace-2",
            mode="live",
        ),
    )

    def raise_unsafe(url: str, allow_demo_local: bool = False) -> str:
        raise UnsafeUrlError("Local hostnames are forbidden.")

    monkeypatch.setattr(web_server, "assert_safe_public_url", raise_unsafe)

    res = await web_server.fetch_article("http://127.0.0.1/admin")
    assert res["status"] == "error"
    assert res["error"]["code"] == "unsafe_url"


@pytest.mark.asyncio
async def test_classify_and_detect_synthetic_image_enabled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    buf = io.BytesIO()
    Image.new("RGB", (32, 32), color=(120, 140, 160)).save(buf, format="PNG")
    raw_png = buf.getvalue()

    class FakeProcessor:
        def __call__(self, images: Any, return_tensors: str = "pt") -> dict[str, torch.Tensor]:
            return {"pixel_values": torch.zeros((1, 3, 32, 32))}

    class FakeModel:
        def __call__(self, **kwargs: Any) -> Any:
            # Index 0 = artificial (logit 2.0), Index 1 = human (logit 0.0)
            return SimpleNamespace(logits=torch.tensor([[2.0, 0.0]]))

    monkeypatch.setattr(
        ml_images,
        "_load_image_classifier",
        lambda model_name, device: (
            FakeProcessor(),
            FakeModel(),
            {0: "artificial", 1: "human"},
            f"{model_name}@test",
        ),
    )

    enabled_settings = Settings(
        app_env="test",
        app_mode="demo",
        enable_image_classifier=True,
        image_classifier_model="umm-maybe/AI-image-detector",
    )
    monkeypatch.setattr(image_server, "get_settings", lambda: enabled_settings)
    monkeypatch.setattr(
        image_server,
        "get_verified_scope",
        lambda **_: McpScope(
            actor_id="user-1",
            investigation_id=str(uuid4()),
            allowed_server="image_forensics",
            allowed_tools=("detect_synthetic_image",),
            trace_id="trace-3",
            mode="demo",
        ),
    )
    monkeypatch.setattr(
        image_server,
        "_load_scoped_image_bytes",
        lambda image_id, actor_id: (SimpleNamespace(id=uuid4()), raw_png),
    )

    res = await image_server.detect_synthetic_image(str(uuid4()))
    assert res["status"] == "ok"
    assert res["data"]["status"] == "evaluated"
    assert res["data"]["label"] == "synthetic"
    assert res["data"]["score"] > 0.8
    assert res["data"]["model_revision"] == "umm-maybe/AI-image-detector@test"


def test_nli_absence_passage_abstains_instead_of_contradicting() -> None:
    import json

    out = _demo_analyze_claim(
        {
            "claim_id": "c-1",
            "claim_text": "City Hall installed quantum traffic lights on Elm Street.",
            "evidence_json": json.dumps(
                [
                    {
                        "evidence_id": "ev-1",
                        "passage": (
                            "Retrieved municipal traffic budgets make no mention of "
                            "quantum traffic signals."
                        ),
                        "nli_label": "contradiction",
                        "retrieval_score": 0.85,
                    }
                ]
            ),
        }
    )
    assert out.candidate_label == "insufficient_evidence"
    assert out.assessments[0].stance == "neutral"


def test_extract_pdf_article_from_reportlab_bytes() -> None:
    from reportlab.pdfgen import canvas

    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    c.setTitle("Municipal Transit Report")
    c.drawString(72, 720, "Standard adult bus fares remain $2.25.")
    c.save()

    extracted = web_server._extract_pdf_article(buf.getvalue(), "https://example.org/report.pdf")
    assert extracted["fetch_status"] == "ok"
    assert extracted["title"] == "Municipal Transit Report"
    assert "Standard adult bus fares remain $2.25." in extracted["text"]


def test_extract_pdf_edge_cases_malformed_encrypted_empty_oversized() -> None:
    from pypdf import PdfWriter

    # 1. Malformed bytes
    malformed = web_server._extract_pdf_article(b"not-a-pdf-at-all", "https://example.org/bad.pdf")
    assert malformed["fetch_status"] == "empty"
    assert malformed["text"] == ""

    # 2. Empty valid PDF (blank page, no text)
    empty_buf = io.BytesIO()
    empty_writer = PdfWriter()
    empty_writer.add_blank_page(width=200, height=200)
    empty_writer.write(empty_buf)
    empty_res = web_server._extract_pdf_article(empty_buf.getvalue(), "https://example.org/empty.pdf")
    assert empty_res["fetch_status"] == "empty"
    assert empty_res["text"] == ""

    # 3. Encrypted PDF
    enc_buf = io.BytesIO()
    enc_writer = PdfWriter()
    enc_writer.add_blank_page(width=200, height=200)
    enc_writer.encrypt("secret-pw")
    enc_writer.write(enc_buf)
    enc_res = web_server._extract_pdf_article(enc_buf.getvalue(), "https://example.org/enc.pdf")
    assert enc_res["fetch_status"] == "empty"
    assert enc_res["text"] == ""

    # 4. Oversized payload (> max_bytes)
    oversized = b"%PDF-1.4\n" + (b"0" * 2048)
    over_res = web_server._extract_pdf_article(
        oversized, "https://example.org/big.pdf", max_bytes=1024
    )
    assert over_res["fetch_status"] == "empty"
    assert over_res["text"] == ""


def test_pdf_settings_defaults() -> None:
    s = Settings(app_env="test", app_mode="demo")
    assert s.pdf_max_bytes == 20 * 1024 * 1024
    assert s.pdf_extract_timeout_seconds == 60.0
    assert s.pdf_max_pages == 100
    assert s.pdf_max_text_chars == 200_000


@pytest.mark.asyncio
async def test_safe_fetch_public_url_enforces_streaming_pdf_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import socket

    import httpx
    import respx

    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda host, port, type=0: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))
        ],
    )
    payload = b"%PDF-1.4\n" + (b"A" * 4096)
    with respx.mock(assert_all_called=True) as router:
        router.get("https://public.example/large.pdf").mock(
            return_value=httpx.Response(
                200,
                headers={"Content-Type": "application/pdf"},
                content=payload,
            )
        )
        async with httpx.AsyncClient(follow_redirects=False) as client:
            res = await safe_fetch_public_url(
                "https://public.example/large.pdf", pdf_max_bytes=1024, client=client
            )
            assert res.truncated is True
            assert len(res.raw_bytes) == 1024


@pytest.mark.asyncio
async def test_safe_fetch_public_url_allows_pdf(monkeypatch: pytest.MonkeyPatch) -> None:
    import socket

    import httpx
    import respx

    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda host, port, type=0: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))
        ],
    )
    with respx.mock(assert_all_called=True) as router:
        router.get("https://public.example/report.pdf").mock(
            return_value=httpx.Response(
                200,
                headers={"Content-Type": "application/pdf"},
                content=b"%PDF-1.4\n%fake-pdf",
            )
        )
        async with httpx.AsyncClient(follow_redirects=False) as client:
            res = await safe_fetch_public_url("https://public.example/report.pdf", client=client)
            assert res.content_type == "application/pdf"
            assert res.raw_bytes.startswith(b"%PDF-1.4")
