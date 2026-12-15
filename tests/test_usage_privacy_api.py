"""The usage, privacy and metrics endpoints (ADR-020)."""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.metrics import install_metrics
from api.routers._usage_shared import resolve_range
from open_notebook.exceptions import InvalidInputError
from open_notebook.observability import local_only, metrics, recorder, store
from open_notebook.observability import settings as privacy_settings


@pytest.fixture
def client():
    from api.main import app

    return TestClient(app)


def _row(**overrides):
    row = {
        "day": "2026-03-01",
        "provider": "ollama",
        "model": "llama3",
        "feature": "chat",
        "kind": "llm",
        "calls": 2,
        "input_tokens": 100,
        "output_tokens": 40,
        "latency_ms_total": 300.0,
        "errors": 0,
        "estimated_calls": 0,
    }
    row.update(overrides)
    return row


# --- date range ------------------------------------------------------------


def test_range_defaults_to_the_last_30_days():
    start, end = resolve_range(None, None)
    assert timedelta(days=29, hours=23) < end - start <= timedelta(days=30, seconds=1)
    assert end.tzinfo is not None


def test_bare_end_date_is_inclusive():
    start, end = resolve_range("2026-03-01", "2026-03-02")
    assert start == datetime(2026, 3, 1, tzinfo=timezone.utc)
    assert end == datetime(2026, 3, 3, tzinfo=timezone.utc)


def test_datetimes_are_normalised_to_utc():
    start, end = resolve_range("2026-03-01T10:00:00+02:00", "2026-03-01T12:00:00Z")
    assert start == datetime(2026, 3, 1, 8, tzinfo=timezone.utc)
    assert end == datetime(2026, 3, 1, 12, tzinfo=timezone.utc)


@pytest.mark.parametrize(
    "start,end",
    [("yesterday", None), (None, "2026-13-45"), ("2026-03-02", "2026-03-01T00:00:00")],
)
def test_bad_ranges_are_invalid_input(start, end):
    with pytest.raises(InvalidInputError):
        resolve_range(start, end)


# --- GET /api/usage/summary -------------------------------------------------


def test_usage_summary_groups_by_day_model_and_feature(client):
    rows = [
        _row(),
        _row(day="2026-03-02", feature="ask", calls=1, errors=1, latency_ms_total=50.0),
        _row(
            provider="openai",
            model="text-embedding-3-small",
            kind="embedding",
            feature="embedding",
            calls=5,
            input_tokens=900,
            output_tokens=0,
            estimated_calls=5,
            latency_ms_total=500.0,
        ),
    ]
    query = AsyncMock(return_value=rows)
    with patch.object(store, "repo_query", query):
        response = client.get(
            "/api/usage/summary", params={"start": "2026-03-01", "end": "2026-03-02"}
        )

    assert response.status_code == 200
    body = response.json()
    assert body["totals"] == {
        "calls": 8,
        "input_tokens": 1100,
        "output_tokens": 80,
        "errors": 1,
        "estimated_calls": 5,
        "avg_latency_ms": 106.2,
    }
    assert [d["day"] for d in body["by_day"]] == ["2026-03-01", "2026-03-02"]
    assert body["by_day"][0]["calls"] == 7
    assert [(m["provider"], m["model"], m["calls"]) for m in body["by_model"]] == [
        ("openai", "text-embedding-3-small", 5),
        ("ollama", "llama3", 3),
    ]
    assert [f["feature"] for f in body["by_feature"]] == ["embedding", "chat", "ask"]

    sql, params = query.call_args.args
    # Every value is bound; refused calls are not usage.
    assert "$start" in sql and "$end" in sql and "$kinds" in sql
    assert "blocked = false" in sql
    assert params["start"] == datetime(2026, 3, 1, tzinfo=timezone.utc)
    assert params["end"] == datetime(2026, 3, 3, tzinfo=timezone.utc)
    assert params["kinds"] == ["llm", "embedding", "tts", "stt", "image", "reranker"]


def test_usage_summary_of_nothing_is_zeroes(client):
    with patch.object(store, "repo_query", AsyncMock(return_value=[])):
        body = client.get("/api/usage/summary").json()
    assert body["totals"]["calls"] == 0
    assert body["totals"]["avg_latency_ms"] == 0
    assert body["by_day"] == [] and body["by_model"] == []


def test_usage_summary_rejects_a_bad_date(client):
    response = client.get("/api/usage/summary", params={"start": "last week"})
    assert response.status_code == 400
    assert "start" in response.json()["detail"]


def test_usage_summary_hides_internal_errors(client):
    with patch.object(
        store, "repo_query", AsyncMock(side_effect=RuntimeError("secret detail"))
    ):
        response = client.get("/api/usage/summary")
    assert response.status_code == 500
    assert "secret detail" not in response.text


# --- GET /api/usage/events ---------------------------------------------------


def _event(**overrides):
    event = {
        "id": "usage_event:abc",
        "created": datetime(2026, 3, 1, 12, tzinfo=timezone.utc),
        "kind": "llm",
        "feature": "chat",
        "provider": "ollama",
        "model": "llama3",
        "input_tokens": 10,
        "output_tokens": 5,
        "tokens_estimated": False,
        "latency_ms": 120.5,
        "success": True,
        "blocked": False,
        "dest_host": "127.0.0.1",
        "dest_is_local": True,
        "egress": True,
        "chars_sent": 40,
        "bytes_sent": 40,
        "content_hash": "0123456789abcdef",
        "notebook_id": "notebook:1",
    }
    event.update(overrides)
    return event


def test_usage_events_are_paged_and_filtered(client):
    query = AsyncMock(side_effect=[[{"total": 73}], [_event()]])
    with patch.object(store, "repo_query", query):
        response = client.get(
            "/api/usage/events",
            params={
                "limit": 10,
                "offset": 20,
                "provider": "ollama",
                "feature": "chat",
                "kind": "llm",
            },
        )
    assert response.status_code == 200
    body = response.json()
    assert (body["total"], body["limit"], body["offset"]) == (73, 10, 20)
    (event,) = body["events"]
    assert event["id"] == "usage_event:abc"
    assert event["created"].startswith("2026-03-01T12:00:00")
    assert event["error_class"] is None

    sql, params = query.call_args_list[1].args
    assert "ORDER BY created DESC LIMIT $limit START $offset" in sql
    assert "provider = $provider" in sql and "feature = $feature" in sql
    assert params["limit"] == 10 and params["offset"] == 20
    assert params["provider"] == "ollama" and params["kinds"] == ["llm"]
    # Filter values never appear in the query text.
    assert "ollama" not in sql and "chat" not in sql


def test_usage_events_default_to_model_calls_only(client):
    query = AsyncMock(side_effect=[[], []])
    with patch.object(store, "repo_query", query):
        body = client.get("/api/usage/events").json()
    assert body == {"events": [], "total": 0, "limit": 50, "offset": 0}
    assert query.call_args_list[0].args[1]["kinds"] == list(store.MODEL_KINDS)


@pytest.mark.parametrize("params", [{"limit": 0}, {"limit": 201}, {"offset": -1}])
def test_usage_events_validate_paging(client, params):
    assert client.get("/api/usage/events", params=params).status_code == 422


# --- privacy status and settings ---------------------------------------------


def _settings(**overrides):
    fields = {
        "local_only_mode": False,
        "usage_tracking_enabled": True,
        "usage_retention_days": 90,
    }
    settings = SimpleNamespace(**{**fields, **overrides})
    settings.update = AsyncMock(return_value=settings)
    return settings


def _patch_settings(settings):
    return patch.object(
        privacy_settings.ContentSettings,
        "get_instance",
        new=AsyncMock(return_value=settings),
    )


def test_privacy_status_reports_the_stored_setting(client):
    with _patch_settings(_settings(local_only_mode=True)):
        body = client.get("/api/privacy/status").json()
    assert body["local_only"] is True
    assert body["local_only_locked"] is False
    assert body["local_only_env_var"] == "OPEN_NOTEBOOK_LOCAL_ONLY"
    assert body["recording_enabled"] is True
    assert body["retention_days"] == 90
    # Reading the status also refreshes the flag the model guard uses.
    assert local_only.local_only_cached() is True


def test_privacy_status_shows_the_env_lock(client, monkeypatch):
    monkeypatch.setenv(local_only.LOCAL_ONLY_ENV, "true")
    monkeypatch.setenv(recorder.TRACKING_ENV, "false")
    monkeypatch.setenv(
        "OPEN_NOTEBOOK_LOCAL_ONLY_ALLOWED_HOSTS", "llm.corp.example, .lan"
    )
    with _patch_settings(_settings(local_only_mode=False)):
        body = client.get("/api/privacy/status").json()
    assert body["local_only"] is True
    assert body["local_only_locked"] is True
    assert body["recording_enabled"] is False
    assert body["recording_locked"] is True
    assert body["allowed_hosts"] == ["llm.corp.example", ".lan"]


def test_settings_from_before_the_fields_existed_read_as_defaults(client):
    settings = _settings(
        local_only_mode=None, usage_tracking_enabled=None, usage_retention_days=None
    )
    with _patch_settings(settings):
        body = client.get("/api/privacy/status").json()
    assert body["local_only"] is False
    assert body["recording_enabled"] is True
    assert body["retention_days"] == 90


def test_turning_local_only_on_is_saved_and_takes_effect_at_once(client):
    settings = _settings()
    with _patch_settings(settings):
        response = client.put("/api/privacy/settings", json={"local_only_mode": True})
    assert response.status_code == 200
    assert response.json()["local_only"] is True
    assert settings.local_only_mode is True
    settings.update.assert_awaited_once()
    assert local_only.local_only_cached() is True


def test_env_forced_local_only_cannot_be_turned_off(client, monkeypatch):
    monkeypatch.setenv(local_only.LOCAL_ONLY_ENV, "1")
    settings = _settings(local_only_mode=True)
    with _patch_settings(settings):
        response = client.put("/api/privacy/settings", json={"local_only_mode": False})
    assert response.status_code == 422
    assert "OPEN_NOTEBOOK_LOCAL_ONLY" in response.json()["detail"]
    settings.update.assert_not_awaited()
    assert settings.local_only_mode is True


def test_env_disabled_recording_cannot_be_turned_on(client, monkeypatch):
    monkeypatch.setenv(recorder.TRACKING_ENV, "off")
    settings = _settings(usage_tracking_enabled=False)
    with _patch_settings(settings):
        response = client.put("/api/privacy/settings", json={"recording_enabled": True})
    assert response.status_code == 422
    settings.update.assert_not_awaited()


def test_recording_and_retention_can_be_changed(client):
    settings = _settings()
    with _patch_settings(settings):
        response = client.put(
            "/api/privacy/settings",
            json={"recording_enabled": False, "retention_days": 14},
        )
    assert response.status_code == 200
    body = response.json()
    assert body["recording_enabled"] is False
    assert body["retention_days"] == 14
    assert settings.local_only_mode is False  # untouched


@pytest.mark.parametrize("days", [0, -5, 100000])
def test_retention_out_of_range_is_rejected(client, days):
    settings = _settings()
    with _patch_settings(settings):
        response = client.put("/api/privacy/settings", json={"retention_days": days})
    assert response.status_code == 400
    settings.update.assert_not_awaited()


# --- privacy summary and ledger ----------------------------------------------


def test_privacy_summary_totals_per_host(client):
    seen = datetime(2026, 3, 1, 12, tzinfo=timezone.utc)
    rows = [
        {
            "dest_host": "api.openai.com",
            "provider": "openai",
            "dest_is_local": False,
            "requests": 4,
            "bytes_sent": 4000,
            "last_seen": seen,
        },
        {
            "dest_host": "api.openai.com",
            "provider": "openai-compatible",
            "dest_is_local": False,
            "requests": 1,
            "bytes_sent": 500,
            "last_seen": seen + timedelta(hours=1),
        },
        {
            "dest_host": "127.0.0.1",
            "provider": "ollama",
            "dest_is_local": True,
            "requests": 10,
            "bytes_sent": 90000,
            "last_seen": seen,
        },
    ]
    query = AsyncMock(side_effect=[rows, [{"total": 3}]])
    with patch.object(store, "repo_query", query):
        response = client.get("/api/privacy/summary", params={"days": 30})
    assert response.status_code == 200
    body = response.json()
    assert (body["requests"], body["bytes_sent"]) == (15, 94500)
    assert (body["external_requests"], body["external_bytes_sent"]) == (5, 4500)
    assert (body["local_requests"], body["local_bytes_sent"]) == (10, 90000)
    assert body["blocked_requests"] == 3
    # External hosts first.
    assert [h["host"] for h in body["hosts"]] == ["api.openai.com", "127.0.0.1"]
    external = body["hosts"][0]
    assert external["providers"] == ["openai", "openai-compatible"]
    assert external["requests"] == 5
    assert external["last_seen"].startswith("2026-03-01T13:00:00")

    sql, params = query.call_args_list[0].args
    assert "egress = true" in sql
    assert timedelta(days=29, hours=23) < params["end"] - params["start"]


def test_privacy_ledger_filters_local_or_external(client):
    query = AsyncMock(side_effect=[[{"total": 1}], [_event(kind="fetch")]])
    with patch.object(store, "repo_query", query):
        response = client.get(
            "/api/privacy/ledger",
            params={"destination": "external", "provider": "jina"},
        )
    assert response.status_code == 200
    assert response.json()["total"] == 1
    sql, params = query.call_args_list[1].args
    assert "dest_is_local = $is_local" in sql
    assert params["is_local"] is False
    assert params["provider"] == "jina"
    # The ledger is egress plus refused attempts, of every kind.
    assert "(egress = true OR blocked = true)" in sql
    assert "kinds" not in params


def test_privacy_ledger_unfiltered_has_no_locality_clause(client):
    query = AsyncMock(side_effect=[[], []])
    with patch.object(store, "repo_query", query):
        assert client.get("/api/privacy/ledger").status_code == 200
    assert "dest_is_local" not in query.call_args_list[0].args[0]


def test_privacy_ledger_rejects_an_unknown_destination(client):
    response = client.get("/api/privacy/ledger", params={"destination": "mars"})
    assert response.status_code == 422


# --- GET /metrics --------------------------------------------------------------


def _metrics_app(enabled: bool) -> TestClient:
    app = FastAPI()

    @app.get("/api/things/{thing_id}")
    async def thing(thing_id: str):
        return {"id": thing_id}

    install_metrics(app, enabled=enabled)
    return TestClient(app)


@pytest.fixture
def clean_registry():
    metrics.registry.reset()
    yield
    metrics.registry.reset()


def test_metrics_are_off_by_default(monkeypatch):
    monkeypatch.delenv(metrics.METRICS_ENV, raising=False)
    assert metrics.metrics_enabled() is False
    assert _metrics_app(enabled=False).get("/metrics").status_code == 404


def test_default_app_does_not_serve_metrics(client, monkeypatch):
    """The real app is built without the flag in tests: /metrics is a 404."""
    assert client.get("/metrics").status_code == 404


@pytest.mark.parametrize("value", ["true", "1", "on", "YES"])
def test_env_flag_enables_metrics(monkeypatch, value):
    monkeypatch.setenv(metrics.METRICS_ENV, value)
    assert metrics.metrics_enabled() is True


def test_metrics_expose_requests_jobs_and_model_calls(clean_registry):
    client = _metrics_app(enabled=True)
    client.get("/api/things/secret-id-123")
    client.get("/api/things/another-id")
    client.get("/nope")
    recorder.record_event(
        recorder.PendingEvent(
            kind="llm",
            provider="ollama",
            feature="chat",
            dest_host="127.0.0.1",
            input_tokens=12,
            output_tokens=4,
        )
    )

    recent = [
        {
            "kind": "embedding",
            "provider": "openai",
            "dest_is_local": False,
            "success": True,
            "blocked": False,
            "total": 7,
        }
    ]
    with (
        patch.object(
            store,
            "job_counts_by_status",
            AsyncMock(return_value={"completed": 5, "failed": 1}),
        ),
        patch.object(store, "recent_event_counts", AsyncMock(return_value=recent)),
    ):
        response = client.get("/metrics")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/plain; version=0.0.4")
    text = response.text
    assert (
        'open_notebook_http_requests_total{method="GET",'
        'path="/api/things/{thing_id}",status="200"} 2'
    ) in text
    assert 'path="unmatched",status="404"} 1' in text
    # Ids never become label values.
    assert "secret-id-123" not in text
    assert "# TYPE open_notebook_http_request_duration_seconds histogram" in text
    assert (
        'open_notebook_http_request_duration_seconds_count{method="GET",'
        'path="/api/things/{thing_id}"} 2'
    ) in text
    assert 'le="+Inf"' in text
    assert 'open_notebook_jobs{status="completed"} 5' in text
    assert 'open_notebook_jobs{status="failed"} 1' in text
    assert (
        'open_notebook_model_calls_total{feature="chat",kind="llm",'
        'provider="ollama",status="ok"} 1'
    ) in text
    assert (
        'open_notebook_model_tokens_total{direction="input",provider="ollama"} 12'
    ) in text
    assert (
        'open_notebook_usage_events{kind="embedding",local="false",'
        'provider="openai",status="ok"} 7'
    ) in text


def test_metrics_survive_an_unreachable_database(clean_registry):
    client = _metrics_app(enabled=True)
    with (
        patch.object(
            store, "job_counts_by_status", AsyncMock(side_effect=RuntimeError("down"))
        ),
        patch.object(
            store, "recent_event_counts", AsyncMock(side_effect=RuntimeError("down"))
        ),
    ):
        response = client.get("/metrics")
    assert response.status_code == 200
    assert "open_notebook_jobs" not in response.text


def test_label_values_are_escaped():
    lines = metrics.render_gauge("m", "help", [({"a": 'x"y\\z\nw'}, 1)])
    assert lines[-1] == 'm{a="x\\"y\\\\z\\nw"} 1'


def test_histogram_buckets_are_cumulative(clean_registry):
    metrics.observe_http_request("GET", "/x", 200, 0.02)
    metrics.observe_http_request("GET", "/x", 200, 3.0)
    text = metrics.render_metrics()
    assert 'le="0.01"} 0' in text
    assert 'le="0.05"} 1' in text
    assert 'le="2.5"} 1' in text
    assert 'le="5"} 2' in text
    assert 'le="+Inf"} 2' in text


def test_metrics_require_the_password_when_one_is_set(monkeypatch):
    """/metrics is not on the auth middleware's public list."""
    from api.auth import PasswordAuthMiddleware

    app = FastAPI()
    install_metrics(app, enabled=True)
    monkeypatch.setenv("OPEN_NOTEBOOK_PASSWORD", "s3cret-test-value")
    app.add_middleware(PasswordAuthMiddleware)
    response = TestClient(app).get("/metrics")
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_usage_summary_counts_image_and_reranker_calls():
    """Both model kinds added by the outputs and chat batches are counted."""
    from datetime import datetime, timedelta, timezone

    from open_notebook.observability import store
    from tests.memdb import memory_database

    now = datetime.now(timezone.utc)
    async with memory_database() as db:
        for kind, model in (
            ("image", "gpt-image-1"),
            ("reranker", "rerank-v3.5"),
            ("llm", "gpt-test"),
            ("fetch", "-"),  # not a model call: left out
        ):
            await db.query(
                "CREATE usage_event SET created = $now, kind = $kind, "
                "provider = 'openai', model = $model, feature = 'test', "
                "success = true, blocked = false, latency_ms = 5, "
                "dest_host = 'api.example.com', dest_is_local = false",
                {"now": now, "kind": kind, "model": model},
            )
        summary = await store.usage_summary(
            now - timedelta(hours=1), now + timedelta(hours=1)
        )
    assert {item["kind"] for item in summary["by_model"]} == {
        "image",
        "reranker",
        "llm",
    }
