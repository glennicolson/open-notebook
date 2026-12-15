"""Embeddable chat widget: keys, origins, rate limits, usage and the public
endpoints (ADR-041)."""

# Mocks and MCP results are loosely typed; a wrong shape fails the test anyway.
# mypy: disable-error-code="union-attr,index,attr-defined,arg-type,operator"

from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from api.auth import PasswordAuthMiddleware
from api.routers import widgets as widgets_router
from open_notebook.clients import widgets
from open_notebook.clients.answering import Answer, Citation
from open_notebook.clients.rate_limit import SlidingWindowLimiter
from open_notebook.exceptions import (
    AuthenticationError,
    InvalidInputError,
    RateLimitError,
)
from tests.memdb import memory_database

SITE = "https://docs.example.org"


@pytest.fixture(autouse=True)
def _fresh_limiter():
    widgets.limiter.reset()
    yield
    widgets.limiter.reset()


async def _notebook(db):
    await db.query(
        "CREATE notebook:nb SET name = 'Product docs', description = '', archived = false;"
    )


class TestOrigins:
    def test_normalizes_scheme_host_and_default_port(self):
        assert widgets.normalize_origin("HTTPS://Docs.Example.org:443/page") == SITE
        assert (
            widgets.normalize_origin("http://localhost:8080") == "http://localhost:8080"
        )

    @pytest.mark.parametrize(
        "bad",
        ["*", "ftp://example.org", "example.org", "https://user:pw@example.org", ""],
    )
    def test_rejects_non_origins(self, bad):
        with pytest.raises(InvalidInputError):
            widgets.normalize_origin(bad)

    def test_needs_at_least_one_origin(self):
        with pytest.raises(InvalidInputError):
            widgets.normalize_origins([" "])


class TestKeys:
    def test_keys_are_random_prefixed_and_hashed(self):
        a, b = widgets.generate_widget_key(), widgets.generate_widget_key()
        assert a != b and a.startswith("onw_")
        assert widgets.is_well_formed_key(a)
        assert widgets.hash_widget_key(a) != a
        assert not widgets.is_well_formed_key("onw_short")


@pytest.mark.asyncio
async def test_create_authenticate_and_revoke():
    async with memory_database() as db:
        await _notebook(db)
        widget, key = await widgets.create_widget(
            name="Docs bot", notebook_id="notebook:nb", allowed_origins=[SITE + "/"]
        )
        rows = await db.query("SELECT * FROM client_widget")
        assert key not in str(rows)  # only the hash is stored
        assert widget.allowed_origins == [SITE]
        assert widget.notebook_name == "Product docs"

        found = await widgets.authenticate(key, SITE)
        assert found.id == widget.id

        for bad_key, origin in [
            (key, "https://evil.example.net"),
            (widgets.generate_widget_key(), SITE),
            (key, None),
            ("not-a-key", SITE),
        ]:
            with pytest.raises(AuthenticationError):
                await widgets.authenticate(bad_key, origin)

        rotated, new_key = await widgets.rotate_key(widget.id)
        with pytest.raises(AuthenticationError):
            await widgets.authenticate(key, SITE)
        assert (await widgets.authenticate(new_key, SITE)).id == widget.id

        await widgets.delete_widget(widget.id)
        with pytest.raises(AuthenticationError):
            await widgets.authenticate(new_key, SITE)


@pytest.mark.asyncio
async def test_deleting_the_notebook_deletes_its_widgets():
    async with memory_database() as db:
        await _notebook(db)
        await widgets.create_widget(
            name="Docs bot", notebook_id="notebook:nb", allowed_origins=[SITE]
        )
        await db.query("DELETE notebook:nb")
        assert await widgets.list_widgets() == []


@pytest.mark.asyncio
async def test_usage_counter_and_daily_cap():
    async with memory_database() as db:
        await _notebook(db)
        widget, _ = await widgets.create_widget(
            name="Docs bot",
            notebook_id="notebook:nb",
            allowed_origins=[SITE],
            daily_limit=2,
        )
        await widgets.record_use(widget, "2026-12-15")
        await widgets.record_use(widget, "2026-12-15")
        widget = await widgets.get_widget(widget.id)
        assert widget.usage_count == 2
        assert widget.used_today("2026-12-15") == 2
        with pytest.raises(RateLimitError):
            widgets.enforce_rate_limits(widget, "198.51.100.7", "2026-12-15")
        # A new day starts a new count; the total keeps growing.
        await widgets.record_use(widget, "2026-12-16")
        widget = await widgets.get_widget(widget.id)
        assert widget.usage_count == 3
        assert widget.used_today("2026-12-16") == 1
        widgets.enforce_rate_limits(widget, "198.51.100.7", "2026-12-16")


def test_per_minute_limits_per_widget_and_per_visitor():
    widget = widgets.Widget(
        id="client_widget:w",
        name="w",
        notebook="notebook:nb",
        key_hint="abcd",
        rate_limit_per_minute=8,
    )
    for _ in range(widgets.PER_VISITOR_PER_MINUTE):
        widgets.enforce_rate_limits(widget, "198.51.100.7", "d")
    with pytest.raises(RateLimitError) as caught:
        widgets.enforce_rate_limits(widget, "198.51.100.7", "d")
    assert caught.value.retry_after and caught.value.retry_after > 0
    # Another visitor still gets through until the widget-wide limit (8).
    widgets.enforce_rate_limits(widget, "198.51.100.8", "d")
    with pytest.raises(RateLimitError):
        widgets.enforce_rate_limits(widget, "198.51.100.9", "d")


def test_sliding_window_frees_up_after_the_window():
    now = [0.0]
    limiter = SlidingWindowLimiter(clock=lambda: now[0])
    assert limiter.check("k", 1) == 0
    assert limiter.check("k", 1) > 0
    now[0] = 61.0
    assert limiter.check("k", 1) == 0


# --- HTTP ------------------------------------------------------------------


@pytest.fixture
def client():
    from api.main import app

    return TestClient(app)


def test_public_paths_are_the_only_login_exemptions(client):
    from api.main import app

    auth = [m for m in app.user_middleware if m.cls is PasswordAuthMiddleware][0]
    excluded = auth.kwargs["excluded_paths"]
    for path in widgets_router.PUBLIC_WIDGET_PATHS:
        assert path in excluded
    assert "/api/widgets" not in excluded


def test_management_needs_the_login(client):
    from api.auth_login import SOURCE_DATABASE, LoginConfig

    on = LoginConfig(
        source=SOURCE_DATABASE, username="t", password_hash="x", session_secret="s"
    )
    with patch("api.auth.get_login_config", AsyncMock(return_value=on)):
        assert client.get("/api/widgets").status_code == 401
        # The public chat does not ask for the login, only for a widget key.
        response = client.post(
            "/api/widgets/public/chat",
            json={"message": "hi"},
            headers={"Origin": SITE},
        )
        assert response.status_code == 401
        assert response.json()["detail"] == "This chat widget is not available here"


def test_widget_script_is_served(client):
    response = client.get("/widget.js")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/javascript")
    assert "data-widget-key" in response.text


def test_preflight_answers_any_origin_without_credentials(client):
    response = client.options(
        "/api/widgets/public/chat",
        headers={
            "Origin": SITE,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type,x-widget-key",
        },
    )
    assert response.status_code == 204
    assert response.headers["access-control-allow-origin"] == SITE
    assert "x-widget-key" in response.headers["access-control-allow-headers"]
    assert "access-control-allow-credentials" not in response.headers


def test_public_chat_end_to_end(client):
    widget = widgets.Widget(
        id="client_widget:w",
        name="w",
        notebook="notebook:nb",
        key_hint="abcd",
        allowed_origins=[SITE],
        notebook_name="Product docs",
    )
    answer = Answer(
        answer="Reset it from the menu [source:abc]. Unknown [source:zzz].",
        citations=[
            Citation(ref="source:abc", kind="source", id="source:abc", title="Manual")
        ],
        context_items=1,
    )
    with (
        patch(
            "api.routers.widgets.widgets.authenticate", AsyncMock(return_value=widget)
        ) as auth,
        patch(
            "api.routers.widgets.answer_question", AsyncMock(return_value=answer)
        ) as ask,
        patch("api.routers.widgets.widgets.record_use", AsyncMock()) as used,
    ):
        response = client.post(
            "/api/widgets/public/chat",
            json={
                "message": "How do I reset?",
                "history": [{"role": "user", "content": "hello"}],
            },
            headers={"Origin": SITE, "X-Widget-Key": "onw_" + "a" * 43},
        )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["answer"] == "Reset it from the menu [1]. Unknown."
    assert body["citations"] == [{"number": 1, "title": "Manual"}]
    assert "source:" not in response.text  # no record ids reach a visitor
    assert response.headers["access-control-allow-origin"] == SITE
    auth.assert_awaited_once_with("onw_" + "a" * 43, SITE)
    # Read-only and scoped: the widget's own notebook, nothing else.
    assert ask.await_args.args == ("How do I reset?", ["notebook:nb"])
    assert ask.await_args.kwargs["feature"] == "widget"
    used.assert_awaited_once()


def test_public_chat_rate_limited_answers_429(client):
    widget = widgets.Widget(
        id="client_widget:w",
        name="w",
        notebook="notebook:nb",
        key_hint="abcd",
        allowed_origins=[SITE],
        rate_limit_per_minute=1,
    )
    answer = Answer(answer="ok", citations=[], context_items=0)
    with (
        patch(
            "api.routers.widgets.widgets.authenticate", AsyncMock(return_value=widget)
        ),
        patch("api.routers.widgets.answer_question", AsyncMock(return_value=answer)),
        patch("api.routers.widgets.widgets.record_use", AsyncMock()),
    ):
        headers = {"Origin": SITE, "X-Widget-Key": "onw_" + "a" * 43}
        assert (
            client.post(
                "/api/widgets/public/chat", json={"message": "a"}, headers=headers
            ).status_code
            == 200
        )
        limited = client.post(
            "/api/widgets/public/chat", json={"message": "b"}, headers=headers
        )
    assert limited.status_code == 429
    assert int(limited.headers["retry-after"]) > 0
    assert limited.headers["access-control-allow-origin"] == SITE


def test_create_returns_key_once_and_embed_snippet(client):
    widget = widgets.Widget(
        id="client_widget:w",
        name="Docs",
        notebook="notebook:nb",
        key_hint="wxyz",
        allowed_origins=[SITE],
    )
    with patch(
        "api.routers.widgets.widgets.create_widget",
        AsyncMock(return_value=(widget, "onw_" + "k" * 43)),
    ):
        response = client.post(
            "/api/widgets",
            json={
                "name": "Docs",
                "notebook_id": "notebook:nb",
                "allowed_origins": [SITE],
            },
        )
    assert response.status_code == 201
    body = response.json()
    assert body["key"] == "onw_" + "k" * 43
    assert 'data-widget-key="onw_' in body["embed_snippet"]
    assert "/widget.js" in body["embed_snippet"]
    with patch(
        "api.routers.widgets.widgets.list_widgets", AsyncMock(return_value=[widget])
    ):
        listed = client.get("/api/widgets").json()
    assert "key" not in listed[0]
