"""Unit tests for SSRF URL validation, redirect blocking, and MCP scope tokens."""

from __future__ import annotations

import socket

import httpx
import pytest
import respx

from app.config import Settings
from app.services.url_safety import (
    UnsafeUrlError,
    assert_safe_public_url,
    safe_fetch_public_url,
)
from mcp_servers.common.auth import (
    ScopeAuthorizationError,
    issue_scope_token,
    verify_scope_token,
)


def test_ssrf_blocks_private_loopback_and_bad_schemes() -> None:
    bad_urls = [
        "file:///etc/passwd",
        "ftp://example.com/resource",
        "http://localhost/admin",
        "http://127.0.0.1/internal",
        "http://169.254.169.254/latest/meta-data/",
        "http://10.0.0.5/secret",
        "http://192.168.1.10/router",
        "http://100.64.0.1/cgnat",
        "http://[::1]/loopback",
        "https://user:pass@example.com/page",
        "https://example.com:8080/nonstandard",
    ]
    for url in bad_urls:
        with pytest.raises(UnsafeUrlError):
            assert_safe_public_url(url)


@pytest.mark.asyncio
async def test_ssrf_blocks_redirect_to_private_ip(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_getaddrinfo(host: str, port: int, type: int = 0) -> list[tuple]:
        if host == "public.example":
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))]
        raise socket.gaierror("Unexpected host")

    monkeypatch.setattr(socket, "getaddrinfo", fake_getaddrinfo)

    with respx.mock(assert_all_called=True) as mock_router:
        mock_router.get("https://public.example/article").mock(
            return_value=httpx.Response(
                302,
                headers={"Location": "http://127.0.0.1/secret"},
            )
        )
        async with httpx.AsyncClient(follow_redirects=False) as client:
            with pytest.raises(UnsafeUrlError):
                await safe_fetch_public_url("https://public.example/article", client=client)


def test_mcp_scope_token_verification_and_rejection() -> None:
    settings = Settings(
        app_env="test",
        app_mode="demo",
        mcp_internal_auth_secret="test-mcp-secret-1234567890-extra-bytes",
    )
    tok = issue_scope_token(
        actor_id="user-1",
        investigation_id="inv-1",
        allowed_server="web_research",
        allowed_tools=["search_web"],
        settings=settings,
    )
    scope = verify_scope_token(tok, expected_server="web_research", settings=settings)
    assert scope.actor_id == "user-1"
    assert scope.investigation_id == "inv-1"

    with pytest.raises(ScopeAuthorizationError):
        verify_scope_token(tok, expected_server="knowledge", settings=settings)

    with pytest.raises(ScopeAuthorizationError):
        verify_scope_token("forged.jwt.token", expected_server="web_research", settings=settings)

    expired = issue_scope_token(
        actor_id="user-1",
        investigation_id="inv-1",
        allowed_server="web_research",
        allowed_tools=["search_web"],
        settings=settings,
        expires_seconds=-10,
    )
    with pytest.raises(ScopeAuthorizationError):
        verify_scope_token(expired, expected_server="web_research", settings=settings)
