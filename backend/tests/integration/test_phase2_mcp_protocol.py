"""Phase 2 integration tests: real 5-server MCP discovery, protocol calls, scope & failures."""

from __future__ import annotations

import asyncio
import contextlib
import io
import socket
from collections.abc import AsyncGenerator
from typing import Any
from uuid import uuid4

import httpx
import pytest
import pytest_asyncio
import uvicorn
from PIL import Image
from sqlalchemy import select

from app.ai.mcp_client import McpExecutionContext, ScopedMcpToolkit
from app.config import Settings
from app.db import get_session_factory
from app.models.entities import Claim, Investigation, Profile, ToolAudit, Upload
from app.schemas.common import InvestigationStatus, ToolStatus
from mcp_servers.fact_check.server import create_app as create_factcheck_app
from mcp_servers.image_forensics.server import create_app as create_image_app
from mcp_servers.investigations.server import create_app as create_management_app
from mcp_servers.knowledge.server import create_app as create_knowledge_app
from mcp_servers.web_research.server import create_app as create_web_app


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


async def _start_server(app: Any, port: int) -> tuple[uvicorn.Server, asyncio.Task[None]]:
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
    server = uvicorn.Server(config)
    task = asyncio.create_task(server.serve())
    while not server.started:
        await asyncio.sleep(0.05)
    return server, task


@pytest_asyncio.fixture()
async def live_mcp_endpoints(test_settings: Settings) -> AsyncGenerator[dict[str, str], None]:
    """Start all five real FastMCP Streamable HTTP servers on ephemeral ports."""
    apps = {
        "web_research": create_web_app(),
        "fact_check": create_factcheck_app(),
        "knowledge": create_knowledge_app(),
        "image_forensics": create_image_app(),
        "investigations": create_management_app(),
    }
    servers: list[tuple[uvicorn.Server, asyncio.Task[None]]] = []
    endpoints: dict[str, str] = {}
    for name, app in apps.items():
        port = _free_port()
        srv, task = await _start_server(app, port)
        servers.append((srv, task))
        endpoints[name] = f"http://127.0.0.1:{port}/mcp"

    try:
        yield endpoints
    finally:
        for srv, task in servers:
            srv.should_exit = True
            with contextlib.suppress(Exception):
                await asyncio.wait_for(task, timeout=5.0)


@pytest.mark.asyncio
async def test_all_five_mcp_servers_protocol_and_scope_isolation(
    live_mcp_endpoints: dict[str, str],
    test_settings: Settings,
) -> None:
    factory = get_session_factory(test_settings)
    inv_a_id = uuid4()
    inv_b_id = uuid4()
    claim_a_id = uuid4()
    upload_a_id = uuid4()

    # Seed private PNG upload + investigations for User A and User B
    buf = io.BytesIO()
    Image.new("RGB", (40, 40), color=(30, 80, 140)).save(buf, format="PNG")
    from app.services.storage import (
        generate_private_object_key,
        get_storage_backend,
        validate_uploaded_image,
    )

    validated = validate_uploaded_image(buf.getvalue(), test_settings)
    obj_key = generate_private_object_key("mcp-user-a", validated.extension)
    get_storage_backend(test_settings).put_bytes(obj_key, validated.raw_bytes, validated.mime_type)

    with factory() as db:
        for uid in ("mcp-user-a", "mcp-user-b"):
            if db.get(Profile, uid) is None:
                db.add(Profile(user_id=uid, display_name=uid, role="user"))
        db.add(
            Upload(
                id=upload_a_id,
                owner_id="mcp-user-a",
                private_object_key=obj_key,
                mime_type=validated.mime_type,
                sha256=validated.sha256,
                byte_size=validated.byte_size,
                width=validated.width,
                height=validated.height,
                status="ready",
            )
        )
        db.flush()
        db.add(
            Investigation(
                id=inv_a_id,
                owner_id="mcp-user-a",
                input_type="text",
                input_text="Metro bus network will become free for everyone.",
                upload_id=upload_a_id,
                status=InvestigationStatus.RUNNING.value,
                stage="research",
                mode="demo",
            )
        )
        db.add(
            Claim(
                id=claim_a_id,
                investigation_id=inv_a_id,
                ordinal=1,
                original_span="Metro bus network will become free for everyone.",
                normalized_claim="Metro bus network will become free for everyone.",
            )
        )
        db.add(
            Investigation(
                id=inv_b_id,
                owner_id="mcp-user-b",
                input_type="text",
                input_text="Harbor district microgrid claim.",
                status=InvestigationStatus.RUNNING.value,
                stage="research",
                mode="demo",
            )
        )
        db.commit()

    # 1. Verify HTTP endpoint rejects unauthenticated/unscoped MCP calls
    async with httpx.AsyncClient() as raw_http:
        unauth_resp = await raw_http.post(live_mcp_endpoints["web_research"], json={})
        assert unauth_resp.status_code == 403

    # 2. Discover tools from all 5 MCP servers using real MultiServerMCPClient protocol
    ctx_a = McpExecutionContext(
        actor_id="mcp-user-a",
        investigation_id=str(inv_a_id),
        settings=test_settings,
    )
    toolkit_a = ScopedMcpToolkit(ctx_a, endpoints=live_mcp_endpoints, transport="streamable_http")
    discovered = await toolkit_a.discover_and_validate()
    assert len(discovered) == 19

    # 3. Call Web Research MCP
    search_res = await toolkit_a.call_tool(
        "web_research", "search_web", {"query": "Metro bus free fares", "limit": 3}
    )
    assert search_res.status == ToolStatus.OK
    assert len(search_res.data["hits"]) >= 1

    fetch_res = await toolkit_a.call_tool(
        "web_research",
        "fetch_article",
        {"url": "https://demo.verilens.local/articles/transit-fare-2026"},
    )
    assert fetch_res.status == ToolStatus.OK
    assert "standard adult bus fares remain $2.25" in fetch_res.data["text"]

    ssrf_res = await toolkit_a.call_tool(
        "web_research", "fetch_article", {"url": "http://127.0.0.1/admin"}
    )
    assert ssrf_res.status == ToolStatus.ERROR
    assert ssrf_res.error is not None and ssrf_res.error.code == "unsafe_url"

    # 4. Call Fact-Check MCP
    fc_search = await toolkit_a.call_tool(
        "fact_check", "search_fact_checks", {"claim": "Metro city bus network free", "limit": 3}
    )
    assert fc_search.status == ToolStatus.OK
    assert fc_search.data["records"][0]["record_id"] == "fc-demo-001"

    fc_get = await toolkit_a.call_tool(
        "fact_check", "retrieve_fact_check", {"record_id": "fc-demo-001"}
    )
    assert fc_get.status == ToolStatus.OK

    # 5. Call Knowledge & Evidence MCP (index + search + retrieve)
    source_id = str(uuid4())
    idx_res = await toolkit_a.call_tool(
        "knowledge",
        "index_evidence",
        {
            "source_id": source_id,
            "text": fetch_res.data["text"],
            "title": fetch_res.data["title"],
            "canonical_url": fetch_res.data["canonical_url"],
            "origin_group": "metro-civic-record",
        },
    )
    assert idx_res.status == ToolStatus.OK
    ev_id = idx_res.data["indexed_ids"][0]

    ev_search = await toolkit_a.call_tool(
        "knowledge", "search_evidence", {"query": "adult bus fares", "k": 3}
    )
    assert ev_search.status == ToolStatus.OK
    assert len(ev_search.data["records"]) >= 1

    ev_doc = await toolkit_a.call_tool(
        "knowledge", "retrieve_document", {"document_id": ev_id}
    )
    assert ev_doc.status == ToolStatus.OK

    # 6. Call Image Forensics MCP
    meta_res = await toolkit_a.call_tool(
        "image_forensics", "extract_image_metadata", {"image_id": str(upload_a_id)}
    )
    assert meta_res.status == ToolStatus.OK
    assert meta_res.data["width"] == 40

    synth_res = await toolkit_a.call_tool(
        "image_forensics", "detect_synthetic_image", {"image_id": str(upload_a_id)}
    )
    assert synth_res.status == ToolStatus.OK
    assert synth_res.data["status"] == "not_evaluated"

    hash_res = await toolkit_a.call_tool(
        "image_forensics", "find_similar_images", {"image_id": str(upload_a_id), "limit": 3}
    )
    assert hash_res.status == ToolStatus.OK
    assert "phash" in hash_res.data

    # 7. Call Investigation Management MCP
    inv_get = await toolkit_a.call_tool(
        "investigations", "retrieve_investigation", {"investigation_id": str(inv_a_id)}
    )
    assert inv_get.status == ToolStatus.OK

    save_res = await toolkit_a.call_tool(
        "investigations",
        "save_verified_evidence",
        {
            "investigation_id": str(inv_a_id),
            "claim_id": str(claim_a_id),
            "evidence_links": [{"evidence_id": ev_id, "stance": "contradicts"}],
            "verdict": {
                "label": "contradicted",
                "rationale": "Board statement confirms standard adult fares remain $2.25.",
                "supporting_evidence_ids": [],
                "contradictory_evidence_ids": [ev_id],
                "context_evidence_ids": [],
                "limitations": ["Demo fixture check."],
                "verification_status": "verified",
            },
            "idempotency_key": "save-1",
        },
    )
    assert save_res.status == ToolStatus.OK

    rep_res = await toolkit_a.call_tool(
        "investigations",
        "generate_report",
        {"investigation_id": str(inv_a_id), "verdict_revision": 1, "idempotency_key": "rep-1"},
    )
    assert rep_res.status == ToolStatus.OK
    assert rep_res.data["version"] == 1

    # 8. Cross-tenant isolation: User B cannot read User A's investigation, evidence, or image
    ctx_b = McpExecutionContext(
        actor_id="mcp-user-b",
        investigation_id=str(inv_b_id),
        settings=test_settings,
    )
    toolkit_b = ScopedMcpToolkit(ctx_b, endpoints=live_mcp_endpoints, transport="streamable_http")
    await toolkit_b.discover_and_validate()

    cross_inv = await toolkit_b.call_tool(
        "investigations", "retrieve_investigation", {"investigation_id": str(inv_a_id)}
    )
    assert cross_inv.status == ToolStatus.ERROR
    assert cross_inv.error is not None and cross_inv.error.code == "forbidden_scope"

    cross_doc = await toolkit_b.call_tool(
        "knowledge", "retrieve_document", {"document_id": ev_id}
    )
    assert cross_doc.status == ToolStatus.ERROR

    cross_img = await toolkit_b.call_tool(
        "image_forensics", "extract_image_metadata", {"image_id": str(upload_a_id)}
    )
    assert cross_img.status == ToolStatus.ERROR

    cross_search = await toolkit_b.call_tool(
        "knowledge", "search_evidence", {"query": "adult bus fares", "k": 3}
    )
    assert cross_search.status == ToolStatus.OK
    assert cross_search.data["records"] == []

    # 9. Verify ToolAudit records were persisted cleanly
    with factory() as db:
        audits = list(
            db.scalars(select(ToolAudit).where(ToolAudit.investigation_id == inv_a_id)).all()
        )
        assert len(audits) >= 10
        assert any(a.tool_name == "search_web" and a.server == "web_research" for a in audits)


@pytest.mark.asyncio
async def test_mcp_live_mode_missing_keys_explicit_unavailable(
    pg_test_env: dict[str, str],
) -> None:
    """Ensure live mode returns explicit unavailable instead of falling back to demo fixtures."""
    live_settings = Settings(
        app_env="test",
        app_mode="live",
        database_url=pg_test_env["pg_url"],
        supabase_jwt_secret="live-hmac-secret-key-at-least-32-bytes-long",
        mcp_internal_auth_secret="test-mcp-secret-1234567890-extra-bytes",
        tavily_api_key="",
        fact_check_api_key="",
    )
    # Temporarily override settings via env for server tool handlers
    import os

    from app.config import get_settings

    prev_mode = os.environ.get("APP_MODE")
    prev_jwt = os.environ.get("SUPABASE_JWT_SECRET")
    os.environ["APP_MODE"] = "live"
    os.environ["SUPABASE_JWT_SECRET"] = live_settings.supabase_jwt_secret
    from app.config import clear_settings_cache

    clear_settings_cache()

    web_port = _free_port()
    fc_port = _free_port()
    srv_w, task_w = await _start_server(create_web_app(), web_port)
    srv_f, task_f = await _start_server(create_factcheck_app(), fc_port)
    try:
        from langchain_mcp_adapters.client import MultiServerMCPClient

        from mcp_servers.common.auth import SCOPE_HEADER, issue_scope_token

        tok_w = issue_scope_token(
            actor_id="live-u",
            investigation_id=str(uuid4()),
            allowed_server="web_research",
            allowed_tools=["search_web"],
            settings=live_settings,
        )
        tok_f = issue_scope_token(
            actor_id="live-u",
            investigation_id=str(uuid4()),
            allowed_server="fact_check",
            allowed_tools=["search_fact_checks"],
            settings=live_settings,
        )
        client = MultiServerMCPClient(
            connections={
                "web_research": {
                    "transport": "streamable_http",
                    "url": f"http://127.0.0.1:{web_port}/mcp",
                    "headers": {SCOPE_HEADER: tok_w},
                },
                "fact_check": {
                    "transport": "streamable_http",
                    "url": f"http://127.0.0.1:{fc_port}/mcp",
                    "headers": {SCOPE_HEADER: tok_f},
                },
            },
            tool_name_prefix=True,
        )
        tools = {t.name: t for t in await client.get_tools()}
        from app.ai.mcp_client import parse_mcp_tool_result

        w_res = parse_mcp_tool_result(
            await tools["web_research_search_web"].ainvoke({"query": "test claim", "limit": 2})
        )
        f_res = parse_mcp_tool_result(
            await tools["fact_check_search_fact_checks"].ainvoke(
                {"claim": "test claim", "limit": 2}
            )
        )
        assert w_res.status == ToolStatus.UNAVAILABLE
        assert w_res.error is not None and w_res.error.code == "missing_search_provider_key"
        assert f_res.status == ToolStatus.UNAVAILABLE
        assert f_res.error is not None and f_res.error.code == "missing_fact_check_api_key"
    finally:
        srv_w.should_exit = True
        srv_f.should_exit = True
        with contextlib.suppress(Exception):
            await asyncio.wait_for(task_w, timeout=5.0)
            await asyncio.wait_for(task_f, timeout=5.0)
        if prev_mode is None:
            os.environ.pop("APP_MODE", None)
        else:
            os.environ["APP_MODE"] = prev_mode
        if prev_jwt is None:
            os.environ.pop("SUPABASE_JWT_SECRET", None)
        else:
            os.environ["SUPABASE_JWT_SECRET"] = prev_jwt
        clear_settings_cache()
        _ = get_settings()
