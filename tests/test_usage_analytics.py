"""Usage of shared items (migration 60): views per day of share links, widgets
and gallery entries with nothing about the visitor, who opened a notebook
(names only, for its owner), comment activity, and the admin activity page."""

from datetime import datetime, timedelta, timezone
from typing import Any, AsyncIterator, Dict

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from api import auth_login, users
from api.share_links import create_link
from open_notebook.collab import analytics
from tests.accounts_db import PASSWORD, accounts_db, sign_in

__all__ = ["accounts_db"]

TODAY = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)


@pytest.mark.asyncio
async def test_views_are_counted_per_day_and_nothing_else(accounts_db: Any) -> None:
    db = accounts_db
    await db.query("CREATE notebook:nb SET name = 'N', description = ''")
    for _ in range(3):
        await analytics.record_view("share_link", "share_link:a", "notebook:nb", TODAY)
    await analytics.record_view(
        "share_link", "share_link:a", "notebook:nb", TODAY - timedelta(days=1)
    )
    await analytics.record_view("widget", "client_widget:w", "notebook:nb", TODAY)
    rows = await db.query("SELECT * FROM share_view_day ORDER BY day, kind")
    counts = {(r["kind"], r["day"]): r["views"] for r in rows}
    assert counts == {
        ("share_link", "2026-12-09"): 1,
        ("share_link", "2026-12-10"): 3,
        ("widget", "2026-12-10"): 1,
    }
    # Only the count: no address, browser, cookie or time of day.
    for row in rows:
        assert set(row) <= {"id", "kind", "target", "notebook", "day", "views"}


@pytest.mark.asyncio
async def test_a_gallery_entry_is_counted_when_its_link_is_opened(
    accounts_db: Any,
) -> None:
    db = accounts_db
    await db.query(
        "CREATE notebook:nb SET name = 'N', description = '';"
        "CREATE share_link:g SET notebook = notebook:nb, kind = 'notebook',"
        " hint = 'onl_x';"
        "CREATE share_link:plain SET notebook = notebook:nb, kind = 'notebook',"
        " hint = 'onl_y';"
        "CREATE gallery_entry:e SET notebook = notebook:nb, share_link = share_link:g,"
        " title = 'N';"
    )
    await analytics.record_share_link_view("share_link:g", "notebook:nb", TODAY)
    await analytics.record_share_link_view("share_link:plain", "notebook:nb", TODAY)
    rows = await db.query("SELECT kind, target, views FROM share_view_day")
    counts = {(r["kind"], r["target"]): r["views"] for r in rows}
    assert counts == {
        ("share_link", "share_link:g"): 1,
        ("share_link", "share_link:plain"): 1,
        ("gallery", "gallery_entry:e"): 1,
    }


@pytest.mark.asyncio
async def test_counting_never_breaks_the_page(accounts_db: Any) -> None:
    await analytics.record_view("nonsense", "x")  # ignored
    await analytics.record_view("share_link", "")  # ignored
    await analytics.record_visit("", "user:x", "X")  # ignored
    await analytics.record_visit("not a record id ⟩", "user:x", "X")  # swallowed
    rows = await accounts_db.query("SELECT * FROM share_view_day")
    assert rows == []


@pytest.mark.asyncio
async def test_visits_close_together_count_once(accounts_db: Any) -> None:
    db = accounts_db
    await db.query("CREATE notebook:nb SET name = 'N', description = ''")
    await analytics.record_visit("notebook:nb", "user:v", "Vi", TODAY)
    await analytics.record_visit(
        "notebook:nb", "user:v", "Vi", TODAY + timedelta(minutes=5)
    )
    await analytics.record_visit(
        "notebook:nb", "user:v", "Vi", TODAY + timedelta(hours=2)
    )
    rows = await db.query("SELECT * FROM notebook_visit")
    assert len(rows) == 1
    assert rows[0]["visits"] == 2
    assert rows[0]["user_name"] == "Vi"
    assert set(rows[0]) <= {
        "id",
        "notebook",
        "user",
        "user_name",
        "visits",
        "first_at",
        "last_at",
    }


@pytest_asyncio.fixture
async def shared(accounts_db: Any) -> AsyncIterator[Dict[str, Any]]:
    from api.main import app
    from open_notebook.database.repository import ensure_record_id

    db = accounts_db
    await auth_login.create_login("admin", PASSWORD)
    ids = {}
    for name, role in (("ed", "editor"), ("vi", "viewer"), ("out", "editor")):
        user, _ = await users.create_user(name, role, password=PASSWORD)
        ids[name] = user.id
    await db.query(
        "CREATE notebook:alpha SET name = 'Alpha', description = '', owner = $ed;"
        "CREATE notebook_share SET notebook = notebook:alpha, user = $vi, role = 'viewer';",
        {"ed": ensure_record_id(ids["ed"]), "vi": ensure_record_id(ids["vi"])},
    )
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        heads = {n: await sign_in(client, n) for n in ("admin", "ed", "vi", "out")}
        yield {"client": client, "as": heads, "ids": ids, "db": db}


@pytest.mark.asyncio
async def test_share_link_views_reach_the_owners_page(shared: Dict[str, Any]) -> None:
    client: AsyncClient = shared["client"]
    link, token = await create_link(
        "notebook:alpha", "notebook", None, "For the class", None, shared["ids"]["ed"]
    )
    for _ in range(2):
        assert (await client.get(f"/api/shared/{token}")).status_code == 200
    usage = await client.get(
        "/api/notebooks/notebook:alpha/usage-analytics?days=7",
        headers=shared["as"]["ed"],
    )
    assert usage.status_code == 200, usage.text
    body = usage.json()
    assert body["total_views"] == 2
    item = body["items"][0]
    assert item["kind"] == "share_link" and item["label"] == "For the class"
    assert len(item["by_day"]) == 7 and item["by_day"][-1]["count"] == 2


@pytest.mark.asyncio
async def test_who_opened_the_notebook_names_only_and_never_the_owner(
    shared: Dict[str, Any],
) -> None:
    client: AsyncClient = shared["client"]
    for who in ("vi", "ed", "vi"):
        response = await client.get(
            "/api/notebooks/notebook:alpha", headers=shared["as"][who]
        )
        assert response.status_code == 200
    body = (
        await client.get(
            "/api/notebooks/notebook:alpha/usage-analytics", headers=shared["as"]["ed"]
        )
    ).json()
    assert [v["user_name"] for v in body["visitors"]] == ["vi"]
    assert body["visitors"][0]["visits"] == 1  # the second open was moments later
    assert set(body["visitors"][0]) == {
        "user_id",
        "user_name",
        "visits",
        "first_at",
        "last_at",
    }


@pytest.mark.asyncio
async def test_comment_activity_is_counted(shared: Dict[str, Any]) -> None:
    db = shared["db"]
    await db.query(
        "CREATE comment:c1 SET notebook = notebook:alpha, target_kind = 'note',"
        " target_id = 'note:n', body = 'Look', created_by = $vi;"
        "CREATE comment:c2 SET notebook = notebook:alpha, target_kind = 'note',"
        " target_id = 'note:n', body = 'Yes', parent = comment:c1, created_by = $ed;",
        {"vi": shared["ids"]["vi"], "ed": shared["ids"]["ed"]},
    )
    body = (
        await shared["client"].get(
            "/api/notebooks/notebook:alpha/usage-analytics",
            headers=shared["as"]["ed"],
        )
    ).json()
    assert body["total_comments"] == 2
    assert body["threads"] == 1 and body["commenters"] == 2
    assert body["comments_by_day"][-1]["count"] == 2


@pytest.mark.asyncio
async def test_only_the_owner_reads_a_notebooks_usage(shared: Dict[str, Any]) -> None:
    client: AsyncClient = shared["client"]
    path = "/api/notebooks/notebook:alpha/usage-analytics"
    assert (await client.get(path, headers=shared["as"]["vi"])).status_code == 403
    assert (await client.get(path, headers=shared["as"]["out"])).status_code == 404
    assert (await client.get(path, headers=shared["as"]["admin"])).status_code == 200


@pytest.mark.asyncio
async def test_the_activity_page_is_for_admins(shared: Dict[str, Any]) -> None:
    client: AsyncClient = shared["client"]
    await analytics.record_view("widget", "client_widget:w", "notebook:alpha")
    await client.get("/api/notebooks/notebook:alpha", headers=shared["as"]["vi"])
    assert (
        await client.get("/api/admin/activity", headers=shared["as"]["ed"])
    ).status_code == 403
    response = await client.get(
        "/api/admin/activity?days=14", headers=shared["as"]["admin"]
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert len(body["views_by_day"]) == 14
    assert body["totals"]["widget_views"] == 1
    assert body["totals"]["visitors"] == 1
    assert body["totals"]["new_notebooks"] >= 1
    assert body["active_users_by_day"][-1]["count"] >= 1
    top = body["top_notebooks"][0]
    assert top["notebook_id"] == "notebook:alpha" and top["name"] == "Alpha"


def test_day_ranges() -> None:
    assert analytics.clamp_days(None) == 30
    assert analytics.clamp_days(10_000) == analytics.MAX_DAYS
    span = analytics.day_range(3, TODAY.date())
    assert span == ["2026-12-08", "2026-12-09", "2026-12-10"]


@pytest.mark.asyncio
async def test_each_widget_load_is_one_view(shared: Dict[str, Any]) -> None:
    from open_notebook.clients import widgets

    site = "https://docs.example.org"
    widget, key = await widgets.create_widget(
        name="Docs bot", notebook_id="notebook:alpha", allowed_origins=[site]
    )
    client: AsyncClient = shared["client"]
    for _ in range(2):
        response = await client.get(
            "/api/widgets/public/config",
            headers={"X-Widget-Key": key, "Origin": site},
        )
        assert response.status_code == 200, response.text
    body = (
        await client.get(
            "/api/notebooks/notebook:alpha/usage-analytics", headers=shared["as"]["ed"]
        )
    ).json()
    item = body["items"][0]
    assert item["kind"] == "widget" and item["target"] == widget.id
    assert item["label"] == "Docs bot" and item["total"] == 2
