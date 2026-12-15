"""Who may change the instance (ADR-028, ADR-029, ADR-030).

Settings, models, credentials, transformation writes, background jobs, all usage,
the privacy switch and backups are for admins; feeds, briefings and discovery
runs follow the notebook they belong to. Runs against an embedded SurrealDB
with every migration (tests/accounts_db.py) behind the real auth middleware.
"""

from typing import Any, AsyncIterator, Dict
from unittest.mock import AsyncMock, patch

import pytest
import pytest_asyncio
from httpx import AsyncClient

from api import access_keys, auth_login, users
from api.routers import (
    backup,
    commands,
    credentials,
    discovery,
    living,
    models,
    privacy,
    settings,
    transformations,
    usage,
)
from tests.accounts_db import (
    PASSWORD,
    accounts_app,
    accounts_db,
    bearer,
    client_for,
    sign_in,
)

__all__ = ["accounts_db"]

FAKE_KEY = "sk-test-not-a-real-key-0000"


@pytest_asyncio.fixture
async def world(accounts_db: Any) -> AsyncIterator[Dict[str, Any]]:
    """An admin, an editor who owns a notebook shared with a viewer, and an
    editor with a notebook of their own."""
    admin = await auth_login.create_login("admin", PASSWORD)
    editor, _ = await users.create_user("ed", "editor", password=PASSWORD)
    viewer, _ = await users.create_user("vi", "viewer", password=PASSWORD)
    other, _ = await users.create_user("other", "editor", password=PASSWORD)
    await accounts_db.query(
        "CREATE notebook:mine SET name = 'Mine', description = '', owner = $ed;"
        "CREATE notebook:theirs SET name = 'Theirs', description = '', owner = $other;"
        "CREATE notebook_share SET notebook = notebook:mine, user = $vi, role = 'viewer';"
        "CREATE watcher:feed SET notebook = notebook:mine, kind = 'rss', "
        "name = 'Feed', config = {url: 'https://feeds.example.com/a.xml'};"
        "CREATE discovery_run:run SET notebook = notebook:mine, question = 'q', "
        "providers = ['wikipedia'];",
        {
            "ed": users._user_record(editor.id),
            "vi": users._user_record(viewer.id),
            "other": users._user_record(other.id),
        },
    )
    yield {"db": accounts_db, "admin": admin, "editor": editor, "viewer": viewer}


@pytest_asyncio.fixture
async def client(world: Dict[str, Any]) -> AsyncIterator[AsyncClient]:
    app = accounts_app(
        routers=[
            settings.router,
            models.router,
            credentials.router,
            transformations.router,
            commands.router,
            usage.router,
            privacy.router,
            backup.router,
            living.router,
            discovery.router,
        ]
    )
    async with client_for(app) as http:
        yield http


async def _as(client: AsyncClient, name: str) -> dict:
    return await sign_in(client, name)


async def _key(world: Dict[str, Any], scopes: list) -> dict:
    _, token = await access_keys.create_access_key(
        world["admin"].id, "admin", "agent", scopes
    )
    return bearer(token)


# --- instance-wide configuration ----------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("who", ["ed", "vi"])
@pytest.mark.parametrize(
    "method,path,body",
    [
        ("put", "/api/settings", {"auto_delete_files": "no"}),
        (
            "post",
            "/api/models",
            {"name": "m", "provider": "openai", "type": "language"},
        ),
        ("delete", "/api/models/model:x", None),
        ("put", "/api/models/defaults", {"default_chat_model": "model:x"}),
        ("post", "/api/models/sync", None),
        ("post", "/api/models/auto-assign", None),
        ("get", "/api/credentials", None),
        ("get", "/api/credentials/status", None),
        ("post", "/api/credentials", {"name": "k", "provider": "openai"}),
        # Transformations are owned library items now (ADR-044): editors make
        # their own; tests/test_shared_library_items.py covers who changes what.
        (
            "put",
            "/api/transformations/default-prompt",
            {"transformation_instructions": "x"},
        ),
        ("get", "/api/commands/jobs", None),
        ("delete", "/api/commands/jobs/command:x", None),
        ("put", "/api/privacy/settings", {"local_only_mode": True}),
        ("get", "/api/privacy/ledger", None),
        ("get", "/api/privacy/summary", None),
        ("get", "/api/backup", None),
        ("post", "/api/backup", None),
        ("delete", "/api/backup/x.tar.gz", None),
        ("put", "/api/discovery/settings", {"searxng_url": None}),
    ],
)
async def test_only_an_admin_changes_the_instance(
    client: AsyncClient, who: str, method: str, path: str, body: Any
) -> None:
    headers = await _as(client, who)
    kwargs: Dict[str, Any] = {"headers": headers}
    if body is not None:
        kwargs["json"] = body
    response = await client.request(method.upper(), path, **kwargs)
    assert response.status_code == 403, (path, response.text)


@pytest.mark.asyncio
async def test_restore_is_refused_to_an_editor_before_anything_is_read(
    client: AsyncClient,
) -> None:
    with patch.object(backup, "restore_backup", new=AsyncMock()) as restore:
        response = await client.post(
            "/api/restore",
            headers=await _as(client, "ed"),
            data={"backup_name": "x.tar.gz", "current_password": PASSWORD},
        )
    assert response.status_code == 403
    restore.assert_not_awaited()


@pytest.mark.asyncio
async def test_everyone_signed_in_reads_what_holds_no_secret(
    client: AsyncClient,
) -> None:
    headers = await _as(client, "vi")
    for path in ("/api/settings", "/api/models", "/api/transformations"):
        response = await client.get(path, headers=headers)
        assert response.status_code == 200, (path, response.text)
    status = await client.get("/api/privacy/status", headers=headers)
    assert status.status_code == 200


@pytest.mark.asyncio
async def test_a_viewer_cannot_run_a_model_on_text(client: AsyncClient) -> None:
    response = await client.post(
        "/api/transformations/execute",
        headers=await _as(client, "vi"),
        json={"transformation_id": "transformation:x", "input_text": "hello"},
    )
    assert response.status_code == 403


@pytest.mark.asyncio
async def test_the_admin_changes_settings_and_the_audit_names_only_fields(
    client: AsyncClient, _isolated_accounts: list
) -> None:
    response = await client.put(
        "/api/settings",
        headers=await _as(client, "admin"),
        json={"docling_vision_model": "secret-looking-model-name"},
    )
    assert response.status_code == 200, response.text
    events = [e for e in _isolated_accounts if e["event"] == "settings.changed"]
    assert len(events) == 1
    assert events[0]["detail"] == {"fields": ["docling_vision_model"]}
    assert "secret-looking-model-name" not in str(events)


@pytest.mark.asyncio
async def test_credential_changes_are_audited_without_the_key(
    client: AsyncClient, _isolated_accounts: list, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OPEN_NOTEBOOK_ENCRYPTION_KEY", "private-test-key")
    monkeypatch.delenv("OPEN_NOTEBOOK_ENCRYPTION_KEY_FILE", raising=False)
    headers = await _as(client, "admin")
    created = await client.post(
        "/api/credentials",
        headers=headers,
        json={"name": "Work", "provider": "openai", "api_key": FAKE_KEY},
    )
    assert created.status_code == 201, created.text
    credential_id = created.json()["id"]
    updated = await client.put(
        f"/api/credentials/{credential_id}",
        headers=headers,
        json={"name": "Work 2", "api_key": FAKE_KEY + "1"},
    )
    assert updated.status_code == 200, updated.text
    deleted = await client.delete(f"/api/credentials/{credential_id}", headers=headers)
    assert deleted.status_code == 200, deleted.text

    events = [e for e in _isolated_accounts if e["event"] == "credential.changed"]
    assert [e["detail"]["action"] for e in events] == ["created", "updated", "deleted"]
    assert all(e["detail"]["provider"] == "openai" for e in events)
    assert FAKE_KEY not in str(_isolated_accounts)


@pytest.mark.asyncio
async def test_the_privacy_switch_is_audited(
    client: AsyncClient, _isolated_accounts: list
) -> None:
    status = (
        await client.get("/api/privacy/status", headers=await _as(client, "admin"))
    ).json()
    with patch.object(
        privacy.privacy_settings,
        "update_privacy_settings",
        new=AsyncMock(return_value={**status, "local_only": True}),
    ):
        response = await client.put(
            "/api/privacy/settings",
            headers=await _as(client, "admin"),
            json={"local_only_mode": True},
        )
    assert response.status_code == 200, response.text
    events = [e for e in _isolated_accounts if e["event"] == "privacy.changed"]
    assert events and events[0]["detail"] == {"local_only_mode": True}


@pytest.mark.asyncio
async def test_backups_are_audited(
    client: AsyncClient, _isolated_accounts: list
) -> None:
    headers = await _as(client, "admin")
    with (
        patch.object(
            backup.CommandService,
            "submit_command_job",
            new=AsyncMock(return_value="command:b1"),
        ),
        patch.object(backup, "delete_backup") as delete,
        patch.object(backup, "list_backups", return_value=[]),
    ):
        assert (await client.get("/api/backup", headers=headers)).status_code == 200
        started = await client.post("/api/backup", headers=headers, json={})
        assert started.status_code == 200, started.text
        removed = await client.delete("/api/backup/old.tar.gz", headers=headers)
        assert removed.status_code == 200
    delete.assert_called_once_with("old.tar.gz")
    names = [e["event"] for e in _isolated_accounts]
    assert "backup.created" in names and "backup.deleted" in names


@pytest.mark.asyncio
async def test_a_job_result_is_for_admins_only(client: AsyncClient) -> None:
    status = {
        "job_id": "command:j1",
        "status": "completed",
        "result": {"text": "content from some notebook"},
    }
    with patch.object(
        commands.CommandService,
        "get_command_status",
        new=AsyncMock(return_value=status),
    ):
        mine = await client.get(
            "/api/commands/jobs/command:j1", headers=await _as(client, "ed")
        )
        admin = await client.get(
            "/api/commands/jobs/command:j1", headers=await _as(client, "admin")
        )
    assert mine.status_code == 200
    assert mine.json()["status"] == "completed" and mine.json()["result"] is None
    assert admin.json()["result"] == {"text": "content from some notebook"}


# --- access keys ------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("path", ["/api/credentials", "/api/backup"])
async def test_an_admin_key_never_reaches_credentials_or_backups(
    client: AsyncClient, world: Dict[str, Any], path: str
) -> None:
    headers = await _key(world, ["read", "write", "admin"])
    response = await client.get(path, headers=headers)
    assert response.status_code in (401, 403)


@pytest.mark.asyncio
async def test_an_admin_key_reads_settings_but_cannot_flip_privacy(
    client: AsyncClient, world: Dict[str, Any]
) -> None:
    headers = await _key(world, ["read", "write", "admin"])
    assert (await client.get("/api/settings", headers=headers)).status_code == 200
    flipped = await client.put(
        "/api/privacy/settings", headers=headers, json={"local_only_mode": True}
    )
    assert flipped.status_code == 403


@pytest.mark.asyncio
async def test_a_read_only_key_of_an_admin_cannot_change_settings(
    client: AsyncClient, world: Dict[str, Any]
) -> None:
    headers = await _key(world, ["read"])
    assert (await client.get("/api/settings", headers=headers)).status_code == 200
    changed = await client.put(
        "/api/settings", headers=headers, json={"auto_delete_files": "no"}
    )
    assert changed.status_code == 403


# --- feeds, briefings and discovery follow their notebook ----------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "who,expected", [("ed", 200), ("vi", 200), ("other", 404), ("admin", 200)]
)
async def test_reading_a_notebooks_feeds(
    client: AsyncClient, who: str, expected: int
) -> None:
    response = await client.get(
        "/api/notebooks/notebook:mine/watchers", headers=await _as(client, who)
    )
    assert response.status_code == expected, response.text
    if expected == 200:
        assert [w["name"] for w in response.json()] == ["Feed"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "who,expected", [("ed", 200), ("vi", 403), ("other", 404), ("admin", 200)]
)
async def test_pausing_a_feed_needs_editor(
    client: AsyncClient, who: str, expected: int
) -> None:
    response = await client.post(
        "/api/watchers/watcher:feed/pause", headers=await _as(client, who)
    )
    assert response.status_code == expected, response.text


@pytest.mark.asyncio
async def test_deleting_and_running_feeds(client: AsyncClient) -> None:
    viewer = await _as(client, "vi")
    assert (
        await client.delete("/api/watchers/watcher:feed", headers=viewer)
    ).status_code == 403
    assert (
        await client.post("/api/watchers/watcher:feed/run", headers=viewer)
    ).status_code == 403
    with patch.object(living, "_submit", new=AsyncMock(return_value="command:w")):
        ran = await client.post(
            "/api/watchers/watcher:feed/run", headers=await _as(client, "ed")
        )
    assert ran.status_code == 200
    gone = await client.delete(
        "/api/watchers/watcher:feed", headers=await _as(client, "ed")
    )
    assert gone.status_code == 200


@pytest.mark.asyncio
async def test_a_viewer_cannot_add_a_feed_and_only_admins_watch_folders(
    client: AsyncClient,
) -> None:
    body = {"kind": "rss", "name": "New", "url": "https://feeds.example.com/b.xml"}
    viewer = await client.post(
        "/api/notebooks/notebook:mine/watchers",
        headers=await _as(client, "vi"),
        json=body,
    )
    assert viewer.status_code == 403
    folder = await client.post(
        "/api/notebooks/notebook:mine/watchers",
        headers=await _as(client, "ed"),
        json={"kind": "folder", "name": "Files", "path": "/srv/watch"},
    )
    assert folder.status_code == 403
    assert "admin" in folder.json()["detail"]


@pytest.mark.asyncio
async def test_briefings_follow_the_notebook(client: AsyncClient) -> None:
    viewer = await _as(client, "vi")
    assert (
        await client.get("/api/notebooks/notebook:mine/briefing", headers=viewer)
    ).status_code == 200
    assert (
        await client.put(
            "/api/notebooks/notebook:mine/briefing",
            headers=viewer,
            json={"enabled": False},
        )
    ).status_code == 403
    assert (
        await client.post("/api/notebooks/notebook:mine/briefing/run", headers=viewer)
    ).status_code == 403
    assert (
        await client.get(
            "/api/notebooks/notebook:mine/briefing", headers=await _as(client, "other")
        )
    ).status_code == 404


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "who,read,delete", [("vi", 200, 403), ("other", 404, 404), ("ed", 200, 200)]
)
async def test_discovery_runs_follow_the_notebook(
    client: AsyncClient, who: str, read: int, delete: int
) -> None:
    headers = await _as(client, who)
    got = await client.get("/api/discovery/runs/discovery_run:run", headers=headers)
    assert got.status_code == read, got.text
    listed = await client.get("/api/notebooks/notebook:mine/discovery", headers=headers)
    assert listed.status_code == read
    removed = await client.delete(
        "/api/discovery/runs/discovery_run:run", headers=headers
    )
    assert removed.status_code == delete


@pytest.mark.asyncio
async def test_adding_discovered_results_needs_editor(client: AsyncClient) -> None:
    with patch.object(discovery.service, "add_candidates", new=AsyncMock()) as add:
        response = await client.post(
            "/api/discovery/runs/discovery_run:run/add",
            headers=await _as(client, "vi"),
            json={"urls": ["https://a.example/1"]},
        )
    assert response.status_code == 403
    add.assert_not_awaited()


@pytest.mark.asyncio
async def test_starting_discovery_in_someone_elses_notebook_is_not_found(
    client: AsyncClient,
) -> None:
    response = await client.post(
        "/api/notebooks/notebook:theirs/discovery",
        headers=await _as(client, "ed"),
        json={"question": "anything"},
    )
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_usage_shows_each_person_their_own_calls(
    client: AsyncClient, world: Dict[str, Any]
) -> None:
    """Admins see every model call; anyone else only those their requests made."""
    await world["db"].query(
        "CREATE usage_event SET kind = 'llm', feature = 'chat', provider = 'p', "
        "model = 'm', dest_host = 'h', dest_is_local = true, user_id = $ed;"
        "CREATE usage_event SET kind = 'llm', feature = 'chat', provider = 'p', "
        "model = 'm', dest_host = 'h', dest_is_local = true, user_id = $vi;"
        "CREATE usage_event SET kind = 'llm', feature = 'podcast', provider = 'p', "
        "model = 'm', dest_host = 'h', dest_is_local = true;",
        {"ed": world["editor"].id, "vi": world["viewer"].id},
    )
    totals = {}
    for who in ("ed", "vi", "admin"):
        headers = await _as(client, who)
        events = await client.get("/api/usage/events", headers=headers)
        assert events.status_code == 200, events.text
        summary = await client.get("/api/usage/summary", headers=headers)
        assert summary.status_code == 200, summary.text
        totals[who] = (events.json()["total"], summary.json()["totals"]["calls"])
    assert totals == {"ed": (1, 1), "vi": (1, 1), "admin": (3, 3)}


def test_a_model_call_is_recorded_with_the_account_that_made_it() -> None:
    from api.principal import KIND_USER, Principal, use_principal
    from open_notebook.observability import recorder

    rows: list = []
    recorder.set_sink(rows.append)
    try:
        with use_principal(
            Principal(kind=KIND_USER, role="editor", user_id="user:ed", username="ed")
        ):
            recorder.record_event(
                recorder.PendingEvent(kind="llm", provider="p", dest_host="h")
            )
        recorder.record_event(
            recorder.PendingEvent(kind="llm", provider="p", dest_host="h")
        )
    finally:
        recorder.set_sink(None)
    assert [row.get("user_id") for row in rows] == ["user:ed", None]
