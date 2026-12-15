"""Shared set-up for tests of accounts, sharing and access keys (ADR-028..030).

``accounts_db`` is an embedded SurrealDB with every migration applied
(tests/memdb.py), with the real account store switched back on (conftest
answers "no login" by default) and the caches emptied. ``accounts_app``
builds the routers behind the auth middleware with the exception handlers,
wired like api/main.py.
"""

from typing import Any, AsyncIterator, Iterable, Optional

import pytest
import pytest_asyncio
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from api import access_keys, auth_login, auth_sessions, users
from api.auth import PasswordAuthMiddleware
from api.auth_login import load_stored_login as real_load_stored_login
from api.login_rate_limit import login_rate_limiter
from tests.memdb import memory_database

PASSWORD = "a long enough passphrase"
OTHER_PASSWORD = "another fine passphrase"


@pytest_asyncio.fixture
async def accounts_db(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[Any]:
    monkeypatch.setattr(auth_login, "_SCRYPT_N", 2**10)
    monkeypatch.setattr(auth_login, "load_stored_login", real_load_stored_login)
    monkeypatch.setenv("OPEN_NOTEBOOK_PASSWORD", "")
    monkeypatch.setenv("OPEN_NOTEBOOK_USERNAME", "")

    def forget() -> None:
        auth_login.invalidate_login_cache()
        auth_sessions.clear_session_cache()
        users.forget_cached_user()
        access_keys.forget_cached_keys()
        login_rate_limiter.reset()

    async with memory_database() as db:
        forget()
        yield db
        forget()


def accounts_app(
    routers: Iterable[Any] = (), excluded: Optional[list] = None
) -> FastAPI:
    from api import main
    from api.routers import auth as auth_router
    from api.routers import shared as shared_router
    from open_notebook import exceptions

    app = FastAPI()
    app.add_middleware(
        PasswordAuthMiddleware,
        excluded_paths=excluded
        or [
            "/health",
            "/api/auth/status",
            "/api/auth/login",
            "/api/auth/login/passkey",
            "/api/auth/login/recovery",
            "/api/auth/login/totp",
            "/api/auth/setup",
            "/api/auth/setup-account",
            "/api/auth/oidc/start",
            "/api/auth/oidc/callback",
        ],
        excluded_path_patterns=shared_router.SHARED_PATH_PATTERNS,
    )
    handlers = [
        (exceptions.RateLimitError, main.rate_limit_error_handler),
        (exceptions.AuthenticationError, main.authentication_error_handler),
        (exceptions.InvalidInputError, main.invalid_input_error_handler),
        (exceptions.ConflictError, main.conflict_error_handler),
        (exceptions.NotFoundError, main.not_found_error_handler),
        (exceptions.PermissionDeniedError, main.permission_denied_error_handler),
        (exceptions.ConfigurationError, main.configuration_error_handler),
    ]
    for exc, handler in handlers:
        app.add_exception_handler(exc, handler)  # type: ignore[arg-type]
    app.include_router(auth_router.router, prefix="/api")
    for router in routers:
        app.include_router(router, prefix="/api")

    @app.get("/api/protected")
    async def protected() -> dict:
        return {"ok": True}

    return app


def client_for(app: FastAPI) -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


def bearer(value: str) -> dict:
    return {"Authorization": f"Bearer {value}"}


async def sign_in(client: AsyncClient, username: str, password: str = PASSWORD) -> dict:
    response = await client.post(
        "/api/auth/login", json={"username": username, "password": password}
    )
    assert response.status_code == 200, response.text
    return bearer(response.json()["token"])
