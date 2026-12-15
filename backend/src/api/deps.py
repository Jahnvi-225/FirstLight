"""FastAPI auth dependencies: bearer-token -> User."""

from __future__ import annotations

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from src.config.settings import get_settings
from src.persistence.db import session_scope
from src.persistence.models import User
from src.services import auth as auth_service

_bearer = HTTPBearer(auto_error=False)


async def get_current_user(
    creds: HTTPAuthorizationCredentials | None = Depends(_bearer),
) -> User:
    """Resolve the bearer JWT to a User row. 401 on any failure."""
    if creds is None or creds.scheme.lower() != "bearer":
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "missing bearer token")
    payload = auth_service.decode_access_token(creds.credentials)
    if payload is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid or expired token")
    try:
        user_id = int(payload["sub"])
    except (KeyError, ValueError, TypeError):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "malformed token")

    async with session_scope() as session:
        user = await auth_service.get_user_by_id(session, user_id)
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "user not found")
    return user


async def get_optional_user(
    creds: HTTPAuthorizationCredentials | None = Depends(_bearer),
) -> User | None:
    """Like get_current_user but returns None instead of 401.

    Used by endpoints that must stay callable without auth (legacy
    integrations/tests) while still enforcing ownership when a project
    is referenced.
    """
    if creds is None or creds.scheme.lower() != "bearer":
        return None
    payload = auth_service.decode_access_token(creds.credentials)
    if payload is None:
        return None
    try:
        user_id = int(payload["sub"])
    except (KeyError, ValueError, TypeError):
        return None
    async with session_scope() as session:
        return await auth_service.get_user_by_id(session, user_id)


def is_admin_user(user: User) -> bool:
    """Admin = may use the legacy env-global ShopPulse target."""
    emails = {
        e.strip().lower()
        for e in get_settings().admin_emails.split(",")
        if e.strip()
    }
    return (user.email or "").lower() in emails


async def require_admin(user: User = Depends(get_current_user)) -> User:
    """Dependency: authenticated admin only (403 otherwise)."""
    if not is_admin_user(user):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "admin access required")
    return user
