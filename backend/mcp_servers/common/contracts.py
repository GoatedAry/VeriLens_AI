"""Common MCP response helpers and audit redaction utilities (PRD §7.2)."""

from __future__ import annotations

import time
import uuid
from typing import Any

from app.schemas.common import ToolError, ToolResult, ToolStatus

SENSITIVE_KEY_MARKERS = ("token", "secret", "key", "password", "authorization", "cookie")


def ok_result(
    *,
    data: dict[str, Any] | None = None,
    sources: list[dict[str, Any]] | None = None,
    warnings: list[str] | None = None,
    trace_id: str | None = None,
    started_at: float | None = None,
) -> dict[str, Any]:
    """Return a validated ToolResult payload with status='ok'."""
    duration_ms = int((time.perf_counter() - started_at) * 1000) if started_at else 0
    return ToolResult(
        status=ToolStatus.OK,
        data=data or {},
        sources=sources or [],
        warnings=warnings or [],
        error=None,
        trace_id=trace_id or uuid.uuid4().hex,
        duration_ms=max(0, duration_ms),
    ).model_dump(mode="json")


def partial_result(
    *,
    data: dict[str, Any] | None = None,
    sources: list[dict[str, Any]] | None = None,
    warnings: list[str] | None = None,
    error_code: str | None = None,
    error_message: str | None = None,
    trace_id: str | None = None,
    started_at: float | None = None,
) -> dict[str, Any]:
    """Return a validated ToolResult payload with status='partial'."""
    duration_ms = int((time.perf_counter() - started_at) * 1000) if started_at else 0
    err = (
        ToolError(code=error_code, message=error_message or "", retryable=False)
        if error_code
        else None
    )
    return ToolResult(
        status=ToolStatus.PARTIAL,
        data=data or {},
        sources=sources or [],
        warnings=warnings or [],
        error=err,
        trace_id=trace_id or uuid.uuid4().hex,
        duration_ms=max(0, duration_ms),
    ).model_dump(mode="json")


def unavailable_result(
    *,
    code: str,
    message: str,
    retryable: bool = False,
    warnings: list[str] | None = None,
    trace_id: str | None = None,
    started_at: float | None = None,
) -> dict[str, Any]:
    """Return an explicit unavailable ToolResult payload (never silent fallback)."""
    duration_ms = int((time.perf_counter() - started_at) * 1000) if started_at else 0
    return ToolResult(
        status=ToolStatus.UNAVAILABLE,
        data={},
        sources=[],
        warnings=warnings or [],
        error=ToolError(code=code, message=message, retryable=retryable),
        trace_id=trace_id or uuid.uuid4().hex,
        duration_ms=max(0, duration_ms),
    ).model_dump(mode="json")


def error_result(
    *,
    code: str,
    message: str,
    retryable: bool = False,
    trace_id: str | None = None,
    started_at: float | None = None,
) -> dict[str, Any]:
    """Return a typed error ToolResult payload."""
    duration_ms = int((time.perf_counter() - started_at) * 1000) if started_at else 0
    return ToolResult(
        status=ToolStatus.ERROR,
        data={},
        sources=[],
        warnings=[],
        error=ToolError(code=code, message=message, retryable=retryable),
        trace_id=trace_id or uuid.uuid4().hex,
        duration_ms=max(0, duration_ms),
    ).model_dump(mode="json")


def redact_args(args: dict[str, Any]) -> dict[str, Any]:
    """Produce a safe, truncated, secret-redacted argument summary for tool_audit."""
    redacted: dict[str, Any] = {}
    for k, v in args.items():
        lower_k = k.lower()
        if any(marker in lower_k for marker in SENSITIVE_KEY_MARKERS):
            redacted[k] = "[REDACTED]"
        elif isinstance(v, str):
            redacted[k] = v[:160] + ("..." if len(v) > 160 else "")
        elif isinstance(v, list):
            redacted[k] = f"<list len={len(v)}>"
        elif isinstance(v, dict):
            redacted[k] = f"<dict keys={list(v.keys())[:8]}>"
        else:
            redacted[k] = v
    return redacted
