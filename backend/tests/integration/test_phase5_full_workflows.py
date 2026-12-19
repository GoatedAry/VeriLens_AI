"""Phase 5 integration tests: URL flow, Image+EasyOCR flow, timeline, HTML/PDF export, deletion."""

from __future__ import annotations

import asyncio
import io
import socket
import threading
from collections.abc import Generator
from pathlib import Path
from uuid import UUID

import chromadb
import pytest
import uvicorn
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw, ImageFont
from sqlalchemy import text

from app.config import Settings
from app.db import get_engine, get_session_factory
from app.schemas.common import InvestigationStatus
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


class _ThreadedMcpSuiteP5:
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

        def _run() -> None:
            async def _serve() -> None:
                tasks = []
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

            asyncio.run(_serve())

        self._thread = threading.Thread(target=_run, daemon=True)
        self._thread.start()
        assert self._ready.wait(timeout=15.0)
        return self.endpoints

    def stop(self) -> None:
        for srv in self._servers:
            srv.should_exit = True
        if self._thread:
            self._thread.join(timeout=5.0)


@pytest.fixture(scope="module")
def mcp_suite_p5(pg_test_env: dict[str, str]) -> Generator[dict[str, str], None, None]:
    suite = _ThreadedMcpSuiteP5()
    eps = suite.start()
    try:
        yield eps
    finally:
        suite.stop()


def _demo_headers(client: TestClient, user_id: str) -> dict[str, str]:
    resp = client.post(
        "/api/v1/auth/demo-login",
        json={"user_id": user_id, "display_name": user_id},
    )
    assert resp.status_code == 200
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def _make_text_png(caption: str) -> bytes:
    img = Image.new("RGB", (640, 180), color=(255, 255, 255))
    draw = ImageDraw.Draw(img)
    font = ImageFont.load_default(size=24)
    draw.text((24, 65), caption, fill=(15, 23, 42), font=font)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def test_url_investigation_timeline_report_export_and_deletion(
    client: TestClient,
    test_settings: Settings,
    mcp_suite_p5: dict[str, str],
) -> None:
    hdr = _demo_headers(client, "p5-url-user")
    factory = get_session_factory(test_settings)
    worker = InvestigationWorker(
        session_factory=factory,
        settings=test_settings,
        worker_id="p5-worker-1",
        mcp_endpoints=mcp_suite_p5,
        transport="streamable_http",
    )

    create_resp = client.post(
        "/api/v1/investigations",
        headers=hdr,
        json={
            "input_type": "url",
            "url": "https://demo.verilens.local/articles/solar-microgrid-pilot",
        },
    )
    assert create_resp.status_code == 202
    inv_id = create_resp.json()["investigation_id"]
    assert worker.run_once() is True

    detail = client.get(f"/api/v1/investigations/{inv_id}", headers=hdr).json()
    assert detail["status"] == InvestigationStatus.COMPLETED.value

    timeline = client.get(f"/api/v1/investigations/{inv_id}/timeline", headers=hdr)
    assert timeline.status_code == 200
    assert len(timeline.json()["dated_sources"]) >= 1

    html_dl = client.get(
        f"/api/v1/investigations/{inv_id}/report/download?format=html",
        headers=hdr,
    )
    assert html_dl.status_code == 200
    assert "DEMO — fixture data" in html_dl.text
    assert "VeriLens AI Investigation Report" in html_dl.text

    pdf_dl = client.get(
        f"/api/v1/investigations/{inv_id}/report/download?format=pdf",
        headers=hdr,
    )
    assert pdf_dl.status_code == 200
    assert pdf_dl.content.startswith(b"%PDF-")

    # Verify Chroma collection and checkpoint rows exist before delete, then are purged
    col_name = f"inv_{UUID(inv_id).hex}"
    chroma_dir = str(Path(test_settings.local_chroma_dir).resolve())
    chroma_client = chromadb.PersistentClient(path=chroma_dir)
    assert col_name in [c.name for c in chroma_client.list_collections()]

    del_resp = client.delete(f"/api/v1/investigations/{inv_id}", headers=hdr)
    assert del_resp.status_code == 204
    assert col_name not in [c.name for c in chroma_client.list_collections()]

    with get_engine(test_settings).connect() as conn:
        cnt = conn.execute(
            text("SELECT COUNT(*) FROM checkpoints WHERE thread_id = :tid"),
            {"tid": f"inv:{inv_id}"},
        ).scalar()
        assert cnt == 0


def test_image_ocr_forensics_workflow(
    client: TestClient,
    test_settings: Settings,
    mcp_suite_p5: dict[str, str],
) -> None:
    hdr = _demo_headers(client, "p5-img-user")
    factory = get_session_factory(test_settings)
    worker = InvestigationWorker(
        session_factory=factory,
        settings=test_settings,
        worker_id="p5-worker-img",
        mcp_endpoints=mcp_suite_p5,
        transport="streamable_http",
    )

    png = _make_text_png("Harbor solar microgrid 12 MW")
    up = client.post(
        "/api/v1/uploads",
        headers=hdr,
        files={"file": ("screenshot.png", png, "image/png")},
    )
    assert up.status_code == 201
    upload_id = up.json()["id"]

    # Private image content is accessible to owner only
    assert client.get(f"/api/v1/uploads/{upload_id}/content", headers=hdr).status_code == 200

    create_resp = client.post(
        "/api/v1/investigations",
        headers=hdr,
        json={
            "input_type": "image",
            "upload_id": upload_id,
            "options": {"include_image_analysis": True},
        },
    )
    assert create_resp.status_code == 202
    inv_id = create_resp.json()["investigation_id"]
    assert worker.run_once() is True

    img_resp = client.get(f"/api/v1/investigations/{inv_id}/image", headers=hdr)
    assert img_resp.status_code == 200
    img_data = img_resp.json()
    assert img_data["classifier_status"] == "not_evaluated"
    assert img_data["ocr_text"] is not None
    assert "Harbor" in img_data["ocr_text"] or "solar" in img_data["ocr_text"].lower()
