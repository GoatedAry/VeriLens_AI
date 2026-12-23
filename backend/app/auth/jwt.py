"""JWT verification for Supabase Auth (live) and isolated demo auth."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from typing import Any

import jwt
from jwt import InvalidTokenError, PyJWKClient

from app.config import Settings
from app.schemas.common import UserRole

_ALLOWED_ASYMMETRIC_ALGS = (
    "RS256",
    "RS384",
    "RS512",
    "ES256",
    "ES384",
    "ES512",
    "PS256",
    "PS384",
    "PS512",
    "EdDSA",
)


class AuthVerificationError(Exception):
    """Raised when a bearer token is missing, invalid, or expired."""


@dataclass(frozen=True)
class TokenClaims:
    user_id: str
    display_name: str
    role: UserRole
    auth_mode: str


@lru_cache(maxsize=4)
def _get_jwks_client(jwks_url: str) -> PyJWKClient:
    return PyJWKClient(jwks_url, cache_keys=True)


def issue_demo_token(
    *,
    user_id: str,
    display_name: str,
    settings: Settings,
    role: UserRole = UserRole.USER,
    expires_minutes: int = 240,
) -> str:
    """Issue a signed demo JWT only when APP_MODE=demo and APP_ENV != production."""
    if settings.app_env == "production" or settings.app_mode != "demo":
        raise AuthVerificationError("Demo authentication is disabled in this environment.")
    now = datetime.now(UTC)
    payload: dict[str, Any] = {
        "sub": user_id,
        "name": display_name,
        "role": role.value,
        "iss": "verilens-demo",
        "aud": "verilens-api",
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=expires_minutes)).timestamp()),
    }
    return jwt.encode(payload, settings.demo_auth_secret, algorithm="HS256")


def verify_bearer_token(token: str, settings: Settings) -> TokenClaims:
    """Cryptographically verify a bearer token according to active mode."""
    if not token or len(token) > 8192:
        raise AuthVerificationError("Invalid bearer token.")

    try:
        header = jwt.get_unverified_header(token)
    except InvalidTokenError as exc:
        raise AuthVerificationError("Malformed JWT header.") from exc

    alg = str(header.get("alg", ""))
    if not alg or alg.lower() == "none":
        raise AuthVerificationError("Unsupported JWT algorithm.")

    if settings.app_mode == "demo":
        if settings.app_env == "production":
            raise AuthVerificationError("Demo mode is forbidden in production.")
        try:
            payload = jwt.decode(
                token,
                settings.demo_auth_secret,
                algorithms=["HS256"],
                audience="verilens-api",
                issuer="verilens-demo",
                options={"require": ["sub", "exp", "iss", "aud"]},
            )
        except InvalidTokenError as exc:
            raise AuthVerificationError("Invalid or expired demo token.") from exc

        sub = str(payload.get("sub", "")).strip()
        if not sub:
            raise AuthVerificationError("Token missing subject.")
        return TokenClaims(
            user_id=sub,
            display_name=str(payload.get("name") or sub),
            role=UserRole.USER,
            auth_mode="demo",
        )

    # Live mode: Supabase JWT verification via JWKS or configured HS256 secret
    issuer = settings.resolved_jwt_issuer
    audience = settings.supabase_jwt_audience or "authenticated"
    if settings.app_env == "production" and not issuer:
        raise AuthVerificationError("JWT issuer must be configured in production.")

    try:
        if alg in _ALLOWED_ASYMMETRIC_ALGS and settings.resolved_jwks_url:
            signing_key = _get_jwks_client(settings.resolved_jwks_url).get_signing_key_from_jwt(
                token
            )
            decode_kwargs: dict[str, Any] = {
                "algorithms": list(_ALLOWED_ASYMMETRIC_ALGS),
                "audience": audience,
                "options": {"require": ["sub", "exp"]},
            }
            if issuer:
                decode_kwargs["issuer"] = issuer
            payload = jwt.decode(token, signing_key.key, **decode_kwargs)
        elif alg == "HS256" and settings.supabase_jwt_secret:
            decode_kwargs = {
                "algorithms": ["HS256"],
                "audience": audience,
                "options": {"require": ["sub", "exp"]},
            }
            if issuer:
                decode_kwargs["issuer"] = issuer
            payload = jwt.decode(token, settings.supabase_jwt_secret, **decode_kwargs)
        else:
            raise AuthVerificationError("Unsupported token algorithm for configured verifier.")
    except InvalidTokenError as exc:
        raise AuthVerificationError("Invalid or expired authentication token.") from exc
    except Exception as exc:
        raise AuthVerificationError("Token signature verification failed.") from exc

    sub = str(payload.get("sub", "")).strip()
    if not sub:
        raise AuthVerificationError("Token missing subject.")

    user_meta = payload.get("user_metadata") or {}
    display_name = str(
        user_meta.get("full_name") or user_meta.get("name") or payload.get("email") or sub
    )
    return TokenClaims(
        user_id=sub,
        display_name=display_name,
        role=UserRole.USER,
        auth_mode="live",
    )
