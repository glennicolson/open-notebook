"""Nested folders (collections with a parent, ADR-044) on an embedded database."""

from typing import Any, AsyncIterator, Dict

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from api import auth_login, users
from open_notebook.domain import organization
from open_notebook.exceptions import ConflictError, InvalidInputError
from tests.accounts_db import PASSWORD, accounts_db, sign_in

__all__ = ["accounts_db"]


@pytest_asyncio.fixture
async def db(accounts_db: Any) -> AsyncIterator[Any]:
    await accounts_db.query(
        "CREATE notebook:n1 SET name = 'One', description = '';"
        "CREATE notebook:n2 SET name = 'Two', description = '';"
    )
    yield accounts_db


@pytest.mark.asyncio
async def test_folders_nest_and_names_are_unique_per_parent(db: Any) -> None:
    research = await organization.create_collection("Research")
    physics = await organization.create_collection("Physics", parent_id=research["id"])
    assert physics["parent_id"] == research["id"]
    # The same name elsewhere is fine; twice in one folder is not.
    await organization.create_collection("Physics")
    with pytest.raises(ConflictError):
        await organization.create_collection("Physics", parent_id=research["id"])
    with pytest.raises(ConflictError):
        await organization.create_collection("Research")

    path = await organization.collection_path(physics["id"])
    assert [p["name"] for p in path] == ["Research", "Physics"]


@pytest.mark.asyncio
async def test_a_folder_cannot_go_inside_itself(db: Any) -> None:
    a = await organization.create_collection("A")
    b = await organization.create_collection("B", parent_id=a["id"])
    c = await organization.create_collection("C", parent_id=b["id"])
    for target in (a["id"], b["id"], c["id"]):
        with pytest.raises(InvalidInputError):
            await organization.update_collection(a["id"], parent_id=target, move=True)
    moved = await organization.update_collection(c["id"], parent_id=None, move=True)
    assert moved["parent_id"] is None


@pytest.mark.asyncio
async def test_nesting_depth_is_capped(db: Any) -> None:
    parent = None
    for level in range(organization.MAX_FOLDER_DEPTH):
        folder = await organization.create_collection(f"L{level}", parent_id=parent)
        parent = folder["id"]
    with pytest.raises(InvalidInputError):
        await organization.create_collection("Too deep", parent_id=parent)


@pytest.mark.asyncio
async def test_deleting_a_folder_moves_its_subfolders_up(db: Any) -> None:
    top = await organization.create_collection("Top")
    middle = await organization.create_collection("Middle", parent_id=top["id"])
    leaf = await organization.create_collection("Leaf", parent_id=middle["id"])
    await organization.delete_collection(middle["id"])
    assert (await organization.get_collection(leaf["id"]))["parent_id"] == top["id"]


@pytest.mark.asyncio
async def test_moving_a_notebook_between_folders(db: Any) -> None:
    a = await organization.create_collection("A", notebook_ids=["notebook:n1"])
    b = await organization.create_collection("B")
    await organization.move_notebook("notebook:n1", b["id"], a["id"])
    assert (await organization.get_collection(a["id"]))["notebook_ids"] == []
    assert (await organization.get_collection(b["id"]))["notebook_ids"] == [
        "notebook:n1"
    ]
    # Moving it again where it already is changes nothing.
    await organization.move_notebook("notebook:n1", b["id"], None)
    assert (await organization.get_collection(b["id"]))["notebook_ids"] == [
        "notebook:n1"
    ]
    await organization.move_notebook("notebook:n1", None, b["id"])
    assert (await organization.get_collection(b["id"]))["notebook_ids"] == []


@pytest_asyncio.fixture
async def api(db: Any) -> AsyncIterator[Dict[str, Any]]:
    from api.main import app
    from open_notebook.database.repository import ensure_record_id

    await auth_login.create_login("admin", PASSWORD)
    ed, _ = await users.create_user("ed", "editor", password=PASSWORD)
    await users.create_user("vi", "viewer", password=PASSWORD)
    await db.query(
        "UPDATE notebook:n1 SET owner = $ed", {"ed": ensure_record_id(ed.id)}
    )
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as c:
        yield {"client": c, "ed": await sign_in(c, "ed"), "vi": await sign_in(c, "vi")}


@pytest.mark.asyncio
async def test_folder_api(api: Dict[str, Any]) -> None:
    client, ed = api["client"], api["ed"]
    top = (
        await client.post("/api/collections", json={"name": "Top"}, headers=ed)
    ).json()
    sub = (
        await client.post(
            "/api/collections", json={"name": "Sub", "parent_id": top["id"]}, headers=ed
        )
    ).json()
    assert sub["parent_id"] == top["id"]

    r = await client.post(
        f"/api/collections/{top['id']}/move", json={"parent_id": sub["id"]}, headers=ed
    )
    assert r.status_code == 400

    r = await client.post(
        f"/api/collections/{sub['id']}/notebooks",
        json={"notebook_id": "notebook:n1"},
        headers=ed,
    )
    assert r.status_code == 200 and r.json()["notebook_ids"] == ["notebook:n1"]
    r = await client.post(
        f"/api/collections/{top['id']}/notebooks",
        json={"notebook_id": "notebook:n1", "from_collection_id": sub["id"]},
        headers=ed,
    )
    assert r.json()["notebook_ids"] == ["notebook:n1"]

    # A notebook Ed cannot see cannot be dragged anywhere.
    r = await client.post(
        f"/api/collections/{top['id']}/notebooks",
        json={"notebook_id": "notebook:n2"},
        headers=ed,
    )
    assert r.status_code == 404
    # Viewers cannot rearrange folders.
    r = await client.post(
        f"/api/collections/{sub['id']}/move",
        json={"parent_id": None},
        headers=api["vi"],
    )
    assert r.status_code == 403

    path = (await client.get(f"/api/collections/{sub['id']}/path", headers=ed)).json()
    assert [p["name"] for p in path] == ["Top", "Sub"]
    r = await client.delete(
        f"/api/collections/{top['id']}/notebooks/notebook:n1", headers=ed
    )
    assert r.status_code == 200
    listed = {
        c["id"]: c for c in (await client.get("/api/collections", headers=ed)).json()
    }
    assert listed[top["id"]]["notebook_ids"] == []


@pytest.mark.asyncio
async def test_migration_59_round_trip_keeps_collection_names_unique() -> None:
    """Up: names unique per parent. Down: unique across the instance again."""
    from surrealdb import AsyncSurreal

    from open_notebook.database.async_migrate import AsyncMigrationManager

    manager = AsyncMigrationManager()
    # Migration 59 by its content: the list skips a number, so not by position.
    index = next(
        i for i, m in enumerate(manager.up_migrations) if "gallery_entry" in m.sql
    )
    assert "gallery_entry" in manager.down_migrations[index].sql
    db: Any
    async with AsyncSurreal("mem://") as db:
        await db.use("test", "test")
        for migration in manager.up_migrations[: index + 1]:
            await db.query(migration.sql)
        indexes = (await db.query("INFO FOR TABLE collection"))["indexes"]
        assert "idx_collection_parent_name" in indexes
        assert "idx_collection_name" not in indexes
        assert "gallery_entry" in (await db.query("INFO FOR DB"))["tables"]

        await db.query(manager.down_migrations[index].sql)
        info = await db.query("INFO FOR DB")
        assert "gallery_entry" not in info["tables"]
        assert "gallery_settings" not in info["tables"]
        indexes = (await db.query("INFO FOR TABLE collection"))["indexes"]
        assert "idx_collection_name" in indexes
        assert "idx_collection_parent_name" not in indexes
