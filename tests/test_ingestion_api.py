"""HTTP surface of connectors, crawl, paste, Takeout, image settings and
re-sync (services patched)."""

import io
import zipfile
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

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


CONNECTOR = {
    "id": "connector:c1",
    "type": "notion",
    "name": "Work",
    "config": {},
    "secret": "gAAAAAB-encrypted-token",
    "status": "ok",
    "account": "Workspace",
    "created": datetime(2026, 6, 1, tzinfo=timezone.utc),
}
SYNC = {
    "id": "connector_sync:s1",
    "notebook": "notebook:n1",
    "connector": "connector:c1",
    "name": "Pages",
    "selection": {"page_ids": ["x"]},
    "auto_sync": True,
    "interval_minutes": 360,
    "max_items": 50,
    "last_status": "never",
}


class TestConnectorsApi:
    def test_types_describe_every_connector(self, client):
        response = client.get("/api/connectors/types")
        assert response.status_code == 200
        types = {item["type"] for item in response.json()}
        assert {"google_drive", "notion", "github", "obsidian", "onedrive"} <= types

    def test_list_never_returns_secrets(self, client):
        with (
            patch(
                "api.routers.connectors.connectors.list_connectors",
                new=AsyncMock(return_value=[CONNECTOR]),
            ),
            patch(
                "api.routers.connectors.connectors.secret_presence",
                return_value={"token": True},
            ),
        ):
            response = client.get("/api/connectors")
        assert response.status_code == 200
        body = response.json()[0]
        assert body["secrets_set"] == {"token": True}
        assert "encrypted-token" not in response.text and "secret" not in body

    def test_create_passes_secrets_and_maps_errors(self, client):
        create = AsyncMock(return_value=CONNECTOR)
        with (
            patch("api.routers.connectors.connectors.create_connector", new=create),
            patch(
                "api.routers.connectors.connectors.secret_presence",
                return_value={"token": True},
            ),
        ):
            response = client.post(
                "/api/connectors",
                json={"type": "notion", "name": "Work", "secrets": {"token": "tok"}},
            )
        assert response.status_code == 200
        assert create.await_args_list[-1].args == (
            "notion",
            "Work",
            {},
            {"token": "tok"},
        )
        assert "tok" not in response.text.replace("token", "")

        with patch(
            "api.routers.connectors.connectors.create_connector",
            new=AsyncMock(side_effect=InvalidInputError("Unknown connector type 'x'")),
        ):
            response = client.post("/api/connectors", json={"type": "x"})
        assert response.status_code == 400

    def test_missing_connector_is_404(self, client):
        with patch(
            "api.routers.connectors.connectors.get_connector",
            new=AsyncMock(side_effect=NotFoundError("Connector not found")),
        ):
            assert client.get("/api/connectors/connector:nope").status_code == 404

    def test_oauth_start_checks_the_redirect(self, client):
        start = AsyncMock(return_value="https://accounts.google.com/o/oauth2/v2/auth?x")
        with patch("api.routers.connectors.connectors.oauth_start", new=start):
            bad = client.post(
                "/api/connectors/connector:c1/oauth/start",
                json={"redirect_uri": "https://evil.example/steal"},
            )
            good = client.post(
                "/api/connectors/connector:c1/oauth/start",
                json={
                    "redirect_uri": "https://nb.example.org/settings/connectors/oauth"
                },
            )
        assert bad.status_code == 400
        assert good.status_code == 200
        assert good.json()["authorization_url"].startswith(
            "https://accounts.google.com"
        )

    def test_add_from_connector_creates_a_sync_and_runs_it(self, client):
        create = AsyncMock(return_value=SYNC)
        with (
            patch("api.routers.connectors.connectors.create_sync", new=create),
            patch(
                "api.routers.connectors.connectors.submit_sync",
                new=AsyncMock(return_value="command:1"),
            ),
            patch(
                "api.routers.connectors.connectors.get_connector",
                new=AsyncMock(return_value=CONNECTOR),
            ),
            patch(
                "api.routers.connectors.schedule_store.get_schedule_for",
                new=AsyncMock(return_value=None),
            ),
        ):
            response = client.post(
                "/api/notebooks/notebook:n1/connector-syncs",
                json={"connector_id": "connector:c1", "selection": {"page_ids": ["x"]}},
            )
        assert response.status_code == 200
        body = response.json()
        assert body["command_id"] == "command:1"
        assert body["connector_type"] == "notion"
        assert create.await_args_list[-1].args[:2] == ("notebook:n1", "connector:c1")


class TestIngestionApi:
    def test_crawl_validates_and_queues(self, client):
        submit = AsyncMock(return_value="command:9")
        with patch("api.routers.ingestion._submit", new=submit):
            ok = client.post(
                "/api/notebooks/notebook:n1/crawl",
                json={
                    "url": "https://docs.example.org/",
                    "max_pages": 5,
                    "mode": "combined",
                },
            )
            metadata = client.post(
                "/api/notebooks/notebook:n1/crawl",
                json={"url": "http://169.254.169.254/latest/"},
            )
            too_deep = client.post(
                "/api/notebooks/notebook:n1/crawl",
                json={"url": "https://docs.example.org/", "max_depth": 9},
            )
        assert ok.status_code == 200 and ok.json() == {"command_id": "command:9"}
        assert submit.await_args_list[-1].args[0] == "crawl_site"
        assert submit.await_args_list[-1].args[1]["combined"] is True
        assert metadata.status_code == 400
        assert too_deep.status_code == 422

    def test_paste_creates_a_text_source(self, client):
        ingest = AsyncMock(return_value="source:p1")
        with patch("api.routers.ingestion.ingest_source", new=ingest):
            response = client.post(
                "/api/notebooks/notebook:n1/paste",
                json={
                    "html": "<h1>Meeting</h1><p><a href='https://x.example'>x</a></p>"
                },
            )
            empty = client.post("/api/notebooks/notebook:n1/paste", json={})
        assert response.status_code == 200
        assert response.json() == {"source_id": "source:p1", "title": "Meeting"}
        kwargs = ingest.await_args_list[-1].kwargs
        assert (
            kwargs["content"].startswith("# Meeting") and kwargs["title"] == "Meeting"
        )
        assert empty.status_code == 400

    def test_takeout_upload(self, client):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("Takeout/NotebookLM/N/Sources/a.txt", "text")
        summary = {
            "notebooks": [{"id": "notebook:t1", "name": "N"}],
            "sources": 1,
            "notes": 0,
            "skipped": [],
        }
        importer = AsyncMock(return_value=summary)
        with patch("api.routers.ingestion.import_takeout", new=importer):
            response = client.post(
                "/api/import/takeout",
                files={"file": ("takeout.zip", buffer.getvalue(), "application/zip")},
            )
        assert response.status_code == 200
        assert response.json()["notebooks"][0]["id"] == "notebook:t1"

    def test_image_settings(self, client):
        settings = SimpleNamespace(
            image_description_model=None, image_local_ocr=True, update=AsyncMock()
        )
        with (
            patch(
                "api.routers.ingestion.ContentSettings.get_instance",
                new=AsyncMock(return_value=settings),
            ),
            patch("api.routers.ingestion.local_ocr_available", return_value=False),
            patch(
                "open_notebook.ai.models.Model.get",
                new=AsyncMock(return_value=SimpleNamespace(type="language")),
            ),
        ):
            got = client.get("/api/ingestion/image-settings")
            put = client.put(
                "/api/ingestion/image-settings",
                json={"image_description_model": "model:v", "image_local_ocr": False},
            )
        assert got.json() == {
            "image_description_model": None,
            "image_local_ocr": True,
            "local_ocr_available": False,
        }
        assert put.json()["image_description_model"] == "model:v"
        assert settings.image_local_ocr is False
        settings.update.assert_awaited()

    def test_check_updates_refuses_uploads(self, client):
        uploaded = {"id": "source:s1", "asset": {"file_path": "/x"}}
        linked = {"id": "source:s2", "asset": {"url": "https://x.example"}}
        submit = AsyncMock(return_value="command:5")
        with (
            patch(
                "api.routers.ingestion.resync._load_source",
                new=AsyncMock(side_effect=[uploaded, linked]),
            ),
            patch("api.routers.ingestion._submit", new=submit),
        ):
            refused = client.post("/api/sources/source:s1/check-updates")
            queued = client.post("/api/sources/source:s2/check-updates")
        assert refused.status_code == 400
        assert queued.json() == {"command_id": "command:5"}
        assert submit.await_args_list[-1].args == (
            "resync_source",
            {"source_id": "source:s2"},
        )

    def test_resync_policy(self, client):
        with patch(
            "api.routers.ingestion.resync.set_policy",
            new=AsyncMock(return_value={"policy": "daily", "next_run_at": None}),
        ) as set_policy:
            response = client.put(
                "/api/notebooks/notebook:n1/resync-policy", json={"policy": "daily"}
            )
            bad = client.put(
                "/api/notebooks/notebook:n1/resync-policy", json={"policy": "hourly"}
            )
        assert response.status_code == 200 and response.json()["policy"] == "daily"
        set_policy.assert_awaited_once_with("notebook:n1", "daily")
        assert bad.status_code == 422

    def test_source_sync_status(self, client):
        source = {
            "id": "source:s2",
            "origin": {"kind": "connector"},
            "check_status": "updated",
            "last_checked_at": datetime(2026, 6, 2, tzinfo=timezone.utc),
        }
        with (
            patch(
                "api.routers.ingestion.resync._load_source",
                new=AsyncMock(return_value=source),
            ),
            patch(
                "api.routers.ingestion.resync.list_changes",
                new=AsyncMock(
                    return_value=[{"changed_ranges": [[0, 4]], "old_length": 4}]
                ),
            ),
        ):
            response = client.get("/api/sources/source:s2/sync")
        body = response.json()
        assert body["can_check"] is True and body["origin_kind"] == "connector"
        assert body["changes"][0]["changed_ranges"] == 1
