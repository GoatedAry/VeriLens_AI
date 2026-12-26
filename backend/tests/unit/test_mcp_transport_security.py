"""Regression tests for MCP transport security, CPU build consistency, and Compose recovery."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx
import pytest
import yaml

from app.config import Settings
from mcp_servers.common.auth import SCOPE_HEADER, issue_scope_token
from mcp_servers.common.runner import build_http_app
from mcp_servers.fact_check.server import mcp as factcheck_mcp
from mcp_servers.image_forensics.server import mcp as image_mcp
from mcp_servers.investigations.server import mcp as management_mcp
from mcp_servers.knowledge.server import mcp as knowledge_mcp
from mcp_servers.web_research.server import mcp as web_mcp

REPO_ROOT = Path(__file__).resolve().parents[3]
CUDA_FILTER_RE = re.compile(r"^(torch|torchvision|triton|cuda-[a-z0-9-]+|nvidia-[a-z0-9-]+)==")

MCP_SERVERS: list[tuple[str, str, int, Any]] = [
    ("web_research", "mcp-web:8101", 8101, web_mcp),
    ("fact_check", "mcp-factcheck:8102", 8102, factcheck_mcp),
    ("knowledge", "mcp-knowledge:8103", 8103, knowledge_mcp),
    ("image_forensics", "mcp-image:8104", 8104, image_mcp),
    ("investigations", "mcp-investigations:8105", 8105, management_mcp),
]


def _make_settings() -> Settings:
    return Settings(
        app_env="test",
        app_mode="demo",
        mcp_internal_auth_secret="test-mcp-secret-1234567890-extra-bytes",
    )


def _issue_token(server_name: str, settings: Settings) -> str:
    return issue_scope_token(
        actor_id="sec-user",
        investigation_id=str(uuid4()),
        allowed_server=server_name,
        allowed_tools=[],
        settings=settings,
    )


@pytest.mark.parametrize(("server_name", "docker_host", "port", "mcp_obj"), MCP_SERVERS)
def test_mcp_transport_security_settings_strict(
    server_name: str,
    docker_host: str,
    port: int,
    mcp_obj: Any,
) -> None:
    ts = mcp_obj.settings.transport_security
    assert ts is not None
    assert ts.enable_dns_rebinding_protection is True
    assert docker_host in ts.allowed_hosts
    assert "127.0.0.1:*" in ts.allowed_hosts
    assert "localhost:*" in ts.allowed_hosts
    assert "[::1]:*" in ts.allowed_hosts
    for host in ts.allowed_hosts:
        assert host not in {"*", "*:*"}
        assert not host.startswith("*.")
    for origin in ts.allowed_origins:
        assert origin not in {"*", "http://*", "https://*"}
        assert origin.startswith(("http://127.0.0.1:", "http://localhost:", "http://[::1]:"))
    # Server must not allow another service's Docker hostname.
    for other_name, other_docker_host, _, _ in MCP_SERVERS:
        if other_name != server_name:
            assert other_docker_host not in ts.allowed_hosts
    assert docker_host.endswith(f":{port}")


@pytest.mark.asyncio
@pytest.mark.parametrize(("server_name", "docker_host", "port", "mcp_obj"), MCP_SERVERS)
async def test_mcp_host_origin_and_hmac_enforcement(
    server_name: str,
    docker_host: str,
    port: int,
    mcp_obj: Any,
) -> None:
    settings = _make_settings()
    app = build_http_app(mcp_obj, server_name=server_name, settings=settings)
    valid_token = _issue_token(server_name, settings)
    base_headers = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
    }

    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url=f"http://{docker_host}") as http:
            # Missing and invalid HMAC tokens remain rejected with 403 on valid Docker host.
            resp_no_auth = await http.post("/mcp", json={})
            assert resp_no_auth.status_code == 403

            resp_bad_auth = await http.post(
                "/mcp",
                headers={**base_headers, SCOPE_HEADER: "invalid.token"},
                json={},
            )
            assert resp_bad_auth.status_code == 403

            # Legitimate Docker hostname passes both HMAC and DNS rebinding checks.
            resp_docker_ok = await http.post(
                "/mcp",
                headers={**base_headers, "Host": docker_host, SCOPE_HEADER: valid_token},
                json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}},
            )
            assert resp_docker_ok.status_code not in {403, 421}

            # Local development compatibility on default and custom ports.
            for local_host in (
                f"localhost:{port}",
                f"127.0.0.1:{port}",
                f"[::1]:{port}",
                "127.0.0.1:19876",
            ):
                resp_local = await http.post(
                    "/mcp",
                    headers={**base_headers, "Host": local_host, SCOPE_HEADER: valid_token},
                    json={"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
                )
                assert resp_local.status_code not in {403, 421}

            resp_local_origin = await http.post(
                "/mcp",
                headers={
                    **base_headers,
                    "Host": "localhost:19876",
                    "Origin": "http://localhost:19876",
                    SCOPE_HEADER: valid_token,
                },
                json={"jsonrpc": "2.0", "id": 3, "method": "tools/list", "params": {}},
            )
            assert resp_local_origin.status_code not in {403, 421}

            # Unauthorized hosts rejected with 421 even when HMAC token is valid.
            other_host = "mcp-factcheck:8101" if server_name != "fact_check" else "mcp-web:8102"
            for bad_host in (
                "evil.com",
                f"evil.com:{port}",
                docker_host.replace(f":{port}", ":9999"),
                other_host,
                f"localhost.evil.com:{port}",
                f"127.0.0.1.evil.com:{port}",
            ):
                resp_bad_host = await http.post(
                    "/mcp",
                    headers={**base_headers, "Host": bad_host, SCOPE_HEADER: valid_token},
                    json={"jsonrpc": "2.0", "id": 4, "method": "tools/list", "params": {}},
                )
                assert resp_bad_host.status_code == 421, f"{server_name} allowed {bad_host}"

            # Unauthorized Origin rejected with 403 even on legitimate Host with valid HMAC token.
            for bad_origin in ("https://evil.com", f"http://localhost.evil.com:{port}"):
                resp_bad_origin = await http.post(
                    "/mcp",
                    headers={
                        **base_headers,
                        "Host": docker_host,
                        "Origin": bad_origin,
                        SCOPE_HEADER: valid_token,
                    },
                    json={"jsonrpc": "2.0", "id": 5, "method": "tools/list", "params": {}},
                )
                assert resp_bad_origin.status_code == 403, f"{server_name} allowed {bad_origin}"


def test_cpu_requirements_consistent_with_lockfile() -> None:
    lock_lines = (
        (REPO_ROOT / "backend" / "requirements.lock").read_text(encoding="utf-8").splitlines()
    )
    cpu_text = (REPO_ROOT / "backend" / "requirements-cpu.txt").read_text(encoding="utf-8")
    cpu_lines = [
        line.strip()
        for line in cpu_text.splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]
    dockerfile = (REPO_ROOT / "backend" / "Dockerfile").read_text(encoding="utf-8")

    # Dockerfile must preserve the exact tested grep exclusion regex and non-root caches.
    assert CUDA_FILTER_RE.pattern in dockerfile
    assert "/data/hf_cache" in dockerfile
    assert "/data/easyocr" in dockerfile
    assert "USER verilens" in dockerfile

    removed = [line for line in lock_lines if CUDA_FILTER_RE.match(line)]
    remaining = [line for line in lock_lines if not CUDA_FILTER_RE.match(line)]

    assert any(line.startswith("torch==2.16.0") for line in removed)
    assert any(line.startswith("torchvision==0.29.2") for line in removed)
    assert not any(
        line.startswith(("torch==", "torchvision==", "triton==", "cuda-", "nvidia-"))
        for line in remaining
    )
    assert len(cpu_lines) == 2
    assert any(
        line.startswith("torch @ https://") and "torch-2.16.0%2Bcpu-" in line and "#sha256=" in line
        for line in cpu_lines
    )
    assert any(
        line.startswith("torchvision @ https://")
        and "torchvision-0.29.2%2Bcpu-" in line
        and "#sha256=" in line
        for line in cpu_lines
    )


def test_docker_compose_restart_policies_and_private_networking() -> None:
    data = yaml.safe_load((REPO_ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    services = data["services"]

    assert services["migrate"]["restart"] == "no"
    for name, cfg in services.items():
        if name == "migrate":
            continue
        assert cfg.get("restart") == "unless-stopped", f"{name} missing restart: unless-stopped"

    # Private data/MCP services must not publish host ports.
    for private_svc in (
        "postgres",
        "chroma",
        "migrate",
        "mcp-web",
        "mcp-factcheck",
        "mcp-knowledge",
        "mcp-image",
        "mcp-investigations",
        "worker",
    ):
        assert "ports" not in services[private_svc], f"{private_svc} must not expose host ports"

    for host_svc in ("api", "frontend"):
        for mapping in services[host_svc]["ports"]:
            assert str(mapping).startswith("127.0.0.1:"), f"{host_svc} port must bind loopback only"
