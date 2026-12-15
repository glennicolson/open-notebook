import re
import secrets
from typing import Optional

from fastapi import Request
from loguru import logger
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.responses import JSONResponse, Response
from starlette.types import ASGIApp

from api import access_keys, users
from api.auth_login import (
    SOURCE_DATABASE,
    SOURCE_ENVIRONMENT,
    environment_login,
    get_login_config,
)
from api.auth_sessions import (
    looks_like_session_token,
    lookup_session,
    password_bearer_allowed,
)
from api.login_rate_limit import client_key, login_rate_limiter
from api.principal import (
    ANONYMOUS_PRINCIPAL,
    ENVIRONMENT_PRINCIPAL,
    KIND_USER,
    OPEN_PRINCIPAL,
    Principal,
    set_current_principal,
    set_principal,
)

# What an access key may never reach, whatever its scopes (ADR-028): managing
# users, keys, the login, passkeys, TOTP and SSO (all under /api/auth),
# credentials, backups and restore, sharing and share links, and the secrets
# of the instance's integrations: connectors and their syncs' sign-in, MCP
# servers, plugins, webhooks, email and calendar settings, the Telegram bot
# token, chat widgets and their keys. Each pattern matches the start of the
# path; tests/test_route_permissions.py checks every such route is covered.
KEY_FORBIDDEN_PATTERNS = [
    re.compile(pattern)
    for pattern in (
        r"^/api/auth(/|$)",
        r"^/api/users(/|$)",
        r"^/api/access-keys(/|$)",
        r"^/api/credentials(/|$)",
        r"^/api/backup(/|$)",
        r"^/api/restore(/|$)",
        r"^/api/share-links(/|$)",
        r"^/api/notebooks/[^/]+/(shares|share-links|owner)(/|$)",
        # Featuring or publishing a notebook changes who can read it (ADR-044).
        r"^/api/notebooks/[^/]+/(featured|gallery)(/|$)",
        r"^/api/connectors(/|$)",
        r"^/api/mcp-servers(/|$)",
        r"^/api/agents/plugins(/|$)",
        r"^/api/webhooks(/|$)",
        r"^/api/integrations/(settings|email)(/|$)",
        r"^/api/telegram(/|$)",
        r"^/api/widgets(/|$)",
    )
]

# Requests a key with only the read scope may send besides GET and HEAD:
# questions that read and change nothing.
READ_ONLY_POSTS = {
    "/api/search",
    "/api/search/ask",
    "/api/search/ask/simple",
    "/api/chat/context",
    "/api/library-chat/context",
    "/api/sources/check-duplicates",
    # The built-in MCP server: its write tools check the write scope
    # themselves (an editor role capped to viewer by a read-only key).
    "/mcp",
    "/api/clients/ask",
}


def key_may_request(principal: Principal, method: str, path: str) -> Optional[str]:
    """None when an access key may send this request, else why not."""
    if any(pattern.match(path) for pattern in KEY_FORBIDDEN_PATTERNS):
        return "An access key cannot do this. Sign in to the app."
    if method in ("GET", "HEAD") or principal.can_write:
        return None
    if method == "POST" and path.rstrip("/") in READ_ONLY_POSTS:
        return None
    return "This access key can only read."


def _forbidden(detail: str) -> JSONResponse:
    return JSONResponse(status_code=403, content={"detail": detail})


def _unauthorized(detail: str) -> JSONResponse:
    return JSONResponse(
        status_code=401,
        content={"detail": detail},
        headers={"WWW-Authenticate": "Bearer"},
    )


class PasswordAuthMiddleware(BaseHTTPMiddleware):
    """
    Middleware to check authentication for all API requests, and to say who
    the caller is: a ``Principal`` stored in the request scope
    (api/principal.py), which routers check permissions against
    (api/permissions.py). Every admitted request also counts against the
    per-caller rate limit (api/api_rate_limit.py).

    Which login is in force is asked on every request (``get_login_config``,
    api/auth_login.py): the one in the database, the one in the environment
    (``OPEN_NOTEBOOK_PASSWORD``, optionally with ``OPEN_NOTEBOOK_USERNAME``),
    or none, in which case authentication is off. The database answer is
    cached for a few seconds. When the database cannot say, the request is
    refused with 503: an outage must never open the instance.

    Three kinds of ``Authorization: Bearer`` value are accepted:

    - an access key (``onk_...``, api/access_keys.py) of a user, for agents
      and API clients; limited by its scopes and never allowed to manage
      accounts, keys, credentials, backups or sharing (``key_may_request``);
    - a session token from ``POST /api/auth/login`` (what the web UI sends),
      which belongs to one user (ADR-028) or to the environment login;
    - the raw password, only for the environment login without a username and
      while ``OPEN_NOTEBOOK_ALLOW_PASSWORD_BEARER`` is on (default,
      deprecated). Wrong guesses count against the same per-client lockout as
      the login endpoint. A login with a username never accepts it (it would
      skip the username), and the database login cannot: the server does not
      have the password to compare with.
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
        from_environment = environment_login()
        if from_environment and from_environment.username and password_bearer_allowed():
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
        if (
            from_environment
            and from_environment.password_bearer_possible
            and password_bearer_allowed()
        ):
            logger.info(
                "The raw password is still accepted as a bearer token "
                "(deprecated). Clients should sign in through "
                "POST /api/auth/login and send the session token; then set "
                "OPEN_NOTEBOOK_ALLOW_PASSWORD_BEARER=false."
            )

    async def dispatch(
        self, request: Request, call_next: RequestResponseEndpoint
    ) -> Response:
        # Until a caller is known, code that checks permissions directly
        # (api/permissions.caller) sees one that reaches no notebook.
        set_current_principal(ANONYMOUS_PRINCIPAL)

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

        try:
            config = await get_login_config()
        except Exception as e:
            # Fail closed: not knowing whether a login exists is not "none".
            logger.error(f"Could not read the login configuration: {e}")
            return JSONResponse(
                status_code=503,
                content={"detail": "Login configuration unavailable"},
            )

        # No login configured: authentication is off
        if not config.enabled:
            set_principal(request, OPEN_PRINCIPAL)
            return await call_next(request)

        # Check authorization header
        auth_header = request.headers.get("Authorization")

        if not auth_header:
            return _unauthorized("Missing authorization header")

        # Expected format: "Bearer {session token, access key or password}"
        try:
            scheme, credentials = auth_header.split(" ", 1)
            if scheme.lower() != "bearer":
                raise ValueError("Invalid authentication scheme")
        except ValueError:
            return _unauthorized("Invalid authorization header format")

        # 1. Access key (ADR-028)
        if access_keys.looks_like_access_key(credentials):
            try:
                principal, first_today = await access_keys.authenticate_access_key(
                    credentials, from_environment=config.source == SOURCE_ENVIRONMENT
                )
            except Exception as e:
                logger.error(f"Could not check an access key: {e}")
                return JSONResponse(
                    status_code=503,
                    content={"detail": "Access key store unavailable"},
                )
            if principal is None:
                return _unauthorized("Invalid, expired or revoked access key")
            refusal = key_may_request(principal, request.method, request.url.path)
            if refusal:
                return _forbidden(refusal)
            if first_today:
                await self._audit_key_use(request, principal)
            return await self._admit(request, call_next, principal)

        # 2. Session token (issued by POST /api/auth/login)
        is_session_token = looks_like_session_token(credentials)
        if is_session_token:
            try:
                session = await lookup_session(credentials, config.session_secret)
                principal_for_session = (
                    await self._principal_for_session(config.source, session)
                    if session is not None
                    else None
                )
            except Exception as e:
                # The session store is the database. Answering 401 here would
                # sign the user out because of an outage, so say what it is.
                logger.error(f"Could not validate the login session: {e}")
                return JSONResponse(
                    status_code=503,
                    content={"detail": "Session store unavailable"},
                )
            # Outside the try: an error in the request itself is not an
            # outage of the session store.
            if principal_for_session is not None:
                return await self._admit(request, call_next, principal_for_session)

        if not (
            config.source == SOURCE_ENVIRONMENT
            and config.password_bearer_possible
            and password_bearer_allowed()
        ):
            return _unauthorized("Invalid or expired session")

        # 3. Raw password as bearer (deprecated compatibility path)
        key = client_key(request)
        if not is_session_token:
            retry_after = await login_rate_limiter.check(key)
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
            credentials.encode("latin-1"), (config.password or "").encode("utf-8")
        ):
            return await self._admit(request, call_next, ENVIRONMENT_PRINCIPAL)

        if is_session_token:
            # An expired or revoked session from a browser, not a password
            # guess: it must not lock the user out of signing in again.
            return _unauthorized("Invalid or expired session")

        await login_rate_limiter.failure(key)
        return _unauthorized("Invalid password")

    @staticmethod
    async def _principal_for_session(source: str, session) -> Optional[Principal]:
        """The caller a live session stands for; None when it no longer may."""
        if source == SOURCE_ENVIRONMENT:
            return ENVIRONMENT_PRINCIPAL if session.user_id is None else None
        if source != SOURCE_DATABASE or session.user_id is None:
            return None
        user = await users.get_user_cached(session.user_id)
        if user is None or user.disabled:
            return None
        return Principal(
            kind=KIND_USER,
            role=user.role,
            user_id=user.id,
            username=user.username,
            display_name=user.name,
            session_id=session.session_id,
        )

    async def _admit(
        self, request: Request, call_next: RequestResponseEndpoint, principal: Principal
    ) -> Response:
        set_principal(request, principal)
        from api.api_rate_limit import api_rate_limiter

        retry_after = api_rate_limiter.hit(principal)
        if retry_after:
            return JSONResponse(
                status_code=429,
                content={
                    "detail": f"Too many requests. Try again in {retry_after} seconds."
                },
                headers={"Retry-After": str(retry_after)},
            )
        return await call_next(request)

    @staticmethod
    async def _audit_key_use(request: Request, principal: Principal) -> None:
        try:
            from api import audit

            await audit.record(
                "access_key.used",
                principal=principal,
                request=request,
                target=f"access_key:{principal.key_id}",
            )
        except Exception as e:  # never blocks the request
            logger.warning(f"Could not record an access key use: {e}")
