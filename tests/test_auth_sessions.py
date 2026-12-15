"""Login sessions: token store, login/logout endpoints, middleware, lockout.

The session store runs against an embedded SurrealDB with migration 30
applied, so the SurrealQL in api/auth_sessions.py is exercised for real.
"""

import asyncio
from datetime import datetime, timedelta, timezone
from typing import Any, AsyncIterator, Optional

import pytest
import pytest_asyncio
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from surrealdb import AsyncSurreal

from api import auth_login, auth_sessions
from api.auth import PasswordAuthMiddleware
from api.login_rate_limit import LoginRateLimiter, client_key, login_rate_limiter
from api.main import (
    authentication_error_handler,
    invalid_input_error_handler,
    rate_limit_error_handler,
)
from api.routers import auth as auth_router
from open_notebook.database.async_migrate import AsyncMigrationManager
from open_notebook.database.repository import parse_record_ids
from open_notebook.exceptions import (
    AuthenticationError,
    InvalidInputError,
    RateLimitError,
)

PASSWORD = "correct horse battery staple"
USERNAME = "Robin"
# Migration 30 is index 29.
MIGRATION_30 = 29


@pytest_asyncio.fixture
async def session_db(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[Any]:
    """An embedded database holding the auth_session table."""
    manager = AsyncMigrationManager()
    db: Any
    async with AsyncSurreal("mem://") as db:
        await db.use("auth_sessions", "test")
        await db.query(manager.up_migrations[MIGRATION_30].sql)

        async def fake_repo_query(query: str, vars: Optional[dict] = None) -> Any:
            return parse_record_ids(await db.query(query, vars))

        monkeypatch.setattr(auth_sessions, "repo_query", fake_repo_query)
        auth_sessions.clear_session_cache()
        login_rate_limiter.reset()
        yield db
        auth_sessions.clear_session_cache()
        login_rate_limiter.reset()


def _app(
    monkeypatch: pytest.MonkeyPatch,
    *,
    allow_password_bearer: bool,
    username: Optional[str] = None,
) -> FastAPI:
    """The auth router behind the auth middleware, wired like api/main.py."""
    monkeypatch.setenv("OPEN_NOTEBOOK_PASSWORD", PASSWORD)
    monkeypatch.setenv("OPEN_NOTEBOOK_USERNAME", username or "")
    monkeypatch.setenv(
        "OPEN_NOTEBOOK_ALLOW_PASSWORD_BEARER",
        "true" if allow_password_bearer else "false",
    )
    app = FastAPI()
    app.add_middleware(
        PasswordAuthMiddleware,
        excluded_paths=["/health", "/api/auth/status", "/api/auth/login"],
    )
    app.add_exception_handler(RateLimitError, rate_limit_error_handler)  # type: ignore[arg-type]
    app.add_exception_handler(AuthenticationError, authentication_error_handler)  # type: ignore[arg-type]
    app.add_exception_handler(InvalidInputError, invalid_input_error_handler)  # type: ignore[arg-type]
    app.include_router(auth_router.router, prefix="/api")

    @app.get("/api/protected")
    async def protected() -> dict:
        return {"ok": True}

    return app


def _client(app: FastAPI) -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


def _bearer(value: str) -> dict:
    return {"Authorization": f"Bearer {value}"}


class TestSessionStore:
    @pytest.mark.asyncio
    async def test_token_is_random_and_only_its_hash_is_stored(
        self, session_db: Any
    ) -> None:
        token, expires_at = await auth_sessions.create_session(PASSWORD)
        other, _ = await auth_sessions.create_session(PASSWORD)

        assert token.startswith(auth_sessions.SESSION_TOKEN_PREFIX)
        assert token != other
        assert expires_at > datetime.now(timezone.utc) + timedelta(days=6)

        rows = await session_db.query("SELECT * FROM auth_session")
        assert len(rows) == 2
        stored = repr(rows)
        assert token not in stored and PASSWORD not in stored
        assert auth_sessions.hash_session_token(token, PASSWORD) in stored

    @pytest.mark.asyncio
    async def test_validates_only_the_issued_token(self, session_db: Any) -> None:
        token, _ = await auth_sessions.create_session(PASSWORD)

        assert await auth_sessions.validate_session(token, PASSWORD) is True
        assert await auth_sessions.validate_session(token + "x", PASSWORD) is False
        assert await auth_sessions.validate_session(PASSWORD, PASSWORD) is False

    @pytest.mark.asyncio
    async def test_changing_the_password_invalidates_sessions(
        self, session_db: Any
    ) -> None:
        token, _ = await auth_sessions.create_session(PASSWORD)
        auth_sessions.clear_session_cache()

        assert await auth_sessions.validate_session(token, "a new password") is False

    @pytest.mark.asyncio
    async def test_expired_session_is_rejected(self, session_db: Any) -> None:
        token, _ = await auth_sessions.create_session(PASSWORD)
        await session_db.query("UPDATE auth_session SET expires_at = time::now() - 1s")
        auth_sessions.clear_session_cache()

        assert await auth_sessions.validate_session(token, PASSWORD) is False

    @pytest.mark.asyncio
    async def test_use_slides_the_expiry_forward(self, session_db: Any) -> None:
        token, _ = await auth_sessions.create_session(PASSWORD)
        await session_db.query("UPDATE auth_session SET expires_at = time::now() + 1m")
        auth_sessions.clear_session_cache()

        assert await auth_sessions.validate_session(token, PASSWORD) is True

        rows = await session_db.query("SELECT expires_at FROM auth_session")
        assert rows[0]["expires_at"] > datetime.now(timezone.utc) + timedelta(days=6)

    @pytest.mark.asyncio
    async def test_use_never_slides_past_the_absolute_limit(
        self, session_db: Any
    ) -> None:
        token, _ = await auth_sessions.create_session(PASSWORD)
        # Signed in 29 days ago and used every day since.
        await session_db.query(
            "UPDATE auth_session SET created = time::now() - 29d, "
            "expires_at = time::now() + 1m"
        )
        auth_sessions.clear_session_cache()

        assert await auth_sessions.validate_session(token, PASSWORD) is True
        rows = await session_db.query("SELECT expires_at FROM auth_session")
        left = rows[0]["expires_at"] - datetime.now(timezone.utc)
        assert timedelta(hours=23) < left < timedelta(days=1, minutes=1)

    @pytest.mark.asyncio
    async def test_a_session_past_the_absolute_limit_is_rejected(
        self, session_db: Any
    ) -> None:
        token, _ = await auth_sessions.create_session(PASSWORD)
        await session_db.query("UPDATE auth_session SET created = time::now() - 31d")
        auth_sessions.clear_session_cache()

        assert await auth_sessions.validate_session(token, PASSWORD) is False

    @pytest.mark.asyncio
    async def test_revoke_all_signs_out_every_session(self, session_db: Any) -> None:
        first, _ = await auth_sessions.create_session(PASSWORD)
        second, _ = await auth_sessions.create_session(PASSWORD)
        assert await auth_sessions.validate_session(first, PASSWORD) is True

        assert await auth_sessions.revoke_all_sessions() == 2

        assert await auth_sessions.validate_session(first, PASSWORD) is False
        assert await auth_sessions.validate_session(second, PASSWORD) is False

    @pytest.mark.asyncio
    async def test_cached_session_needs_no_database(
        self, session_db: Any, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        token, _ = await auth_sessions.create_session(PASSWORD)

        async def unreachable(*_: Any, **__: Any) -> Any:
            raise AssertionError("a cached session must not query the database")

        monkeypatch.setattr(auth_sessions, "repo_query", unreachable)

        assert await auth_sessions.validate_session(token, PASSWORD) is True

    @pytest.mark.asyncio
    async def test_stale_cache_entry_is_rechecked(self, session_db: Any) -> None:
        token, _ = await auth_sessions.create_session(PASSWORD)
        await session_db.query("DELETE auth_session")
        for cached in auth_sessions._session_cache.values():
            cached.checked_at -= auth_sessions.SESSION_CACHE_SECONDS + 1

        assert await auth_sessions.validate_session(token, PASSWORD) is False

    @pytest.mark.asyncio
    async def test_revoke_is_immediate_despite_the_cache(self, session_db: Any) -> None:
        token, _ = await auth_sessions.create_session(PASSWORD)
        assert await auth_sessions.validate_session(token, PASSWORD) is True

        assert await auth_sessions.revoke_session(token, PASSWORD) is True

        assert await auth_sessions.validate_session(token, PASSWORD) is False
        assert await auth_sessions.revoke_session(token, PASSWORD) is False

    @pytest.mark.asyncio
    async def test_login_purges_expired_sessions(self, session_db: Any) -> None:
        await auth_sessions.create_session(PASSWORD)
        await session_db.query("UPDATE auth_session SET expires_at = time::now() - 1s")

        await auth_sessions.create_session(PASSWORD)

        rows = await session_db.query("SELECT * FROM auth_session")
        assert len(rows) == 1


class TestConfiguration:
    @pytest.mark.parametrize(
        "raw, expected_days",
        [(None, 30), ("90", 90), ("nonsense", 30), ("0", 30), ("1", 7)],
    )
    def test_absolute_limit_from_env(
        self, monkeypatch: pytest.MonkeyPatch, raw: Optional[str], expected_days: int
    ) -> None:
        monkeypatch.delenv("OPEN_NOTEBOOK_SESSION_TTL_HOURS", raising=False)
        if raw is None:
            monkeypatch.delenv("OPEN_NOTEBOOK_SESSION_MAX_DAYS", raising=False)
        else:
            monkeypatch.setenv("OPEN_NOTEBOOK_SESSION_MAX_DAYS", raw)
        # Never shorter than one sliding period (7 days by default).
        assert auth_sessions.get_session_max_seconds() == expected_days * 86400

    def test_default_lifetime_is_seven_days(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("OPEN_NOTEBOOK_SESSION_TTL_HOURS", raising=False)
        assert auth_sessions.get_session_ttl_seconds() == 7 * 24 * 3600

    @pytest.mark.parametrize(
        "raw, expected",
        [
            ("24", 24 * 3600),
            ("0.5", 1800),
            ("0.001", auth_sessions.MIN_SESSION_TTL_SECONDS),
            ("0", 7 * 24 * 3600),
            ("-3", 7 * 24 * 3600),
            ("soon", 7 * 24 * 3600),
            ("", 7 * 24 * 3600),
        ],
    )
    def test_lifetime_from_env(
        self, monkeypatch: pytest.MonkeyPatch, raw: str, expected: int
    ) -> None:
        monkeypatch.setenv("OPEN_NOTEBOOK_SESSION_TTL_HOURS", raw)
        assert auth_sessions.get_session_ttl_seconds() == expected

    @pytest.mark.parametrize(
        "raw, expected",
        [
            (None, True),
            ("", True),
            ("true", True),
            ("1", True),
            ("nonsense", True),
            ("false", False),
            ("0", False),
            ("No", False),
            ("off", False),
        ],
    )
    def test_password_bearer_flag(
        self, monkeypatch: pytest.MonkeyPatch, raw: Optional[str], expected: bool
    ) -> None:
        if raw is None:
            monkeypatch.delenv("OPEN_NOTEBOOK_ALLOW_PASSWORD_BEARER", raising=False)
        else:
            monkeypatch.setenv("OPEN_NOTEBOOK_ALLOW_PASSWORD_BEARER", raw)
        assert auth_sessions.password_bearer_allowed() is expected


class TestLoginEndpoint:
    @pytest.mark.asyncio
    async def test_login_returns_a_working_session_token(
        self, session_db: Any, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        app = _app(monkeypatch, allow_password_bearer=False)
        async with _client(app) as client:
            response = await client.post("/api/auth/login", json={"password": PASSWORD})
            assert response.status_code == 200
            body = response.json()
            assert body["token_type"] == "bearer"
            assert body["expires_in"] == 7 * 24 * 3600
            assert body["token"] != PASSWORD

            ok = await client.get("/api/protected", headers=_bearer(body["token"]))
            assert ok.status_code == 200

    @pytest.mark.asyncio
    async def test_wrong_password_is_401_and_creates_no_session(
        self, session_db: Any, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        app = _app(monkeypatch, allow_password_bearer=False)
        async with _client(app) as client:
            response = await client.post("/api/auth/login", json={"password": "nope"})

        assert response.status_code == 401
        assert response.json() == {"detail": "Invalid password"}
        assert await session_db.query("SELECT * FROM auth_session") == []

    @pytest.mark.asyncio
    async def test_login_without_a_configured_password_is_400(
        self, session_db: Any, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        app = _app(monkeypatch, allow_password_bearer=False)
        monkeypatch.setenv("OPEN_NOTEBOOK_PASSWORD", "")
        async with _client(app) as client:
            response = await client.post("/api/auth/login", json={"password": "x"})

        assert response.status_code == 400

    @pytest.mark.asyncio
    async def test_repeated_failures_lock_the_client_out(
        self, session_db: Any, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        app = _app(monkeypatch, allow_password_bearer=False)
        async with _client(app) as client:
            statuses = [
                (
                    await client.post("/api/auth/login", json={"password": f"guess{i}"})
                ).status_code
                for i in range(login_rate_limiter.max_attempts)
            ]
            assert statuses == [401] * (login_rate_limiter.max_attempts - 1) + [429]

            # Even the right password waits out the lockout.
            locked = await client.post("/api/auth/login", json={"password": PASSWORD})
            assert locked.status_code == 429
            assert int(locked.headers["Retry-After"]) > 0
            assert "Too many failed attempts" in locked.json()["detail"]

    @pytest.mark.asyncio
    async def test_successful_login_clears_the_failure_count(
        self, session_db: Any, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        app = _app(monkeypatch, allow_password_bearer=False)
        async with _client(app) as client:
            for _ in range(login_rate_limiter.max_attempts - 1):
                await client.post("/api/auth/login", json={"password": "nope"})
            assert (
                await client.post("/api/auth/login", json={"password": PASSWORD})
            ).status_code == 200
            # The streak starts over: one more failure is not a lockout.
            again = await client.post("/api/auth/login", json={"password": "nope"})
            assert again.status_code == 401

    @pytest.mark.asyncio
    async def test_logout_revokes_the_session(
        self, session_db: Any, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        app = _app(monkeypatch, allow_password_bearer=False)
        async with _client(app) as client:
            token = (
                await client.post("/api/auth/login", json={"password": PASSWORD})
            ).json()["token"]

            out = await client.post("/api/auth/logout", headers=_bearer(token))
            assert out.status_code == 200
            assert out.json() == {"revoked": True}

            after = await client.get("/api/protected", headers=_bearer(token))
            assert after.status_code == 401

    @pytest.mark.asyncio
    async def test_sign_out_everywhere_ends_every_session(
        self, session_db: Any, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        app = _app(monkeypatch, allow_password_bearer=False)
        async with _client(app) as client:
            tokens = []
            for _ in range(2):
                response = await client.post(
                    "/api/auth/login", json={"password": PASSWORD}
                )
                tokens.append(response.json()["token"])

            response = await client.post(
                "/api/auth/sessions/revoke-all", headers=_bearer(tokens[0])
            )
            assert response.status_code == 200
            assert response.json() == {"revoked": 2}

            for token in tokens:
                after = await client.get("/api/protected", headers=_bearer(token))
                assert after.status_code == 401

    @pytest.mark.asyncio
    async def test_sign_out_everywhere_needs_a_session(
        self, session_db: Any, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        app = _app(monkeypatch, allow_password_bearer=False)
        async with _client(app) as client:
            response = await client.post("/api/auth/sessions/revoke-all")
        assert response.status_code == 401

    @pytest.mark.asyncio
    async def test_logout_with_the_raw_password_revokes_nothing(
        self, session_db: Any, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        app = _app(monkeypatch, allow_password_bearer=True)
        async with _client(app) as client:
            out = await client.post("/api/auth/logout", headers=_bearer(PASSWORD))

        assert out.status_code == 200
        assert out.json() == {"revoked": False}


class TestUsername:
    """OPEN_NOTEBOOK_USERNAME: one optional username next to the password."""

    @pytest.mark.asyncio
    async def test_status_says_whether_a_username_is_asked_for(
        self, session_db: Any, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        async with _client(_app(monkeypatch, allow_password_bearer=False)) as client:
            without = (await client.get("/api/auth/status")).json()
        app = _app(monkeypatch, allow_password_bearer=False, username=USERNAME)
        async with _client(app) as client:
            with_username = (await client.get("/api/auth/status")).json()

        assert without["username_required"] is False
        assert with_username["username_required"] is True
        assert with_username["auth_enabled"] is True
        # The status is public: it must not give the username away.
        assert USERNAME.lower() not in str(with_username).lower()

    @pytest.mark.asyncio
    async def test_username_and_password_sign_in(
        self, session_db: Any, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        app = _app(monkeypatch, allow_password_bearer=False, username=USERNAME)
        async with _client(app) as client:
            response = await client.post(
                "/api/auth/login", json={"username": USERNAME, "password": PASSWORD}
            )
            assert response.status_code == 200
            token = response.json()["token"]
            ok = await client.get("/api/protected", headers=_bearer(token))
            out = await client.post("/api/auth/logout", headers=_bearer(token))
            after = await client.get("/api/protected", headers=_bearer(token))

        assert ok.status_code == 200
        assert out.json() == {"revoked": True}
        assert after.status_code == 401

    @pytest.mark.asyncio
    @pytest.mark.parametrize("typed", ["robin", "ROBIN", "  Robin  "])
    async def test_username_ignores_case_and_surrounding_spaces(
        self, session_db: Any, monkeypatch: pytest.MonkeyPatch, typed: str
    ) -> None:
        app = _app(monkeypatch, allow_password_bearer=False, username=USERNAME)
        async with _client(app) as client:
            response = await client.post(
                "/api/auth/login", json={"username": typed, "password": PASSWORD}
            )
        assert response.status_code == 200

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "payload",
        [
            {"password": PASSWORD},  # right password, no username
            {"username": "", "password": PASSWORD},
            {"username": "someone-else", "password": PASSWORD},
            {"username": USERNAME, "password": "nope"},
            {"username": "someone-else", "password": "nope"},
        ],
    )
    async def test_a_wrong_half_is_refused_without_saying_which(
        self, session_db: Any, monkeypatch: pytest.MonkeyPatch, payload: dict
    ) -> None:
        app = _app(monkeypatch, allow_password_bearer=False, username=USERNAME)
        async with _client(app) as client:
            response = await client.post("/api/auth/login", json=payload)

        assert response.status_code == 401
        assert response.json() == {"detail": "Invalid username or password"}
        assert await session_db.query("SELECT * FROM auth_session") == []

    @pytest.mark.asyncio
    async def test_wrong_usernames_count_toward_the_lockout(
        self, session_db: Any, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        app = _app(monkeypatch, allow_password_bearer=False, username=USERNAME)
        async with _client(app) as client:
            statuses = [
                (
                    await client.post(
                        "/api/auth/login",
                        json={"username": "guess", "password": PASSWORD},
                    )
                ).status_code
                for _ in range(6)
            ]
            locked = await client.post(
                "/api/auth/login", json={"username": USERNAME, "password": PASSWORD}
            )

        assert 429 in statuses
        assert locked.status_code == 429

    @pytest.mark.asyncio
    async def test_the_bare_password_is_never_a_bearer_when_a_username_is_set(
        self, session_db: Any, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # The flag is on, and would let a client skip the username.
        app = _app(monkeypatch, allow_password_bearer=True, username=USERNAME)
        async with _client(app) as client:
            response = await client.get("/api/protected", headers=_bearer(PASSWORD))

        assert response.status_code == 401

    @pytest.mark.asyncio
    async def test_a_username_sent_to_a_password_only_server_is_ignored(
        self, session_db: Any, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        app = _app(monkeypatch, allow_password_bearer=False)
        async with _client(app) as client:
            response = await client.post(
                "/api/auth/login", json={"username": "anything", "password": PASSWORD}
            )
        assert response.status_code == 200

    @pytest.mark.asyncio
    async def test_adding_or_changing_the_username_signs_everyone_out(
        self, session_db: Any, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        app = _app(monkeypatch, allow_password_bearer=False)
        async with _client(app) as client:
            token = (
                await client.post("/api/auth/login", json={"password": PASSWORD})
            ).json()["token"]
            assert (
                await client.get("/api/protected", headers=_bearer(token))
            ).status_code == 200

        auth_sessions.clear_session_cache()  # a restart
        app = _app(monkeypatch, allow_password_bearer=False, username=USERNAME)
        async with _client(app) as client:
            after = await client.get("/api/protected", headers=_bearer(token))
        assert after.status_code == 401

    def test_session_key_is_the_password_alone_without_a_username(self) -> None:
        # Sessions issued before this feature must stay valid on upgrade.
        assert auth_sessions.session_secret(PASSWORD) == PASSWORD
        assert auth_sessions.session_secret(PASSWORD, None) == PASSWORD
        keyed = auth_sessions.session_secret(PASSWORD, USERNAME)
        assert keyed != PASSWORD
        assert keyed == auth_sessions.session_secret(PASSWORD, " robin ")

    def test_a_username_without_a_password_leaves_the_login_off(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("OPEN_NOTEBOOK_PASSWORD", "")
        monkeypatch.setenv("OPEN_NOTEBOOK_USERNAME", USERNAME)
        assert auth_login.environment_login() is None


class TestMiddleware:
    @pytest.mark.asyncio
    async def test_raw_password_is_accepted_by_default(
        self, session_db: Any, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        app = _app(monkeypatch, allow_password_bearer=True)
        async with _client(app) as client:
            response = await client.get("/api/protected", headers=_bearer(PASSWORD))

        assert response.status_code == 200

    @pytest.mark.asyncio
    async def test_raw_password_is_rejected_when_the_flag_is_off(
        self, session_db: Any, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        app = _app(monkeypatch, allow_password_bearer=False)
        async with _client(app) as client:
            response = await client.get("/api/protected", headers=_bearer(PASSWORD))

        assert response.status_code == 401
        assert response.json() == {"detail": "Invalid or expired session"}

    @pytest.mark.asyncio
    async def test_wrong_password_bearers_are_throttled(
        self, session_db: Any, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        app = _app(monkeypatch, allow_password_bearer=True)
        async with _client(app) as client:
            for _ in range(login_rate_limiter.max_attempts):
                bad = await client.get("/api/protected", headers=_bearer("guess"))
                assert bad.status_code == 401

            locked = await client.get("/api/protected", headers=_bearer(PASSWORD))
            assert locked.status_code == 429
            assert int(locked.headers["Retry-After"]) > 0

            # The login endpoint shares the same budget.
            login = await client.post("/api/auth/login", json={"password": PASSWORD})
            assert login.status_code == 429

    @pytest.mark.asyncio
    async def test_expired_sessions_do_not_count_as_password_guesses(
        self, session_db: Any, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        app = _app(monkeypatch, allow_password_bearer=True)
        async with _client(app) as client:
            token = (
                await client.post("/api/auth/login", json={"password": PASSWORD})
            ).json()["token"]
            await client.post("/api/auth/logout", headers=_bearer(token))

            for _ in range(login_rate_limiter.max_attempts + 2):
                stale = await client.get("/api/protected", headers=_bearer(token))
                assert stale.status_code == 401

            login = await client.post("/api/auth/login", json={"password": PASSWORD})
            assert login.status_code == 200

    @pytest.mark.asyncio
    async def test_live_sessions_keep_working_during_a_lockout(
        self, session_db: Any, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        app = _app(monkeypatch, allow_password_bearer=True)
        async with _client(app) as client:
            token = (
                await client.post("/api/auth/login", json={"password": PASSWORD})
            ).json()["token"]
            for _ in range(login_rate_limiter.max_attempts):
                await client.post("/api/auth/login", json={"password": "nope"})

            response = await client.get("/api/protected", headers=_bearer(token))

        assert response.status_code == 200

    @pytest.mark.asyncio
    async def test_database_outage_is_503_not_a_sign_out(
        self, session_db: Any, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        app = _app(monkeypatch, allow_password_bearer=False)

        async def down(*_: Any, **__: Any) -> Any:
            raise ConnectionError("database unreachable")

        monkeypatch.setattr(auth_sessions, "repo_query", down)
        async with _client(app) as client:
            response = await client.get(
                "/api/protected",
                headers=_bearer(auth_sessions.SESSION_TOKEN_PREFIX + "anything"),
            )

        assert response.status_code == 503

    @pytest.mark.asyncio
    async def test_login_and_status_need_no_credentials(
        self, session_db: Any, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        app = _app(monkeypatch, allow_password_bearer=False)
        async with _client(app) as client:
            status = await client.get("/api/auth/status")
            protected = await client.get("/api/protected")

        assert status.status_code == 200
        assert status.json()["auth_enabled"] is True
        assert protected.status_code == 401


class _Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


class TestLoginRateLimiter:
    def _limiter(self, clock: _Clock) -> LoginRateLimiter:
        return LoginRateLimiter(max_attempts=3, lockout_seconds=10, clock=clock)

    def test_locks_after_the_limit_and_unlocks_when_time_passes(self) -> None:
        clock = _Clock()
        limiter = self._limiter(clock)

        assert limiter.record_failure("a") == 0
        assert limiter.record_failure("a") == 0
        assert limiter.retry_after("a") == 0
        assert limiter.record_failure("a") == 10
        assert limiter.retry_after("a") == 10

        clock.now += 4.5
        assert limiter.retry_after("a") == 6
        clock.now += 6
        assert limiter.retry_after("a") == 0

    def test_backoff_doubles_up_to_the_cap(self) -> None:
        clock = _Clock()
        limiter = LoginRateLimiter(
            max_attempts=1, lockout_seconds=10, max_lockout_seconds=35, clock=clock
        )

        lockouts = []
        for _ in range(4):
            lockouts.append(limiter.record_failure("a"))
            clock.now += 60

        assert lockouts == [10, 20, 35, 35]

    def test_clients_are_counted_separately(self) -> None:
        clock = _Clock()
        limiter = self._limiter(clock)
        for _ in range(3):
            limiter.record_failure("a")

        assert limiter.retry_after("a") > 0
        assert limiter.retry_after("b") == 0

    def test_success_and_an_old_streak_reset_the_count(self) -> None:
        clock = _Clock()
        limiter = self._limiter(clock)
        limiter.record_failure("a")
        limiter.record_failure("a")
        limiter.record_success("a")
        assert limiter.record_failure("a") == 0

        limiter.record_failure("b")
        limiter.record_failure("b")
        clock.now += limiter.window_seconds + 1
        assert limiter.record_failure("b") == 0

    def test_limits_come_from_the_environment(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("OPEN_NOTEBOOK_LOGIN_MAX_ATTEMPTS", "2")
        monkeypatch.setenv("OPEN_NOTEBOOK_LOGIN_LOCKOUT_SECONDS", "7")
        limiter = LoginRateLimiter()
        assert (limiter.max_attempts, limiter.lockout_seconds) == (2, 7)

        monkeypatch.setenv("OPEN_NOTEBOOK_LOGIN_MAX_ATTEMPTS", "many")
        monkeypatch.setenv("OPEN_NOTEBOOK_LOGIN_LOCKOUT_SECONDS", "-1")
        limiter = LoginRateLimiter()
        assert (limiter.max_attempts, limiter.lockout_seconds) == (5, 30)


class _Request:
    """The two attributes client_key() reads."""

    def __init__(self, peer: str, forwarded: Optional[str] = None) -> None:
        self.client = type("Client", (), {"host": peer})()
        self.headers = {"x-forwarded-for": forwarded} if forwarded else {}


class TestClientKey:
    def test_uses_the_peer_address_by_default(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("OPEN_NOTEBOOK_TRUST_FORWARDED_FOR", raising=False)
        request: Any = _Request("10.0.0.9", "1.2.3.4")

        assert client_key(request) == "10.0.0.9"

    def test_uses_the_last_forwarded_hop_when_trusted(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("OPEN_NOTEBOOK_TRUST_FORWARDED_FOR", "true")

        spoofed: Any = _Request("127.0.0.1", "6.6.6.6, 203.0.113.7")
        assert client_key(spoofed) == "203.0.113.7"

        direct: Any = _Request("127.0.0.1")
        assert client_key(direct) == "127.0.0.1"


class TestParallelRequests:
    """A page sends many requests at once, all with the same session. Each used
    to extend the session's row itself; SurrealDB refuses conflicting writes,
    and the losers were answered 503 "Session store unavailable"."""

    CONFLICT = RuntimeError(
        "Failed to commit transaction due to a read or write conflict. "
        "This transaction can be retried"
    )

    @pytest.fixture(autouse=True)
    def _empty_cache(self):
        auth_sessions.clear_session_cache()
        yield
        auth_sessions.clear_session_cache()

    @staticmethod
    def _row():
        return [{"expires_at": datetime.now(timezone.utc) + timedelta(hours=1)}]

    @pytest.mark.asyncio
    async def test_one_write_for_a_burst_of_requests(self, monkeypatch):
        writing = 0
        writes = 0

        async def query(_sql, _vars=None):
            nonlocal writing, writes
            writing += 1
            writes += 1
            try:
                await asyncio.sleep(0.01)
                if writing > 1:
                    raise self.CONFLICT
                return self._row()
            finally:
                writing -= 1

        monkeypatch.setattr(auth_sessions, "repo_query", query)
        token = auth_sessions.SESSION_TOKEN_PREFIX + "burst"
        found = await asyncio.gather(
            *(auth_sessions.lookup_session(token, "secret") for _ in range(10))
        )
        assert all(session is not None for session in found)
        assert writes == 1

    @pytest.mark.asyncio
    async def test_a_conflict_with_another_process_is_retried(self, monkeypatch):
        answers = [self.CONFLICT, self._row()]

        async def query(_sql, _vars=None):
            answer = answers.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return answer

        monkeypatch.setattr(auth_sessions, "repo_query", query)
        token = auth_sessions.SESSION_TOKEN_PREFIX + "other-process"
        assert await auth_sessions.lookup_session(token, "secret") is not None

    @pytest.mark.asyncio
    async def test_an_outage_is_still_raised_at_once(self, monkeypatch):
        calls = 0

        async def query(_sql, _vars=None):
            nonlocal calls
            calls += 1
            raise ConnectionError("database is down")

        monkeypatch.setattr(auth_sessions, "repo_query", query)
        token = auth_sessions.SESSION_TOKEN_PREFIX + "outage"
        with pytest.raises(ConnectionError):
            await auth_sessions.lookup_session(token, "secret")
        assert calls == 1
