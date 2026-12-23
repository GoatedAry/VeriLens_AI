"""Real MCP client wrapper using langchain-mcp-adapters with scope injection, budget, and audit."""

from __future__ import annotations

import asyncio
import json
import logging
import random
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from langchain_core.tools import BaseTool
from langchain_mcp_adapters.client import MultiServerMCPClient
from langchain_mcp_adapters.interceptors import MCPToolCallRequest
from langchain_mcp_adapters.sessions import Connection, StdioConnection, StreamableHttpConnection

from app.config import Settings
from app.db import get_session_factory
from app.models.entities import ToolAudit
from app.schemas.common import ToolError, ToolResult, ToolStatus
from mcp_servers.common.auth import SCOPE_HEADER, STDIO_SCOPE_ENV, issue_scope_token
from mcp_servers.common.contracts import redact_args

EXPECTED_MCP_TOOLS: dict[str, set[str]] = {
    "web_research": {"search_web", "fetch_article", "extract_article_metadata"},
    "fact_check": {"search_fact_checks", "retrieve_fact_check", "find_related_claims"},
    "knowledge": {
        "index_evidence",
        "search_evidence",
        "retrieve_document",
        "find_similar_evidence",
        "get_evidence_metadata",
    },
    "image_forensics": {
        "extract_image_metadata",
        "extract_image_text",
        "detect_synthetic_image",
        "find_similar_images",
    },
    "investigations": {
        "create_investigation",
        "retrieve_investigation",
        "save_verified_evidence",
        "generate_report",
    },
}


class ToolBudgetExceededError(RuntimeError):
    """Raised when an investigation exceeds its configured MCP tool-call budget."""


@dataclass
class McpExecutionContext:
    actor_id: str
    investigation_id: str
    settings: Settings
    max_tool_calls: int = 60
    tool_calls_used: int = 0
    timeout_seconds: float = 45.0
    tool_timeouts: dict[tuple[str, str], float] | None = None
    cancel_check: Callable[[], bool] | None = None

    def effective_timeout_seconds(self, server_name: str, tool_name: str) -> float:
        """Return operation-specific hard timeout budget for an MCP tool call."""
        if self.tool_timeouts and (server_name, tool_name) in self.tool_timeouts:
            return self.tool_timeouts[(server_name, tool_name)]
        if server_name == "web_research" and tool_name in {
            "fetch_article",
            "extract_article_metadata",
        }:
            return self.settings.resolved_mcp_web_fetch_timeout_seconds
        return self.timeout_seconds

    def server_timeout_seconds(self, server_name: str) -> float:
        """Return HTTP transport timeout covering the largest tool budget for a server."""
        candidates = [self.timeout_seconds]
        if server_name == "web_research":
            candidates.append(self.settings.resolved_mcp_web_fetch_timeout_seconds)
        if self.tool_timeouts:
            candidates.extend(
                val for (srv, _tool), val in self.tool_timeouts.items() if srv == server_name
            )
        return max(candidates)


def parse_mcp_tool_result(raw: Any, *, trace_id: str = "") -> ToolResult:
    """Validate and normalize MCP tool output into ToolResult."""
    parsed: Any = raw
    if isinstance(raw, list):
        for block in raw:
            if isinstance(block, dict) and block.get("type") == "text":
                parsed = block.get("text", "")
                break
    if isinstance(parsed, str):
        try:
            parsed = json.loads(parsed)
        except json.JSONDecodeError:
            return ToolResult(
                status=ToolStatus.ERROR,
                error=ToolError(
                    code="invalid_tool_json",
                    message="Tool returned non-JSON response.",
                    retryable=False,
                ),
                trace_id=trace_id or uuid.uuid4().hex,
            )

    if isinstance(parsed, dict):
        return ToolResult.model_validate(parsed)

    return ToolResult(
        status=ToolStatus.ERROR,
        error=ToolError(
            code="unexpected_tool_output",
            message="Tool output did not match ToolResult contract.",
            retryable=False,
        ),
        trace_id=trace_id or uuid.uuid4().hex,
    )


class VerilensMcpInterceptor:
    """ToolCallInterceptor injecting HMAC scope headers, enforcing budgets, and auditing calls."""

    def __init__(self, ctx: McpExecutionContext) -> None:
        self.ctx = ctx

    async def __call__(
        self,
        request: MCPToolCallRequest,
        handler: Callable[[MCPToolCallRequest], Awaitable[Any]],
    ) -> Any:
        if self.ctx.cancel_check and self.ctx.cancel_check():
            raise asyncio.CancelledError("Investigation cancellation requested.")
        if self.ctx.tool_calls_used >= self.ctx.max_tool_calls:
            raise ToolBudgetExceededError(
                f"Exceeded maximum tool calls ({self.ctx.max_tool_calls})."
            )

        self.ctx.tool_calls_used += 1
        server_name = request.server_name or "unknown"
        call_timeout = self.ctx.effective_timeout_seconds(server_name, request.name)
        trace_id = uuid.uuid4().hex
        scope_token = issue_scope_token(
            actor_id=self.ctx.actor_id,
            investigation_id=self.ctx.investigation_id,
            allowed_server=server_name,
            allowed_tools=[request.name],
            settings=self.ctx.settings,
            trace_id=trace_id,
            expires_seconds=max(120, int(call_timeout) + 30),
        )
        headers = dict(request.headers or {})
        headers[SCOPE_HEADER] = scope_token
        scoped_req = request.override(headers=headers)

        started = time.perf_counter()
        status_str = "ok"
        error_code: str | None = None
        try:
            result = await asyncio.wait_for(handler(scoped_req), timeout=call_timeout)
            return result
        except TimeoutError:
            status_str = "timeout"
            error_code = "tool_timeout"
            raise
        except Exception as exc:
            status_str = "error"
            error_code = type(exc).__name__[:64]
            raise
        finally:
            duration_ms = int((time.perf_counter() - started) * 1000)
            self._write_audit(
                tool_name=request.name,
                server=server_name,
                trace_id=trace_id,
                args=dict(request.args or {}),
                status=status_str,
                duration_ms=duration_ms,
                error_code=error_code,
            )

    def _write_audit(
        self,
        *,
        tool_name: str,
        server: str,
        trace_id: str,
        args: dict[str, Any],
        status: str,
        duration_ms: int,
        error_code: str | None,
    ) -> None:
        try:
            factory = get_session_factory(self.ctx.settings)
            with factory() as db:
                db.add(
                    ToolAudit(
                        investigation_id=UUID(self.ctx.investigation_id),
                        tool_name=tool_name[:128],
                        server=server[:64],
                        trace_id=trace_id[:128],
                        redacted_args_summary=redact_args(args),
                        status=status[:32],
                        duration_ms=max(0, duration_ms),
                        error_code=error_code,
                    )
                )
                db.commit()
        except Exception as exc:
            logging.getLogger(__name__).debug("Audit write skipped: %s", exc)


def build_server_connections(
    *,
    ctx: McpExecutionContext,
    endpoints: dict[str, str] | None = None,
    transport: str | None = None,
) -> dict[str, Connection]:
    """Build MultiServerMCPClient connections for all five VeriLens MCP servers."""
    cfg = ctx.settings
    chosen_transport = transport or cfg.mcp_transport
    resolved_endpoints = endpoints or {
        "web_research": cfg.mcp_web_endpoint,
        "fact_check": cfg.mcp_factcheck_endpoint,
        "knowledge": cfg.mcp_knowledge_endpoint,
        "image_forensics": cfg.mcp_image_endpoint,
        "investigations": cfg.mcp_management_endpoint,
    }

    connections: dict[str, Connection] = {}
    if chosen_transport == "stdio":
        import sys

        module_map = {
            "web_research": "mcp_servers.web_research.server",
            "fact_check": "mcp_servers.fact_check.server",
            "knowledge": "mcp_servers.knowledge.server",
            "image_forensics": "mcp_servers.image_forensics.server",
            "investigations": "mcp_servers.investigations.server",
        }
        for srv_name, mod in module_map.items():
            tok = issue_scope_token(
                actor_id=ctx.actor_id,
                investigation_id=ctx.investigation_id,
                allowed_server=srv_name,
                allowed_tools=sorted(EXPECTED_MCP_TOOLS[srv_name]),
                settings=cfg,
            )
            conn: StdioConnection = {
                "transport": "stdio",
                "command": sys.executable,
                "args": ["-m", mod, "--transport", "stdio"],
                "env": {STDIO_SCOPE_ENV: tok},
            }
            connections[srv_name] = conn
        return connections

    for srv_name, url in resolved_endpoints.items():
        tok = issue_scope_token(
            actor_id=ctx.actor_id,
            investigation_id=ctx.investigation_id,
            allowed_server=srv_name,
            allowed_tools=sorted(EXPECTED_MCP_TOOLS[srv_name]),
            settings=cfg,
        )
        http_conn: StreamableHttpConnection = {
            "transport": "streamable_http",
            "url": url,
            "headers": {SCOPE_HEADER: tok},
            "timeout": ctx.server_timeout_seconds(srv_name),
        }
        connections[srv_name] = http_conn
    return connections


class ScopedMcpToolkit:
    """Discovers, validates, and invokes tools across all five MCP servers."""

    def __init__(
        self,
        ctx: McpExecutionContext,
        *,
        endpoints: dict[str, str] | None = None,
        transport: str | None = None,
    ) -> None:
        self.ctx = ctx
        self.connections = build_server_connections(
            ctx=ctx, endpoints=endpoints, transport=transport
        )
        self.interceptor = VerilensMcpInterceptor(ctx)
        self.client = MultiServerMCPClient(
            connections=self.connections,
            tool_interceptors=[self.interceptor],
            tool_name_prefix=True,
        )
        self._tools_by_name: dict[str, BaseTool] = {}

    async def discover_and_validate(self) -> dict[str, BaseTool]:
        """Connect to all five MCP servers via protocol and validate tool contracts."""
        tools = await self.client.get_tools()
        self._tools_by_name = {t.name: t for t in tools}

        missing: list[str] = []
        for server_name, expected_names in EXPECTED_MCP_TOOLS.items():
            for tool_name in expected_names:
                prefixed = f"{server_name}_{tool_name}"
                if prefixed not in self._tools_by_name:
                    missing.append(prefixed)
        if missing:
            raise RuntimeError(f"MCP discovery missing required tools: {missing}")
        return dict(self._tools_by_name)

    def tools_for_server(self, server_name: str) -> list[BaseTool]:
        """Return only discovered tools belonging to a specific server (least privilege)."""
        prefix = f"{server_name}_"
        return [t for name, t in self._tools_by_name.items() if name.startswith(prefix)]

    async def call_tool(
        self,
        server_name: str,
        tool_name: str,
        args: dict[str, Any],
    ) -> ToolResult:
        """Invoke a discovered MCP tool with one transient retry and schema validation."""
        full_name = f"{server_name}_{tool_name}"
        if full_name not in self._tools_by_name:
            await self.discover_and_validate()
        tool = self._tools_by_name[full_name]

        for attempt in range(2):
            try:
                raw = await tool.ainvoke(args)
                parsed = parse_mcp_tool_result(raw)
                if (
                    attempt == 0
                    and parsed.status == ToolStatus.UNAVAILABLE
                    and parsed.error is not None
                    and parsed.error.retryable
                ):
                    await asyncio.sleep(0.1 + random.uniform(0.0, 0.15))  # noqa: S311
                    continue
                return parsed
            except TimeoutError as exc:
                # Do not blindly double-retry a call that already exhausted its full timeout budget.
                return ToolResult(
                    status=ToolStatus.UNAVAILABLE,
                    error=ToolError(
                        code="mcp_tool_timeout",
                        message=f"MCP tool '{full_name}' timed out: {type(exc).__name__}",
                        retryable=False,
                    ),
                    trace_id=uuid.uuid4().hex,
                )
            except ConnectionError as exc:
                if attempt == 0:
                    await asyncio.sleep(0.1 + random.uniform(0.0, 0.15))  # noqa: S311
                    continue
                return ToolResult(
                    status=ToolStatus.UNAVAILABLE,
                    error=ToolError(
                        code="mcp_transport_unavailable",
                        message=f"MCP call failed: {type(exc).__name__}",
                        retryable=True,
                    ),
                    trace_id=uuid.uuid4().hex,
                )
        return ToolResult(
            status=ToolStatus.ERROR,
            error=ToolError(code="retry_exhausted", message="Tool retry exhausted."),
            trace_id=uuid.uuid4().hex,
        )
