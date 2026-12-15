"""The accounts stored in the database: hashing, the store, the endpoints
(ADR-025, ADR-028).

Runs against an embedded SurrealDB with every migration applied, so the
SurrealQL in api/auth_login.py and api/users.py is real.
"""

import os
import stat
from typing import Any

import pytest
from fastapi import FastAPI
from httpx import AsyncClient

from api import auth_login, auth_sessions, users
from api.routers import auth as auth_router
from open_notebook.backup import service as backup_service
from open_notebook.exceptions import (
    AuthenticationError,
    ConflictError,
    InvalidInputError,
)
from tests.accounts_db import accounts_app, accounts_db, bearer, client_for

__all__ = ["accounts_db"]

USERNAME = "Morgan"
PASSWORD = "a long enough passphrase"
OTHER_PASSWORD = "another fine passphrase"


@pytest.fixture(autouse=True)
def _fast_hash(monkeypatch: pytest.MonkeyPatch) -> None:
    # Same code path, a fraction of the work: these tests hash dozens of times.
    monkeypatch.setattr(auth_login, "_SCRYPT_N", 2**10)


@pytest.fixture
def login_db(accounts_db: Any) -> Any:
    return accounts_db


def _app() -> FastAPI:
    """The auth router behind the auth middleware, wired like api/main.py."""
    return accounts_app()


def _client(app: FastAPI) -> AsyncClient:
    return client_for(app)


def _bearer(value: str) -> dict:
    return bearer(value)


def _setup_code() -> str:
    auth_login.ensure_setup_code()
    code = auth_login.read_setup_code()
    assert code
    return code


class TestPasswordHash:
    def test_round_trip_and_a_fresh_salt_every_time(self) -> None:
        first = auth_login.hash_password(PASSWORD)
        second = auth_login.hash_password(PASSWORD)

        assert first != second
        assert PASSWORD not in first
        assert first.startswith("scrypt$")
        assert auth_login.verify_password(PASSWORD, first)
        assert auth_login.verify_password(PASSWORD, second)
        assert not auth_login.verify_password(PASSWORD + "x", first)
        assert not auth_login.verify_password("", first)

    def test_the_shipped_cost_is_the_slow_one(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.undo()
        assert auth_login._SCRYPT_N == 2**16
        stored = auth_login.hash_password(PASSWORD)
        assert stored.split("$")[1:4] == ["65536", "8", "1"]
        assert auth_login.verify_password(PASSWORD, stored)

    def test_unicode_forms_of_one_password_match(self) -> None:
        composed, decomposed = "café society 12", "café society 12"
        assert auth_login.verify_password(
            decomposed, auth_login.hash_password(composed)
        )

    @pytest.mark.parametrize(
        "stored",
        [
            "",
            "plain text",
            "scrypt$1024$8$1$not base64!$AAAA",
            "bcrypt$1024$8$1$AAAA$AAAA",
            # A tampered record must not make a login attempt cost gigabytes.
            "scrypt$1073741824$8$1$AAAAAAAAAAAAAAAAAAAAAA==$AAAA",
            "scrypt$1000$8$1$AAAAAAAAAAAAAAAAAAAAAA==$AAAA",
            "scrypt$1024$8$1$AAAAAAAAAAAAAAAAAAAAAA==$",
        ],
    )
    def test_a_malformed_stored_value_never_matches(self, stored: str) -> None:
        assert not auth_login.verify_password(PASSWORD, stored)


class TestRules:
    def test_username_is_trimmed_and_must_be_text(self) -> None:
        assert auth_login.clean_username("  Morgan ") == "Morgan"
        for bad in ("", "   ", "a" * 65, "mor\x00gan"):
            with pytest.raises(InvalidInputError):
                auth_login.clean_username(bad)

    def test_password_rules(self) -> None:
        assert auth_login.check_new_password(PASSWORD, USERNAME) == PASSWORD
        for bad in ("short", "", "x" * 257):
            with pytest.raises(InvalidInputError):
                auth_login.check_new_password(bad, USERNAME)
        with pytest.raises(InvalidInputError):
            auth_login.check_new_password("morgan-morgan", "Morgan-Morgan")


class TestSetupCode:
    def test_written_once_for_the_owner_only_and_removed_when_used(self) -> None:
        path = auth_login.ensure_setup_code()
        assert path and os.path.isfile(path)
        assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
        code = auth_login.read_setup_code()
        assert code and len(code) >= 20

        assert auth_login.ensure_setup_code() == path
        assert auth_login.read_setup_code() == code

        assert auth_login.setup_code_matches(f"  {code}\n")
        assert not auth_login.setup_code_matches(code[:-1])
        assert not auth_login.setup_code_matches("")
        assert not auth_login.setup_code_matches(None)

        auth_login.clear_setup_code()
        assert auth_login.read_setup_code() is None
        assert not auth_login.setup_code_matches(code)
        auth_login.clear_setup_code()  # twice is fine


class TestStore:
    @pytest.mark.asyncio
    async def test_only_a_hash_is_stored(self, login_db: Any) -> None:
        assert not (await auth_login.get_login_config()).enabled
        _setup_code()

        user = await auth_login.create_login(f" {USERNAME} ", PASSWORD)

        rows = await login_db.query("SELECT * FROM user")
        assert len(rows) == 1
        assert rows[0]["username"] == USERNAME
        assert rows[0]["role"] == "admin"
        assert PASSWORD not in str(rows[0])
        assert rows[0]["password_hash"].startswith("scrypt$")
        assert user.role == "admin"

        config = await auth_login.get_login_config()
        assert config.source == auth_login.SOURCE_DATABASE
        assert config.username_required
        assert config.password is None
        assert not config.password_bearer_possible
        # Creating the login used the setup code up.
        assert auth_login.read_setup_code() is None

    @pytest.mark.asyncio
    async def test_a_second_first_account_cannot_be_created(
        self, login_db: Any
    ) -> None:
        await auth_login.create_login(USERNAME, PASSWORD)
        with pytest.raises(ConflictError):
            await auth_login.create_login("someone-else", OTHER_PASSWORD)
        assert (await auth_login.get_login_config(fresh=True)).users == 1

    @pytest.mark.asyncio
    async def test_weak_input_creates_nothing(self, login_db: Any) -> None:
        for username, password in (("", PASSWORD), (USERNAME, "short")):
            with pytest.raises(InvalidInputError):
                await auth_login.create_login(username, password)
        assert await login_db.query("SELECT * FROM user") == []

    @pytest.mark.asyncio
    async def test_checking_credentials(self, login_db: Any) -> None:
        user = await auth_login.create_login(USERNAME, PASSWORD)

        found = await auth_login.authenticate_user(USERNAME, PASSWORD)
        assert found is not None and found.id == user.id
        found = await auth_login.authenticate_user(" morgan ", PASSWORD)
        assert found is not None and found.id == user.id
        assert await auth_login.authenticate_user(USERNAME, OTHER_PASSWORD) is None
        assert await auth_login.authenticate_user("nobody", PASSWORD) is None
        assert await auth_login.authenticate_user(None, PASSWORD) is None
        # The environment check never answers for database accounts.
        config = await auth_login.get_login_config()
        assert not await auth_login.check_credentials(config, USERNAME, PASSWORD)

    @pytest.mark.asyncio
    async def test_a_disabled_account_cannot_sign_in(self, login_db: Any) -> None:
        admin = await auth_login.create_login(USERNAME, PASSWORD)
        other, _ = await users.create_user("riley", "editor", password=OTHER_PASSWORD)
        await users.update_user(other.id, disabled=True)

        with pytest.raises(AuthenticationError, match="disabled"):
            await auth_login.authenticate_user("riley", OTHER_PASSWORD)
        # A wrong password says nothing about the account being disabled.
        assert await auth_login.authenticate_user("riley", PASSWORD) is None
        # The last enabled admin cannot be disabled or demoted.
        with pytest.raises(ConflictError):
            await users.update_user(admin.id, disabled=True)
        with pytest.raises(ConflictError):
            await users.update_user(admin.id, role="viewer")

    @pytest.mark.asyncio
    async def test_changing_needs_the_current_password(self, login_db: Any) -> None:
        user = await auth_login.create_login(USERNAME, PASSWORD)
        secret = (await auth_login.get_login_config()).session_secret
        token, _ = await auth_sessions.create_session(secret, user_id=user.id)

        with pytest.raises(AuthenticationError):
            await auth_login.change_login(
                user.id, OTHER_PASSWORD, new_password=OTHER_PASSWORD
            )
        with pytest.raises(InvalidInputError):
            await auth_login.change_login(user.id, PASSWORD)  # nothing to change
        with pytest.raises(InvalidInputError):
            await auth_login.change_login(user.id, PASSWORD, new_password="short")
        assert await auth_sessions.validate_session(token, secret)

        await auth_login.change_login(user.id, PASSWORD, new_password=OTHER_PASSWORD)

        assert await auth_login.authenticate_user(USERNAME, OTHER_PASSWORD)
        assert await auth_login.authenticate_user(USERNAME, PASSWORD) is None
        # The account was signed out everywhere.
        assert await login_db.query("SELECT * FROM auth_session") == []
        assert not await auth_sessions.validate_session(token, secret)

    @pytest.mark.asyncio
    async def test_changing_only_the_username(self, login_db: Any) -> None:
        user = await auth_login.create_login(USERNAME, PASSWORD)

        await auth_login.change_login(user.id, PASSWORD, new_username="Riley")

        assert await auth_login.authenticate_user("riley", PASSWORD)
        assert await auth_login.authenticate_user(USERNAME, PASSWORD) is None

    @pytest.mark.asyncio
    async def test_a_password_change_signs_out_only_that_account(
        self, login_db: Any
    ) -> None:
        admin = await auth_login.create_login(USERNAME, PASSWORD)
        other, _ = await users.create_user("riley", "editor", password=OTHER_PASSWORD)
        secret = (await auth_login.get_login_config()).session_secret
        mine, _ = await auth_sessions.create_session(secret, user_id=admin.id)
        theirs, _ = await auth_sessions.create_session(secret, user_id=other.id)

        await auth_login.change_login(
            admin.id, PASSWORD, new_password="a third good passphrase"
        )

        assert not await auth_sessions.validate_session(mine, secret)
        assert await auth_sessions.validate_session(theirs, secret)

    @pytest.mark.asyncio
    async def test_terminal_reset_and_removal(self, login_db: Any) -> None:
        await auth_login.create_login(USERNAME, PASSWORD)

        await auth_login.set_login(USERNAME, OTHER_PASSWORD)  # no current password
        assert await auth_login.authenticate_user(USERNAME, OTHER_PASSWORD)
        await auth_login.set_login("Riley", OTHER_PASSWORD)  # a second admin
        riley = await users.find_by_username("riley")
        assert riley and riley.role == "admin"
        assert len(await login_db.query("SELECT * FROM user")) == 2

        assert await auth_login.remove_login() is True
        assert not (await auth_login.get_login_config()).enabled
        assert await auth_login.remove_login() is False

    @pytest.mark.asyncio
    async def test_the_configured_password_wins_over_the_stored_login(
        self, login_db: Any, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        await auth_login.create_login(USERNAME, PASSWORD)
        monkeypatch.setenv("OPEN_NOTEBOOK_PASSWORD", "from the settings file")

        config = await auth_login.get_login_config()
        assert config.source == auth_login.SOURCE_ENVIRONMENT
        assert await auth_login.check_credentials(
            config, None, "from the settings file"
        )
        assert not await auth_login.check_credentials(config, USERNAME, PASSWORD)

    @pytest.mark.asyncio
    async def test_a_change_by_another_process_is_seen_after_the_cache(
        self, login_db: Any, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        assert not (await auth_login.get_login_config()).enabled
        # Written behind this process's back, as the terminal command does.
        await login_db.query(
            "CREATE user:outside SET username = $u, username_key = 'morgan', "
            "display_name = '', role = 'admin', password_hash = $h",
            {"u": USERNAME, "h": auth_login.hash_password(PASSWORD)},
        )
        assert not (await auth_login.get_login_config()).enabled  # cached
        assert (await auth_login.get_login_config(fresh=True)).enabled

        await login_db.query("DELETE user")
        assert (await auth_login.get_login_config()).enabled  # cached
        monkeypatch.setattr(auth_login, "LOGIN_CACHE_SECONDS", 0.0)
        assert not (await auth_login.get_login_config()).enabled

    @pytest.mark.asyncio
    async def test_the_login_stays_in_force_while_the_database_is_replaced(
        self, login_db: Any
    ) -> None:
        await auth_login.create_login(USERNAME, PASSWORD)
        async with auth_login.hold_login():
            await login_db.query("DELETE user")
            held = await auth_login.get_login_config(fresh=True)
            assert held.source == auth_login.SOURCE_DATABASE
        assert not (await auth_login.get_login_config()).enabled


class TestMigration43:
    """The single stored login becomes the first admin, sign-in unchanged."""

    @pytest.mark.asyncio
    async def test_the_stored_login_becomes_the_admin(self) -> None:
        from surrealdb import AsyncSurreal

        from open_notebook.database.async_migrate import AsyncMigrationManager

        manager = AsyncMigrationManager()
        stored = auth_login.hash_password(PASSWORD)
        db: Any
        async with AsyncSurreal("mem://") as db:
            await db.use("m43", "test")
            for migration in manager.up_migrations[:42]:
                await db.query(migration.sql)
            await db.query(
                "CREATE auth_login:main SET username = $u, password_hash = $h",
                {"u": USERNAME, "h": stored},
            )
            await db.query(
                "CREATE auth_passkey:one SET credential_id = 'c', public_key = 'k', "
                "name = 'Laptop', rp_id = 'localhost', origin = 'http://localhost'"
            )
            await db.query("CREATE auth_recovery_code:abc")
            await db.query("CREATE notebook:n1 SET name = 'Old', description = ''")
            for migration in manager.up_migrations[42:]:
                await db.query(migration.sql)

            user = (await db.query("SELECT * FROM user"))[0]
            assert str(user["id"]) == "user:admin"
            assert user["username"] == USERNAME
            assert user["username_key"] == "morgan"
            assert user["role"] == "admin"
            assert user["password_hash"] == stored  # the same password signs in
            passkey = (await db.query("SELECT * FROM auth_passkey"))[0]
            assert str(passkey["user"]) == "user:admin"
            code = (await db.query("SELECT * FROM auth_recovery_code"))[0]
            assert str(code["user"]) == "user:admin"
            notebook = (await db.query("SELECT * FROM notebook"))[0]
            assert str(notebook["owner"]) == "user:admin"
            assert await db.query("SELECT * FROM auth_login") == []

            # And back down: the admin is the single login again.
            for migration in reversed(manager.down_migrations[42:45]):
                await db.query(migration.sql)
            login = (await db.query("SELECT * FROM auth_login"))[0]
            assert login["username"] == USERNAME
            assert login["password_hash"] == stored

    @pytest.mark.asyncio
    async def test_without_a_login_no_account_is_made(self) -> None:
        from surrealdb import AsyncSurreal

        from open_notebook.database.async_migrate import AsyncMigrationManager

        db: Any
        async with AsyncSurreal("mem://") as db:
            await db.use("m43b", "test")
            for migration in AsyncMigrationManager().up_migrations:
                await db.query(migration.sql)
            assert await db.query("SELECT * FROM user") == []


class TestRestoreKeepsTheAccounts:
    @pytest.mark.asyncio
    async def test_the_current_accounts_replace_the_ones_in_the_backup(
        self, login_db: Any
    ) -> None:
        await auth_login.create_login(USERNAME, PASSWORD)
        before = await backup_service._current_login()
        assert before and before["identity"][0][1] == USERNAME

        # What a restore leaves behind: the accounts of whoever made the backup.
        await login_db.query("DELETE user")
        await auth_login.set_login("Riley", OTHER_PASSWORD)
        assert await backup_service._keep_login(before) is True

        users.forget_cached_user()
        assert await auth_login.authenticate_user(USERNAME, PASSWORD)
        assert await auth_login.authenticate_user("Riley", OTHER_PASSWORD) is None

    @pytest.mark.asyncio
    async def test_the_restored_data_goes_to_an_existing_user(
        self, login_db: Any
    ) -> None:
        admin = await auth_login.create_login(USERNAME, PASSWORD)
        before = await backup_service._current_login()

        # The backup's notebook belongs to a user this installation lacks,
        # and is shared with one.
        await login_db.query("DELETE user")
        await login_db.query(
            "CREATE notebook:restored SET name = 'Theirs', description = '', "
            "owner = user:stranger"
        )
        await login_db.query(
            "CREATE notebook_share SET notebook = notebook:restored, "
            "user = user:stranger, role = 'editor'"
        )
        await backup_service._keep_login(before)

        notebook = (await login_db.query("SELECT owner FROM notebook:restored"))[0]
        assert str(notebook["owner"]) == admin.id
        assert await login_db.query("SELECT * FROM notebook_share") == []

    @pytest.mark.asyncio
    async def test_a_backup_without_accounts_does_not_switch_them_off(
        self, login_db: Any
    ) -> None:
        await auth_login.create_login(USERNAME, PASSWORD)
        before = await backup_service._current_login()
        await login_db.query("DELETE user")

        assert await backup_service._keep_login(before) is False
        assert await auth_login.authenticate_user(USERNAME, PASSWORD)

    @pytest.mark.asyncio
    async def test_an_installation_without_accounts_takes_the_backups(
        self, login_db: Any
    ) -> None:
        assert await backup_service._current_login() is None
        await auth_login.set_login(USERNAME, PASSWORD)  # came with the backup

        assert await backup_service._keep_login(None) is False
        assert (await auth_login.get_login_config(fresh=True)).enabled


class TestEndpoints:
    @pytest.mark.asyncio
    async def test_without_a_login_the_app_is_open_and_setup_is_offered(
        self, login_db: Any
    ) -> None:
        async with _client(_app()) as client:
            status = (await client.get("/api/auth/status")).json()
            assert status["auth_enabled"] is False
            assert status["setup_available"] is True
            assert (await client.get("/api/protected")).status_code == 200

            account = (await client.get("/api/auth/account")).json()
            assert account["source"] == "none"
            assert account["can_change"] is False
            assert account["role"] == "admin"
            assert account["setup_code_path"] == auth_login.setup_code_path()
            # The path is shown; the code never is.
            assert _setup_code() not in str(account)

    @pytest.mark.asyncio
    async def test_setup_needs_the_code_and_then_protects_the_app(
        self, login_db: Any
    ) -> None:
        code = _setup_code()
        body = {"username": USERNAME, "password": PASSWORD}
        async with _client(_app()) as client:
            wrong = await client.post(
                "/api/auth/setup", json={**body, "setup_code": "guess"}
            )
            assert wrong.status_code == 401
            assert (await client.get("/api/protected")).status_code == 200

            weak = await client.post(
                "/api/auth/setup",
                json={"username": USERNAME, "password": "short", "setup_code": code},
            )
            assert weak.status_code == 400
            assert auth_login.read_setup_code() == code  # not used up

            created = await client.post(
                "/api/auth/setup", json={**body, "setup_code": code}
            )
            assert created.status_code == 200
            token = created.json()["token"]

            assert (await client.get("/api/protected")).status_code == 401
            ok = await client.get("/api/protected", headers=_bearer(token))
            assert ok.status_code == 200

            status = (await client.get("/api/auth/status")).json()
            assert status == {
                "auth_enabled": True,
                "username_required": True,
                "setup_available": False,
                "sso_available": False,
                "sso_name": None,
                "message": "Authentication is required",
            }

            again = await client.post(
                "/api/auth/setup", json={**body, "setup_code": code}
            )
            assert again.status_code == 409

    @pytest.mark.asyncio
    async def test_guessing_the_setup_code_locks_the_client_out(
        self, login_db: Any
    ) -> None:
        _setup_code()
        body = {"username": USERNAME, "password": PASSWORD, "setup_code": "guess"}
        async with _client(_app()) as client:
            codes = [
                (await client.post("/api/auth/setup", json=body)).status_code
                for _ in range(6)
            ]
        assert codes[:4] == [401] * 4
        assert codes[-1] == 429
        assert not (await auth_login.get_login_config(fresh=True)).enabled

    @pytest.mark.asyncio
    async def test_sign_in_sign_out_and_no_password_bearer(
        self, login_db: Any, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("OPEN_NOTEBOOK_ALLOW_PASSWORD_BEARER", "true")
        await auth_login.create_login(USERNAME, PASSWORD)
        async with _client(_app()) as client:
            for body in (
                {"username": USERNAME, "password": OTHER_PASSWORD},
                {"username": "nobody", "password": PASSWORD},
                {"password": PASSWORD},
            ):
                refused = await client.post("/api/auth/login", json=body)
                assert refused.status_code == 401
                assert refused.json()["detail"] == "Invalid username or password"

            # The server has no password to compare a bearer value with.
            bare = await client.get("/api/protected", headers=_bearer(PASSWORD))
            assert bare.status_code == 401

            login = await client.post(
                "/api/auth/login", json={"username": "MORGAN", "password": PASSWORD}
            )
            assert login.status_code == 200
            token = login.json()["token"]
            assert (
                await client.get("/api/protected", headers=_bearer(token))
            ).status_code == 200

            out = await client.post("/api/auth/logout", headers=_bearer(token))
            assert out.json() == {"revoked": True}
            assert (
                await client.get("/api/protected", headers=_bearer(token))
            ).status_code == 401

    @pytest.mark.asyncio
    async def test_sign_ins_are_audited_without_secrets(
        self, login_db: Any, _isolated_accounts: list
    ) -> None:
        await auth_login.create_login(USERNAME, PASSWORD)
        async with _client(_app()) as client:
            await client.post(
                "/api/auth/login", json={"username": USERNAME, "password": "wrong one!"}
            )
            await client.post(
                "/api/auth/login", json={"username": USERNAME, "password": PASSWORD}
            )
        kinds = [(e["event"], e["outcome"]) for e in _isolated_accounts]
        assert ("auth.sign_in_failed", "failure") in kinds
        assert ("auth.sign_in", "success") in kinds
        assert PASSWORD not in str(_isolated_accounts)
        assert "wrong one!" not in str(_isolated_accounts)

    @pytest.mark.asyncio
    async def test_account_shows_the_user_and_never_the_hash(
        self, login_db: Any
    ) -> None:
        admin = await auth_login.create_login(USERNAME, PASSWORD)
        async with _client(_app()) as client:
            assert (await client.get("/api/auth/account")).status_code == 401
            login = await client.post(
                "/api/auth/login", json={"username": USERNAME, "password": PASSWORD}
            )
            account = await client.get(
                "/api/auth/account", headers=_bearer(login.json()["token"])
            )
        assert account.json() == {
            "source": "database",
            "username": USERNAME,
            "can_change": True,
            "setup_available": False,
            "setup_code_path": None,
            "password_min_length": auth_login.MIN_PASSWORD_LENGTH,
            "user_id": admin.id,
            "display_name": USERNAME,
            "email": None,
            "role": "admin",
            "has_password": True,
            "totp_enabled": False,
        }
        assert "scrypt" not in account.text

    @pytest.mark.asyncio
    async def test_changing_the_password_signs_other_sessions_out(
        self, login_db: Any
    ) -> None:
        await auth_login.create_login(USERNAME, PASSWORD)
        credentials = {"username": USERNAME, "password": PASSWORD}
        async with _client(_app()) as client:
            here = (await client.post("/api/auth/login", json=credentials)).json()
            elsewhere = (await client.post("/api/auth/login", json=credentials)).json()

            unauthenticated = await client.put(
                "/api/auth/account",
                json={"current_password": PASSWORD, "new_password": OTHER_PASSWORD},
            )
            assert unauthenticated.status_code == 401

            wrong = await client.put(
                "/api/auth/account",
                headers=_bearer(here["token"]),
                json={
                    "current_password": OTHER_PASSWORD,
                    "new_password": OTHER_PASSWORD,
                },
            )
            assert wrong.status_code == 401

            changed = await client.put(
                "/api/auth/account",
                headers=_bearer(here["token"]),
                json={
                    "current_password": PASSWORD,
                    "new_username": "Riley",
                    "new_password": OTHER_PASSWORD,
                },
            )
            assert changed.status_code == 200
            fresh = changed.json()["token"]

            for old in (here["token"], elsewhere["token"]):
                assert (
                    await client.get("/api/protected", headers=_bearer(old))
                ).status_code == 401
            assert (
                await client.get("/api/protected", headers=_bearer(fresh))
            ).status_code == 200

            assert (
                await client.post("/api/auth/login", json=credentials)
            ).status_code == 401
            assert (
                await client.post(
                    "/api/auth/login",
                    json={"username": "riley", "password": OTHER_PASSWORD},
                )
            ).status_code == 200

    @pytest.mark.asyncio
    async def test_sessions_are_listed_and_ended_per_account(
        self, login_db: Any
    ) -> None:
        await auth_login.create_login(USERNAME, PASSWORD)
        await users.create_user("riley", "viewer", password=OTHER_PASSWORD)
        async with _client(_app()) as client:
            mine = (
                await client.post(
                    "/api/auth/login", json={"username": USERNAME, "password": PASSWORD}
                )
            ).json()["token"]
            other_mine = (
                await client.post(
                    "/api/auth/login", json={"username": USERNAME, "password": PASSWORD}
                )
            ).json()["token"]
            theirs = (
                await client.post(
                    "/api/auth/login",
                    json={"username": "riley", "password": OTHER_PASSWORD},
                )
            ).json()["token"]

            listed = (
                await client.get("/api/auth/sessions", headers=_bearer(mine))
            ).json()["sessions"]
            assert len(listed) == 2
            assert sum(1 for s in listed if s["current"]) == 1
            other_id = next(s["id"] for s in listed if not s["current"])

            ended = await client.post(
                f"/api/auth/sessions/{other_id}/revoke", headers=_bearer(mine)
            )
            assert ended.status_code == 200
            assert (
                await client.get("/api/protected", headers=_bearer(other_mine))
            ).status_code == 401

            # Another account's session cannot be ended from here.
            their_id = (
                await client.get("/api/auth/sessions", headers=_bearer(theirs))
            ).json()["sessions"][0]["id"]
            refused = await client.post(
                f"/api/auth/sessions/{their_id}/revoke", headers=_bearer(mine)
            )
            assert refused.status_code == 404

            everywhere = await client.post(
                "/api/auth/sessions/revoke-all", headers=_bearer(mine)
            )
            assert everywhere.json() == {"revoked": 1}
            assert (
                await client.get("/api/protected", headers=_bearer(mine))
            ).status_code == 401
            assert (
                await client.get("/api/protected", headers=_bearer(theirs))
            ).status_code == 200

    @pytest.mark.asyncio
    async def test_a_configured_password_cannot_be_managed_in_the_app(
        self, login_db: Any, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("OPEN_NOTEBOOK_PASSWORD", "from the settings file")
        code = _setup_code()
        async with _client(_app()) as client:
            setup = await client.post(
                "/api/auth/setup",
                json={"username": USERNAME, "password": PASSWORD, "setup_code": code},
            )
            assert setup.status_code == 409

            login = await client.post(
                "/api/auth/login", json={"password": "from the settings file"}
            )
            headers = _bearer(login.json()["token"])
            account = (await client.get("/api/auth/account", headers=headers)).json()
            assert account["source"] == "environment"
            assert account["can_change"] is False
            assert account["role"] == "admin"

            change = await client.put(
                "/api/auth/account",
                headers=headers,
                json={
                    "current_password": "from the settings file",
                    "new_password": OTHER_PASSWORD,
                },
            )
            assert change.status_code == 409
        assert await login_db.query("SELECT * FROM user") == []

    @pytest.mark.asyncio
    async def test_a_database_outage_never_opens_the_app(
        self, login_db: Any, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        async def unreachable() -> None:
            raise RuntimeError("connection refused")

        monkeypatch.setattr(auth_login, "load_stored_login", unreachable)
        auth_login.invalidate_login_cache()
        async with _client(_app()) as client:
            response = await client.get("/api/protected")
        assert response.status_code == 503
        assert response.json() == {"detail": "Login configuration unavailable"}


assert auth_router.router is not None
