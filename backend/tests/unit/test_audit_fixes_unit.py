"""Regression tests for Phase 1 audit fixes (config, PDF pipe, timeouts, SSRF DNS rebinding)."""

from __future__ import annotations

import asyncio
import multiprocessing
import socket
import time
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpcore
import httpx
import pytest
import respx
import yaml
from pydantic import ValidationError

from app.ai.llm import build_chat_model
from app.ai.mcp_client import (
    McpExecutionContext,
    ScopedMcpToolkit,
    VerilensMcpInterceptor,
    build_server_connections,
)
from app.config import Settings
from app.schemas.common import ToolStatus
from app.services.url_safety import (
    UnsafeUrlError,
    _PinnedPublicNetworkBackend,
    assert_safe_public_url,
    safe_fetch_public_url,
)
from mcp_servers.web_research import server as web_server

REPO_ROOT = Path(__file__).resolve().parents[3]


def _large_payload_worker(
    _raw: bytes,
    final_url: str,
    conn: Any,
    _max_bytes: int = 0,
    _max_pages: int = 0,
    max_chars: int = 200_000,
) -> None:
    text = "X" * min(max_chars, 195_000)
    try:
        conn.send(
            {
                "title": "Large Extracted PDF",
                "text": text,
                "canonical_url": final_url,
                "fetch_status": "ok",
            }
        )
    finally:
        conn.close()


def _stall_before_send_worker(
    _raw: bytes,
    _final_url: str,
    _conn: Any,
    _max_bytes: int = 0,
    _max_pages: int = 0,
    _max_chars: int = 0,
) -> None:
    time.sleep(30)


def _crash_before_send_worker(
    _raw: bytes,
    _final_url: str,
    conn: Any,
    _max_bytes: int = 0,
    _max_pages: int = 0,
    _max_chars: int = 0,
) -> None:
    try:
        raise RuntimeError("boom inside pdf worker")
    finally:
        conn.close()


def _send_then_stall_worker(
    _raw: bytes,
    final_url: str,
    conn: Any,
    _max_bytes: int = 0,
    _max_pages: int = 0,
    _max_chars: int = 0,
) -> None:
    conn.send(
        {
            "title": "Stall After Send",
            "text": "Y" * 120_000,
            "canonical_url": final_url,
            "fetch_status": "ok",
        }
    )
    conn.close()
    time.sleep(30)


def _mid_frame_stall_worker(
    _raw: bytes,
    _final_url: str,
    conn: Any,
    _max_bytes: int = 0,
    _max_pages: int = 0,
    _max_chars: int = 0,
) -> None:
    import os
    import struct

    # Write a partial length-prefixed frame (claims 100 KB payload, sends only 4 bytes) then stall.
    os.write(conn.fileno(), struct.pack("!i", 100_000) + b"part")
    time.sleep(30)


# --- Task 1: Production & Compose Configuration ---


def test_render_yaml_production_secrets_and_chroma_purge_flag() -> None:
    data = yaml.safe_load((REPO_ROOT / "render.yaml").read_text(encoding="utf-8"))
    services = {svc["name"]: svc for svc in data["services"]}

    api_env = {e["key"]: e for e in services["verilens-api"]["envVars"]}
    worker_env = {e["key"]: e for e in services["verilens-worker-and-mcp"]["envVars"]}

    assert "DEMO_AUTH_SECRET" in api_env
    assert api_env["DEMO_AUTH_SECRET"].get("generateValue") is True
    assert "DEMO_AUTH_SECRET" in worker_env
    assert worker_env["DEMO_AUTH_SECRET"]["fromService"]["name"] == "verilens-api"
    assert worker_env["DEMO_AUTH_SECRET"]["fromService"]["envVarKey"] == "DEMO_AUTH_SECRET"

    assert "MCP_INTERNAL_AUTH_SECRET" in worker_env
    assert api_env["CHROMA_PURGE_VIA_WORKER"]["value"] == "true"

    # Production invariants stay strict: default DEMO_AUTH_SECRET is rejected
    with pytest.raises(ValidationError, match="demo_auth_secret"):
        Settings(
            _env_file=None,  # type: ignore[call-arg]
            app_env="production",
            app_mode="live",
            database_url="postgresql://user:pass@db.internal:5432/verilens",
            supabase_url="https://proj.supabase.co",
            supabase_server_key="srv-key",
            storage_backend="supabase",
            frontend_origin="https://verilens.example",
            mcp_internal_auth_secret="prod-mcp-secret-value-at-least-32-chars",
            demo_auth_secret="dev-only-demo-secret-change-me-32b",
        )

    # With DEMO_AUTH_SECRET supplied, production settings validate cleanly
    cfg = Settings(
        app_env="production",
        app_mode="live",
        database_url="postgresql://user:pass@db.internal:5432/verilens",
        supabase_url="https://proj.supabase.co",
        supabase_server_key="srv-key",
        storage_backend="supabase",
        frontend_origin="https://verilens.example",
        mcp_internal_auth_secret="prod-mcp-secret-value-at-least-32-chars",
        demo_auth_secret="prod-demo-secret-value-at-least-32-chars",
        chroma_purge_via_worker=True,
    )
    assert cfg.chroma_purge_via_worker is True


def test_docker_compose_defines_required_auth_secrets_across_backend_services() -> None:
    data = yaml.safe_load((REPO_ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    services = data["services"]
    backend_services = [
        "migrate",
        "mcp-web",
        "mcp-factcheck",
        "mcp-knowledge",
        "mcp-image",
        "mcp-investigations",
        "api",
        "worker",
    ]
    for name in backend_services:
        env = services[name]["environment"]
        assert "DEMO_AUTH_SECRET" in env, f"{name} missing DEMO_AUTH_SECRET"
        assert "MCP_INTERNAL_AUTH_SECRET" in env, f"{name} missing MCP_INTERNAL_AUTH_SECRET"


# --- Task 2: PDF Subprocess Pipe Deadlock & Limits ---


def test_pdf_subprocess_defaults_preserved() -> None:
    cfg = Settings(app_env="test", app_mode="demo")
    assert cfg.pdf_max_bytes == 20 * 1024 * 1024
    assert cfg.pdf_extract_timeout_seconds == 60.0
    assert cfg.pdf_max_pages == 100
    assert cfg.pdf_max_text_chars == 200_000
    assert cfg.pdf_max_concurrent == 2
    assert web_server.MAX_PDF_BYTES == 20 * 1024 * 1024
    assert web_server.PDF_EXTRACT_TIMEOUT_SECONDS == 60.0
    assert web_server.MAX_PDF_PAGES == 100
    assert web_server.MAX_PDF_TEXT_CHARS == 200_000
    assert web_server.PDF_MAX_CONCURRENT == 2


def test_pdf_subprocess_handles_large_payload_without_pipe_deadlock() -> None:
    started = time.perf_counter()
    res = web_server._extract_pdf_bounded_process(
        b"%PDF-1.4\nlarge",
        "https://example.org/large.pdf",
        timeout_seconds=10.0,
        worker_fn=_large_payload_worker,
    )
    elapsed = time.perf_counter() - started
    assert res["fetch_status"] == "ok"
    assert len(res["text"]) == 195_000
    assert elapsed < 8.0
    assert multiprocessing.active_children() == []


def test_pdf_subprocess_handles_malformed_crash_and_stall() -> None:
    malformed = web_server._extract_pdf_bounded_process(
        b"definitely-not-a-pdf",
        "https://example.org/bad.pdf",
        timeout_seconds=10.0,
    )
    assert malformed["fetch_status"] == "empty"
    assert malformed["text"] == ""

    crashed = web_server._extract_pdf_bounded_process(
        b"%PDF-1.4\ncrash",
        "https://example.org/crash.pdf",
        timeout_seconds=10.0,
        worker_fn=_crash_before_send_worker,
    )
    assert crashed["fetch_status"] == "empty"
    assert multiprocessing.active_children() == []

    started = time.perf_counter()
    with pytest.raises(TimeoutError, match="exceeded timeout"):
        web_server._extract_pdf_bounded_process(
            b"%PDF-1.4\nstall",
            "https://example.org/stall.pdf",
            timeout_seconds=0.4,
            worker_fn=_stall_before_send_worker,
        )
    assert time.perf_counter() - started < 4.0
    assert multiprocessing.active_children() == []

    # Payload received then child stalls exiting -> still killed cleanly without waiting 30s
    started = time.perf_counter()
    res = web_server._extract_pdf_bounded_process(
        b"%PDF-1.4\nsend-stall",
        "https://example.org/send-stall.pdf",
        timeout_seconds=8.0,
        worker_fn=_send_then_stall_worker,
    )
    assert res["fetch_status"] == "ok"
    assert len(res["text"]) == 120_000
    assert time.perf_counter() - started < 15.0
    assert multiprocessing.active_children() == []


def test_pdf_subprocess_terminates_mid_frame_pipe_stall() -> None:
    import threading

    started = time.perf_counter()
    with pytest.raises(TimeoutError, match="exceeded timeout"):
        web_server._extract_pdf_bounded_process(
            b"%PDF-1.4\nmidframe",
            "https://example.org/midframe.pdf",
            timeout_seconds=1.5,
            worker_fn=_mid_frame_stall_worker,
        )
    elapsed = time.perf_counter() - started
    assert elapsed < 6.0
    assert multiprocessing.active_children() == []
    assert [t for t in threading.enumerate() if t.name == "verilens-pdf-pipe-reader"] == []


# --- Task 3: Timeout Coordination ---


def test_operation_specific_timeout_budgets_resolve_pdf_mcp_conflict() -> None:
    cfg = Settings(
        app_env="test",
        app_mode="demo",
        http_fetch_timeout_seconds=15.0,
        pdf_extract_timeout_seconds=60.0,
        mcp_tool_timeout_seconds=45.0,
        llm_timeout_seconds=22.0,
        groq_api_key="test-key",
    )
    assert cfg.resolved_mcp_web_fetch_timeout_seconds == 90.0
    assert cfg.resolved_mcp_web_fetch_timeout_seconds > cfg.pdf_extract_timeout_seconds

    ctx = McpExecutionContext(
        actor_id="u1",
        investigation_id=str(uuid4()),
        settings=cfg,
        timeout_seconds=cfg.mcp_tool_timeout_seconds,
    )
    assert ctx.effective_timeout_seconds("web_research", "fetch_article") == 90.0
    assert ctx.effective_timeout_seconds("web_research", "extract_article_metadata") == 90.0
    assert ctx.effective_timeout_seconds("web_research", "search_web") == 45.0
    assert ctx.effective_timeout_seconds("knowledge", "search_evidence") == 45.0

    conns = build_server_connections(ctx=ctx, transport="streamable_http")
    assert conns["web_research"]["timeout"] == 90.0
    assert conns["knowledge"]["timeout"] == 45.0

    llm = build_chat_model(cfg)
    assert llm is not None
    assert llm.request_timeout == 22.0


@pytest.mark.asyncio
async def test_mcp_interceptor_uses_tool_timeout_and_no_blind_timeout_retry() -> None:
    cfg = Settings(
        app_env="test",
        app_mode="demo",
        http_fetch_timeout_seconds=1.0,
        pdf_extract_timeout_seconds=2.0,
        mcp_tool_timeout_seconds=1.0,
        mcp_web_fetch_timeout_seconds=3.0,
    )
    ctx = McpExecutionContext(
        actor_id="u1",
        investigation_id=str(uuid4()),
        settings=cfg,
        timeout_seconds=0.2,
        tool_timeouts={("web_research", "fetch_article"): 1.5},
    )
    interceptor = VerilensMcpInterceptor(ctx)

    class _FakeReq:
        def __init__(self, server_name: str, name: str) -> None:
            self.server_name = server_name
            self.name = name
            self.headers: dict[str, str] = {}
            self.args: dict[str, Any] = {}

        def override(self, **kwargs: Any) -> Any:
            clone = _FakeReq(self.server_name, self.name)
            clone.headers = kwargs.get("headers", self.headers)
            clone.args = self.args
            return clone

    async def slow_handler(_req: Any) -> str:
        await asyncio.sleep(0.35)
        return "ok"

    # fetch_article gets 1.5s budget (> 0.2s default) so a 0.35s call succeeds
    res = await interceptor(_FakeReq("web_research", "fetch_article"), slow_handler)  # type: ignore[arg-type]
    assert res == "ok"

    # search_web gets 0.2s default budget so a 0.35s call times out
    with pytest.raises(TimeoutError):
        await interceptor(_FakeReq("web_research", "search_web"), slow_handler)  # type: ignore[arg-type]

    # ScopedMcpToolkit.call_tool must NOT double-retry on TimeoutError
    calls = 0

    class _TimeoutTool:
        name = "web_research_fetch_article"

        async def ainvoke(self, _args: dict[str, Any]) -> Any:
            nonlocal calls
            calls += 1
            raise TimeoutError("timed out")

    toolkit = ScopedMcpToolkit(ctx, transport="streamable_http")
    toolkit._tools_by_name = {"web_research_fetch_article": _TimeoutTool()}  # type: ignore[dict-item]
    parsed = await toolkit.call_tool("web_research", "fetch_article", {"url": "https://a.example"})
    assert calls == 1
    assert parsed.status == ToolStatus.UNAVAILABLE
    assert parsed.error is not None and parsed.error.code == "mcp_tool_timeout"
    assert parsed.error.retryable is False


# --- Task 5: SSRF & DNS Rebinding Protection ---


def test_ssrf_blocks_obfuscated_ipv4_literals() -> None:
    for url in (
        "http://2130706433/admin",  # 127.0.0.1 decimal
        "http://0x7f000001/admin",  # 127.0.0.1 hex
        "http://0177.0.0.1/admin",  # 127.0.0.1 octal
        "http://127.1/admin",  # 127.0.0.1 shortened
        "http://2852039166/latest/meta-data/",  # 169.254.169.254 decimal
    ):
        with pytest.raises(UnsafeUrlError):
            assert_safe_public_url(url)


class _RecordingStream(httpcore.AsyncNetworkStream):
    def __init__(self, response_bytes: bytes) -> None:
        self._buf = bytearray(response_bytes)
        self.tls_server_hostname: str | None = None

    async def read(self, max_bytes: int, timeout: float | None = None) -> bytes:
        if not self._buf:
            return b""
        chunk = bytes(self._buf[:max_bytes])
        del self._buf[:max_bytes]
        return chunk

    async def write(self, buffer: bytes, timeout: float | None = None) -> None:
        return None

    async def aclose(self) -> None:
        return None

    async def start_tls(
        self,
        ssl_context: Any,
        server_hostname: str | None = None,
        timeout: float | None = None,
    ) -> httpcore.AsyncNetworkStream:
        self.tls_server_hostname = server_hostname
        return self

    def get_extra_info(self, info: str) -> Any:
        return None


class _RecordingBackend(httpcore.AsyncNetworkBackend):
    def __init__(self, raw_http_response: bytes) -> None:
        self.connected_targets: list[tuple[str, int]] = []
        self.streams: list[_RecordingStream] = []
        self._raw = raw_http_response

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: Any = None,
    ) -> httpcore.AsyncNetworkStream:
        self.connected_targets.append((host, port))
        s = _RecordingStream(self._raw)
        self.streams.append(s)
        return s

    async def connect_unix_socket(
        self, path: str, timeout: float | None = None, socket_options: Any = None
    ) -> httpcore.AsyncNetworkStream:
        raise AssertionError("unix socket must never be called")

    async def sleep(self, seconds: float) -> None:
        await asyncio.sleep(seconds)


@pytest.mark.asyncio
async def test_dns_rebinding_uses_pinned_public_ip_and_preserves_tls_sni(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    dns_calls = 0

    def rebinding_getaddrinfo(host: str, port: int, type: int = 0) -> list[tuple[Any, ...]]:
        nonlocal dns_calls
        dns_calls += 1
        # First lookup returns public IP; any second lookup would return loopback 127.0.0.1!
        ip = "93.184.216.34" if dns_calls == 1 else "127.0.0.1"
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port))]

    monkeypatch.setattr(socket, "getaddrinfo", rebinding_getaddrinfo)

    raw_response = (
        b"HTTP/1.1 200 OK\r\n"
        b"Content-Type: text/html; charset=utf-8\r\n"
        b"Content-Length: 19\r\n"
        b"Connection: close\r\n\r\n"
        b"<p>Public page.</p>"
    )
    spy = _RecordingBackend(raw_response)

    orig_anyio = httpcore.AnyIOBackend
    monkeypatch.setattr(httpcore, "AnyIOBackend", lambda: spy)
    try:
        res = await safe_fetch_public_url("https://rebind.example/report")
    finally:
        monkeypatch.setattr(httpcore, "AnyIOBackend", orig_anyio)

    assert res.status_code == 200
    assert res.text == "<p>Public page.</p>"
    # DNS resolved only once; TCP connected strictly to the validated IP literal, NOT 127.0.0.1
    assert dns_calls == 1
    assert spy.connected_targets == [("93.184.216.34", 443)]
    # Original hostname preserved for TLS SNI / certificate hostname verification
    assert spy.streams[0].tls_server_hostname == "rebind.example"


@pytest.mark.asyncio
async def test_pinned_backend_fails_closed_for_unpinned_private_ip_and_unix_socket(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda host, port, type=0: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("169.254.169.254", port))
        ],
    )
    spy = _RecordingBackend(b"")
    backend = _PinnedPublicNetworkBackend(inner=spy)

    with pytest.raises(UnsafeUrlError):
        await backend.connect_tcp("metadata.example", 80)
    assert spy.connected_targets == []

    with pytest.raises(UnsafeUrlError):
        await backend.connect_unix_socket("/var/run/docker.sock")


@pytest.mark.asyncio
async def test_redirect_revalidates_dns_rebinding_and_allows_public_pdf(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    hop_counts: dict[str, int] = {}

    def fake_getaddrinfo(host: str, port: int, type: int = 0) -> list[tuple[Any, ...]]:
        hop_counts[host] = hop_counts.get(host, 0) + 1
        if host == "public.example":
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))]
        if host == "evil-rebind.example":
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.5", port))]
        raise socket.gaierror("unknown host")

    monkeypatch.setattr(socket, "getaddrinfo", fake_getaddrinfo)

    with respx.mock(assert_all_called=True) as router:
        router.get("https://public.example/go").mock(
            return_value=httpx.Response(
                302, headers={"Location": "https://evil-rebind.example/secret"}
            )
        )
        async with httpx.AsyncClient(follow_redirects=False) as client:
            with pytest.raises(UnsafeUrlError):
                await safe_fetch_public_url("https://public.example/go", client=client)

    with respx.mock(assert_all_called=True) as router:
        router.get("https://public.example/doc.pdf").mock(
            return_value=httpx.Response(
                200,
                headers={"Content-Type": "application/pdf"},
                content=b"%PDF-1.4\nhello",
            )
        )
        async with httpx.AsyncClient(follow_redirects=False) as client:
            pdf_res = await safe_fetch_public_url("https://public.example/doc.pdf", client=client)
            assert pdf_res.content_type == "application/pdf"
            assert pdf_res.raw_bytes.startswith(b"%PDF-1.4")
