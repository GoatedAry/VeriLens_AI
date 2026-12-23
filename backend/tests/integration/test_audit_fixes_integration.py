"""Integration tests for worker heartbeat/fencing, source failure isolation, and data deletion."""

from __future__ import annotations

import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import chromadb
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.graph.nodes.research import research_node
from app.ai.graph.state import GraphRuntimeContext, InvestigationState
from app.config import Settings
from app.db import get_session_factory
from app.models.entities import (
    ArtifactPurgeTask,
    Investigation,
    InvestigationJob,
    Profile,
)
from app.schemas.common import InvestigationStatus, JobStatus, ToolError, ToolResult, ToolStatus
from app.services.jobs import JobService
from app.services.reports import drain_pending_artifact_purges
from app.worker import InvestigationWorker, RunnerOutcome
from mcp_servers.common.auth import McpScope
from mcp_servers.investigations import server as inv_mcp_server
from mcp_servers.knowledge import server as knowledge_mcp_server


def _demo_headers(client: TestClient, user_id: str) -> dict[str, str]:
    resp = client.post(
        "/api/v1/auth/demo-login",
        json={"user_id": user_id, "display_name": user_id},
    )
    assert resp.status_code == 200
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


# --- Task 4: Continuous Lease Renewal & Fencing ---


def test_worker_heartbeat_renews_lease_and_blocks_competing_worker(
    client: TestClient, test_settings: Settings
) -> None:
    hdr = _demo_headers(client, "hb-user-1")
    created = client.post(
        "/api/v1/investigations",
        headers=hdr,
        json={"input_type": "text", "text": "Long running investigation for heartbeat test."},
    )
    assert created.status_code == 202
    inv_id = UUID(created.json()["investigation_id"])
    factory = get_session_factory(test_settings)

    competitor_claimed = False
    started_evt = threading.Event()
    release_evt = threading.Event()
    initial_expiry: list[datetime] = []
    renewed_expiry: list[datetime] = []

    def slow_runner(
        _db: Session,
        _inv: Investigation,
        job: InvestigationJob,
        _settings: Settings,
    ) -> RunnerOutcome:
        with factory() as snap_db:
            snap = snap_db.get(InvestigationJob, job.id)
            assert snap is not None and snap.lease_expires_at is not None
            initial_expiry.append(snap.lease_expires_at)
        started_evt.set()
        release_evt.wait(timeout=5.0)
        with factory() as snap_db:
            snap = snap_db.get(InvestigationJob, job.id)
            assert snap is not None and snap.lease_expires_at is not None
            renewed_expiry.append(snap.lease_expires_at)
        return RunnerOutcome(
            status=InvestigationStatus.COMPLETED,
            stage="completed",
            safe_message="Long investigation finished cleanly.",
        )

    worker_a = InvestigationWorker(
        session_factory=factory,
        settings=test_settings,
        worker_id="worker-alpha",
        lease_seconds=1,
        heartbeat_interval_seconds=0.15,
        runner=slow_runner,
    )
    worker_b = InvestigationWorker(
        session_factory=factory,
        settings=test_settings,
        worker_id="worker-beta",
        lease_seconds=1,
        runner=slow_runner,
    )

    t = threading.Thread(target=worker_a.run_once, daemon=True)
    t.start()
    assert started_evt.wait(timeout=5.0)

    # Sleep longer than the 1-second lease duration while competing worker tries to reclaim.
    time.sleep(1.5)
    competitor_claimed = worker_b.run_once()
    release_evt.set()
    t.join(timeout=5.0)

    assert competitor_claimed is False
    assert renewed_expiry[0] > initial_expiry[0]
    detail = client.get(f"/api/v1/investigations/{inv_id}", headers=hdr)
    assert detail.json()["status"] == InvestigationStatus.COMPLETED.value

    # Heartbeat thread must be stopped and cleaned up.
    hb_threads = [th for th in threading.enumerate() if th.name.startswith("verilens-heartbeat-")]
    assert hb_threads == []


def test_stale_worker_cannot_finalize_after_lease_lost_and_heartbeat_cleans_up_on_error(
    client: TestClient, test_settings: Settings
) -> None:
    hdr = _demo_headers(client, "hb-user-2")
    created = client.post(
        "/api/v1/investigations",
        headers=hdr,
        json={"input_type": "text", "text": "Lease fencing regression test claim."},
    )
    inv_id = UUID(created.json()["investigation_id"])
    factory = get_session_factory(test_settings)

    def hijacked_runner(
        _db: Session,
        _inv: Investigation,
        job: InvestigationJob,
        _settings: Settings,
    ) -> RunnerOutcome:
        # Simulate another worker reclaiming this job with incremented attempt token.
        with factory() as hijack_db:
            row = hijack_db.get(InvestigationJob, job.id)
            assert row is not None
            row.worker_id = "worker-new"
            row.attempts += 1
            row.lease_expires_at = datetime.now(UTC) + timedelta(seconds=60)
            hijack_db.commit()
        time.sleep(0.4)
        return RunnerOutcome(
            status=InvestigationStatus.COMPLETED,
            stage="completed",
            safe_message="Stale worker attempted to finalize.",
        )

    worker_stale = InvestigationWorker(
        session_factory=factory,
        settings=test_settings,
        worker_id="worker-old",
        lease_seconds=1,
        heartbeat_interval_seconds=0.1,
        runner=hijacked_runner,
    )
    assert worker_stale.run_once() is True

    with factory() as db:
        job = db.scalar(select(InvestigationJob).where(InvestigationJob.investigation_id == inv_id))
        assert job is not None
        assert job.worker_id == "worker-new"
        assert job.status == JobStatus.RUNNING.value

    # Direct finalize_job with stale worker_id or stale expected_attempt must fail
    with factory() as db:
        svc = JobService(db, test_settings)
        assert (
            svc.finalize_job(
                job_id=job.id,
                worker_id="worker-old",
                final_status=InvestigationStatus.FAILED,
                stage="failed",
                safe_message="stale",
            )
            is False
        )
        assert (
            svc.finalize_job(
                job_id=job.id,
                worker_id="worker-new",
                final_status=InvestigationStatus.FAILED,
                stage="failed",
                safe_message="wrong attempt",
                expected_attempt=job.attempts - 1,
            )
            is False
        )

    # Also verify heartbeat cleanup when runner raises an exception
    def failing_runner(
        _db: Session,
        _inv: Investigation,
        _job: InvestigationJob,
        _settings: Settings,
    ) -> RunnerOutcome:
        raise RuntimeError("simulated worker boom")

    try:
        with factory() as db:
            row = db.get(InvestigationJob, job.id)
            assert row is not None
            row.worker_id = "worker-err"
            row.status = JobStatus.RUNNING.value
            row.lease_expires_at = datetime.now(UTC) - timedelta(seconds=5)
            row.attempts = 1
            db.commit()

        worker_err = InvestigationWorker(
            session_factory=factory,
            settings=test_settings,
            worker_id="worker-err",
            lease_seconds=2,
            heartbeat_interval_seconds=0.1,
            runner=failing_runner,
        )
        assert worker_err.run_once() is True
        hb_threads = [
            th for th in threading.enumerate() if th.name.startswith("verilens-heartbeat-")
        ]
        assert hb_threads == []
    finally:
        # Clean up so subsequent integration tests on the shared DB don't claim this job.
        client.delete(f"/api/v1/investigations/{inv_id}", headers=hdr)


# --- Task 3: Individual Source Failure Isolation ---


@pytest.mark.asyncio
async def test_research_node_continues_when_one_source_times_out(
    test_settings: Settings,
) -> None:
    factory = get_session_factory(test_settings)
    inv_id = uuid4()
    with factory() as db:
        if db.get(Profile, "timeout-user") is None:
            db.add(Profile(user_id="timeout-user", display_name="Timeout User", role="user"))
        db.add(
            Investigation(
                id=inv_id,
                owner_id="timeout-user",
                input_type="text",
                input_text="Metro transit fares check.",
                status=InvestigationStatus.RUNNING.value,
                stage="research",
                mode="demo",
            )
        )
        db.commit()

    class _FakeCtx:
        tool_calls_used = 2

    class _PartialToolkit:
        ctx = _FakeCtx()

        async def call_tool(
            self, server_name: str, tool_name: str, args: dict[str, Any]
        ) -> ToolResult:
            if (server_name, tool_name) == ("web_research", "search_web"):
                return ToolResult(
                    status=ToolStatus.OK,
                    data={
                        "hits": [
                            {"url": "https://slow.example/a.pdf", "title": "Slow PDF"},
                            {"url": "https://fast.example/b", "title": "Good Article"},
                        ]
                    },
                    trace_id="t1",
                )
            if (server_name, tool_name) == ("web_research", "fetch_article"):
                if "slow.example" in args["url"]:
                    return ToolResult(
                        status=ToolStatus.UNAVAILABLE,
                        error=ToolError(
                            code="pdf_extract_timeout",
                            message="PDF text extraction exceeded timeout.",
                            retryable=False,
                        ),
                        trace_id="t2",
                    )
                return ToolResult(
                    status=ToolStatus.OK,
                    data={
                        "title": "Good Article",
                        "text": "Adult bus fares remain $2.25 in 2026.",
                        "canonical_url": args["url"],
                    },
                    trace_id="t3",
                )
            if (server_name, tool_name) == ("knowledge", "index_evidence"):
                return ToolResult(
                    status=ToolStatus.OK, data={"indexed_ids": ["ev-1"]}, trace_id="t4"
                )
            if (server_name, tool_name) == ("knowledge", "search_evidence"):
                return ToolResult(
                    status=ToolStatus.OK,
                    data={
                        "records": [
                            {
                                "evidence_id": "ev-1",
                                "source_id": "src-1",
                                "passage": "Adult bus fares remain $2.25 in 2026.",
                                "locator": "chunk:0",
                                "origin_group": "fast.example",
                                "retrieval_score": 0.9,
                            }
                        ]
                    },
                    trace_id="t5",
                )
            return ToolResult(status=ToolStatus.OK, data={"records": []}, trace_id="t6")

    ctx = GraphRuntimeContext(
        settings=test_settings,
        session_factory=factory,
        toolkit=_PartialToolkit(),  # type: ignore[arg-type]
    )
    state: InvestigationState = {
        "investigation_id": str(inv_id),
        "claims": [
            {
                "id": "c1",
                "normalized_claim": "Adult bus fares remain $2.25.",
                "checkable": True,
            }
        ],
        "evidence_records": [],
        "research_pass": 0,
        "warnings": [],
        "errors": [],
        "search_warnings": [],
    }
    out = await research_node(state, ctx=ctx)
    assert out["search_completed"] is True
    assert len(out["evidence_records"]) == 1
    assert any("pdf_extract_timeout" in w for w in out["search_warnings"])


# --- Task 6: Cross-service Deletion, Observability, Recovery & Guards ---


def test_cross_service_chroma_purge_via_worker_and_unrelated_preserved(
    client: TestClient,
    test_settings: Settings,
    tmp_path: Path,
) -> None:
    from app.config import get_settings

    # Simulate Render split filesystem: API has chroma_purge_via_worker=True, worker owns chroma_dir
    worker_chroma = tmp_path / "worker_chroma"
    worker_chroma.mkdir(parents=True, exist_ok=True)
    api_settings = test_settings.model_copy(
        update={"chroma_mode": "local", "chroma_purge_via_worker": True}
    )
    worker_settings = test_settings.model_copy(
        update={"chroma_mode": "local", "local_chroma_dir": str(worker_chroma)}
    )
    client.app.dependency_overrides[get_settings] = lambda: api_settings  # type: ignore[attr-defined]

    try:
        hdr_a = _demo_headers(client, "del-owner-a")
        hdr_b = _demo_headers(client, "del-owner-b")
        inv_a = UUID(
            client.post(
                "/api/v1/investigations",
                headers=hdr_a,
                json={"input_type": "text", "text": "Investigation A to delete."},
            ).json()["investigation_id"]
        )
        inv_b = UUID(
            client.post(
                "/api/v1/investigations",
                headers=hdr_b,
                json={"input_type": "text", "text": "Investigation B must remain."},
            ).json()["investigation_id"]
        )

        # Seed Chroma collections on the worker disk for both investigations
        chroma = chromadb.PersistentClient(path=str(worker_chroma))
        chroma.get_or_create_collection(name=f"inv_{inv_a.hex}")
        chroma.get_or_create_collection(name=f"inv_{inv_b.hex}")

        # Non-owner cannot delete inv_a or enqueue purge task
        assert client.delete(f"/api/v1/investigations/{inv_a}", headers=hdr_b).status_code == 404
        factory = get_session_factory(test_settings)
        with factory() as db:
            assert (
                db.scalar(
                    select(ArtifactPurgeTask).where(ArtifactPurgeTask.investigation_id == inv_a)
                )
                is None
            )

        # Owner deletes inv_a -> API defers Chroma purge to worker via durable task
        assert client.delete(f"/api/v1/investigations/{inv_a}", headers=hdr_a).status_code == 204
        with factory() as db:
            task = db.scalar(
                select(ArtifactPurgeTask).where(ArtifactPurgeTask.investigation_id == inv_a)
            )
            assert task is not None
            assert task.status == "pending"
            assert task.chroma_purged is False
            assert task.checkpoints_purged is True
        # Collection still exists until worker drains
        assert f"inv_{inv_a.hex}" in [c.name for c in chroma.list_collections()]

        # Worker drains purge tasks against its local disk
        processed = drain_pending_artifact_purges(factory, worker_settings)
        assert processed >= 1
        remaining = [c.name for c in chroma.list_collections()]
        assert f"inv_{inv_a.hex}" not in remaining
        assert f"inv_{inv_b.hex}" in remaining

        with factory() as db:
            task = db.scalar(
                select(ArtifactPurgeTask).where(ArtifactPurgeTask.investigation_id == inv_a)
            )
            assert task is not None
            assert task.status == "completed"
            assert task.chroma_purged is True
    finally:
        client.app.dependency_overrides[get_settings] = lambda: test_settings  # type: ignore[attr-defined]
        client.delete(f"/api/v1/investigations/{inv_b}", headers=hdr_b)


def test_purge_failure_is_observable_and_recoverable(
    client: TestClient,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    hdr = _demo_headers(client, "purge-fail-admin")
    inv_id = UUID(
        client.post(
            "/api/v1/investigations",
            headers=hdr,
            json={"input_type": "text", "text": "Retry purge task on failure."},
        ).json()["investigation_id"]
    )
    factory = get_session_factory(test_settings)

    with factory() as db:
        prof = db.get(Profile, "purge-fail-admin")
        assert prof is not None
        prof.role = "admin"
        db.commit()

    def failing_chroma(*_a: Any, **_kw: Any) -> tuple[bool, str | None]:
        return False, "chroma_purge_error:ConnectionError"

    monkeypatch.setattr("app.services.reports.purge_chroma_collection", failing_chroma)
    assert client.delete(f"/api/v1/investigations/{inv_id}", headers=hdr).status_code == 204

    with factory() as db:
        task = db.scalar(
            select(ArtifactPurgeTask).where(ArtifactPurgeTask.investigation_id == inv_id)
        )
        assert task is not None
        assert task.status == "pending"
        assert task.attempts == 1
        assert task.last_error == "chroma_purge_error:ConnectionError"
        # Move next_attempt_at to now so recovery test runs immediately
        task.next_attempt_at = datetime.now(UTC) - timedelta(seconds=1)
        db.commit()

    metrics = client.get("/api/v1/admin/metrics", headers=hdr).json()
    assert metrics["pending_artifact_purges"] >= 1

    # Restore real purge and drain -> task completes
    monkeypatch.setattr(
        "app.services.reports.purge_chroma_collection",
        lambda *_a, **_kw: (True, None),
    )
    assert drain_pending_artifact_purges(factory, test_settings) >= 1
    with factory() as db:
        task = db.scalar(
            select(ArtifactPurgeTask).where(ArtifactPurgeTask.investigation_id == inv_id)
        )
        assert task is not None
        assert task.status == "completed"
        assert task.chroma_purged is True
        assert task.last_error is None


@pytest.mark.asyncio
async def test_canceled_or_deleted_investigation_cannot_recreate_artifacts(
    test_settings: Settings,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    factory = get_session_factory(test_settings)
    chroma_dir = tmp_path / "guard_chroma"
    chroma_dir.mkdir(parents=True, exist_ok=True)
    cfg = test_settings.model_copy(update={"local_chroma_dir": str(chroma_dir)})
    inv_id = uuid4()

    with factory() as db:
        if db.get(Profile, "guard-user") is None:
            db.add(Profile(user_id="guard-user", display_name="Guard", role="user"))
        db.add(
            Investigation(
                id=inv_id,
                owner_id="guard-user",
                input_type="text",
                input_text="Guarded investigation.",
                status=InvestigationStatus.RUNNING.value,
                stage="research",
                mode="demo",
            )
        )
        db.add(
            InvestigationJob(
                investigation_id=inv_id,
                status=JobStatus.RUNNING.value,
                attempts=1,
                worker_id="w1",
                cancel_requested=True,
            )
        )
        db.commit()

    monkeypatch.setattr(knowledge_mcp_server, "get_settings", lambda: cfg)
    monkeypatch.setattr(
        knowledge_mcp_server,
        "get_verified_scope",
        lambda **_: McpScope(
            actor_id="guard-user",
            investigation_id=str(inv_id),
            allowed_server="knowledge",
            allowed_tools=("index_evidence",),
            trace_id="t-guard",
            mode="demo",
        ),
    )

    idx_res = await knowledge_mcp_server.index_evidence(
        source_id=str(uuid4()),
        text="Should never be indexed into Chroma after cancel.",
    )
    assert idx_res["status"] == "error"
    assert idx_res["error"]["code"] == "investigation_canceled"

    # No Chroma collection created for canceled investigation
    chroma = chromadb.PersistentClient(path=str(chroma_dir))
    assert f"inv_{inv_id.hex}" not in [c.name for c in chroma.list_collections()]

    monkeypatch.setattr(inv_mcp_server, "get_settings", lambda: cfg)
    monkeypatch.setattr(
        inv_mcp_server,
        "get_verified_scope",
        lambda **_: McpScope(
            actor_id="guard-user",
            investigation_id=str(inv_id),
            allowed_server="investigations",
            allowed_tools=("save_verified_evidence", "generate_report"),
            trace_id="t-guard-2",
            mode="demo",
        ),
    )
    rep_res = await inv_mcp_server.generate_report(investigation_id=str(inv_id))
    assert rep_res["status"] == "error"
    assert rep_res["error"]["code"] == "investigation_canceled"

    # Clean up seeded test record
    with factory() as db:
        leftover = db.get(Investigation, inv_id)
        if leftover is not None:
            db.delete(leftover)
            db.commit()


def test_running_deletion_defers_other_worker_purge_until_owner_finishes(
    client: TestClient,
    test_settings: Settings,
) -> None:
    hdr = _demo_headers(client, "defer-purge-user")
    inv_id = UUID(
        client.post(
            "/api/v1/investigations",
            headers=hdr,
            json={"input_type": "text", "text": "Running deletion deferral test."},
        ).json()["investigation_id"]
    )
    factory = get_session_factory(test_settings)
    with factory() as db:
        inv = db.get(Investigation, inv_id)
        assert inv is not None
        inv.status = InvestigationStatus.RUNNING.value
        db.commit()

    assert client.delete(f"/api/v1/investigations/{inv_id}", headers=hdr).status_code == 204

    # An unrelated worker draining without force_investigation_id must not complete it yet.
    drain_pending_artifact_purges(factory, test_settings)
    with factory() as db:
        task = db.scalar(
            select(ArtifactPurgeTask).where(ArtifactPurgeTask.investigation_id == inv_id)
        )
        assert task is not None
        assert task.status == "pending"

    # Owning worker sweeping after its runner exits forces immediate cleanup.
    drain_pending_artifact_purges(factory, test_settings, force_investigation_id=inv_id)
    with factory() as db:
        task = db.scalar(
            select(ArtifactPurgeTask).where(ArtifactPurgeTask.investigation_id == inv_id)
        )
        assert task is not None
        assert task.status == "completed"
