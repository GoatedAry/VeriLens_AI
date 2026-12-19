"""Phase 1 integration tests: auth, tenant isolation, uploads, jobs, worker leases, cancel."""

from __future__ import annotations

import io
from datetime import UTC, datetime, timedelta
from uuid import UUID

import jwt
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import select

from app.auth.jwt import AuthVerificationError, verify_bearer_token
from app.config import Settings
from app.db import get_session_factory
from app.models.entities import Investigation, InvestigationJob, Profile
from app.schemas.common import InvestigationStatus, JobStatus, UserRole
from app.services.jobs import JobService
from app.worker import InvestigationWorker, default_phase1_runner


def _png_bytes() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (24, 24), color=(15, 45, 90)).save(buf, format="PNG")
    return buf.getvalue()


def _demo_headers(client: TestClient, user_id: str, name: str) -> dict[str, str]:
    resp = client.post(
        "/api/v1/auth/demo-login",
        json={"user_id": user_id, "display_name": name},
    )
    assert resp.status_code == 200
    token = resp.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_health_and_unauthenticated_rejection(client: TestClient) -> None:
    assert client.get("/api/v1/health").status_code == 200
    ready = client.get("/api/v1/ready")
    assert ready.status_code == 200
    assert ready.json()["database"] == "ok"

    assert client.get("/api/v1/me").status_code == 401
    assert client.get("/api/v1/investigations").status_code == 401
    assert (
        client.post(
            "/api/v1/investigations",
            json={"input_type": "text", "text": "hi"},
        ).status_code
        == 401
    )


def test_live_mode_jwt_verification_rejects_invalid_and_accepts_signed() -> None:
    live_settings = Settings(
        app_env="test",
        app_mode="live",
        supabase_jwt_secret="live-hmac-secret-key-at-least-32-bytes-long",
        supabase_jwt_issuer="https://example.supabase.co/auth/v1",
        supabase_jwt_audience="authenticated",
    )
    now = datetime.now(UTC)
    valid_token = jwt.encode(
        {
            "sub": "user-live-1",
            "aud": "authenticated",
            "iss": "https://example.supabase.co/auth/v1",
            "exp": int((now + timedelta(minutes=15)).timestamp()),
            "email": "live@example.com",
        },
        live_settings.supabase_jwt_secret,
        algorithm="HS256",
    )
    claims = verify_bearer_token(valid_token, live_settings)
    assert claims.user_id == "user-live-1"
    assert claims.auth_mode == "live"

    expired_token = jwt.encode(
        {
            "sub": "user-live-1",
            "aud": "authenticated",
            "iss": "https://example.supabase.co/auth/v1",
            "exp": int((now - timedelta(minutes=5)).timestamp()),
        },
        live_settings.supabase_jwt_secret,
        algorithm="HS256",
    )
    try:
        verify_bearer_token(expired_token, live_settings)
        raise AssertionError("Expected expired token failure")
    except AuthVerificationError:
        pass


def test_tenant_isolation_uploads_and_concurrency_limit(client: TestClient) -> None:
    hdr_a = _demo_headers(client, "tenant-alpha", "Alpha")
    hdr_b = _demo_headers(client, "tenant-beta", "Beta")

    # Upload owned by Alpha
    up_resp = client.post(
        "/api/v1/uploads",
        headers=hdr_a,
        files={"file": ("sample.png", _png_bytes(), "image/png")},
    )
    assert up_resp.status_code == 201
    upload_id = up_resp.json()["id"]

    # Beta cannot view metadata, content, or delete Alpha's upload
    assert client.get(f"/api/v1/uploads/{upload_id}", headers=hdr_b).status_code == 404
    assert client.get(f"/api/v1/uploads/{upload_id}/content", headers=hdr_b).status_code == 404
    assert client.delete(f"/api/v1/uploads/{upload_id}", headers=hdr_b).status_code == 404

    # Alpha creates image investigation with idempotency key
    create_1 = client.post(
        "/api/v1/investigations",
        headers={**hdr_a, "Idempotency-Key": "idem-1"},
        json={"input_type": "image", "upload_id": upload_id, "text": "Check this screenshot"},
    )
    assert create_1.status_code == 202
    inv_id = create_1.json()["investigation_id"]

    # Repeat idempotency key returns same investigation
    create_1_dup = client.post(
        "/api/v1/investigations",
        headers={**hdr_a, "Idempotency-Key": "idem-1"},
        json={"input_type": "image", "upload_id": upload_id, "text": "Check this screenshot"},
    )
    assert create_1_dup.json()["investigation_id"] == inv_id

    # Referenced upload cannot be deleted
    assert client.delete(f"/api/v1/uploads/{upload_id}", headers=hdr_a).status_code == 409

    # Beta cannot read, list, cancel, or delete Alpha's investigation
    assert client.get(f"/api/v1/investigations/{inv_id}", headers=hdr_b).status_code == 404
    assert client.get(f"/api/v1/investigations/{inv_id}/events", headers=hdr_b).status_code == 404
    assert client.post(f"/api/v1/investigations/{inv_id}/cancel", headers=hdr_b).status_code == 404
    assert client.delete(f"/api/v1/investigations/{inv_id}", headers=hdr_b).status_code == 404
    assert client.get("/api/v1/investigations", headers=hdr_b).json()["items"] == []

    # Alpha creates 2nd active job (allowed, limit=2), 3rd returns 429
    create_2 = client.post(
        "/api/v1/investigations",
        headers=hdr_a,
        json={"input_type": "text", "text": "Second active claim."},
    )
    assert create_2.status_code == 202

    create_3 = client.post(
        "/api/v1/investigations",
        headers=hdr_a,
        json={"input_type": "text", "text": "Third concurrent claim should rate-limit."},
    )
    assert create_3.status_code == 429
    assert "Retry-After" in create_3.headers

    # Cancel both Alpha jobs cleanly
    assert client.post(f"/api/v1/investigations/{inv_id}/cancel", headers=hdr_a).status_code == 202
    assert (
        client.post(
            f"/api/v1/investigations/{create_2.json()['investigation_id']}/cancel",
            headers=hdr_a,
        ).status_code
        == 202
    )
    assert client.delete(f"/api/v1/investigations/{inv_id}", headers=hdr_a).status_code == 204
    assert client.delete(f"/api/v1/uploads/{upload_id}", headers=hdr_a).status_code == 204


def test_worker_lease_recovery_and_admin_metrics(
    client: TestClient, test_settings: Settings
) -> None:
    hdr = _demo_headers(client, "worker-user-1", "Worker Tester")
    resp = client.post(
        "/api/v1/investigations",
        headers=hdr,
        json={"input_type": "text", "text": "Public transit will expand next year."},
    )
    assert resp.status_code == 202
    inv_id = UUID(resp.json()["investigation_id"])

    # Simulate an expired worker lease before our live worker polls
    factory = get_session_factory(test_settings)
    with factory() as db:
        job = db.scalar(select(InvestigationJob).where(InvestigationJob.investigation_id == inv_id))
        assert job is not None
        job.status = JobStatus.RUNNING.value
        job.worker_id = "dead-worker-1"
        job.attempts = 1
        job.lease_expires_at = datetime.now(UTC) - timedelta(seconds=60)
        inv = db.get(Investigation, inv_id)
        assert inv is not None
        inv.status = InvestigationStatus.RUNNING.value
        db.commit()

    worker = InvestigationWorker(
        session_factory=factory,
        settings=test_settings,
        worker_id="w-live",
        runner=default_phase1_runner,
    )
    assert worker.run_once() is True

    detail = client.get(f"/api/v1/investigations/{inv_id}", headers=hdr)
    assert detail.status_code == 200
    assert detail.json()["status"] == InvestigationStatus.PARTIAL.value

    events = client.get(f"/api/v1/investigations/{inv_id}/events", headers=hdr).json()["events"]
    event_types = [e["event_type"] for e in events]
    assert "lease_expired_requeued" in event_types
    assert "job_started" in event_types

    # Admin metrics check: normal user forbidden, promoted admin allowed with aggregate-only output
    assert client.get("/api/v1/admin/metrics", headers=hdr).status_code == 403
    with factory() as db:
        prof = db.get(Profile, "worker-user-1")
        assert prof is not None
        prof.role = UserRole.ADMIN.value
        db.commit()
    metrics = client.get("/api/v1/admin/metrics", headers=hdr)
    assert metrics.status_code == 200
    body = metrics.json()
    assert body["db_ready"] is True
    assert body["total_investigations"] >= 1
    assert "input_text" not in str(body)
    assert JobService(factory(), test_settings) is not None
