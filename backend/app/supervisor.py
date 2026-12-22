"""Lightweight process supervisor for the five private MCP servers and worker."""

from __future__ import annotations

import logging
import signal
import socket
import subprocess
import sys
import time
from dataclasses import dataclass

logger = logging.getLogger("verilens.supervisor")

MCP_SPECS: tuple[tuple[str, str, int], ...] = (
    ("web_research", "mcp_servers.web_research.server", 8101),
    ("fact_check", "mcp_servers.fact_check.server", 8102),
    ("knowledge", "mcp_servers.knowledge.server", 8103),
    ("image_forensics", "mcp_servers.image_forensics.server", 8104),
    ("investigations", "mcp_servers.investigations.server", 8105),
)


@dataclass
class ManagedProcess:
    name: str
    cmd: list[str]
    port: int | None
    proc: subprocess.Popen[bytes] | None = None


def _is_port_ready(host: str, port: int, timeout: float = 0.5) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def wait_for_mcp_readiness(
    processes: list[ManagedProcess],
    *,
    host: str = "127.0.0.1",
    timeout_seconds: float = 45.0,
    poll_interval: float = 0.25,
) -> None:
    """Block until every MCP server accepts TCP connections or raise on failure/timeout."""
    deadline = time.monotonic() + timeout_seconds
    pending = {p.name: p for p in processes if p.port is not None}

    while pending:
        for name in list(pending):
            mp = pending[name]
            if mp.proc is not None and mp.proc.poll() is not None:
                raise RuntimeError(
                    f"MCP server '{name}' exited prematurely with code {mp.proc.returncode}."
                )
            assert mp.port is not None
            if _is_port_ready(host, mp.port):
                logger.info("MCP server '%s' is ready on %s:%d", name, host, mp.port)
                pending.pop(name)

        if not pending:
            return
        if time.monotonic() >= deadline:
            missing = ", ".join(sorted(pending))
            raise TimeoutError(f"Timed out waiting for MCP servers: {missing}")
        time.sleep(poll_interval)


def terminate_all(processes: list[ManagedProcess], *, grace_seconds: float = 5.0) -> None:
    """Gracefully terminate all managed child processes, force-killing stragglers."""
    alive = [mp for mp in processes if mp.proc is not None and mp.proc.poll() is None]
    for mp in alive:
        assert mp.proc is not None
        logger.info("Stopping child process '%s' (pid=%d)", mp.name, mp.proc.pid)
        try:
            mp.proc.terminate()
        except OSError:
            pass

    deadline = time.monotonic() + grace_seconds
    for mp in alive:
        assert mp.proc is not None
        remaining = max(0.05, deadline - time.monotonic())
        try:
            mp.proc.wait(timeout=remaining)
        except subprocess.TimeoutExpired:
            logger.warning("Force-killing unresponsive child '%s' (pid=%d)", mp.name, mp.proc.pid)
            try:
                mp.proc.kill()
                mp.proc.wait(timeout=2.0)
            except OSError:
                pass


def run_supervisor(
    *,
    mcp_specs: tuple[tuple[str, str, int], ...] = MCP_SPECS,
    worker_cmd: list[str] | None = None,
    readiness_timeout: float = 45.0,
    poll_interval: float = 0.5,
) -> int:
    """Start MCP servers, verify readiness, launch worker, and supervise all children."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )
    py = sys.executable
    managed: list[ManagedProcess] = [
        ManagedProcess(
            name=name,
            cmd=[py, "-m", mod, "--host", "127.0.0.1", "--port", str(port)],
            port=port,
        )
        for name, mod, port in mcp_specs
    ]
    worker = ManagedProcess(
        name="worker",
        cmd=worker_cmd or [py, "-m", "app.worker"],
        port=None,
    )
    all_procs = [*managed, worker]
    stopping = False

    def _handle_signal(signum: int, _frame: object) -> None:
        nonlocal stopping
        if not stopping:
            logger.info("Received signal %d; shutting down supervisor.", signum)
            stopping = True

    prev_term = signal.signal(signal.SIGTERM, _handle_signal)
    prev_int = signal.signal(signal.SIGINT, _handle_signal)

    try:
        for mp in managed:
            logger.info("Starting MCP server '%s' on port %d", mp.name, mp.port)
            mp.proc = subprocess.Popen(mp.cmd)  # noqa: S603

        wait_for_mcp_readiness(managed, timeout_seconds=readiness_timeout)

        logger.info("All MCP servers ready; starting investigation worker.")
        worker.proc = subprocess.Popen(worker.cmd)  # noqa: S603

        while not stopping:
            for mp in all_procs:
                if mp.proc is not None:
                    rc = mp.proc.poll()
                    if rc is not None:
                        logger.error(
                            "Critical process '%s' (pid=%d) exited unexpectedly with code %d.",
                            mp.name,
                            mp.proc.pid,
                            rc,
                        )
                        return rc if rc != 0 else 1
            time.sleep(poll_interval)

        return 0
    except Exception as exc:
        logger.error("Supervisor startup/runtime failure: %s", exc)
        return 1
    finally:
        terminate_all(all_procs)
        signal.signal(signal.SIGTERM, prev_term)
        signal.signal(signal.SIGINT, prev_int)


if __name__ == "__main__":
    raise SystemExit(run_supervisor())
