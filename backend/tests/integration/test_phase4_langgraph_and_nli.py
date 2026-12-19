"""Phase 4 integration tests: LangGraph 6-node workflow, DeBERTa NLI, checkpoints, review."""

from __future__ import annotations

import asyncio
import contextlib
import socket
import threading
from collections.abc import Generator
from typing import Any
from uuid import UUID

import pytest
import uvicorn
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.config import Settings
from app.db import get_session_factory
from app.models.entities import Evidence, InvestigationJob
from app.schemas.common import InvestigationStatus, VerdictLabel
from app.worker import InvestigationWorker
from mcp_servers.fact_check.server import create_app as create_factcheck_app
from mcp_servers.image_forensics.server import create_app as create_image_app
from mcp_servers.investigations.server import create_app as create_management_app
from mcp_servers.knowledge.server import create_app as create_knowledge_app
from mcp_servers.web_research.server import create_app as create_web_app


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class _ThreadedMcpServers:
    """Run all five FastMCP HTTP servers in a background thread so sync worker can call them."""

    def __init__(self) -> None:
        self.endpoints: dict[str, str] = {}
        self._servers: list[uvicorn.Server] = []
        self._thread: threading.Thread | None = None
        self._ready = threading.Event()

    def start(self) -> dict[str, str]:
        apps = {
            "web_research": create_web_app(),
            "fact_check": create_factcheck_app(),
            "knowledge": create_knowledge_app(),
            "image_forensics": create_image_app(),
            "investigations": create_management_app(),
        }
        ports = {name: _free_port() for name in apps}
        self.endpoints = {name: f"http://127.0.0.1:{port}/mcp" for name, port in ports.items()}

        def _run_loop() -> None:
            async def _serve_all() -> None:
                tasks: list[asyncio.Task[None]] = []
                for name, app in apps.items():
                    cfg = uvicorn.Config(
                        app, host="127.0.0.1", port=ports[name], log_level="warning"
                    )
                    srv = uvicorn.Server(cfg)
                    self._servers.append(srv)
                    tasks.append(asyncio.create_task(srv.serve()))
                for srv in self._servers:
                    while not srv.started:
                        await asyncio.sleep(0.05)
                self._ready.set()
                await asyncio.gather(*tasks, return_exceptions=True)

            asyncio.run(_serve_all())

        self._thread = threading.Thread(target=_run_loop, daemon=True)
        self._thread.start()
        assert self._ready.wait(timeout=15.0)
        return self.endpoints

    def stop(self) -> None:
        for srv in self._servers:
            srv.should_exit = True
        if self._thread:
            self._thread.join(timeout=5.0)


@pytest.fixture(scope="module")
def mcp_suite_p4(pg_test_env: dict[str, str]) -> Generator[dict[str, str], None, None]:
    suite = _ThreadedMcpServers()
    endpoints = suite.start()
    try:
        yield endpoints
    finally:
        suite.stop()


def _demo_headers(client: TestClient, user_id: str) -> dict[str, str]:
    resp = client.post(
        "/api/v1/auth/demo-login",
        json={"user_id": user_id, "display_name": user_id},
    )
    assert resp.status_code == 200
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def _assert_all_citations_valid(
    client: TestClient, hdr: dict[str, str], inv_id: str, settings: Settings
) -> list[dict[str, Any]]:
    claims_resp = client.get(f"/api/v1/investigations/{inv_id}/claims", headers=hdr)
    assert claims_resp.status_code == 200
    claims_data: list[dict[str, Any]] = claims_resp.json()

    factory = get_session_factory(settings)
    with factory() as db:
        owned_ev = {
            str(e.id)
            for e in db.scalars(
                select(Evidence).where(Evidence.investigation_id == UUID(inv_id))
            ).all()
        }

    for entry in claims_data:
        verdict = entry.get("verdict")
        assert verdict is not None
        cited = (
            verdict["supporting_evidence_ids"]
            + verdict["contradictory_evidence_ids"]
            + verdict["context_evidence_ids"]
        )
        for eid in cited:
            assert eid in owned_ev, f"Invented or cross-investigation citation {eid}!"
    return claims_data


def test_langgraph_supported_contradicted_and_abstention_paths(
    client: TestClient,
    test_settings: Settings,
    mcp_suite_p4: dict[str, str],
) -> None:
    hdr = _demo_headers(client, "lg-user-1")
    factory = get_session_factory(test_settings)
    worker = InvestigationWorker(
        session_factory=factory,
        settings=test_settings,
        worker_id="lg-worker-1",
        mcp_endpoints=mcp_suite_p4,
        transport="streamable_http",
    )

    # 1. Supported claim (Harbor District solar microgrid corroborated across 2 sources)
    sup_create = client.post(
        "/api/v1/investigations",
        headers=hdr,
        json={
            "input_type": "text",
            "text": (
                "The Harbor District Utilities Authority commissioned a 12-megawatt solar "
                "microgrid pilot serving three public hospitals on April 2, 2026."
            ),
        },
    )
    assert sup_create.status_code == 202
    sup_id = sup_create.json()["investigation_id"]
    assert worker.run_once() is True

    sup_detail = client.get(f"/api/v1/investigations/{sup_id}", headers=hdr).json()
    assert sup_detail["status"] == InvestigationStatus.COMPLETED.value
    sup_claims = _assert_all_citations_valid(client, hdr, sup_id, test_settings)
    assert sup_claims[0]["verdict"]["label"] == VerdictLabel.SUPPORTED.value

    rep = client.get(f"/api/v1/investigations/{sup_id}/report", headers=hdr)
    assert rep.status_code == 200
    assert rep.json()["demo_watermark"] == "DEMO — fixture data"

    # 2. Contradicted claim (Metro transit free for all adult riders)
    con_create = client.post(
        "/api/v1/investigations",
        headers=hdr,
        json={
            "input_type": "text",
            "text": (
                "The Metro Transit Board adopted a citywide free bus fare policy for all "
                "adult riders on March 10, 2026."
            ),
        },
    )
    assert con_create.status_code == 202
    con_id = con_create.json()["investigation_id"]
    assert worker.run_once() is True

    con_claims = _assert_all_citations_valid(client, hdr, con_id, test_settings)
    assert con_claims[0]["verdict"]["label"] == VerdictLabel.CONTRADICTED.value

    # 3. Insufficient evidence + bounded research retry (initial + max 2 = 3 research passes)
    abs_create = client.post(
        "/api/v1/investigations",
        headers=hdr,
        json={
            "input_type": "text",
            "text": "Zorgon Lunar Rail opened a commercial helium depot on Crater Nine in 2026.",
        },
    )
    assert abs_create.status_code == 202
    abs_id = abs_create.json()["investigation_id"]
    assert worker.run_once() is True

    abs_claims = _assert_all_citations_valid(client, hdr, abs_id, test_settings)
    assert abs_claims[0]["verdict"]["label"] == VerdictLabel.INSUFFICIENT_EVIDENCE.value

    events = client.get(f"/api/v1/investigations/{abs_id}/events", headers=hdr).json()["events"]
    research_stages = [e["stage"] for e in events if e["stage"].startswith("research_pass_")]
    assert research_stages == ["research_pass_1", "research_pass_2", "research_pass_3"]


def test_langgraph_human_review_interrupt_and_resume(
    client: TestClient,
    test_settings: Settings,
    mcp_suite_p4: dict[str, str],
) -> None:
    hdr = _demo_headers(client, "lg-user-review")
    factory = get_session_factory(test_settings)
    worker = InvestigationWorker(
        session_factory=factory,
        settings=test_settings,
        worker_id="lg-worker-review",
        mcp_endpoints=mcp_suite_p4,
        transport="streamable_http",
    )

    # Ambiguous claim triggers human review interrupt before research
    ambig_create = client.post(
        "/api/v1/investigations",
        headers=hdr,
        json={
            "input_type": "text",
            "text": "A city council announced that its bus network will become free next month.",
        },
    )
    assert ambig_create.status_code == 202
    inv_id = ambig_create.json()["investigation_id"]

    assert worker.run_once() is True
    detail = client.get(f"/api/v1/investigations/{inv_id}", headers=hdr).json()
    assert detail["status"] == InvestigationStatus.NEEDS_REVIEW.value
    assert detail["pending_review"] is not None

    # Lease must not remain active while awaiting human input
    with factory() as db:
        job = db.scalar(
            select(InvestigationJob).where(InvestigationJob.investigation_id == UUID(inv_id))
        )
        assert job is not None
        assert job.lease_expires_at is None

    # Submit clarification via REST API and resume worker execution from Postgres checkpoint
    rev_resp = client.post(
        f"/api/v1/investigations/{inv_id}/review",
        headers=hdr,
        json={
            "clarification": "Metro Transit Board youth pass vote on March 10, 2026.",
            "action": "provide_context",
        },
    )
    assert rev_resp.status_code == 202

    assert worker.run_once() is True
    resumed_detail = client.get(f"/api/v1/investigations/{inv_id}", headers=hdr).json()
    assert resumed_detail["status"] in {
        InvestigationStatus.COMPLETED.value,
        InvestigationStatus.PARTIAL.value,
    }
    claims = _assert_all_citations_valid(client, hdr, inv_id, test_settings)
    assert len(claims) >= 1
    with contextlib.suppress(Exception):
        client.delete(f"/api/v1/investigations/{inv_id}", headers=hdr)
