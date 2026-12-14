import re
import secrets
from typing import Optional

from fastapi import Request
from loguru import logger
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.responses import JSONResponse, Response
from starlette.types import ASGIApp

from api.auth_sessions import (
    configured_username,
    looks_like_session_token,
    password_bearer_allowed,
    session_secret,
    validate_session,
)
from api.login_rate_limit import client_key, login_rate_limiter
from open_notebook.utils.encryption import get_secret_from_env


def _unauthorized(detail: str) -> JSONResponse:
    return JSONResponse(
        status_code=401,
        content={"detail": detail},
        headers={"WWW-Authenticate": "Bearer"},
    )


class PasswordAuthMiddleware(BaseHTTPMiddleware):
    """
    Middleware to check authentication for all API requests.

    Auth is fully disabled (no hardcoded default password) if
    OPEN_NOTEBOOK_PASSWORD is not set.
    Supports Docker secrets via OPEN_NOTEBOOK_PASSWORD_FILE.

    Two kinds of ``Authorization: Bearer`` value are accepted:

    - a session token from ``POST /api/auth/login`` (what the web UI sends);
    - the raw password, while ``OPEN_NOTEBOOK_ALLOW_PASSWORD_BEARER`` is on
      (default, deprecated). Kept so API and MCP clients written before login
      sessions keep working; wrong guesses count against the same per-client
      lockout as the login endpoint. Never accepted when
      ``OPEN_NOTEBOOK_USERNAME`` is set: it would bypass the username.
    """

    def __init__(
        self,
        app: ASGIApp,
        excluded_paths: Optional[list[str]] = None,
        excluded_path_patterns: Optional[list[str]] = None,
    ) -> None:
        super().__init__(app)
        # Routes that carry their own credential in the path (private podcast
        # feeds). Each pattern must match the WHOLE path, and only GET/HEAD
        # are exempt, so nothing else can ride on the exemption.
        self.excluded_path_patterns = [
            re.compile(pattern) for pattern in (excluded_path_patterns or [])
        ]
        self.password = get_secret_from_env("OPEN_NOTEBOOK_PASSWORD")
        self.username = configured_username() if self.password else None
        # What sessions are hashed with: the password, plus the username when
        # one is set (see session_secret).
        self.session_secret = session_secret(self.password or "", self.username)
        # A bare password as bearer would skip the username, so that path is
        # closed whenever a username is configured, whatever the flag says.
        self.allow_password_bearer = password_bearer_allowed() and not self.username
        if self.username and password_bearer_allowed():
            logger.info(
                "OPEN_NOTEBOOK_USERNAME is set: the raw password is not accepted "
                "as a bearer token. API and MCP clients sign in through "
                "POST /api/auth/login with the username and password."
            )
        self.excluded_paths: list[str] = excluded_paths or [
            "/",
            "/health",
            "/docs",
            "/openapi.json",
            "/redoc",
            "/api/auth/login",
        ]
        if self.password and self.allow_password_bearer:
            logger.info(
                "The raw password is still accepted as a bearer token "
                "(deprecated). Clients should sign in through "
                "POST /api/auth/login and send the session token; then set "
                "OPEN_NOTEBOOK_ALLOW_PASSWORD_BEARER=false."
            )

    async def dispatch(
        self, request: Request, call_next: RequestResponseEndpoint
    ) -> Response:
        # Skip authentication if no password is set
        if not self.password:
            return await call_next(request)

        # Skip authentication for excluded paths
        if request.url.path in self.excluded_paths:
            return await call_next(request)

        if request.method in ("GET", "HEAD") and any(
            pattern.fullmatch(request.url.path)
            for pattern in self.excluded_path_patterns
        ):
            return await call_next(request)

        # Skip authentication for CORS preflight requests (OPTIONS)
        if request.method == "OPTIONS":
            return await call_next(request)

        # Check authorization header
        auth_header = request.headers.get("Authorization")

        if not auth_header:
            return _unauthorized("Missing authorization header")

        # Expected format: "Bearer {session token or password}"
        try:
            scheme, credentials = auth_header.split(" ", 1)
            if scheme.lower() != "bearer":
                raise ValueError("Invalid authentication scheme")
        except ValueError:
            return _unauthorized("Invalid authorization header format")

        # 1. Session token (issued by POST /api/auth/login)
        is_session_token = looks_like_session_token(credentials)
        if is_session_token:
            try:
                if await validate_session(credentials, self.session_secret):
                    return await call_next(request)
            except Exception as e:
                # The session store is the database. Answering 401 here would
                # sign the user out because of an outage, so say what it is.
                logger.error(f"Could not validate the login session: {e}")
                return JSONResponse(
                    status_code=503,
                    content={"detail": "Session store unavailable"},
                )

        if not self.allow_password_bearer:
            return _unauthorized("Invalid or expired session")

        # 2. Raw password as bearer (deprecated compatibility path)
        key = client_key(request)
        if not is_session_token:
            retry_after = login_rate_limiter.retry_after(key)
            if retry_after:
                return JSONResponse(
                    status_code=429,
                    content={
                        "detail": "Too many failed attempts. "
                        f"Try again in {retry_after} seconds."
                    },
                    headers={"Retry-After": str(retry_after)},
                )

        # Constant-time to avoid a timing side-channel
        if secrets.compare_digest(
            credentials.encode("latin-1"), self.password.encode("utf-8")
        ):
            return await call_next(request)

        if is_session_token:
            # An expired or revoked session from a browser, not a password
            # guess: it must not lock the user out of signing in again.
            return _unauthorized("Invalid or expired session")

        login_rate_limiter.record_failure(key)
        return _unauthorized("Invalid password")
