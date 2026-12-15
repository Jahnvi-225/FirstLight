"""Auth routes: register, login, me."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status

from src.api.deps import get_current_user, is_admin_user
from src.persistence.db import session_scope
from src.persistence.models import User
from src.schemas.auth import LoginRequest, RegisterRequest, TokenResponse, UserResponse
from src.services import auth as auth_service

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


def _user_response(user: User) -> UserResponse:
    return UserResponse(id=user.id, email=user.email, created_at=user.created_at, is_admin=is_admin_user(user))


@router.post("/register", response_model=TokenResponse, status_code=201)
async def register(body: RegisterRequest) -> TokenResponse:
    async with session_scope() as session:
        existing = await auth_service.get_user_by_email(session, body.email)
        if existing is not None:
            raise HTTPException(status.HTTP_409_CONFLICT, "email already registered")
        user = User(email=body.email, password_hash=auth_service.hash_password(body.password))
        session.add(user)
        await session.flush()
        token = auth_service.create_access_token(user.id, user.email)
        return TokenResponse(access_token=token, user=_user_response(user))


@router.post("/login", response_model=TokenResponse)
async def login(body: LoginRequest) -> TokenResponse:
    async with session_scope() as session:
        user = await auth_service.get_user_by_email(session, body.email)
        if user is None or not auth_service.verify_password(body.password, user.password_hash):
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid email or password")
        token = auth_service.create_access_token(user.id, user.email)
        return TokenResponse(access_token=token, user=_user_response(user))


@router.get("/me", response_model=UserResponse)
async def me(user: User = Depends(get_current_user)) -> UserResponse:
    return _user_response(user)
