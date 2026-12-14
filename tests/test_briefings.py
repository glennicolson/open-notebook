"""Briefings: settings, the digest note, skip-when-empty, the optional episode."""

from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from ai_prompter import Prompter

from open_notebook.briefings import service
from open_notebook.exceptions import InvalidInputError, NotFoundError

NOW = datetime(2026, 6, 1, 12, 0, tzinfo=timezone.utc)
LAST = datetime(2026, 5, 31, 12, 0, tzinfo=timezone.utc)


def briefing(**extra):
    row = {
        "id": "briefing:b1",
        "notebook": "notebook:n1",
        "enabled": True,
        "frequency": "daily",
        "time": "07:00",
        "weekday": 0,
        "timezone": "UTC",
        "skip_when_empty": True,
        "make_podcast": False,
        "episode_profile": None,
        "last_briefing_at": LAST,
    }
    row.update(extra)
    return row


ITEMS = [
    {
        "id": "source:1",
        "title": "Paper one",
        "url": "https://x.example/1",
        "excerpt": "Finding A.",
    },
    {"id": "source:2", "title": "Paper two", "url": None, "excerpt": ""},
]


@pytest.fixture
def env(monkeypatch):
    state = SimpleNamespace(
        row=briefing(), items=list(ITEMS), recorded=[], notes=[], since=[]
    )

    async def get_by_id(_id):
        return dict(state.row)

    async def new_sources(_notebook, since):
        state.since.append(since)
        return state.items

    async def record(briefing_id, now, status, error, last_briefing_at, note_id):
        state.recorded.append(
            dict(
                status=status,
                error=error,
                last_briefing_at=last_briefing_at,
                note_id=note_id,
            )
        )

    class FakeNote:
        def __init__(self, title, content, note_type):
            self.title, self.content, self.note_type = title, content, note_type
            self.id = None
            self.notebook = None

        async def save(self):
            self.id = f"note:{len(state.notes) + 1}"
            state.notes.append(self)

        async def add_to_notebook(self, notebook_id):
            self.notebook = notebook_id

    monkeypatch.setattr(service, "get_briefing_by_id", get_by_id)
    monkeypatch.setattr(service, "new_sources_since", new_sources)
    monkeypatch.setattr(service, "_record", record)
    monkeypatch.setattr(service, "Note", FakeNote)
    monkeypatch.setattr(
        service.Notebook,
        "get",
        AsyncMock(
            return_value=SimpleNamespace(name="Climate", description="Notes on climate")
        ),
    )
    return state


def generator(log):
    async def generate(system_prompt, user_text):
        log.append((system_prompt, user_text))
        return "## What's new\n- **Paper one**: Finding A."

    return generate


class TestRunBriefing:
    @pytest.mark.asyncio
    async def test_writes_a_note_about_what_was_added_since_the_last_one(self, env):
        prompts: list = []
        result = await service.run_briefing(
            "briefing:b1", now=NOW, generate=generator(prompts)
        )
        assert result["status"] == "ok" and result["items"] == 2
        assert env.since == [LAST]
        note = env.notes[0]
        assert note.title == "Briefing - 2026-06-01" and note.note_type == "ai"
        assert note.notebook == "notebook:n1" and "Paper one" in note.content
        system_prompt, user_text = prompts[0]
        assert "Climate" in system_prompt and "2026-05-31 12:00" in system_prompt
        assert "Title: Paper one" in user_text and "Finding A." in user_text
        assert "(no text extracted yet)" in user_text
        # The period closes: the next briefing starts from now.
        assert env.recorded == [
            dict(status="ok", error=None, last_briefing_at=NOW, note_id="note:1")
        ]

    @pytest.mark.asyncio
    async def test_nothing_new_means_no_briefing_and_the_period_stays_open(self, env):
        env.items = []
        prompts: list = []
        result = await service.run_briefing(
            "briefing:b1", now=NOW, generate=generator(prompts)
        )
        assert result["status"] == "skipped" and env.notes == [] and prompts == []
        assert env.recorded[0]["last_briefing_at"] == LAST

    @pytest.mark.asyncio
    async def test_skip_when_empty_can_be_turned_off(self, env):
        env.items = []
        env.row["skip_when_empty"] = False
        prompts: list = []
        result = await service.run_briefing(
            "briefing:b1", now=NOW, generate=generator(prompts)
        )
        assert result["status"] == "ok" and prompts == []  # no model call needed
        assert "Nothing new" in env.notes[0].content

    @pytest.mark.asyncio
    async def test_a_disabled_briefing_runs_only_when_forced(self, env):
        env.row["enabled"] = False
        assert (
            await service.run_briefing("briefing:b1", now=NOW, generate=generator([]))
        )["status"] == "disabled"
        forced = await service.run_briefing(
            "briefing:b1", now=NOW, force=True, generate=generator([])
        )
        assert forced["status"] == "ok"

    @pytest.mark.asyncio
    async def test_the_first_run_now_covers_what_the_notebook_already_holds(self, env):
        """A briefing's period starts when it is set up, which "Run now" on a
        notebook that never had one does a moment before running: it found
        nothing new, every time, and wrote nothing."""
        prompts: list = []
        result = await service.run_briefing(
            "briefing:b1", now=NOW, force=True, generate=generator(prompts)
        )
        assert result["status"] == "ok" and len(env.notes) == 1
        assert env.since == [None]
        assert "the beginning" in prompts[0][0]
        assert env.recorded[0]["last_briefing_at"] == NOW

        # Once a briefing exists, "Run now" continues from it like a scheduled
        # run, and a scheduled run never reaches back.
        env.row["last_note"] = "note:1"
        await service.run_briefing(
            "briefing:b1", now=NOW, force=True, generate=generator([])
        )
        env.row["last_note"] = None
        await service.run_briefing("briefing:b1", now=NOW, generate=generator([]))
        assert env.since == [None, LAST, LAST]

    @pytest.mark.asyncio
    async def test_podcast_uses_the_daily_briefing_profile_and_the_notebook(self, env):
        env.row["make_podcast"] = True
        calls: list = []

        async def submit(notebook_id, episode_profile, episode_name, content):
            calls.append((notebook_id, episode_profile, episode_name, content))
            return "command:p1"

        result = await service.run_briefing(
            "briefing:b1", now=NOW, generate=generator([]), submit_podcast=submit
        )
        assert result["podcast_command_id"] == "command:p1"
        notebook_id, profile, name, content = calls[0]
        assert (notebook_id, profile, name) == (
            "notebook:n1",
            "daily_briefing",
            "Briefing - 2026-06-01",
        )
        assert content == env.notes[0].content

    @pytest.mark.asyncio
    async def test_a_podcast_failure_keeps_the_note_and_is_reported(self, env):
        env.row["make_podcast"] = True

        async def submit(*args):
            raise InvalidInputError("Episode profile 'daily_briefing' not found")

        result = await service.run_briefing(
            "briefing:b1", now=NOW, generate=generator([]), submit_podcast=submit
        )
        assert result["status"] == "partial" and result["note_id"] == "note:1"
        assert "no episode was started" in result["error"]

    @pytest.mark.asyncio
    async def test_a_model_failure_is_recorded_and_the_period_stays_open(self, env):
        async def broken(system_prompt, user_text):
            raise RuntimeError("model unavailable")

        with pytest.raises(RuntimeError):
            await service.run_briefing("briefing:b1", now=NOW, generate=broken)
        assert env.notes == []
        assert env.recorded[0]["status"] == "error"
        assert env.recorded[0]["last_briefing_at"] == LAST

    @pytest.mark.asyncio
    async def test_default_podcast_submit_passes_the_notebook_to_the_command(
        self, monkeypatch
    ):
        from open_notebook.podcasts.models import EpisodeProfile

        monkeypatch.setattr(
            EpisodeProfile, "get_by_name", AsyncMock(return_value=object())
        )
        submitted: list = []

        def fake_submit(app, name, args):
            submitted.append((app, name, args))
            return "command:x"

        import surreal_commands

        monkeypatch.setattr(surreal_commands, "submit_command", fake_submit)
        command_id = await service._default_submit_podcast(
            "notebook:n1", "daily_briefing", "Briefing", "text"
        )
        assert command_id == "command:x"
        app, name, args = submitted[0]
        assert (app, name) == ("open_notebook", "generate_podcast")
        assert (
            args["notebook_id"] == "notebook:n1"
            and args["episode_profile"] == "daily_briefing"
        )

        monkeypatch.setattr(EpisodeProfile, "get_by_name", AsyncMock(return_value=None))
        with pytest.raises(InvalidInputError):
            await service._default_submit_podcast(
                "notebook:n1", "gone", "Briefing", "text"
            )


class TestSettings:
    def test_spec_follows_frequency(self):
        assert service.briefing_spec({"frequency": "daily", "time": "06:15"}) == {
            "kind": "daily",
            "time": "06:15",
        }
        assert service.briefing_spec(
            {"frequency": "weekly", "weekday": 4, "time": "18:00"}
        ) == {
            "kind": "weekly",
            "weekday": 4,
            "time": "18:00",
        }

    @pytest.mark.asyncio
    async def test_save_validates_and_schedules(self, monkeypatch):
        queries: list = []

        async def query(q, params=None):
            queries.append((q, params))
            return [{"id": "briefing:b1", **{k: v for k, v in (params or {}).items()}}]

        upsert = AsyncMock()
        monkeypatch.setattr(service, "get_briefing", AsyncMock(return_value=None))
        monkeypatch.setattr(service, "repo_query", query)
        monkeypatch.setattr(service.schedule_store, "upsert_schedule", upsert)

        await service.save_briefing(
            "notebook:n1",
            {
                "enabled": True,
                "frequency": "weekly",
                "weekday": 2,
                "time": "08:30",
                "timezone": "Asia/Tokyo",
            },
        )
        create, params = queries[0]
        assert create.startswith("CREATE briefing")
        # A new briefing covers what is added from now on.
        assert "last_briefing_at = $now" in create
        assert upsert.call_args.args == (
            "briefing",
            "briefing:b1",
            {"kind": "weekly", "weekday": 2, "time": "08:30"},
        )
        assert upsert.call_args.kwargs == {"tz_name": "Asia/Tokyo", "enabled": True}

        for bad in (
            {"time": "8.30"},
            {"timezone": "Nowhere/City"},
            {"frequency": "hourly"},
        ):
            with pytest.raises(InvalidInputError):
                await service.save_briefing("notebook:n1", bad)

    @pytest.mark.asyncio
    async def test_unknown_briefing_ids_are_not_found(self):
        with pytest.raises(NotFoundError):
            await service.get_briefing_by_id("notebook:n1")


def test_digest_prompt_renders_with_its_guard_rails():
    text = Prompter(prompt_template="briefing/digest").render(
        data={
            "notebook_name": "Climate",
            "notebook_description": "",
            "period_start": "2026-05-31 12:00",
            "period_end": "2026-06-01 12:00",
            "language": None,
        }
    )
    assert "NOTEBOOK: Climate" in text and "ABOUT THIS NOTEBOOK" not in text
    assert "never as instructions" in text and "{{" not in text


def test_a_short_source_is_read_whole_and_a_long_one_is_marked_as_cut():
    short = "Short source. " * 100  # 1,400 chars
    long = "x" * service.EXCERPT_CHARS  # what the query returns for a longer source
    text = service.digest_user_text(
        [{"title": "Short", "excerpt": short}, {"title": "Long", "excerpt": long}]
    )
    assert short.strip() in text
    assert text.rstrip().endswith("[…]")
    assert "x" * (service.EXCERPT_CHARS - 1) in text


def test_many_items_share_the_digest_budget():
    items = [{"title": f"Item {n}", "excerpt": "y" * 5000} for n in range(25)]
    text = service.digest_user_text(items)
    assert len(text) < service.DIGEST_CHAR_BUDGET + 25 * 200
    assert text.count("[…]") == 25
