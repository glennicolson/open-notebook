"""Telegram bot: allow-list, questions, captures, files, polling and the
encrypted token, against a fake Bot API (ADR-041)."""

# Mocks and MCP results are loosely typed; a wrong shape fails the test anyway.
# mypy: disable-error-code="union-attr,index,attr-defined,arg-type,operator"

from typing import Any, Dict, List
from unittest.mock import AsyncMock, patch

import pytest

from api import telegram_bot as tg
from open_notebook.clients.answering import Answer, Citation
from open_notebook.exceptions import InvalidInputError
from tests.memdb import memory_database

OWNER = 1001
STRANGER = 2002
TEST_TOKEN = "123456789:" + "A" * 35


class FakeAPI:
    def __init__(self, updates: List[Dict[str, Any]] | None = None, file_bytes=b"data"):
        self.sent: List[tuple[int, str]] = []
        self.actions: List[str] = []
        self.updates = updates or []
        self.offsets: List[int] = []
        self.file_bytes = file_bytes

    async def get_me(self):
        return {"username": "test_notebook_bot"}

    async def get_updates(self, offset, timeout):
        self.offsets.append(offset)
        updates, self.updates = self.updates, []
        return updates

    async def send_message(self, chat_id, text):
        self.sent.append((chat_id, text))

    async def send_chat_action(self, chat_id, action):
        self.actions.append(action)

    async def download_file(self, file_id, max_bytes):
        return self.file_bytes


def msg(text=None, user=OWNER, **extra):
    message: Dict[str, Any] = {
        "message_id": 7,
        "chat": {"id": 555},
        "from": {"id": user},
        **extra,
    }
    if text is not None:
        message["text"] = text
    return {"update_id": 10, "message": message}


def bot(api=None, **settings):
    values = {
        "allowed_user_ids": [OWNER],
        "default_notebook": "notebook:nb",
        **settings,
    }
    return tg.TelegramBot(api or FakeAPI(), tg.TelegramSettings(**values))


@pytest.mark.asyncio
async def test_strangers_only_learn_their_own_id():
    b = bot()
    with patch("api.telegram_bot.answer_question", AsyncMock()) as ask:
        await b.handle_update(msg("what is in my library?", user=STRANGER))
    ask.assert_not_awaited()
    assert str(STRANGER) in b.api.sent[0][1]
    assert "private" in b.api.sent[0][1]


@pytest.mark.asyncio
async def test_question_is_answered_with_numbered_sources():
    answer = Answer(
        answer="Corals bleach in heat [source:abc].",
        citations=[
            Citation(
                ref="source:abc", kind="source", id="source:abc", title="Reef report"
            )
        ],
        context_items=1,
    )
    b = bot()
    with patch(
        "api.telegram_bot.answer_question", AsyncMock(return_value=answer)
    ) as ask:
        await b.handle_update(msg("Why do corals bleach?"))
    ask.assert_awaited_once_with("Why do corals bleach?", [], feature="telegram")
    reply = b.api.sent[0][1]
    assert reply == "Corals bleach in heat [1].\n\nSources:\n1. Reef report"
    assert "typing" in b.api.actions


@pytest.mark.asyncio
async def test_notebook_scope_uses_the_chosen_notebook():
    answer = Answer(answer="ok", citations=[], context_items=0)
    b = bot(answer_scope="notebook")
    with patch(
        "api.telegram_bot.answer_question", AsyncMock(return_value=answer)
    ) as ask:
        await b.handle_update(msg("/ask anything"))
    assert ask.await_args.args == ("anything", ["notebook:nb"])


@pytest.mark.asyncio
async def test_a_link_becomes_a_source():
    b = bot()
    with patch("api.telegram_bot.capture", AsyncMock(return_value="source:x")) as cap:
        await b.handle_update(msg("https://example.com/article"))
    cap.assert_awaited_once_with("notebook:nb", url="https://example.com/article")
    assert "Added" in b.api.sent[0][1]


@pytest.mark.asyncio
async def test_add_text_without_a_notebook_asks_to_choose_one():
    b = bot(default_notebook=None)
    with patch("api.telegram_bot.capture", AsyncMock()) as cap:
        await b.handle_update(msg("/add a thought worth keeping"))
    cap.assert_not_awaited()
    assert "/notebooks" in b.api.sent[0][1]


@pytest.mark.asyncio
async def test_voice_note_is_saved_and_ingested(tmp_path):
    b = bot(api=FakeAPI(file_bytes=b"OggS fake audio"))
    update = msg(voice={"file_id": "f1", "file_size": 15, "duration": 3})
    with (
        patch("open_notebook.config.UPLOADS_FOLDER", str(tmp_path)),
        patch(
            "open_notebook.ingest.ingest_source", AsyncMock(return_value="source:v")
        ) as ingest,
    ):
        await b.handle_update(update)
    path = ingest.await_args.kwargs["file_path"]
    assert path.startswith(str(tmp_path)) and path.endswith(".ogg")
    with open(path, "rb") as handle:
        assert handle.read() == b"OggS fake audio"
    assert ingest.await_args.args == ("notebook:nb",)


@pytest.mark.asyncio
async def test_oversized_files_are_refused_before_download():
    api = FakeAPI()
    api.download_file = AsyncMock()  # type: ignore[method-assign]
    b = bot(api=api)
    await b.handle_update(
        msg(
            document={
                "file_id": "f",
                "file_name": "big.pdf",
                "file_size": 50 * 1024 * 1024,
            }
        )
    )
    api.download_file.assert_not_awaited()
    assert "too large" in api.sent[0][1]


@pytest.mark.asyncio
async def test_notebooks_and_use():
    b = bot()
    rows = [{"id": "notebook:a", "name": "Reefs"}, {"id": "notebook:b", "name": "Kelp"}]
    with patch("api.telegram_bot.repo_query", AsyncMock(return_value=rows)):
        await b.handle_update(msg("/notebooks"))
        await b.handle_update(msg("/use 2"))
    assert "1. Reefs" in b.api.sent[0][1]
    assert b.notebook_for(OWNER) == "notebook:b"


@pytest.mark.asyncio
async def test_errors_are_reported_not_raised():
    b = bot()
    with patch(
        "api.telegram_bot.capture", AsyncMock(side_effect=InvalidInputError("bad link"))
    ):
        await b.handle_update(msg("https://example.com/x"))
    assert b.api.sent[0][1] == "Sorry: bad link"


def test_split_message_respects_the_limit():
    parts = tg.split_message(("word " * 3000).strip(), limit=1000)
    assert all(len(p) <= 1000 for p in parts)
    assert " ".join(parts).split() == ["word"] * 3000


@pytest.mark.asyncio
async def test_token_is_encrypted_and_polling_advances_the_offset(monkeypatch):
    monkeypatch.setenv("OPEN_NOTEBOOK_ENCRYPTION_KEY", "test-only-encryption-key")
    async with memory_database() as db:
        await db.query(
            "CREATE notebook:nb SET name = 'Inbox', description = '', archived = false;"
        )
        with pytest.raises(InvalidInputError):
            await tg.set_token("not-a-token")
        with pytest.raises(InvalidInputError):
            await tg.update_settings(enabled=True)  # no token yet
        settings = await tg.set_token(TEST_TOKEN)
        rows = await db.query("SELECT * FROM telegram_settings")
        assert TEST_TOKEN not in str(rows)
        assert settings.token() == TEST_TOKEN
        assert settings.token_hint == TEST_TOKEN[-4:]

        settings = await tg.update_settings(
            enabled=True, allowed_user_ids=[OWNER], default_notebook="notebook:nb"
        )
        assert settings.enabled and settings.default_notebook == "notebook:nb"

        api = FakeAPI(updates=[{**msg("https://example.com/a"), "update_id": 41}])
        with patch("api.telegram_bot.capture", AsyncMock(return_value="source:x")):
            handled = await tg.poll_once(tg.TelegramBot(api, settings), settings)
        assert handled == 1 and api.offsets == [1]
        assert (await tg.load_settings()).last_update_id == 41

        cleared = await tg.clear_token()
        assert not cleared.has_token and not cleared.enabled


@pytest.mark.asyncio
async def test_run_polling_pauses_in_local_only_mode(monkeypatch):
    import asyncio

    settings = tg.TelegramSettings(enabled=True, token_encrypted="x")
    stop = asyncio.Event()

    async def local_only_on():
        stop.set()
        return True

    monkeypatch.setattr(tg, "load_settings", AsyncMock(return_value=settings))
    monkeypatch.setattr(
        "open_notebook.observability.local_only.refresh_local_only", local_only_on
    )
    created = []
    monkeypatch.setattr(tg, "TelegramAPI", lambda token: created.append(token))
    await asyncio.wait_for(tg.run_polling(stop), timeout=5)
    assert created == []  # never talked to Telegram
