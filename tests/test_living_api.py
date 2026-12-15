"""HTTP surface of feeds, briefings and discovery (services are patched)."""

from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import ANY, AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from open_notebook.exceptions import InvalidInputError, NotFoundError


@pytest.fixture
def client():
    from api.main import app

    return TestClient(app)


@pytest.fixture(autouse=True)
def notebook_exists():
    with patch(
        "open_notebook.domain.notebook.Notebook.get",
        new=AsyncMock(return_value=SimpleNamespace(id="notebook:n1", name="N")),
    ):
        yield


WATCHER = {
    "id": "watcher:w1",
    "notebook": "notebook:n1",
    "kind": "zotero",
    "name": "My library",
    "config": {"library_type": "user", "library_id": "42", "collection_key": None},
    "secret": "gAAAAAB-encrypted-zotero-key",
    "interval_minutes": 120,
    "max_items": 5,
    "paused": False,
    "last_run_at": datetime(2026, 6, 1, 12, tzinfo=timezone.utc),
    "last_status": "error",
    "last_error": "Zotero: api.zotero.org refused the request (403).",
    "last_added": 0,
    "total_added": 7,
}
SCHEDULE = {
    "enabled": True,
    "next_run_at": datetime(2026, 6, 1, 14, tzinfo=timezone.utc),
}


class TestWatchersApi:
    def test_list_shows_state_and_never_the_api_key(self, client):
        with (
            patch(
                "api.routers.living.watchers.list_watchers",
                new=AsyncMock(return_value=[WATCHER]),
            ),
            patch(
                "api.routers.living.schedule_store.get_schedule_for",
                new=AsyncMock(return_value=SCHEDULE),
            ),
        ):
            response = client.get("/api/notebooks/notebook:n1/watchers")
        assert response.status_code == 200
        body = response.json()[0]
        assert body["has_api_key"] is True
        assert body["last_status"] == "error" and "403" in body["last_error"]
        assert body["next_run_at"].startswith("2026-06-01T14:00")
        assert "secret" not in body and "api_key" not in body
        assert "encrypted-zotero-key" not in response.text

    def test_create_passes_the_key_to_the_service_and_does_not_echo_it(self, client):
        create = AsyncMock(return_value=WATCHER)
        with (
            patch("api.routers.living.watchers.create_watcher", new=create),
            patch(
                "api.routers.living.schedule_store.get_schedule_for",
                new=AsyncMock(return_value=SCHEDULE),
            ),
        ):
            response = client.post(
                "/api/notebooks/notebook:n1/watchers",
                json={
                    "kind": "zotero",
                    "name": "My library",
                    "library_id": "42",
                    "api_key": "PLAIN",
                    "interval_minutes": 120,
                    "max_items": 5,
                },
            )
        assert response.status_code == 200 and "PLAIN" not in response.text
        args, kwargs = create.call_args
        assert args[:3] == ("notebook:n1", "zotero", "My library")
        assert args[3] == {"library_id": "42"}
        assert kwargs == {"interval_minutes": 120, "max_items": 5, "api_key": "PLAIN"}

    def test_validation_errors_are_400_and_unknown_kinds_422(self, client):
        with patch(
            "api.routers.living.watchers.create_watcher",
            new=AsyncMock(side_effect=InvalidInputError("A feed URL is required")),
        ):
            bad = client.post(
                "/api/notebooks/notebook:n1/watchers", json={"kind": "rss", "name": "x"}
            )
        assert bad.status_code == 400 and "feed URL" in bad.text
        unknown = client.post(
            "/api/notebooks/notebook:n1/watchers", json={"kind": "imap", "name": "x"}
        )
        assert unknown.status_code == 422

    def test_pause_resume_run_delete(self, client):
        paused = AsyncMock(return_value={**WATCHER, "paused": True})
        with (
            patch("api.routers.living.watchers.set_watcher_paused", new=paused),
            patch(
                "api.routers.living.watchers.get_watcher",
                new=AsyncMock(return_value=WATCHER),
            ),
            patch(
                "api.routers.living.watchers.delete_watcher", new=AsyncMock()
            ) as delete,
            patch(
                "api.routers.living.schedule_store.get_schedule_for",
                new=AsyncMock(return_value=None),
            ),
            patch(
                "api.routers.living._submit", new=AsyncMock(return_value="command:c1")
            ) as submit,
        ):
            assert (
                client.post("/api/watchers/watcher:w1/pause").json()["paused"] is True
            )
            paused.assert_awaited_with("watcher:w1", True)
            client.post("/api/watchers/watcher:w1/resume")
            paused.assert_awaited_with("watcher:w1", False)
            run = client.post("/api/watchers/watcher:w1/run")
            assert run.json() == {"command_id": "command:c1"}
            submit.assert_awaited_with(
                "run_watcher", {"watcher_id": "watcher:w1", "trigger": "manual"}
            )
            assert client.delete("/api/watchers/watcher:w1").status_code == 200
            delete.assert_awaited_once_with("watcher:w1")

    def test_missing_watcher_is_404(self, client):
        with patch(
            "api.routers.living.watchers.get_watcher",
            new=AsyncMock(side_effect=NotFoundError("Feed not found")),
        ):
            assert client.post("/api/watchers/watcher:nope/run").status_code == 404

    def test_options_report_whether_folder_watching_is_enabled(
        self, client, monkeypatch, tmp_path
    ):
        monkeypatch.delenv("OPEN_NOTEBOOK_WATCH_DIRS", raising=False)
        assert (
            client.get("/api/watchers/options").json()["folder_watching_enabled"]
            is False
        )
        monkeypatch.setenv("OPEN_NOTEBOOK_WATCH_DIRS", str(tmp_path))
        body = client.get("/api/watchers/options").json()
        assert body["folder_watching_enabled"] is True and body["scheduler"] == "worker"


class TestBriefingApi:
    def test_defaults_are_returned_before_anything_is_saved(self, client):
        with patch(
            "api.routers.living.briefings.get_briefing",
            new=AsyncMock(return_value=None),
        ):
            body = client.get("/api/notebooks/notebook:n1/briefing").json()
        assert body["id"] is None and body["enabled"] is False
        assert body["frequency"] == "daily" and body["skip_when_empty"] is True

    def test_update_sends_only_the_changed_fields(self, client):
        saved = {
            "id": "briefing:b1",
            "notebook": "notebook:n1",
            "enabled": True,
            "frequency": "weekly",
            "time": "08:00",
            "weekday": 3,
            "timezone": "Europe/Rome",
        }
        save = AsyncMock(return_value=saved)
        with (
            patch("api.routers.living.briefings.save_briefing", new=save),
            patch(
                "api.routers.living.schedule_store.get_schedule_for",
                new=AsyncMock(return_value=SCHEDULE),
            ),
        ):
            response = client.put(
                "/api/notebooks/notebook:n1/briefing",
                json={"enabled": True, "frequency": "weekly", "weekday": 3},
            )
        assert response.status_code == 200 and response.json()["next_run_at"]
        save.assert_awaited_once_with(
            "notebook:n1", {"enabled": True, "frequency": "weekly", "weekday": 3}
        )
        assert (
            client.put(
                "/api/notebooks/notebook:n1/briefing", json={"weekday": 9}
            ).status_code
            == 422
        )

    def test_run_now_creates_settings_if_needed_and_forces_the_run(self, client):
        with (
            patch(
                "api.routers.living.briefings.get_briefing",
                new=AsyncMock(return_value=None),
            ),
            patch(
                "api.routers.living.briefings.save_briefing",
                new=AsyncMock(return_value={"id": "briefing:b1"}),
            ),
            patch(
                "api.routers.living._submit", new=AsyncMock(return_value="command:c2")
            ) as submit,
        ):
            body = client.post("/api/notebooks/notebook:n1/briefing/run").json()
        assert body == {"command_id": "command:c2"}
        submit.assert_awaited_with(
            "run_briefing", {"briefing_id": "briefing:b1", "trigger": "manual"}
        )


def settings(url=None, enabled=None):
    return SimpleNamespace(
        searxng_url=url, enabled_providers=enabled, update=AsyncMock()
    )


RUN = {
    "id": "discovery_run:r1",
    "notebook": "notebook:n1",
    "question": "topic",
    "providers": ["arxiv"],
    "use_llm": False,
    "status": "completed",
    "progress": {"stage": "done"},
    "queries": ["topic"],
    "warnings": [],
    "candidates": [
        {
            "title": "One",
            "url": "https://a.example/1",
            "provider": "arxiv",
            "score": 0.2,
        }
    ],
}


class TestDiscoveryApi:
    @pytest.fixture(autouse=True)
    def no_stored_search_config(self):
        # search_config() reads the DiscoverySettings singleton and the key
        # store; without this the result depends on what earlier tests cached.
        with patch(
            "api.routers.discovery.search_config",
            new=AsyncMock(
                return_value={
                    "searxng_url": None,
                    "api_keys": {},
                    "options": {},
                    "enabled_providers": [],
                    "web_providers": None,
                }
            ),
        ):
            yield

    def test_providers_list_marks_searxng_unconfigured_by_default(self, client):
        with patch(
            "api.routers.discovery._settings", new=AsyncMock(return_value=settings())
        ):
            body = client.get("/api/discovery/providers").json()
        by_name = {p["name"]: p for p in body}
        assert (
            by_name["searxng"]["configured"] is False
            and by_name["searxng"]["enabled"] is False
        )
        assert (
            by_name["arxiv"]["enabled"] is True
            and by_name["arxiv"]["configured"] is True
        )

    def test_settings_update_validates_the_url_and_provider_names(self, client):
        current = settings()
        with (
            patch(
                "api.routers.discovery._settings", new=AsyncMock(return_value=current)
            ),
            patch("api.routers.discovery.secret_names", new=AsyncMock(return_value=[])),
        ):
            ok = client.put(
                "/api/discovery/settings",
                json={
                    "searxng_url": "http://localhost:8888/",
                    "enabled_providers": ["searxng", "arxiv", "arxiv"],
                },
            )
            assert ok.status_code == 200
            assert ok.json() == {
                "searxng_url": "http://localhost:8888",
                "enabled_providers": ["searxng", "arxiv"],
                "provider_options": {},
                "web_providers": None,
                "keys_set": [],
            }
            current.update.assert_awaited_once()
            assert (
                client.put(
                    "/api/discovery/settings",
                    json={"searxng_url": "http://169.254.169.254"},
                ).status_code
                == 400
            )
            assert (
                client.put(
                    "/api/discovery/settings",
                    json={"searxng_url": "file:///etc/passwd"},
                ).status_code
                == 400
            )
            assert (
                client.put(
                    "/api/discovery/settings", json={"enabled_providers": ["altavista"]}
                ).status_code
                == 400
            )
            cleared = client.put("/api/discovery/settings", json={"searxng_url": ""})
            assert cleared.json()["searxng_url"] is None

    def test_start_queues_a_background_run_and_adds_nothing(self, client):
        create = AsyncMock(return_value={**RUN, "status": "queued", "candidates": []})
        with (
            patch(
                "api.routers.discovery._settings",
                new=AsyncMock(return_value=settings()),
            ),
            patch("api.routers.discovery.service.create_run", new=create),
            patch("api.routers.discovery.service.update_run", new=AsyncMock()),
            patch(
                "api.routers.discovery._submit",
                new=AsyncMock(return_value="command:d1"),
            ) as submit,
        ):
            response = client.post(
                "/api/notebooks/notebook:n1/discovery",
                json={
                    "question": "topic",
                    "providers": ["arxiv"],
                    "suggest_queries": True,
                },
            )
        assert response.status_code == 200 and response.json()["status"] == "queued"
        create.assert_awaited_once_with("notebook:n1", "topic", ["arxiv"], True)
        submit.assert_awaited_once_with(
            "discover_sources", {"run_id": "discovery_run:r1"}
        )

    def test_start_refuses_unknown_or_unconfigured_providers(self, client):
        with patch(
            "api.routers.discovery._settings", new=AsyncMock(return_value=settings())
        ):
            unknown = client.post(
                "/api/notebooks/notebook:n1/discovery",
                json={"question": "t", "providers": ["altavista"]},
            )
            unconfigured = client.post(
                "/api/notebooks/notebook:n1/discovery",
                json={"question": "t", "providers": ["searxng"]},
            )
            none = client.post(
                "/api/notebooks/notebook:n1/discovery",
                json={"question": "t", "providers": []},
            )
        assert (
            unknown.status_code == 400
            and unconfigured.status_code == 400
            and none.status_code == 400
        )
        assert "not configured" in unconfigured.text

    def test_get_run_returns_candidates_and_list_returns_counts(self, client):
        listed = {k: v for k, v in RUN.items() if k != "candidates"} | {
            "candidate_count": 1
        }
        with (
            patch(
                "api.routers.discovery.service.get_run", new=AsyncMock(return_value=RUN)
            ),
            patch(
                "api.routers.discovery.service.list_runs",
                new=AsyncMock(return_value=[listed]),
            ),
        ):
            one = client.get("/api/discovery/runs/discovery_run:r1").json()
            many = client.get("/api/notebooks/notebook:n1/discovery").json()
        assert (
            one["candidates"][0]["url"] == "https://a.example/1"
            and one["candidate_count"] == 1
        )
        assert many[0]["candidates"] is None and many[0]["candidate_count"] == 1

    def test_add_selected_optionally_queues_the_report(self, client):
        result = {
            "added": [{"url": "https://a.example/1", "source_id": "source:s1"}],
            "skipped": [],
        }
        with (
            patch(
                "api.routers.discovery.service.add_candidates",
                new=AsyncMock(return_value=result),
            ) as add,
            patch("api.routers.discovery.service.update_run", new=AsyncMock()),
            # The run's notebook decides who may add to it (ADR-029).
            patch(
                "api.routers.discovery.service.get_run",
                new=AsyncMock(
                    return_value={"id": "discovery_run:r1", "notebook": "notebook:n1"}
                ),
            ),
            patch(
                "api.routers.discovery._submit",
                new=AsyncMock(return_value="command:r1"),
            ) as submit,
            # The settings come from the database; this test has none.
            patch(
                "api.routers.discovery._settings",
                new=AsyncMock(return_value=settings()),
            ),
        ):
            plain = client.post(
                "/api/discovery/runs/discovery_run:r1/add",
                json={"urls": ["https://a.example/1"]},
            )
            assert plain.json()["report_command_id"] is None
            submit.assert_not_awaited()
            report = client.post(
                "/api/discovery/runs/discovery_run:r1/add",
                json={"urls": ["https://a.example/1"], "write_report": True},
            )
        add.assert_awaited_with(
            "discovery_run:r1", ["https://a.example/1"], search_host=ANY
        )
        assert report.json()["report_command_id"] == "command:r1"
        submit.assert_awaited_once_with(
            "research_report", {"run_id": "discovery_run:r1"}
        )
        assert (
            client.post(
                "/api/discovery/runs/discovery_run:r1/add", json={"urls": []}
            ).status_code
            == 422
        )


def test_new_commands_are_registered_and_run_once():
    from surreal_commands import registry

    import commands  # noqa: F401

    registered = registry.list_commands()["open_notebook"]
    for name in ("run_watcher", "run_briefing", "discover_sources", "research_report"):
        assert name in registered
        # One attempt only: a retry could add the same items twice.
        assert registered[name].retry_config.max_attempts == 1
