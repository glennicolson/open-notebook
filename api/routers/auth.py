"""
Authentication router for Open Notebook API.

- GET  /auth/status: whether a password is required
- POST /auth/login:  trade the password for a session token
- POST /auth/logout: revoke the session token sent with the request
"""

import secrets

from fastapi import APIRouter, Request

from api.auth_sessions import (
    create_session,
    get_session_ttl_seconds,
    looks_like_session_token,
    revoke_session,
)
from api.login_rate_limit import client_key, login_rate_limiter
from api.models import LoginRequest, LoginResponse, LogoutResponse
from open_notebook.exceptions import (
    AuthenticationError,
    InvalidInputError,
    RateLimitError,
)
from open_notebook.utils.encryption import get_secret_from_env

router = APIRouter(prefix="/auth", tags=["auth"])


@router.get("/status")
async def get_auth_status():
    """
    Check if authentication is enabled.
    Returns whether a password is required to access the API.
    Supports Docker secrets via OPEN_NOTEBOOK_PASSWORD_FILE.
    """
    auth_enabled = bool(get_secret_from_env("OPEN_NOTEBOOK_PASSWORD"))

    return {
        "auth_enabled": auth_enabled,
        "message": "Authentication is required"
        if auth_enabled
        else "Authentication is disabled",
    }


def _too_many_attempts(retry_after: int) -> RateLimitError:
    return RateLimitError(
        f"Too many failed attempts. Try again in {retry_after} seconds.",
        retry_after=retry_after,
    )


@router.post("/login", response_model=LoginResponse)
async def login(payload: LoginRequest, request: Request):
    """
    Exchange the password for a session token.

    The token is random, stored server-side as a hash and expires after
    OPEN_NOTEBOOK_SESSION_TTL_HOURS without use. Send it as
    ``Authorization: Bearer <token>``. Repeated wrong passwords from one
    client are answered with 429 and a Retry-After header.
    """
    password = get_secret_from_env("OPEN_NOTEBOOK_PASSWORD")
    if not password:
        raise InvalidInputError("Authentication is disabled; no login is required")

    key = client_key(request)
    retry_after = login_rate_limiter.retry_after(key)
    if retry_after:
        raise _too_many_attempts(retry_after)

    # Constant-time to avoid a timing side-channel
    if not secrets.compare_digest(
        payload.password.encode("utf-8"), password.encode("utf-8")
    ):
        lockout = login_rate_limiter.record_failure(key)
        if lockout:
            raise _too_many_attempts(lockout)
        raise AuthenticationError("Invalid password")

    login_rate_limiter.record_success(key)
    token, expires_at = await create_session(password)
    return LoginResponse(
        token=token,
        expires_at=expires_at,
        expires_in=get_session_ttl_seconds(),
    )


@router.post("/logout", response_model=LogoutResponse)
async def logout(request: Request):
    """
    Revoke the session token this request was sent with.

    A request authenticated with the raw password (deprecated) has no session
    to revoke and gets ``revoked: false``.
    """
    password = get_secret_from_env("OPEN_NOTEBOOK_PASSWORD")
    scheme, _, credentials = request.headers.get("Authorization", "").partition(" ")
    if (
        not password
        or scheme.lower() != "bearer"
        or not looks_like_session_token(credentials)
    ):
        return LogoutResponse(revoked=False)

    return LogoutResponse(revoked=await revoke_session(credentials, password))
