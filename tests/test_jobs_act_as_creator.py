"""Scheduled jobs, webhooks and the Telegram bot act as a user (ADR-045).

A job runs as the person who made it, through the same context variable the
auth middleware sets, so its searches only reach their notebooks; a job from
before accounts runs as the admin; a disabled or deleted maker stops it.
"""

# mypy: disable-error-code="union-attr,index,attr-defined,arg-type"

from typing import Any, Dict, List
from unittest.mock import AsyncMock, patch

import pytest
import pytest_asyncio

from api import auth_login, run_as, users
from api.principal import KIND_OPEN, KIND_USER, use_principal
from open_notebook.access import readable_notebook_ids, restrict_scope
from open_notebook.database.repository import ensure_record_id, repo_query
from tests.accounts_db import PASSWORD, accounts_db

__all__ = ["accounts_db"]


@pytest_asyncio.fixture
async def people(accounts_db: Any) -> Dict[str, Any]:
    admin = await auth_login.create_login("admin", PASSWORD)
    ann, _ = await users.create_user("ann", "editor", password=PASSWORD)
    bob, _ = await users.create_user("bob", "editor", password=PASSWORD)
    await accounts_db.query(
        "CREATE notebook:ann_nb SET name = 'Ann', description = '', owner = $ann;"
        "CREATE notebook:bob_nb SET name = 'Bob', description = '', owner = $bob;",
        {"ann": ensure_record_id(ann.id), "bob": ensure_record_id(bob.id)},
    )
    return {"admin": admin.id, "ann": ann.id, "bob": bob.id}


async def _watcher(notebook: str, created_by: Any) -> str:
    rows = await repo_query(
        "CREATE watcher SET notebook = $nb, kind = 'rss', name = 'Feed', "
        "config = {}, created_by = $by",
        {"nb": ensure_record_id(notebook), "by": created_by},
    )
    return str(rows[0]["id"])


# --- who a job is --------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_job_searches_only_its_makers_notebooks(people: Dict[str, Any]):
    async with run_as.run_as(people["ann"]) as who:
        assert who.kind == KIND_USER and who.user_id == people["ann"]
        assert await readable_notebook_ids() == {"notebook:ann_nb"}
        assert await restrict_scope(None) == ["notebook:ann_nb"]
        assert await restrict_scope(["notebook:bob_nb"]) is None


@pytest.mark.asyncio
async def test_a_job_from_before_accounts_runs_as_the_admin(people: Dict[str, Any]):
    who = await run_as.job_principal(None)
    assert who.user_id == people["admin"] and who.sees_all_notebooks
    async with run_as.run_as(None):
        assert await readable_notebook_ids() is None


@pytest.mark.asyncio
async def test_disabled_or_deleted_makers_are_refused(people: Dict[str, Any]):
    await users.update_user(people["bob"], disabled=True)
    with pytest.raises(run_as.JobRefusedError):
        await run_as.job_principal(people["bob"])
    with pytest.raises(run_as.JobRefusedError):
        await run_as.job_principal("user:gone")


@pytest.mark.asyncio
async def test_without_a_login_jobs_run_as_the_instance(accounts_db: Any):
    who = await run_as.job_principal("user:whoever")
    assert who.kind == KIND_OPEN


@pytest.mark.asyncio
async def test_a_job_whose_maker_lost_the_notebook_is_refused(
    people: Dict[str, Any],
):
    with pytest.raises(run_as.JobRefusedError):
        async with run_as.run_as(people["ann"], notebook_id="notebook:bob_nb"):
            pass


# --- the commands ------------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_feed_job_runs_as_its_maker(people: Dict[str, Any]):
    from commands.living_commands import RunWatcherInput, run_watcher_command

    seen: List[Any] = []

    async def fake_run(watcher_id: str, force: bool = False) -> Dict[str, Any]:
        seen.append(await readable_notebook_ids())
        return {"status": "ok", "added": 0, "errors": []}

    mine = await _watcher("notebook:ann_nb", people["ann"])
    with patch("open_notebook.watchers.service.run_watcher", fake_run):
        result = await run_watcher_command(RunWatcherInput(watcher_id=mine))
    assert result.success and seen == [{"notebook:ann_nb"}]


@pytest.mark.asyncio
async def test_a_feed_into_someone_elses_notebook_is_refused(people: Dict[str, Any]):
    from commands.living_commands import RunWatcherInput, run_watcher_command

    planted = await _watcher("notebook:bob_nb", people["ann"])
    fake = AsyncMock()
    with patch("open_notebook.watchers.service.run_watcher", fake):
        result = await run_watcher_command(RunWatcherInput(watcher_id=planted))
    fake.assert_not_awaited()
    assert result.status == "refused"
    row = (await repo_query("SELECT * FROM $id", {"id": ensure_record_id(planted)}))[0]
    assert row["last_status"] == "refused" and row["last_error"]


@pytest.mark.asyncio
async def test_a_legacy_feed_runs_as_the_admin(people: Dict[str, Any]):
    from commands.living_commands import RunWatcherInput, run_watcher_command

    seen: List[Any] = []

    async def fake_run(watcher_id: str, force: bool = False) -> Dict[str, Any]:
        seen.append(await readable_notebook_ids())
        return {"status": "ok", "added": 0, "errors": []}

    legacy = await _watcher("notebook:bob_nb", None)
    with patch("open_notebook.watchers.service.run_watcher", fake_run):
        await run_watcher_command(RunWatcherInput(watcher_id=legacy))
    assert seen == [None]


@pytest.mark.asyncio
async def test_a_manual_resync_runs_as_whoever_asked(people: Dict[str, Any]):
    from commands.ingestion_commands import (
        ResyncNotebookInput,
        resync_notebook_command,
    )

    seen: List[Any] = []

    async def fake_resync(notebook_id: str) -> Dict[str, int]:
        seen.append(await readable_notebook_ids())
        return {"checked": 0, "updated": 0, "errors": 0}

    with patch("open_notebook.resync.resync_notebook", fake_resync):
        ok = await resync_notebook_command(
            ResyncNotebookInput(notebook_id="notebook:ann_nb", run_as=people["ann"])
        )
        refused = await resync_notebook_command(
            ResyncNotebookInput(notebook_id="notebook:bob_nb", run_as=people["ann"])
        )
    assert ok.success and seen == [{"notebook:ann_nb"}]
    assert refused.status == "refused"


@pytest.mark.asyncio
async def test_new_feeds_and_schedules_remember_their_maker(people: Dict[str, Any]):
    from api.principal import Principal
    from open_notebook.scheduler import store
    from open_notebook.watchers.service import create_watcher

    ann = Principal(kind=KIND_USER, role="editor", user_id=people["ann"])
    with use_principal(ann):
        with patch(
            "open_notebook.watchers.service.validate_watcher_config",
            AsyncMock(return_value={"url": "https://example.com/feed"}),
        ):
            watcher = await create_watcher("notebook:ann_nb", "rss", "Feed", {})
    assert watcher["created_by"] == people["ann"]
    schedule = await store.get_schedule_for(str(watcher["id"]))
    assert schedule["created_by"] == people["ann"]
    # A legacy schedule is adopted by the next person to change it.
    await store.upsert_schedule(
        "resync", "notebook:bob_nb", {"kind": "interval", "minutes": 60}
    )
    bob = Principal(kind=KIND_USER, role="editor", user_id=people["bob"])
    with use_principal(bob):
        await store.upsert_schedule(
            "resync", "notebook:bob_nb", {"kind": "interval", "minutes": 60}
        )
    with use_principal(ann):
        await store.upsert_schedule(
            "resync", "notebook:bob_nb", {"kind": "interval", "minutes": 60}
        )
    assert await run_as.job_creator("notebook:bob_nb") == people["bob"]


# --- webhooks ------------------------------------------------------------------------


async def _hook(created_by: Any) -> str:
    rows = await repo_query(
        "CREATE webhook SET name = 'h', url = 'https://example.com/h', "
        "events = ['briefing.ready'], enabled = true, created_by = $by",
        {"by": created_by},
    )
    return str(rows[0]["id"])


@pytest.mark.asyncio
async def test_a_webhook_hears_only_about_notebooks_its_maker_reads(
    people: Dict[str, Any],
):
    from open_notebook.integrations.webhooks import emit_event

    await _hook(people["ann"])
    submitted: List[str] = []

    async def submit(delivery_id: str) -> None:
        submitted.append(delivery_id)

    await emit_event("briefing.ready", {"notebook_id": "notebook:bob_nb"}, submit)
    assert submitted == []
    await emit_event("briefing.ready", {"notebook_id": "notebook:ann_nb"}, submit)
    assert len(submitted) == 1


@pytest.mark.asyncio
async def test_a_delivery_stops_when_its_maker_is_disabled(people: Dict[str, Any]):
    from commands.agents_commands import DeliverWebhookInput, deliver_webhook_command

    hook = await _hook(people["ann"])
    rows = await repo_query(
        "CREATE webhook_delivery SET webhook = $hook, event = 'briefing.ready', "
        "delivery_id = 'd1', payload = {notebook_id: 'notebook:ann_nb'}, "
        "status = 'pending'",
        {"hook": ensure_record_id(hook)},
    )
    delivery = str(rows[0]["id"])
    await users.update_user(people["ann"], disabled=True)
    fake = AsyncMock()
    with patch("open_notebook.integrations.webhooks.deliver", fake):
        result = await deliver_webhook_command(
            DeliverWebhookInput(delivery_id=delivery)
        )
    fake.assert_not_awaited()
    assert result.status == "refused"
    row = (await repo_query("SELECT * FROM $id", {"id": ensure_record_id(delivery)}))[0]
    assert row["status"] == "failed"


# --- the Telegram bot ----------------------------------------------------------------


class FakeAPI:
    def __init__(self) -> None:
        self.sent: List[str] = []

    async def send_message(self, chat_id: int, text: str) -> None:
        self.sent.append(text)

    async def send_chat_action(self, chat_id: int, action: str) -> None:
        pass


def _msg(text: str, user: int = 11) -> Dict[str, Any]:
    return {
        "update_id": 1,
        "message": {
            "message_id": 1,
            "chat": {"id": 5},
            "from": {"id": user},
            "text": text,
        },
    }


@pytest.mark.asyncio
async def test_the_bot_acts_as_the_linked_account(people: Dict[str, Any]):
    from api import telegram_bot as tg

    await tg.update_settings(allowed_user_ids=[11, 12])
    with pytest.raises(Exception):
        await tg.link_user(99, people["ann"])  # not on the allow-list
    settings = await tg.link_user(11, people["ann"])
    assert settings.user_links == {11: people["ann"]}

    bot = tg.TelegramBot(FakeAPI(), settings)
    await bot.handle_update(_msg("/notebooks"))
    assert "Ann" in bot.api.sent[-1] and "Bob" not in bot.api.sent[-1]

    seen: List[Any] = []

    async def fake_answer(question: str, scope: List[str], feature: str) -> Any:
        seen.append(await readable_notebook_ids())
        raise tg.InvalidInputError("stop here")

    with patch("api.telegram_bot.answer_question", fake_answer):
        await bot.handle_update(_msg("what is new?"))
    assert seen == [{"notebook:ann_nb"}]

    # Adding to a notebook the account cannot open is refused.
    bot.state.chosen[11] = "notebook:bob_nb"
    capture = AsyncMock()
    with patch("api.telegram_bot.capture", capture):
        await bot.handle_update(_msg("/add some text"))
    capture.assert_not_awaited()


@pytest.mark.asyncio
async def test_unlinked_and_disabled_telegram_users_are_refused(
    people: Dict[str, Any],
):
    from api import telegram_bot as tg

    await tg.update_settings(allowed_user_ids=[11, 12])
    await tg.link_user(12, people["bob"])
    await users.update_user(people["bob"], disabled=True)
    settings = await tg.load_settings()
    answer = AsyncMock()
    with patch("api.telegram_bot.answer_question", answer):
        unlinked = tg.TelegramBot(FakeAPI(), settings)
        await unlinked.handle_update(_msg("hello", user=11))
        assert "not linked" in unlinked.api.sent[-1]
        disabled = tg.TelegramBot(FakeAPI(), settings)
        await disabled.handle_update(_msg("hello", user=12))
        assert "disabled" in disabled.api.sent[-1]
    answer.assert_not_awaited()
    # Dropping an id from the allow-list drops its link.
    settings = await tg.update_settings(allowed_user_ids=[11])
    assert settings.user_links == {}


@pytest.mark.asyncio
async def test_link_routes_are_admin_only(people: Dict[str, Any]):
    from httpx import ASGITransport, AsyncClient

    from api import telegram_bot as tg
    from api.main import app
    from tests.accounts_db import sign_in

    await tg.update_settings(allowed_user_ids=[11])
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        ann = await sign_in(client, "ann")
        admin = await sign_in(client, "admin")
        refused = await client.put(
            "/api/telegram/links/11", json={"user_id": people["ann"]}, headers=ann
        )
        assert refused.status_code == 403
        linked = await client.put(
            "/api/telegram/links/11", json={"user_id": people["ann"]}, headers=admin
        )
        assert linked.status_code == 200
        assert linked.json()["user_links"][0]["username"] == "ann"
        gone = await client.delete("/api/telegram/links/11", headers=admin)
        assert gone.json()["user_links"] == []
