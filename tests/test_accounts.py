"""User accounts, access keys and the permission helper (ADR-028, ADR-029).

Through the HTTP API with real accounts on an embedded database
(tests/accounts_db.py). The cast: ``admin``; ``ed`` (editor) owns notebook
``alpha``, shared with ``vi`` (viewer); ``out`` (viewer) has no share.
"""

from datetime import datetime, timedelta, timezone
from typing import Any, AsyncIterator, Dict

import pytest
import pytest_asyncio
from httpx import AsyncClient

from api import access_keys, auth_login, users
from api.permissions import (
    NB_EDITOR,
    NB_OWNER,
    NB_VIEWER,
    accessible_notebook_ids,
    notebook_role,
    require_notebook_role,
    scope_notebook_ids,
)
from api.principal import (
    KIND_ACCESS_KEY,
    KIND_USER,
    OPEN_PRINCIPAL,
    Principal,
)
from api.routers import access_keys as access_keys_router
from api.routers import notebooks
from api.routers import users as users_router
from open_notebook.exceptions import (
    InvalidInputError,
    NotFoundError,
    PermissionDeniedError,
)
from tests.accounts_db import (
    OTHER_PASSWORD,
    PASSWORD,
    accounts_app,
    accounts_db,
    bearer,
    client_for,
    sign_in,
)

__all__ = ["accounts_db"]

ROUTERS = [users_router.router, access_keys_router.router, notebooks.router]


@pytest_asyncio.fixture
async def world(accounts_db: Any) -> AsyncIterator[Dict[str, Any]]:
    admin = await auth_login.create_login("admin", PASSWORD)
    ed, _ = await users.create_user("ed", "editor", password=PASSWORD)
    vi, _ = await users.create_user("vi", "viewer", password=PASSWORD)
    out, _ = await users.create_user("out", "viewer", password=PASSWORD)
    await accounts_db.query(
        "CREATE notebook:alpha SET name = 'Alpha', description = '', owner = $ed;"
        "CREATE notebook:beta SET name = 'Beta', description = '', owner = $admin;"
        "CREATE notebook:orphan SET name = 'Old', description = '';"
        "CREATE notebook_share SET notebook = notebook:alpha, user = $vi, "
        "role = 'viewer';",
        {
            "ed": users._user_record(ed.id),
            "vi": users._user_record(vi.id),
            "admin": users._user_record(admin.id),
        },
    )
    yield {"admin": admin, "ed": ed, "vi": vi, "out": out, "db": accounts_db}


def _user(user: users.User) -> Principal:
    return Principal(
        kind=KIND_USER, role=user.role, user_id=user.id, username=user.username
    )


def _key(user: users.User, scopes: tuple, notebooks: Any = None) -> Principal:
    return Principal(
        kind=KIND_ACCESS_KEY,
        role=user.role,
        user_id=user.id,
        username=user.username,
        key_id="k",
        scopes=frozenset(scopes),
        notebook_ids=frozenset(notebooks) if notebooks is not None else None,
    )


def _client() -> AsyncClient:
    return client_for(accounts_app(ROUTERS))


# --- the helper ---------------------------------------------------------------------


class TestPermissionHelper:
    @pytest.mark.asyncio
    async def test_roles_on_a_notebook(self, world: Dict[str, Any]) -> None:
        assert await notebook_role(_user(world["ed"]), "alpha") == NB_OWNER
        assert await notebook_role(_user(world["vi"]), "notebook:alpha") == NB_VIEWER
        assert await notebook_role(_user(world["out"]), "alpha") is None
        assert await notebook_role(_user(world["admin"]), "alpha") == NB_OWNER
        # Without an owner a notebook belongs to the instance: admins only.
        assert await notebook_role(_user(world["ed"]), "orphan") is None
        assert await notebook_role(_user(world["admin"]), "orphan") == NB_OWNER
        # Without a login everyone is the admin.
        assert await notebook_role(OPEN_PRINCIPAL, "orphan") == NB_OWNER

    @pytest.mark.asyncio
    async def test_404_when_hidden_403_when_read_only(
        self, world: Dict[str, Any]
    ) -> None:
        with pytest.raises(NotFoundError):
            await require_notebook_role(_user(world["out"]), "alpha", NB_VIEWER)
        with pytest.raises(PermissionDeniedError):
            await require_notebook_role(_user(world["vi"]), "alpha", NB_EDITOR)
        assert await require_notebook_role(_user(world["vi"]), "alpha") == NB_VIEWER
        with pytest.raises(NotFoundError):
            await require_notebook_role(_user(world["ed"]), "source:alpha")

    @pytest.mark.asyncio
    async def test_an_edit_share_is_not_ownership(self, world: Dict[str, Any]) -> None:
        await world["db"].query(
            "UPDATE notebook_share SET role = 'editor' WHERE notebook = notebook:alpha"
        )
        assert await notebook_role(_user(world["vi"]), "alpha") == NB_EDITOR
        with pytest.raises(PermissionDeniedError, match="owner"):
            await require_notebook_role(_user(world["vi"]), "alpha", NB_OWNER)

    @pytest.mark.asyncio
    async def test_a_read_key_is_a_viewer_and_a_limited_key_sees_its_notebooks(
        self, world: Dict[str, Any]
    ) -> None:
        admin = world["admin"]
        reader = _key(admin, ("read",))
        assert await notebook_role(reader, "alpha") == NB_VIEWER
        writer = _key(admin, ("read", "write"), notebooks={"notebook:beta"})
        assert await notebook_role(writer, "beta") == NB_OWNER
        assert await notebook_role(writer, "alpha") is None
        assert await accessible_notebook_ids(writer) == {"notebook:beta"}

    @pytest.mark.asyncio
    async def test_listing_and_scoping(self, world: Dict[str, Any]) -> None:
        assert await accessible_notebook_ids(_user(world["admin"])) is None
        assert await accessible_notebook_ids(_user(world["ed"])) == {"notebook:alpha"}
        assert await accessible_notebook_ids(_user(world["vi"])) == {"notebook:alpha"}
        assert await accessible_notebook_ids(_user(world["out"])) == set()
        assert await scope_notebook_ids(_user(world["out"]), None) == []
        with pytest.raises(NotFoundError):
            await scope_notebook_ids(_user(world["out"]), ["alpha"])
        assert await scope_notebook_ids(_user(world["vi"]), ["alpha"]) == [
            "notebook:alpha"
        ]


# --- user management --------------------------------------------------------------


class TestUsers:
    @pytest.mark.asyncio
    async def test_admin_creates_a_user_who_sets_a_password_and_signs_in(
        self, world: Dict[str, Any], _isolated_accounts: list
    ) -> None:
        async with _client() as client:
            admin = await sign_in(client, "admin")
            created = await client.post(
                "/api/users",
                headers=admin,
                json={"username": "newbie", "role": "editor", "display_name": "New"},
            )
            assert created.status_code == 200, created.text
            body = created.json()
            code = body["setup_code"]
            assert code and body["setup_url_path"] == "/setup-account"
            assert body["user"]["setup_pending"] and not body["user"]["has_password"]
            # The code is stored hashed only.
            rows = await world["db"].query(
                "SELECT * FROM user WHERE username = 'newbie'"
            )
            assert code not in str(rows)

            wrong = await client.post(
                "/api/auth/setup-account",
                json={
                    "username": "newbie",
                    "setup_code": "guess",
                    "password": PASSWORD,
                },
            )
            assert wrong.status_code == 401
            done = await client.post(
                "/api/auth/setup-account",
                json={"username": "newbie", "setup_code": code, "password": PASSWORD},
            )
            assert done.status_code == 200
            assert done.json()["token"]
            again = await client.post(
                "/api/auth/setup-account",
                json={"username": "newbie", "setup_code": code, "password": PASSWORD},
            )
            assert again.status_code == 401  # used up
            await sign_in(client, "newbie")
        assert any(e["event"] == "user.created" for e in _isolated_accounts)
        assert code not in str(_isolated_accounts)

    @pytest.mark.asyncio
    async def test_only_admins_manage_users(self, world: Dict[str, Any]) -> None:
        async with _client() as client:
            ed = await sign_in(client, "ed")
            assert (await client.get("/api/users", headers=ed)).status_code == 403
            refused = await client.post(
                "/api/users", headers=ed, json={"username": "x", "role": "viewer"}
            )
            assert refused.status_code == 403
            # The share picker's directory is open to every signed-in user.
            directory = await client.get("/api/users/directory", headers=ed)
            assert directory.status_code == 200
            assert "password" not in directory.text
            assert {u["username"] for u in directory.json()["users"]} >= {"ed", "vi"}

    @pytest.mark.asyncio
    async def test_making_an_admin_asks_for_the_password(
        self, world: Dict[str, Any]
    ) -> None:
        async with _client() as client:
            admin = await sign_in(client, "admin")
            without = await client.patch(
                f"/api/users/{world['ed'].id}", headers=admin, json={"role": "admin"}
            )
            assert without.status_code == 400
            wrong = await client.patch(
                f"/api/users/{world['ed'].id}",
                headers=admin,
                json={"role": "admin", "current_password": OTHER_PASSWORD},
            )
            assert wrong.status_code == 400
            ok = await client.patch(
                f"/api/users/{world['ed'].id}",
                headers=admin,
                json={"role": "admin", "current_password": PASSWORD},
            )
            assert ok.status_code == 200 and ok.json()["role"] == "admin"

    @pytest.mark.asyncio
    async def test_disabling_signs_the_user_out(self, world: Dict[str, Any]) -> None:
        async with _client() as client:
            admin = await sign_in(client, "admin")
            vi = await sign_in(client, "vi")
            assert (await client.get("/api/protected", headers=vi)).status_code == 200
            off = await client.patch(
                f"/api/users/{world['vi'].id}", headers=admin, json={"disabled": True}
            )
            assert off.status_code == 200
            assert (await client.get("/api/protected", headers=vi)).status_code == 401
            refused = await client.post(
                "/api/auth/login", json={"username": "vi", "password": PASSWORD}
            )
            assert refused.status_code == 401
            # Nor can an admin lock themselves out.
            self_off = await client.patch(
                f"/api/users/{world['admin'].id}",
                headers=admin,
                json={"disabled": True},
            )
            assert self_off.status_code == 400

    @pytest.mark.asyncio
    async def test_admin_signs_a_user_out_and_resets_the_password(
        self, world: Dict[str, Any]
    ) -> None:
        async with _client() as client:
            admin = await sign_in(client, "admin")
            ed = await sign_in(client, "ed")
            out = await client.post(
                f"/api/users/{world['ed'].id}/sign-out", headers=admin
            )
            assert out.json() == {"revoked": 1}
            assert (await client.get("/api/protected", headers=ed)).status_code == 401

            reset = await client.post(
                f"/api/users/{world['ed'].id}/setup-code",
                headers=admin,
                json={"current_password": PASSWORD},
            )
            assert reset.status_code == 200
            code = reset.json()["setup_code"]
            # The old password stops working at once.
            old = await client.post(
                "/api/auth/login", json={"username": "ed", "password": PASSWORD}
            )
            assert old.status_code == 401
            chosen = await client.post(
                "/api/auth/setup-account",
                json={"username": "ed", "setup_code": code, "password": OTHER_PASSWORD},
            )
            assert chosen.status_code == 200
            await sign_in(client, "ed", OTHER_PASSWORD)

    @pytest.mark.asyncio
    async def test_deleting_a_user_hands_their_notebooks_over(
        self, world: Dict[str, Any]
    ) -> None:
        async with _client() as client:
            admin = await sign_in(client, "admin")
            gone = await client.post(
                f"/api/users/{world['ed'].id}/delete",
                headers=admin,
                json={"reassign_to": world["admin"].id, "current_password": PASSWORD},
            )
            assert gone.status_code == 200, gone.text
        rows = await world["db"].query("SELECT owner FROM notebook:alpha")
        assert str(rows[0]["owner"]) == world["admin"].id
        assert await users.get_user(world["ed"].id) is None


# --- access keys --------------------------------------------------------------------


class TestAccessKeys:
    @pytest.mark.asyncio
    async def test_a_key_is_shown_once_stored_hashed_and_works_as_a_bearer(
        self, world: Dict[str, Any], _isolated_accounts: list
    ) -> None:
        async with _client() as client:
            ed = await sign_in(client, "ed")
            refused = await client.post(
                "/api/access-keys",
                headers=ed,
                json={"name": "agent", "scopes": ["read"]},
            )
            assert refused.status_code == 400  # the password is asked again
            created = await client.post(
                "/api/access-keys",
                headers=ed,
                json={
                    "name": "agent",
                    "scopes": ["read", "write"],
                    "current_password": PASSWORD,
                },
            )
            assert created.status_code == 200, created.text
            token = created.json()["token"]
            assert token.startswith("onk_") and len(token) > 40
            assert created.json()["key"]["hint"] == token[-4:]

            listed = (await client.get("/api/access-keys", headers=ed)).json()
            assert token not in str(listed)
            rows = await world["db"].query("SELECT * FROM access_key")
            assert token not in str(rows)

            # The MCP server sends the configured value as a bearer token.
            notebooks_seen = await client.get("/api/notebooks", headers=bearer(token))
            assert notebooks_seen.status_code == 200
            assert [n["name"] for n in notebooks_seen.json()] == ["Alpha"]

            key_id = created.json()["key"]["id"]
            gone = await client.delete(f"/api/access-keys/{key_id}", headers=ed)
            assert gone.status_code == 200
            access_keys.forget_cached_keys()
            after = await client.get("/api/notebooks", headers=bearer(token))
            assert after.status_code == 401
        events = [e["event"] for e in _isolated_accounts]
        assert "access_key.created" in events
        assert "access_key.used" in events
        assert "access_key.revoked" in events
        assert token not in str(_isolated_accounts)

    @pytest.mark.asyncio
    async def test_a_key_cannot_exceed_its_account(self, world: Dict[str, Any]) -> None:
        with pytest.raises(InvalidInputError):
            await access_keys.create_access_key(
                world["vi"].id, "viewer", "too much", ["read", "write"]
            )
        with pytest.raises(InvalidInputError):
            await access_keys.create_access_key(
                world["ed"].id, "editor", "too much", ["admin"]
            )
        _, token = await access_keys.create_access_key(
            world["ed"].id, "editor", "ok", ["read", "write"]
        )
        # The account is demoted later: the key follows the account down.
        await users.update_user(world["ed"].id, role="viewer")
        users.forget_cached_user()
        principal, _ = await access_keys.authenticate_access_key(token, False)
        assert principal is not None
        assert not principal.can_write

    @pytest.mark.asyncio
    async def test_a_read_key_cannot_write_and_no_key_manages_accounts(
        self, world: Dict[str, Any]
    ) -> None:
        _, reader = await access_keys.create_access_key(
            world["admin"].id, "admin", "reader", ["read"]
        )
        _, full = await access_keys.create_access_key(
            world["admin"].id, "admin", "full", ["read", "write", "admin"]
        )
        async with _client() as client:
            write = await client.post(
                "/api/notebooks",
                headers=bearer(reader),
                json={"name": "New", "description": ""},
            )
            assert write.status_code == 403
            for path in (
                "/api/users",
                "/api/access-keys",
                "/api/auth/account",
                "/api/auth/passkeys",
                "/api/credentials",
                "/api/backup",
                "/api/notebooks/alpha/shares",
            ):
                response = await client.get(path, headers=bearer(full))
                assert response.status_code == 403, path
            created = await client.post(
                "/api/access-keys",
                headers=bearer(full),
                json={"name": "more", "current_password": PASSWORD},
            )
            assert created.status_code == 403

    @pytest.mark.asyncio
    async def test_a_key_limited_to_a_notebook_sees_only_it(
        self, world: Dict[str, Any]
    ) -> None:
        async with _client() as client:
            admin = await sign_in(client, "admin")
            created = await client.post(
                "/api/access-keys",
                headers=admin,
                json={
                    "name": "beta only",
                    "scopes": ["read"],
                    "notebook_ids": ["beta"],
                    "current_password": PASSWORD,
                },
            )
            token = created.json()["token"]
            listed = await client.get("/api/notebooks", headers=bearer(token))
            assert [n["name"] for n in listed.json()] == ["Beta"]
            hidden = await client.get(
                "/api/notebooks/notebook:alpha", headers=bearer(token)
            )
            assert hidden.status_code == 404

            # A user cannot limit a key to a notebook they cannot read.
            vi = await sign_in(client, "vi")
            refused = await client.post(
                "/api/access-keys",
                headers=vi,
                json={
                    "name": "x",
                    "notebook_ids": ["beta"],
                    "current_password": PASSWORD,
                },
            )
            assert refused.status_code == 404, refused.text

    @pytest.mark.asyncio
    async def test_expired_and_disabled_keys_stop_working(
        self, world: Dict[str, Any]
    ) -> None:
        old, expired = await access_keys.create_access_key(
            world["ed"].id,
            "editor",
            "old",
            ["read"],
            expires_at=datetime.now(timezone.utc) + timedelta(days=1),
        )
        await world["db"].query(
            "UPDATE type::thing('access_key', $id) SET expires_at = time::now() - 1m",
            {"id": old.id},
        )
        _, live = await access_keys.create_access_key(
            world["vi"].id, "viewer", "live", ["read"]
        )
        async with _client() as client:
            assert (
                await client.get("/api/notebooks", headers=bearer(expired))
            ).status_code == 401
            assert (
                await client.get("/api/notebooks", headers=bearer(live))
            ).status_code == 200
            await users.update_user(world["vi"].id, disabled=True)
            users.forget_cached_user()
            access_keys.forget_cached_keys()
            assert (
                await client.get("/api/notebooks", headers=bearer(live))
            ).status_code == 401
            assert (
                await client.get("/api/notebooks", headers=bearer("onk_" + "x" * 43))
            ).status_code == 401

    @pytest.mark.asyncio
    async def test_users_see_their_own_keys_and_admins_all(
        self, world: Dict[str, Any]
    ) -> None:
        await access_keys.create_access_key(world["ed"].id, "editor", "ed's", ["read"])
        mine, _ = await access_keys.create_access_key(
            world["vi"].id, "viewer", "vi's", ["read"]
        )
        async with _client() as client:
            ed = await sign_in(client, "ed")
            own = (await client.get("/api/access-keys", headers=ed)).json()["keys"]
            assert [k["name"] for k in own] == ["ed's"]
            everyone = await client.get("/api/access-keys?everyone=true", headers=ed)
            assert [k["name"] for k in everyone.json()["keys"]] == ["ed's"]
            stranger = await client.delete(f"/api/access-keys/{mine.id}", headers=ed)
            assert stranger.status_code == 404

            admin = await sign_in(client, "admin")
            all_keys = await client.get("/api/access-keys?everyone=true", headers=admin)
            assert {k["name"] for k in all_keys.json()["keys"]} == {"ed's", "vi's"}

    @pytest.mark.asyncio
    async def test_the_environment_login_can_have_keys(
        self, accounts_db: Any, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """An MCP client of an instance with OPEN_NOTEBOOK_PASSWORD (ADR-028)."""
        monkeypatch.setenv("OPEN_NOTEBOOK_PASSWORD", "configured test password")
        auth_login.invalidate_login_cache()
        async with _client() as client:
            login = await client.post(
                "/api/auth/login", json={"password": "configured test password"}
            )
            session = bearer(login.json()["token"])
            created = await client.post(
                "/api/access-keys",
                headers=session,
                json={
                    "name": "mcp",
                    "scopes": ["read", "write"],
                    "current_password": "configured test password",
                },
            )
            assert created.status_code == 200, created.text
            token = created.json()["token"]
            made = await client.post(
                "/api/notebooks",
                headers=bearer(token),
                json={"name": "From an agent", "description": ""},
            )
            assert made.status_code == 200, made.text
