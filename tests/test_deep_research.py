"""Deep research and scheduled research, with fake search, pages and model.

The database is the in-memory SurrealDB; nothing reaches the network or a
model.
"""

import socket
from typing import List

import pytest

from open_notebook.discovery.base import Candidate
from open_notebook.domain.notebook import Notebook
from open_notebook.exceptions import InvalidInputError
from open_notebook.research import schedules, service
from open_notebook.research.pages import PageText, extract_text, fetch_page_text
from tests.memdb import memory_database


@pytest.fixture(autouse=True)
def quiet_jobs(monkeypatch):
    """Notes would queue an embedding job; there is no worker in tests."""
    import open_notebook.domain.notebook as notebook_module

    monkeypatch.setattr(notebook_module, "submit_command", lambda *a, **k: None)


@pytest.fixture(autouse=True)
def public_dns(monkeypatch):
    def fake(host, *args, **kwargs):
        ip = "10.0.0.8" if str(host).endswith("internal.test") else "93.184.216.34"
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 0))]

    monkeypatch.setattr(socket, "getaddrinfo", fake)


class FakeModel:
    """Answers each research prompt by its kind."""

    def __init__(self, reflect: List[str]):
        self.reflect = list(reflect)
        self.prompts: List[str] = []

    async def __call__(self, system: str, user: str) -> str:
        self.prompts.append(system.split("\n", 1)[0])
        if system.startswith("You plan"):
            return "solar storage costs\n2. grid batteries 2026\nsolar storage costs"
        if system.startswith("You take research notes"):
            return "NOT RELEVANT" if "spam" in user else f"Notes on: {user[:30]}"
        if system.startswith("You review"):
            return self.reflect.pop(0) if self.reflect else "DONE"
        if system.startswith("You write a research report"):
            assert "[1]" in user
            return "# Report\n\nBatteries got cheaper [1][2]. Also [1].\n"
        raise AssertionError(system[:60])


def fake_search(results_by_query):
    searched = []

    async def search(query, limit, providers):
        searched.append(query)
        return [
            Candidate(title=f"Page {url}", url=url, snippet="s", provider="brave")
            for url in results_by_query.get(query, [])
        ]

    search.searched = searched  # type: ignore[attr-defined]
    return search


async def fake_read(url):
    text = "spam spam" if "spam" in url else f"Text of {url}"
    return PageText(url=url, title=f"Title {url[-1]}", text=text)


async def no_library(query, notebook_id, limit):
    return []


async def make_notebook():
    notebook = Notebook(name="Energy", description="")
    await notebook.save()
    return str(notebook.id)


@pytest.mark.asyncio
async def test_full_run_writes_a_cited_report_note():
    async with memory_database():
        notebook_id = await make_notebook()
        run = await service.create_run(
            notebook_id,
            "How fast are battery costs falling?",
            {"breadth": 2, "depth": 2, "use_library": False},
        )
        run_id = str(run["id"])
        search = fake_search(
            {
                "solar storage costs": [
                    "https://a.example/1",
                    "https://spam.example/2",
                ],
                "grid batteries 2026": ["https://a.example/1", "https://b.example/3"],
                "follow up": ["https://c.example/4"],
            }
        )
        model = FakeModel(reflect=["follow up\nsolar storage costs"])
        result = await service.run_deep_research(
            run_id,
            generate=model,
            search=search,
            read_page=fake_read,
            library=no_library,
        )
        assert result["status"] == "completed" and result["note_id"]
        saved = await service.get_run(run_id)
        assert saved["status"] == "completed"
        assert saved["plan"] == ["solar storage costs", "grid batteries 2026"]
        # Follow-ups skip queries already searched.
        assert search.searched == [
            "solar storage costs",
            "grid batteries 2026",
            "follow up",
        ]
        urls = [p["url"] for p in saved["pages"]]
        # The duplicate is read once; the irrelevant page is dropped.
        assert urls == [
            "https://a.example/1",
            "https://b.example/3",
            "https://c.example/4",
        ]
        stages = [s["stage"] for s in saved["steps"]]
        assert stages[0] == "plan" and "reflect" in stages and stages[-1] == "done"
        assert saved["report"].startswith("# Report")
        from open_notebook.domain.notebook import Note

        note = await Note.get(result["note_id"])
        assert "Batteries got cheaper" in (note.content or "")


@pytest.mark.asyncio
async def test_cancel_stops_the_run():
    async with memory_database():
        notebook_id = await make_notebook()
        run_id = str(
            (await service.create_run(notebook_id, "q", {"use_library": False}))["id"]
        )
        await service.update_run(run_id, status="running")
        await service.request_cancel(run_id)

        result = await service.run_deep_research(
            run_id,
            generate=FakeModel([]),
            search=fake_search({}),
            read_page=fake_read,
            library=no_library,
        )
        assert result["status"] == "cancelled"
        assert (await service.get_run(run_id))["status"] == "cancelled"


@pytest.mark.asyncio
async def test_queued_run_cancels_at_once():
    async with memory_database():
        notebook_id = await make_notebook()
        run_id = str((await service.create_run(notebook_id, "q"))["id"])
        row = await service.request_cancel(run_id)
        assert row["status"] == "cancelled"
        assert (await service.run_deep_research(run_id))["status"] == "cancelled"


@pytest.mark.asyncio
async def test_time_budget_goes_straight_to_the_report():
    # Start, first loop check and first page check are in time; then over.
    ticks = iter([0, 10, 10])

    async with memory_database():
        notebook_id = await make_notebook()
        run = await service.get_run(
            str(
                (
                    await service.create_run(
                        notebook_id, "q", {"use_library": False, "breadth": 2}
                    )
                )["id"]
            )
        )
        research = service.DeepResearch(
            run,
            generate=FakeModel([]),
            search=fake_search({"solar storage costs": ["https://a.example/1"]}),
            read_page=fake_read,
            library=no_library,
            clock=lambda: next(ticks, 10_000),
        )
        result = await research.execute()
        assert len(result["pages"]) == 1
        steps = (await service.get_run(str(run["id"])))["steps"]
        assert any(s["stage"] == "budget" for s in steps)


@pytest.mark.asyncio
async def test_nothing_found_fails_with_a_reason():
    async with memory_database():
        notebook_id = await make_notebook()
        run_id = str(
            (await service.create_run(notebook_id, "q", {"use_library": False}))["id"]
        )
        result = await service.run_deep_research(
            run_id,
            generate=FakeModel([]),
            search=fake_search({}),
            read_page=fake_read,
            library=no_library,
        )
        assert result["status"] == "failed"
        assert "Nothing relevant" in result["error"]


@pytest.mark.asyncio
async def test_local_only_falls_back_to_the_library(monkeypatch):
    from open_notebook.observability.local_only import LocalOnlyError

    async def refusing_search(query, limit, providers):
        raise LocalOnlyError("Local-only mode is on")

    async def library(query, notebook_id, limit):
        return [
            {
                "kind": "library",
                "id": "source:1",
                "url": "source:1",
                "title": "Mine",
                "text": "Library text",
            }
        ]

    async with memory_database():
        notebook_id = await make_notebook()
        run_id = str((await service.create_run(notebook_id, "q", {"depth": 1}))["id"])
        result = await service.run_deep_research(
            run_id,
            generate=FakeModel([]),
            search=refusing_search,
            read_page=fake_read,
            library=library,
        )
        assert result["status"] == "completed"
        saved = await service.get_run(run_id)
        assert [p["kind"] for p in saved["pages"]] == ["library"]
        assert any(s["stage"] == "warning" for s in saved["steps"])


@pytest.mark.asyncio
async def test_adding_chosen_pages_as_sources():
    async with memory_database():
        notebook_id = await make_notebook()
        run_id = str((await service.create_run(notebook_id, "q"))["id"])
        pages = [
            {
                "kind": "web",
                "id": "a",
                "url": "https://a.example/1",
                "title": "A",
                "notes": "n",
            },
            {
                "kind": "web",
                "id": "b",
                "url": "http://nas.internal.test/x",
                "title": "B",
                "notes": "n",
            },
            {
                "kind": "library",
                "id": "source:1",
                "url": "source:1",
                "title": "S",
                "notes": "n",
            },
        ]
        await service.update_run(run_id, pages=pages)
        ingested = []

        async def ingest(notebook, url, title, public_only):
            assert public_only is True
            ingested.append(url)
            return "source:new"

        result = await service.add_pages_as_sources(
            run_id,
            [
                "https://a.example/1",
                "http://nas.internal.test/x",
                "https://other.example/",
            ],
            ingest=ingest,
        )
        assert ingested == ["https://a.example/1"]
        assert result["added"] == [
            {"url": "https://a.example/1", "source_id": "source:new"}
        ]
        reasons = {s["url"]: s["reason"] for s in result["skipped"]}
        assert "not a page of this research" in reasons.values()
        assert "http://nas.internal.test/x" in reasons
        again = await service.add_pages_as_sources(
            run_id, ["https://a.example/1"], ingest=ingest
        )
        assert again["added"] == [] and ingested == ["https://a.example/1"]


def test_most_cited_and_config_limits():
    pages = [{"kind": "web", "url": f"https://x.example/{i}"} for i in range(1, 4)]
    assert service.most_cited("a [2] b [2] c [1] d [9]", pages, 2) == [
        "https://x.example/2",
        "https://x.example/1",
    ]
    config = service.clean_config({"breadth": 99, "depth": 0, "bogus": 1})
    assert config["breadth"] == 6 and config["depth"] == 1 and "bogus" not in config
    with pytest.raises(InvalidInputError):
        service.clean_config({"use_web": False, "use_library": False})


def test_page_text_extraction():
    html = """<html><head><title> Battery news </title><script>evil()</script></head>
    <body><nav>menu</nav><article><h1>Costs</h1><p>Prices fell 20%.</p>
    <a href="/more">More</a><a href="javascript:x()">bad</a></article></body></html>"""
    page = extract_text(html, "https://news.example.com/a")
    assert page.title == "Battery news"
    assert "Prices fell 20%." in page.text and "evil" not in page.text
    assert {"text": "More", "url": "https://news.example.com/more"} in page.links
    assert all(not link["url"].startswith("javascript") for link in page.links)


@pytest.mark.asyncio
async def test_fetch_page_refuses_private_addresses():
    with pytest.raises(Exception):
        await fetch_page_text("http://nas.internal.test/admin")


# --- scheduled research ---------------------------------------------------------------


@pytest.mark.asyncio
async def test_schedule_crud_registers_with_the_scheduler():
    async with memory_database():
        notebook_id = await make_notebook()
        row = await schedules.save_schedule(
            {
                "name": "Weekly batteries",
                "notebook_id": notebook_id,
                "query": "battery prices",
                "mode": "search",
                "spec": {"kind": "cron", "expr": "0 7 * * mon"},
                "timezone": "Europe/Berlin",
                "deliver": {"email_to": ["Reader <reader@example.org>"]},
            }
        )
        schedule_id = str(row["id"])
        assert row["deliver"]["email_to"] == ["reader@example.org"]
        assert await schedules.next_run_at(schedule_id) is not None
        updated = await schedules.save_schedule({"enabled": False}, schedule_id)
        assert updated["enabled"] is False and updated["query"] == "battery prices"
        with pytest.raises(InvalidInputError):
            await schedules.save_schedule(
                {"spec": {"kind": "cron", "expr": "* * * * *"}}, schedule_id
            )
        with pytest.raises(InvalidInputError):
            await schedules.save_schedule(
                {"deliver": {"email_to": ["nope"]}}, schedule_id
            )
        await schedules.delete_schedule(schedule_id)
        assert await schedules.next_run_at(schedule_id) is None


@pytest.mark.asyncio
async def test_search_mode_writes_new_results_and_delivers():
    async with memory_database():
        notebook_id = await make_notebook()
        row = await schedules.save_schedule(
            {
                "name": "Watch",
                "notebook_id": notebook_id,
                "query": "battery prices",
                "mode": "search",
                "spec": {"kind": "daily", "time": "07:00"},
                "deliver": {"podcast": True, "email_to": ["r@example.org"]},
            }
        )
        podcasts, emails = [], []

        async def submit_podcast(notebook, profile, title, body):
            podcasts.append((notebook, profile, title))
            return "command:1"

        async def send_email(to, subject, body):
            emails.append((to, subject, body))

        search = fake_search({"battery prices": ["https://a.example/1"]})
        result = await schedules.run_scheduled(
            str(row["id"]),
            search=search,
            submit_podcast=submit_podcast,
            send_email=send_email,
        )
        assert result["status"] == "ok" and result["note_id"]
        assert podcasts and podcasts[0][1] == "daily_briefing"
        assert (
            emails[0][0] == ["r@example.org"] and "https://a.example/1" in emails[0][2]
        )
        saved = await schedules.get_schedule(str(row["id"]))
        assert saved["last_status"] == "ok"

        empty = await schedules.run_scheduled(str(row["id"]), search=fake_search({}))
        assert empty["status"] == "skipped" and empty["note_id"] is None


@pytest.mark.asyncio
async def test_deep_mode_reports_delivery_problems_as_partial():
    async with memory_database():
        notebook_id = await make_notebook()
        row = await schedules.save_schedule(
            {
                "name": "Deep",
                "notebook_id": notebook_id,
                "query": "q",
                "spec": {"kind": "weekly", "weekday": 0, "time": "08:00"},
                "deliver": {"email_to": ["r@example.org"]},
            }
        )

        async def deep(run_id):
            await service.update_run(run_id, report="The report", status="completed")
            return {"status": "completed", "note_id": "note:abc"}

        async def broken_email(to, subject, body):
            raise RuntimeError("SMTP down")

        result = await schedules.run_scheduled(
            str(row["id"]), deep_research=deep, send_email=broken_email
        )
        assert result["status"] == "partial" and "SMTP down" in result["error"]
        assert result["run_id"]

        await schedules.save_schedule({"enabled": False}, str(row["id"]))
        assert (await schedules.run_scheduled(str(row["id"])))["status"] == "disabled"
