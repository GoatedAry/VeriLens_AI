"""Phase 3 integration tests: SentenceTransformer + ChromaDB scoped RAG retrieval."""

from __future__ import annotations

import asyncio
import contextlib
import socket
from collections.abc import AsyncGenerator
from typing import Any
from uuid import uuid4

import pytest
import pytest_asyncio
import uvicorn

from app.ai.mcp_client import McpExecutionContext, ScopedMcpToolkit
from app.ai.rag import ScopedEvidenceRetriever
from app.config import Settings
from app.db import get_session_factory
from app.models.entities import Investigation, Profile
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
async def mcp_endpoints_p3(test_settings: Settings) -> AsyncGenerator[dict[str, str], None]:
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
async def test_sentence_transformer_rag_retrieval_and_isolation(
    mcp_endpoints_p3: dict[str, str],
    test_settings: Settings,
) -> None:
    factory = get_session_factory(test_settings)
    inv_a = uuid4()
    inv_b = uuid4()
    with factory() as db:
        for uid in ("rag-user-a", "rag-user-b"):
            if db.get(Profile, uid) is None:
                db.add(Profile(user_id=uid, display_name=uid, role="user"))
        db.add(
            Investigation(
                id=inv_a,
                owner_id="rag-user-a",
                input_type="text",
                input_text="Harbor solar microgrid and transit fares.",
                status=InvestigationStatus.RUNNING.value,
                stage="research",
                mode="demo",
            )
        )
        db.add(
            Investigation(
                id=inv_b,
                owner_id="rag-user-b",
                input_type="text",
                input_text="Separate user investigation.",
                status=InvestigationStatus.RUNNING.value,
                stage="research",
                mode="demo",
            )
        )
        db.commit()

    ctx_a = McpExecutionContext(
        actor_id="rag-user-a",
        investigation_id=str(inv_a),
        settings=test_settings,
    )
    toolkit_a = ScopedMcpToolkit(ctx_a, endpoints=mcp_endpoints_p3, transport="streamable_http")
    await toolkit_a.discover_and_validate()

    for url in (
        "https://demo.verilens.local/articles/solar-microgrid-pilot",
        "https://demo.verilens.local/articles/transit-fare-2026",
    ):
        art = await toolkit_a.call_tool("web_research", "fetch_article", {"url": url})
        assert art.status == ToolStatus.OK
        idx_res = await toolkit_a.call_tool(
            "knowledge",
            "index_evidence",
            {
                "source_id": str(uuid4()),
                "text": art.data["text"],
                "title": art.data["title"],
                "canonical_url": art.data["canonical_url"],
                "origin_group": art.data.get("origin_group", "demo"),
            },
        )
        assert idx_res.status == ToolStatus.OK
        assert "all-MiniLM-L6-v2" in idx_res.data["index_revision"]

    retriever_a = ScopedEvidenceRetriever(toolkit=toolkit_a, k=5)
    docs_a = await retriever_a.ainvoke("12 MW solar microgrid hospitals resilience grant")
    assert len(docs_a) >= 1
    assert "12-megawatt solar microgrid" in docs_a[0].page_content

    # Dimension / index revision mismatch must be explicitly rejected
    import os

    os.environ["VERILENS_OFFLINE_HASH_EMBEDDINGS"] = "1"
    try:
        mismatch_res = await toolkit_a.call_tool(
            "knowledge",
            "search_evidence",
            {"query": "solar microgrid", "k": 3},
        )
        assert mismatch_res.status == ToolStatus.ERROR
        assert mismatch_res.error is not None
        assert mismatch_res.error.code == "index_revision_mismatch"
    finally:
        os.environ.pop("VERILENS_OFFLINE_HASH_EMBEDDINGS", None)

    # Cross-tenant retriever for User B must return zero records from User A's index
    ctx_b = McpExecutionContext(
        actor_id="rag-user-b",
        investigation_id=str(inv_b),
        settings=test_settings,
    )
    toolkit_b = ScopedMcpToolkit(ctx_b, endpoints=mcp_endpoints_p3, transport="streamable_http")
    await toolkit_b.discover_and_validate()
    retriever_b = ScopedEvidenceRetriever(toolkit=toolkit_b, k=5)
    docs_b = await retriever_b.ainvoke("12 MW solar microgrid")
    assert docs_b == []
