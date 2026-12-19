"""Out-of-band HMAC-signed investigation scope verification for MCP servers."""

from __future__ import annotations

import contextvars
import os
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from jwt import InvalidTokenError
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from app.config import Settings, get_settings

SCOPE_HEADER = "X-Verilens-Scope"
STDIO_SCOPE_ENV = "VERILENS_STDIO_SCOPE"

_current_scope: contextvars.ContextVar[McpScope | None] = contextvars.ContextVar(
    "verilens_mcp_scope", default=None
)


class ScopeAuthorizationError(PermissionError):
    """Raised when an MCP request lacks valid, unexpired, matching scope."""


@dataclass(frozen=True)
class McpScope:
    actor_id: str
    investigation_id: str
    allowed_server: str
    allowed_tools: tuple[str, ...]
    trace_id: str
    mode: str


def issue_scope_token(
    *,
    actor_id: str,
    investigation_id: str,
    allowed_server: str,
    allowed_tools: list[str] | tuple[str, ...],
    settings: Settings,
    trace_id: str | None = None,
    expires_seconds: int = 120,
) -> str:
    """Issue a short-lived HMAC-SHA256 scope token injected out-of-band by the worker."""
    now = datetime.now(UTC)
    payload: dict[str, Any] = {
        "actor_id": actor_id,
        "investigation_id": str(investigation_id),
        "allowed_server": allowed_server,
        "allowed_tools": list(allowed_tools),
        "trace_id": trace_id or uuid.uuid4().hex,
        "mode": settings.app_mode,
        "iss": "verilens-worker",
        "aud": "verilens-mcp",
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(seconds=expires_seconds)).timestamp()),
    }
    return jwt.encode(payload, settings.mcp_internal_auth_secret, algorithm="HS256")


def verify_scope_token(
    token: str,
    *,
    expected_server: str,
    settings: Settings,
) -> McpScope:
    """Verify HMAC signature, expiry, issuer, audience, and target MCP server."""
    if not token:
        raise ScopeAuthorizationError("Missing MCP scope token.")
    try:
        payload = jwt.decode(
            token,
            settings.mcp_internal_auth_secret,
            algorithms=["HS256"],
            audience="verilens-mcp",
            issuer="verilens-worker",
            options={"require": ["actor_id", "investigation_id", "allowed_server", "exp"]},
        )
    except InvalidTokenError as exc:
        raise ScopeAuthorizationError("Invalid or expired MCP scope token.") from exc

    if payload.get("allowed_server") != expected_server:
        raise ScopeAuthorizationError(
            f"Scope token not authorized for server '{expected_server}'."
        )

    actor_id = str(payload.get("actor_id", "")).strip()
    investigation_id = str(payload.get("investigation_id", "")).strip()
    if not actor_id or not investigation_id:
        raise ScopeAuthorizationError("Scope token missing actor or investigation identifier.")

    return McpScope(
        actor_id=actor_id,
        investigation_id=investigation_id,
        allowed_server=expected_server,
        allowed_tools=tuple(str(t) for t in payload.get("allowed_tools", [])),
        trace_id=str(payload.get("trace_id") or uuid.uuid4().hex),
        mode=str(payload.get("mode") or settings.app_mode),
    )


class ScopeAuthMiddleware(BaseHTTPMiddleware):
    """Starlette ASGI middleware enforcing out-of-band MCP scope on every HTTP call."""

    def __init__(self, app: Any, *, server_name: str, settings: Settings | None = None) -> None:
        super().__init__(app)
        self.server_name = server_name
        self.settings = settings or get_settings()

    async def dispatch(self, request: Request, call_next: Any) -> Response:
        raw_token = request.headers.get(SCOPE_HEADER, "")
        try:
            scope = verify_scope_token(
                raw_token, expected_server=self.server_name, settings=self.settings
            )
        except ScopeAuthorizationError as exc:
            return JSONResponse(
                status_code=403,
                content={"error": "forbidden_mcp_scope", "message": str(exc)},
            )

        ctx_token = _current_scope.set(scope)
        try:
            resp: Response = await call_next(request)
            return resp
        finally:
            _current_scope.reset(ctx_token)


def get_verified_scope(
    *,
    expected_server: str,
    tool_name: str,
    requested_investigation_id: str | None = None,
    settings: Settings | None = None,
) -> McpScope:
    """Resolve and validate verified scope for both Streamable HTTP and stdio transports."""
    scope = _current_scope.get()
    if scope is None:
        stdio_token = os.environ.get(STDIO_SCOPE_ENV, "")
        if stdio_token:
            scope = verify_scope_token(
                stdio_token,
                expected_server=expected_server,
                settings=settings or get_settings(),
            )
        else:
            raise ScopeAuthorizationError("No verified MCP execution scope present.")

    if scope.allowed_server != expected_server:
        raise ScopeAuthorizationError("Mismatched MCP server scope.")
    if scope.allowed_tools and tool_name not in scope.allowed_tools:
        raise ScopeAuthorizationError(f"Tool '{tool_name}' is not permitted by this scope.")
    if (
        requested_investigation_id is not None
        and str(requested_investigation_id) != scope.investigation_id
    ):
        raise ScopeAuthorizationError(
            "Requested investigation_id does not match authenticated execution scope."
        )
    return scope
