"""Durable background investigation worker running the compiled LangGraph workflow."""

from __future__ import annotations

import asyncio
import contextvars
import logging
import socket
import sys
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.types import Command
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.ai.graph.builder import build_investigation_graph
from app.ai.graph.state import GraphRuntimeContext, InvestigationState
from app.ai.mcp_client import McpExecutionContext, ScopedMcpToolkit
from app.config import Settings, get_settings
from app.db import get_session_factory, resolve_database_urls
from app.models.entities import Investigation, InvestigationJob, Review
from app.schemas.common import InvestigationStatus, JobStatus
from app.services.jobs import JobService, LeaseLostError, append_event

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class _ActiveLeaseContext:
    job_id: uuid.UUID
    worker_id: str
    attempt: int
    is_lease_lost: Callable[[], bool]


_active_lease_ctx: contextvars.ContextVar[_ActiveLeaseContext | None] = contextvars.ContextVar(
    "verilens_active_lease", default=None
)


class _LeaseHeartbeat:
    """Background daemon thread continuously renewing an active worker's job lease."""

    def __init__(
        self,
        *,
        session_factory: sessionmaker[Session],
        settings: Settings,
        job_id: uuid.UUID,
        worker_id: str,
        expected_attempt: int,
        lease_seconds: int,
        interval_seconds: float,
    ) -> None:
        self._session_factory = session_factory
        self._settings = settings
        self._job_id = job_id
        self._worker_id = worker_id
        self._expected_attempt = expected_attempt
        self._lease_seconds = lease_seconds
        self._interval_seconds = max(0.05, interval_seconds)
        self._stop_event = threading.Event()
        self._lease_lost_event = threading.Event()
        self._cancel_event = threading.Event()
        self._thread: threading.Thread | None = None

    @property
    def lease_lost(self) -> bool:
        return self._lease_lost_event.is_set()

    @property
    def cancel_requested(self) -> bool:
        return self._cancel_event.is_set()

    def start(self) -> None:
        self._thread = threading.Thread(
            target=self._run,
            name=f"verilens-heartbeat-{str(self._job_id)[:8]}",
            daemon=True,
        )
        self._thread.start()

    def _run(self) -> None:
        while not self._stop_event.wait(timeout=self._interval_seconds):
            try:
                with self._session_factory() as hb_db:
                    status = JobService(hb_db, self._settings).renew_job_lease(
                        self._job_id,
                        self._worker_id,
                        lease_seconds=self._lease_seconds,
                        expected_attempt=self._expected_attempt,
                    )
                if status == "lease_lost":
                    logger.warning(
                        "Worker %s lost lease for job %s (attempt=%d).",
                        self._worker_id,
                        self._job_id,
                        self._expected_attempt,
                    )
                    self._lease_lost_event.set()
                    return
                if status == "canceled":
                    self._cancel_event.set()
                    return
            except Exception as exc:
                logger.warning(
                    "Lease heartbeat error for job %s (will retry): %s",
                    self._job_id,
                    type(exc).__name__,
                )

    def stop(self, timeout: float = 5.0) -> None:
        self._stop_event.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=timeout)


@dataclass(frozen=True)
class RunnerOutcome:
    status: InvestigationStatus
    stage: str
    safe_message: str
    error_code: str | None = None


JobRunnerFn = Callable[[Session, Investigation, InvestigationJob, Settings], RunnerOutcome]


def default_phase1_runner(
    db: Session,
    investigation: Investigation,
    job: InvestigationJob,
    settings: Settings,
) -> RunnerOutcome:
    """Minimal queue/lease verification runner used in isolated Phase 1 queue tests."""
    append_event(
        db,
        investigation_id=investigation.id,
        stage="foundation_check",
        event_type="pipeline_stage",
        safe_message="Investigation queued and claimed by durable worker.",
    )
    db.commit()
    return RunnerOutcome(
        status=InvestigationStatus.PARTIAL,
        stage="foundation_partial",
        safe_message="Job lease and persistence verified.",
        error_code="pipeline_not_yet_connected",
    )


def _run_async_coro(coro: Any) -> Any:
    """Execute async LangGraph/psycopg coroutine with SelectorEventLoop on Windows."""
    if sys.platform == "win32":
        return asyncio.run(coro, loop_factory=asyncio.SelectorEventLoop)
    return asyncio.run(coro)


def make_langgraph_runner(
    *,
    mcp_endpoints: dict[str, str] | None = None,
    transport: str | None = None,
) -> JobRunnerFn:
    """Build a worker runner that executes the real compiled LangGraph + MCP workflow."""

    def _runner(
        db: Session,
        investigation: Investigation,
        job: InvestigationJob,
        settings: Settings,
    ) -> RunnerOutcome:
        inv_id = investigation.id
        owner_id = investigation.owner_id
        thread_id = f"inv:{inv_id}"

        # Check if resuming from a resolved human review, then end read transaction before async run
        resolved_review = db.scalar(
            select(Review)
            .where(Review.investigation_id == inv_id, Review.status == "resolved")
            .order_by(Review.resolved_at.desc())
            .limit(1)
        )
        has_resolved_review = resolved_review is not None
        resume_payload = (
            dict(resolved_review.response or {"clarification": ""})
            if resolved_review is not None
            else {"clarification": ""}
        )
        initial_input_url = investigation.input_url
        initial_upload_id = investigation.upload_id
        initial_input_text = investigation.input_text or ""
        initial_input_type = investigation.input_type
        initial_mode = investigation.mode
        job_deadline = job.deadline
        job_id = job.id
        db.commit()

        active_lease = _active_lease_ctx.get()

        def _is_canceled() -> bool:
            if active_lease is not None and active_lease.is_lease_lost():
                return True
            factory = get_session_factory(settings)
            with factory() as check_db:
                row = check_db.get(InvestigationJob, job_id)
                if row is None or row.cancel_requested:
                    return True
                if active_lease is not None and (
                    row.worker_id != active_lease.worker_id
                    or row.status != JobStatus.RUNNING.value
                    or row.attempts != active_lease.attempt
                ):
                    return True
                return False

        _, pg_url = resolve_database_urls(settings)
        factory = get_session_factory(settings)

        async def _execute() -> dict[str, Any]:
            mcp_ctx = McpExecutionContext(
                actor_id=owner_id,
                investigation_id=str(inv_id),
                settings=settings,
                max_tool_calls=settings.max_tool_calls,
                timeout_seconds=settings.mcp_tool_timeout_seconds,
                cancel_check=_is_canceled,
            )
            toolkit = ScopedMcpToolkit(
                mcp_ctx,
                endpoints=mcp_endpoints,
                transport=transport or settings.mcp_transport,
            )
            await toolkit.discover_and_validate()

            graph_ctx = GraphRuntimeContext(
                settings=settings,
                session_factory=factory,
                toolkit=toolkit,
                cancel_check=_is_canceled,
            )

            async with AsyncPostgresSaver.from_conn_string(pg_url) as checkpointer:
                await checkpointer.setup()
                graph = build_investigation_graph(ctx=graph_ctx, checkpointer=checkpointer)
                config = {
                    "configurable": {"thread_id": thread_id},
                    "recursion_limit": 25,
                }

                snapshot = await graph.aget_state(config)
                has_pending_interrupt = bool(
                    snapshot and getattr(snapshot, "next", None)
                )
                if has_resolved_review and has_pending_interrupt:
                    result: dict[str, Any] = await graph.ainvoke(
                        Command(resume=resume_payload), config=config
                    )
                    return result

                deadline = job_deadline or (
                    datetime.now(UTC) + timedelta(seconds=settings.job_timeout_seconds)
                )
                initial_state: InvestigationState = {
                    "investigation_id": str(inv_id),
                    "thread_id": thread_id,
                    "actor_id": owner_id,
                    "mode": initial_mode,
                    "input_type": initial_input_type,
                    "input_ref": (
                        initial_input_url
                        or (str(initial_upload_id) if initial_upload_id else "")
                    ),
                    "normalized_text": initial_input_text,
                    "safe_source_ref": initial_input_url,
                    "image_id": str(initial_upload_id) if initial_upload_id else None,
                    "locale": "en",
                    "user_clarification": "",
                    "requested_routes": [],
                    "per_claim_queries": {},
                    "context_requirements": [],
                    "claims": [],
                    "claims_truncated": False,
                    "evidence_records": [],
                    "source_groups": [],
                    "search_warnings": [],
                    "search_completed": False,
                    "nli_results": {},
                    "claim_analyses": {},
                    "image_assessment": None,
                    "verdicts": {},
                    "missing_requirements": [],
                    "needs_more_research": False,
                    "needs_human_review": False,
                    "review_reason": None,
                    "review_origin": None,
                    "review_completed": False,
                    "research_pass": 0,
                    "max_additional_research": settings.max_additional_research,
                    "tool_calls": 0,
                    "deadline_iso": deadline.isoformat(),
                    "stage": "planner",
                    "errors": [],
                    "warnings": [],
                    "terminal_disposition": "",
                    "report_id": None,
                }
                final_out: dict[str, Any] = await graph.ainvoke(initial_state, config=config)
                return final_out

        output = _run_async_coro(_execute())

        if active_lease is not None and active_lease.is_lease_lost():
            raise LeaseLostError(f"Lease lost for investigation {inv_id} before persisting output.")

        if "__interrupt__" in output:
            if db.get(Investigation, inv_id) is None:
                raise LeaseLostError(f"Investigation {inv_id} deleted before saving review.")
            interrupts = output.get("__interrupt__") or []
            reason = "Clarification or human review required."
            if interrupts:
                first = interrupts[0]
                val = getattr(first, "value", first)
                if isinstance(val, dict) and val.get("reason"):
                    reason = str(val["reason"])

            existing_rev = db.scalar(
                select(Review).where(
                    Review.investigation_id == inv_id,
                    Review.status == "pending",
                )
            )
            if existing_rev is None:
                db.add(
                    Review(
                        investigation_id=inv_id,
                        owner_id=owner_id,
                        reason=reason,
                        status="pending",
                    )
                )
                db.commit()

            return RunnerOutcome(
                status=InvestigationStatus.NEEDS_REVIEW,
                stage="human_review",
                safe_message=f"Paused for human review: {reason}",
            )

        disposition = str(output.get("terminal_disposition") or "completed")
        if disposition == InvestigationStatus.FAILED.value:
            return RunnerOutcome(
                status=InvestigationStatus.FAILED,
                stage="failed",
                safe_message="Investigation failed during verification pipeline.",
                error_code="pipeline_failed",
            )
        if disposition == InvestigationStatus.PARTIAL.value:
            return RunnerOutcome(
                status=InvestigationStatus.PARTIAL,
                stage="completed_partial",
                safe_message="Investigation finished with partial results or warnings.",
            )
        return RunnerOutcome(
            status=InvestigationStatus.COMPLETED,
            stage="completed",
            safe_message="Investigation completed with verified source-linked verdicts.",
        )

    return _runner


class InvestigationWorker:
    """Durable PostgreSQL-backed investigation worker."""

    def __init__(
        self,
        *,
        session_factory: sessionmaker[Session] | None = None,
        settings: Settings | None = None,
        worker_id: str | None = None,
        lease_seconds: int = 60,
        heartbeat_interval_seconds: float | None = None,
        runner: JobRunnerFn | None = None,
        mcp_endpoints: dict[str, str] | None = None,
        transport: str | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.session_factory = session_factory or get_session_factory(self.settings)
        self.worker_id = worker_id or f"{socket.gethostname()}-{uuid.uuid4().hex[:8]}"
        self.lease_seconds = lease_seconds
        self.heartbeat_interval_seconds = (
            heartbeat_interval_seconds
            if heartbeat_interval_seconds is not None
            else max(0.05, lease_seconds / 3.0)
        )
        self.runner = runner or make_langgraph_runner(
            mcp_endpoints=mcp_endpoints, transport=transport
        )
        self._stop_requested = False

    def stop(self) -> None:
        self._stop_requested = True

    def run_once(self) -> bool:
        """Recover expired leases, drain artifact purges, and process at most one queued job."""
        from app.services.reports import drain_pending_artifact_purges

        drain_pending_artifact_purges(self.session_factory, self.settings)

        with self.session_factory() as db:
            svc = JobService(db, self.settings)
            svc.recover_expired_leases()
            job = svc.claim_next_job(self.worker_id, lease_seconds=self.lease_seconds)
            if job is None:
                return False

            expected_attempt = job.attempts
            job_id = job.id
            inv = db.get(Investigation, job.investigation_id)
            if inv is None:
                return False
            inv_id = inv.id

            heartbeat = _LeaseHeartbeat(
                session_factory=self.session_factory,
                settings=self.settings,
                job_id=job_id,
                worker_id=self.worker_id,
                expected_attempt=expected_attempt,
                lease_seconds=self.lease_seconds,
                interval_seconds=self.heartbeat_interval_seconds,
            )
            ctx_token = _active_lease_ctx.set(
                _ActiveLeaseContext(
                    job_id=job_id,
                    worker_id=self.worker_id,
                    attempt=expected_attempt,
                    is_lease_lost=lambda: heartbeat.lease_lost,
                )
            )
            try:
                initial_renewal = svc.renew_job_lease(
                    job_id,
                    self.worker_id,
                    lease_seconds=self.lease_seconds,
                    expected_attempt=expected_attempt,
                )
                if initial_renewal == "lease_lost":
                    logger.warning(
                        "Worker %s lost lease for job %s prior to execution.",
                        self.worker_id,
                        job_id,
                    )
                    return True
                if initial_renewal == "canceled":
                    svc.finalize_job(
                        job_id=job_id,
                        worker_id=self.worker_id,
                        final_status=InvestigationStatus.CANCELED,
                        stage="canceled",
                        safe_message="Investigation canceled prior to execution.",
                        expected_attempt=expected_attempt,
                    )
                    return True

                heartbeat.start()
                outcome = self.runner(db, inv, job, self.settings)
                if heartbeat.lease_lost:
                    logger.warning(
                        "Worker %s skipping finalize for job %s because lease was lost.",
                        self.worker_id,
                        job_id,
                    )
                    return True

                svc.finalize_job(
                    job_id=job_id,
                    worker_id=self.worker_id,
                    final_status=outcome.status,
                    stage=outcome.stage,
                    safe_message=outcome.safe_message,
                    error_code=outcome.error_code,
                    expected_attempt=expected_attempt,
                )
            except LeaseLostError:
                logger.warning(
                    "Worker %s aborted investigation %s after losing lease or deletion.",
                    self.worker_id,
                    inv_id,
                )
                db.rollback()
            except asyncio.CancelledError:
                db.rollback()
                if heartbeat.lease_lost:
                    logger.warning(
                        "Worker %s caught lease-loss cancellation on investigation %s.",
                        self.worker_id,
                        inv_id,
                    )
                else:
                    state = svc.renew_job_lease(
                        job_id,
                        self.worker_id,
                        lease_seconds=self.lease_seconds,
                        expected_attempt=expected_attempt,
                    )
                    if state == "lease_lost":
                        logger.warning(
                            "Worker %s lost lease during cancellation on investigation %s.",
                            self.worker_id,
                            inv_id,
                        )
                    elif state == "canceled":
                        svc.finalize_job(
                            job_id=job_id,
                            worker_id=self.worker_id,
                            final_status=InvestigationStatus.CANCELED,
                            stage="canceled",
                            safe_message="Investigation canceled at safe checkpoint.",
                            expected_attempt=expected_attempt,
                        )
                    else:
                        raise
            except Exception as exc:
                logger.exception("Worker error on investigation %s", inv_id)
                db.rollback()
                if not heartbeat.lease_lost:
                    svc.finalize_job(
                        job_id=job_id,
                        worker_id=self.worker_id,
                        final_status=InvestigationStatus.FAILED,
                        stage="failed",
                        safe_message="Investigation failed due to an unexpected worker error.",
                        error_code=type(exc).__name__[:64],
                        expected_attempt=expected_attempt,
                    )
            finally:
                heartbeat.stop()
                _active_lease_ctx.reset(ctx_token)
                # Re-sweep purges immediately for this investigation if deleted mid-flight.
                drain_pending_artifact_purges(
                    self.session_factory, self.settings, force_investigation_id=inv_id
                )
            return True

    def run_forever(self, poll_interval: float = 1.5) -> None:
        """Poll for jobs until stop() is called."""
        logger.info("Starting VeriLens worker %s", self.worker_id)
        while not self._stop_requested:
            did_work = self.run_once()
            if not did_work:
                time.sleep(poll_interval)


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    worker = InvestigationWorker()
    try:
        worker.run_forever()
    except KeyboardInterrupt:
        worker.stop()


if __name__ == "__main__":
    main()
