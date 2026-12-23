"""Regression tests for MCP supervisor lifecycle and enforceable PDF timeout."""

from __future__ import annotations

import multiprocessing
import socket
import sys
import threading
import time
from typing import Any

import pytest

from app.supervisor import ManagedProcess, run_supervisor, terminate_all, wait_for_mcp_readiness
from mcp_servers.web_research import server as web_server


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _hang_worker(
    _raw: bytes,
    _url: str,
    _conn: Any,
    _max_bytes: int = 0,
    _max_pages: int = 0,
    _max_chars: int = 0,
) -> None:
    time.sleep(30)


def test_supervisor_waits_for_readiness_and_stops_on_crash(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    port = _free_port()
    mcp_script = (
        f"import socket, time; "
        f"s = socket.socket(); s.bind(('127.0.0.1', {port})); s.listen(1); "
        f"time.sleep(30)"
    )
    # Worker exits with code 2 after 0.3s to simulate unexpected critical crash
    worker_cmd = [sys.executable, "-c", "import time, sys; time.sleep(0.3); sys.exit(2)"]

    monkeypatch.setattr(
        "app.supervisor.ManagedProcess",
        ManagedProcess,
    )

    # Patch Popen command for the single dummy MCP server
    orig_popen = __import__("subprocess").Popen
    spawned: list[Any] = []

    def fake_popen(cmd: list[str], **kwargs: Any) -> Any:
        if "-m" in cmd and "dummy_mcp" in cmd:
            p = orig_popen([sys.executable, "-c", mcp_script], **kwargs)
        else:
            p = orig_popen(cmd, **kwargs)
        spawned.append(p)
        return p

    monkeypatch.setattr("app.supervisor.subprocess.Popen", fake_popen)

    rc = run_supervisor(
        mcp_specs=(("dummy_mcp", "dummy_mcp", port),),
        worker_cmd=worker_cmd,
        readiness_timeout=5.0,
        poll_interval=0.1,
    )
    assert rc == 2
    # Every spawned child process must be terminated (no orphans)
    assert all(p.poll() is not None for p in spawned)


def test_supervisor_readiness_fails_if_mcp_crashes_on_startup() -> None:
    import subprocess

    proc = subprocess.Popen([sys.executable, "-c", "import sys; sys.exit(3)"])
    mp = ManagedProcess(name="dead_mcp", cmd=[], port=_free_port(), proc=proc)
    try:
        with pytest.raises(RuntimeError, match="exited prematurely"):
            wait_for_mcp_readiness([mp], timeout_seconds=2.0, poll_interval=0.05)
    finally:
        terminate_all([mp])


def test_supervisor_graceful_shutdown_on_sigint() -> None:
    port = _free_port()
    mcp_script = (
        f"import socket, time; "
        f"s = socket.socket(); s.bind(('127.0.0.1', {port})); s.listen(1); "
        f"time.sleep(30)"
    )
    worker_script = "import time; time.sleep(30)"

    import signal
    import subprocess

    orig_popen = subprocess.Popen
    spawned: list[subprocess.Popen[bytes]] = []

    def fake_popen(cmd: list[str], **kwargs: Any) -> subprocess.Popen[bytes]:
        if "-m" in cmd and "dummy_mcp" in cmd:
            p = orig_popen([sys.executable, "-c", mcp_script], **kwargs)
        elif "-m" in cmd and "app.worker" in cmd:
            p = orig_popen([sys.executable, "-c", worker_script], **kwargs)
        else:
            p = orig_popen(cmd, **kwargs)
        spawned.append(p)
        return p

    # Run supervisor with patched Popen and send SIGINT after startup
    old_popen = __import__("app.supervisor", fromlist=["subprocess"]).subprocess.Popen
    __import__("app.supervisor", fromlist=["subprocess"]).subprocess.Popen = fake_popen
    try:
        def _send_sigint() -> None:
            time.sleep(0.8)
            signal.raise_signal(signal.SIGINT)

        t = threading.Thread(target=_send_sigint, daemon=True)
        t.start()
        rc = run_supervisor(
            mcp_specs=(("dummy_mcp", "dummy_mcp", port),),
            worker_cmd=[sys.executable, "-m", "app.worker"],
            readiness_timeout=5.0,
            poll_interval=0.1,
        )
        t.join(timeout=2.0)
        assert rc == 0
        assert all(p.poll() is not None for p in spawned)
    finally:
        __import__("app.supervisor", fromlist=["subprocess"]).subprocess.Popen = old_popen


def test_pdf_subprocess_timeout_terminates_hung_extractor() -> None:
    started = time.perf_counter()
    with pytest.raises(TimeoutError, match="exceeded timeout"):
        web_server._extract_pdf_bounded_process(
            b"%PDF-1.4\nhang",
            "https://example.org/hang.pdf",
            timeout_seconds=0.4,
            worker_fn=_hang_worker,
        )
    elapsed = time.perf_counter() - started
    # Must terminate promptly rather than waiting 30s for _hang_worker
    assert elapsed < 3.0
    assert multiprocessing.active_children() == []
