"""FastAPI application entrypoint, security middleware, and structured errors."""

from __future__ import annotations

import ipaddress
import logging
import time
import uuid
from collections import defaultdict, deque
from collections.abc import Awaitable, Callable
from threading import Lock

from fastapi import FastAPI, HTTPException, Request, Response, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.v1 import api_v1_router
from app.api.v1.health import health as root_health
from app.api.v1.health import ready as root_ready
from app.config import Settings, get_settings

logger = logging.getLogger(__name__)


def _is_trusted_proxy_peer(host: str) -> bool:
    """Return True when the direct TCP peer is a loopback or private proxy address."""
    try:
        ip_obj = ipaddress.ip_address(host)
    except ValueError:
        return False
    return ip_obj.is_loopback or ip_obj.is_private


def _resolve_client_ip(request: Request) -> str:
    """Resolve client IP, honoring forwarded headers only from local/private reverse proxies."""
    peer = request.client.host if request.client else "unknown"
    if _is_trusted_proxy_peer(peer):
        forwarded_for = request.headers.get("X-Forwarded-For", "")
        if forwarded_for:
            first_hop = forwarded_for.split(",", 1)[0].strip()
            if first_hop:
                return first_hop
        real_ip = request.headers.get("X-Real-IP", "").strip()
        if real_ip:
            return real_ip
    return peer


class SlidingWindowRateLimiter:
    """In-memory per-client sliding-window RPM limiter."""

    def __init__(self, max_per_minute: int) -> None:
        self.max_per_minute = max_per_minute
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = Lock()

    def allow(self, key: str) -> tuple[bool, int]:
        now = time.monotonic()
        cutoff = now - 60.0
        with self._lock:
            if len(self._hits) > 4096:
                stale = [k for k, dq in self._hits.items() if not dq or dq[-1] < cutoff]
                for k in stale:
                    del self._hits[k]
            q = self._hits[key]
            while q and q[0] < cutoff:
                q.popleft()
            if len(q) >= self.max_per_minute:
                retry_after = max(1, int(60.0 - (now - q[0])))
                return False, retry_after
            q.append(now)
            return True, 0


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create and configure the FastAPI application."""
    cfg = settings or get_settings()
    app = FastAPI(
        title="VeriLens AI API",
        version="0.1.0",
        docs_url="/docs" if cfg.app_env != "production" else None,
        redoc_url=None,
    )

    origins = [cfg.frontend_origin] if cfg.frontend_origin else []
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "Idempotency-Key", "X-Trace-ID"],
    )

    limiter = SlidingWindowRateLimiter(cfg.rate_limit_requests_per_minute)

    @app.middleware("http")
    async def trace_and_rate_limit_middleware(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        trace_id = request.headers.get("X-Trace-ID") or uuid.uuid4().hex
        request.state.trace_id = trace_id

        if request.url.path.startswith("/api/v1") and request.url.path not in {
            "/api/v1/health",
            "/api/v1/ready",
        }:
            client_ip = _resolve_client_ip(request)
            # Key by client IP so rotating bogus Authorization headers cannot bypass limits.
            allowed, retry_after = limiter.allow(client_ip)
            if not allowed:
                return JSONResponse(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    content={
                        "code": "rate_limit_exceeded",
                        "message": "Rate limit exceeded. Retry shortly.",
                        "trace_id": trace_id,
                    },
                    headers={"Retry-After": str(retry_after), "X-Trace-ID": trace_id},
                )

        response = await call_next(request)
        response.headers["X-Trace-ID"] = trace_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        return response

    @app.exception_handler(HTTPException)
    async def http_exception_handler(request: Request, exc: HTTPException) -> JSONResponse:
        trace_id = getattr(request.state, "trace_id", uuid.uuid4().hex)
        code = f"http_{exc.status_code}"
        message = exc.detail if isinstance(exc.detail, str) else "Request failed."
        return JSONResponse(
            status_code=exc.status_code,
            content={"code": code, "message": message, "trace_id": trace_id},
            headers=exc.headers or {},
        )

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        trace_id = getattr(request.state, "trace_id", uuid.uuid4().hex)
        errors = exc.errors()
        first_msg = errors[0].get("msg", "Invalid input.") if errors else "Invalid input."
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            content={"code": "validation_error", "message": first_msg, "trace_id": trace_id},
        )

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
        trace_id = getattr(request.state, "trace_id", uuid.uuid4().hex)
        logger.exception("Unhandled error trace_id=%s", trace_id)
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={
                "code": "internal_server_error",
                "message": "An unexpected internal error occurred.",
                "trace_id": trace_id,
            },
        )

    app.include_router(api_v1_router)
    app.add_api_route("/health", root_health, methods=["GET"], include_in_schema=False)
    app.add_api_route("/ready", root_ready, methods=["GET"], include_in_schema=False)
    return app


app = create_app()
