"""FastAPI authentication dependencies and server-side profile loading."""

from __future__ import annotations

from dataclasses import dataclass

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth.jwt import AuthVerificationError, verify_bearer_token
from app.config import Settings, get_settings
from app.db import get_db
from app.models.entities import Profile
from app.schemas.common import UserRole

_bearer_scheme = HTTPBearer(auto_error=False)


@dataclass(frozen=True)
class AuthenticatedUser:
    user_id: str
    display_name: str
    role: UserRole
    auth_mode: str


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
    settings: Settings = Depends(get_settings),
    db: Session = Depends(get_db),
) -> AuthenticatedUser:
    """Validate bearer token and load server-side user profile."""
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    try:
        claims = verify_bearer_token(credentials.credentials, settings)
    except AuthVerificationError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(exc),
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    profile = db.get(Profile, claims.user_id)
    if profile is None:
        profile = Profile(
            user_id=claims.user_id,
            display_name=claims.display_name,
            role=UserRole.USER.value,
        )
        db.add(profile)
        try:
            db.commit()
            db.refresh(profile)
        except IntegrityError:
            db.rollback()
            profile = db.get(Profile, claims.user_id)
            if profile is None:
                raise

    try:
        role = UserRole(profile.role)
    except ValueError:
        role = UserRole.USER

    return AuthenticatedUser(
        user_id=profile.user_id,
        display_name=profile.display_name or claims.display_name,
        role=role,
        auth_mode=claims.auth_mode,
    )


def require_admin(user: AuthenticatedUser = Depends(get_current_user)) -> AuthenticatedUser:
    """Require server-verified admin role."""
    if user.role != UserRole.ADMIN:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Administrator role required.",
        )
    return user
