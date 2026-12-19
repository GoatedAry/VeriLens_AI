"""Shared CLI/ASGI launcher for independent VeriLens FastMCP servers."""

from __future__ import annotations

import argparse
from typing import Any

import uvicorn
from mcp.server.fastmcp import FastMCP
from starlette.applications import Starlette

from app.config import Settings, get_settings
from mcp_servers.common.auth import ScopeAuthMiddleware


def build_http_app(
    mcp_server: FastMCP[Any],
    *,
    server_name: str,
    settings: Settings | None = None,
) -> Starlette:
    """Wrap FastMCP Streamable HTTP Starlette app with out-of-band ScopeAuthMiddleware."""
    # Reset cached session manager so create_app() is reusable across servers/tests.
    mcp_server._session_manager = None  # noqa: SLF001
    app = mcp_server.streamable_http_app()
    app.add_middleware(
        ScopeAuthMiddleware,
        server_name=server_name,
        settings=settings or get_settings(),
    )
    return app


def run_mcp_cli(
    mcp_server: FastMCP[Any],
    *,
    server_name: str,
    default_port: int,
) -> None:
    """Parse CLI args and launch FastMCP via streamable_http or stdio."""
    parser = argparse.ArgumentParser(description=f"VeriLens {server_name} MCP server")
    parser.add_argument(
        "--transport",
        choices=["streamable_http", "stdio"],
        default="streamable_http",
    )
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=default_port)
    args = parser.parse_args()

    if args.transport == "stdio":
        mcp_server.run(transport="stdio")
        return

    app = build_http_app(mcp_server, server_name=server_name)
    uvicorn.run(app, host=args.host, port=args.port, log_level="info")
