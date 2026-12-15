"""Who may do what with notebooks, sources, notes, search, tags and exports
(ADR-029), through the HTTP API with real accounts on an embedded database.

The cast: ``admin``; ``ed`` (editor) owns notebook ``alpha``, shared with
``co`` as editor and ``vi`` as viewer; ``out`` (editor) has no access to it;
``admin`` owns ``beta``.
"""

from typing import Any, AsyncIterator, Dict

import pytest
import pytest_asyncio
from httpx import AsyncClient

from api import access_keys, auth_login, users
from api.routers import (
    embedding_rebuild,
    insights,
    notebooks,
    notes,
    organization,
    portability,
    search,
    sources,
)
from tests.accounts_db import (
    PASSWORD,
    accounts_app,
    accounts_db,
    bearer,
    client_for,
    sign_in,
)

__all__ = ["accounts_db"]

ROUTERS = [
    notebooks.router,
    notes.router,
    sources.router,
    insights.router,
    search.router,
    organization.router,
    portability.router,
    embedding_rebuild.router,
]


@pytest.fixture(autouse=True)
def _no_jobs(monkeypatch: pytest.MonkeyPatch) -> None:
    """Saving a note queues an embedding job; nothing reaches the worker here."""
    import open_notebook.domain.notebook as domain

    monkeypatch.setattr(domain, "submit_command", lambda *a, **k: "command:none")


@pytest_asyncio.fixture
async def world(accounts_db: Any) -> AsyncIterator[Dict[str, Any]]:
    db = accounts_db
    admin = await auth_login.create_login("admin", PASSWORD)
    ids = {"admin": admin.id}
    for name, role in (("ed", "editor"), ("co", "editor"), ("vi", "viewer")):
        user, _ = await users.create_user(name, role, password=PASSWORD)
        ids[name] = user.id
    out, _ = await users.create_user("out", "editor", password=PASSWORD)
    ids["out"] = out.id

    await db.query(
        "CREATE notebook:alpha SET name = 'Alpha', description = '', owner = $ed;"
        "CREATE notebook:beta SET name = 'Beta', description = '', owner = $admin;"
        "CREATE notebook_share SET notebook = notebook:alpha, user = $co, role = 'editor';"
        "CREATE notebook_share SET notebook = notebook:alpha, user = $vi, role = 'viewer';"
        "CREATE source:salpha SET title = 'In alpha', topics = [], owner = $ed;"
        "RELATE source:salpha->reference->notebook:alpha;"
        "CREATE source:sbeta SET title = 'In beta', topics = [], owner = $admin;"
        "RELATE source:sbeta->reference->notebook:beta;"
        "CREATE note:nalpha SET title = 'Alpha note', content = 'x', owner = $ed;"
        "RELATE note:nalpha->artifact->notebook:alpha;",
        {k: _rid(v) for k, v in ids.items()},
    )
    async with client_for(accounts_app(ROUTERS)) as client:
        heads = {name: await sign_in(client, name) for name in ids}
        yield {"client": client, "ids": ids, "as": heads, "db": db}


def _rid(text: str) -> Any:
    from open_notebook.database.repository import ensure_record_id

    return ensure_record_id(text)


async def _key(
    world: Dict[str, Any], user: str, scopes: list, notebooks: Any = None
) -> dict:
    u = await users.require_user(world["ids"][user])
    _, token = await access_keys.create_access_key(
        u.id, u.role, f"{user} key", scopes, notebook_ids=notebooks
    )
    return bearer(token)


def _ids(response: Any) -> set:
    return {item["id"] for item in response.json()}


# --- notebooks ------------------------------------------------------------------


@pytest.mark.asyncio
async def test_notebook_list_shows_only_readable_notebooks(world: Dict) -> None:
    c: AsyncClient = world["client"]
    h = world["as"]
    assert _ids(await c.get("/api/notebooks", headers=h["ed"])) == {"notebook:alpha"}
    assert _ids(await c.get("/api/notebooks", headers=h["vi"])) == {"notebook:alpha"}
    assert _ids(await c.get("/api/notebooks", headers=h["out"])) == set()
    assert _ids(await c.get("/api/notebooks", headers=h["admin"])) == {
        "notebook:alpha",
        "notebook:beta",
    }


@pytest.mark.asyncio
async def test_reading_a_notebook(world: Dict) -> None:
    c, h = world["client"], world["as"]
    for who in ("ed", "co", "vi", "admin"):
        assert (
            await c.get("/api/notebooks/notebook:alpha", headers=h[who])
        ).status_code == 200
    # No access reads as "does not exist".
    assert (
        await c.get("/api/notebooks/notebook:alpha", headers=h["out"])
    ).status_code == 404
    assert (
        await c.get("/api/notebooks/notebook:beta", headers=h["ed"])
    ).status_code == 404


@pytest.mark.asyncio
async def test_changing_a_notebook_needs_editor(world: Dict) -> None:
    c, h = world["client"], world["as"]
    body = {"name": "Renamed"}
    assert (
        await c.put("/api/notebooks/notebook:alpha", json=body, headers=h["vi"])
    ).status_code == 403
    assert (
        await c.put("/api/notebooks/notebook:alpha", json=body, headers=h["out"])
    ).status_code == 404
    assert (
        await c.put("/api/notebooks/notebook:alpha", json=body, headers=h["co"])
    ).status_code == 200


@pytest.mark.asyncio
async def test_deleting_a_notebook_is_the_owners(world: Dict) -> None:
    c, h = world["client"], world["as"]
    assert (
        await c.delete("/api/notebooks/notebook:alpha", headers=h["co"])
    ).status_code == 403
    assert (
        await c.get("/api/notebooks/notebook:alpha/delete-preview", headers=h["co"])
    ).status_code == 403
    assert (
        await c.delete("/api/notebooks/notebook:alpha", headers=h["ed"])
    ).status_code == 200


@pytest.mark.asyncio
async def test_admin_can_delete_any_notebook(world: Dict) -> None:
    c, h = world["client"], world["as"]
    assert (
        await c.delete("/api/notebooks/notebook:alpha", headers=h["admin"])
    ).status_code == 200


@pytest.mark.asyncio
async def test_creating_notebooks(world: Dict) -> None:
    c, h, db = world["client"], world["as"], world["db"]
    refused = await c.post("/api/notebooks", json={"name": "Mine"}, headers=h["vi"])
    assert refused.status_code == 403
    made = await c.post("/api/notebooks", json={"name": "Mine"}, headers=h["out"])
    assert made.status_code == 200
    nb = made.json()["id"]
    row = (await db.query(f"SELECT owner FROM {nb}"))[0]
    assert str(row["owner"]) == world["ids"]["out"]
    assert nb in _ids(await c.get("/api/notebooks", headers=h["out"]))
    assert nb not in _ids(await c.get("/api/notebooks", headers=h["ed"]))


@pytest.mark.asyncio
async def test_linking_a_source_needs_both_sides(world: Dict) -> None:
    c, h = world["client"], world["as"]
    # ed edits alpha but cannot read beta's source: linking must not reveal it.
    steal = await c.post(
        "/api/notebooks/notebook:alpha/sources/source:sbeta", headers=h["ed"]
    )
    assert steal.status_code == 404
    # vi can read the source but only view the notebook.
    assert (
        await c.post(
            "/api/notebooks/notebook:alpha/sources/source:salpha", headers=h["vi"]
        )
    ).status_code == 403
    assert (
        await c.delete(
            "/api/notebooks/notebook:alpha/sources/source:salpha", headers=h["vi"]
        )
    ).status_code == 403
    assert (
        await c.post(
            "/api/notebooks/notebook:beta/sources/source:salpha", headers=h["admin"]
        )
    ).status_code == 200


@pytest.mark.asyncio
async def test_recently_viewed_skips_what_the_caller_cannot_read(world: Dict) -> None:
    c, h, db = world["client"], world["as"], world["db"]
    await db.query(
        "UPDATE notebook:alpha, notebook:beta, source:salpha, source:sbeta "
        "SET last_viewed_at = time::now()"
    )
    seen = _ids(await c.get("/api/recently-viewed", headers=h["vi"]))
    assert seen == {"notebook:alpha", "source:salpha"}
    assert len(_ids(await c.get("/api/recently-viewed", headers=h["admin"]))) == 4


# --- sources -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_source_list_is_filtered(world: Dict) -> None:
    c, h = world["client"], world["as"]
    assert _ids(await c.get("/api/sources", headers=h["vi"])) == {"source:salpha"}
    assert _ids(await c.get("/api/sources", headers=h["out"])) == set()
    assert _ids(await c.get("/api/sources", headers=h["admin"])) == {
        "source:salpha",
        "source:sbeta",
    }
    assert (
        await c.get("/api/sources?notebook_id=notebook:beta", headers=h["vi"])
    ).status_code == 404


@pytest.mark.asyncio
async def test_own_source_outside_notebooks_is_listed(world: Dict) -> None:
    c, h, db = world["client"], world["as"], world["db"]
    await db.query(
        "CREATE source:loose SET title = 'Loose', topics = [], owner = $out",
        {"out": _rid(world["ids"]["out"])},
    )
    assert _ids(await c.get("/api/sources", headers=h["out"])) == {"source:loose"}
    assert (
        await c.get("/api/sources/source:loose", headers=h["out"])
    ).status_code == 200
    assert (
        await c.get("/api/sources/source:loose", headers=h["ed"])
    ).status_code == 404


@pytest.mark.asyncio
async def test_source_read_change_delete(world: Dict) -> None:
    c, h = world["client"], world["as"]
    assert (
        await c.get("/api/sources/source:salpha", headers=h["vi"])
    ).status_code == 200
    assert (
        await c.get("/api/sources/source:sbeta", headers=h["vi"])
    ).status_code == 404
    assert (
        await c.put("/api/sources/source:salpha", json={"title": "x"}, headers=h["vi"])
    ).status_code == 403
    assert (
        await c.put("/api/sources/source:salpha", json={"title": "x"}, headers=h["co"])
    ).status_code == 200
    assert (
        await c.delete("/api/sources/source:salpha", headers=h["vi"])
    ).status_code == 403
    assert (
        await c.get("/api/sources/source:salpha/insights", headers=h["vi"])
    ).status_code == 200
    assert (
        await c.get("/api/sources/source:sbeta/insights", headers=h["out"])
    ).status_code == 404
    assert (
        await c.get("/api/sources/source:sbeta/status", headers=h["out"])
    ).status_code == 404
    assert (
        await c.get("/api/sources/source:sbeta/download", headers=h["out"])
    ).status_code == 404


@pytest.mark.asyncio
async def test_deleting_a_source_needs_every_notebook(world: Dict) -> None:
    c, h, db = world["client"], world["as"], world["db"]
    # The source is also in beta, which co cannot edit.
    await db.query("RELATE source:salpha->reference->notebook:beta")
    assert (
        await c.delete("/api/sources/source:salpha", headers=h["co"])
    ).status_code == 404
    # Its owner may still delete it.
    assert (
        await c.delete("/api/sources/source:salpha", headers=h["ed"])
    ).status_code == 200


@pytest.mark.asyncio
async def test_creating_a_source_needs_editor_on_its_notebooks(
    world: Dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    from api.routers import sources as sources_pkg

    async def queued(*args: Any, **kwargs: Any) -> str:
        return "command:queued"

    monkeypatch.setattr(sources_pkg.CommandService, "submit_command_job", queued)
    c, h, db = world["client"], world["as"], world["db"]
    body = {
        "type": "text",
        "content": "Some words",
        "title": "Typed",
        "notebooks": ["notebook:alpha"],
        "async_processing": True,
    }
    assert (
        await c.post("/api/sources/json", json=body, headers=h["vi"])
    ).status_code == 403
    assert (
        await c.post("/api/sources/json", json=body, headers=h["out"])
    ).status_code == 404
    made = await c.post("/api/sources/json", json=body, headers=h["co"])
    assert made.status_code == 200, made.text
    row = (await db.query(f"SELECT owner FROM {made.json()['id']}"))[0]
    assert str(row["owner"]) == world["ids"]["co"]
    # Without a notebook a viewer account cannot create.
    alone = {**body, "notebooks": []}
    assert (
        await c.post("/api/sources/json", json=alone, headers=h["vi"])
    ).status_code == 403


@pytest.mark.asyncio
async def test_duplicate_probe_only_sees_readable_sources(world: Dict) -> None:
    c, h = world["client"], world["as"]
    body = {"type": "text", "title": "In beta"}
    found = await c.post("/api/sources/check-duplicates", json=body, headers=h["admin"])
    assert [d["id"] for d in found.json()["duplicates"]] == ["source:sbeta"]
    hidden = await c.post("/api/sources/check-duplicates", json=body, headers=h["ed"])
    assert hidden.json()["duplicates"] == []


# --- notes ---------------------------------------------------------------------


@pytest.mark.asyncio
async def test_notes(world: Dict) -> None:
    c, h, db = world["client"], world["as"], world["db"]
    assert _ids(await c.get("/api/notes", headers=h["vi"])) == {"note:nalpha"}
    assert _ids(await c.get("/api/notes", headers=h["out"])) == set()
    assert (await c.get("/api/notes/note:nalpha", headers=h["out"])).status_code == 404
    assert (
        await c.put("/api/notes/note:nalpha", json={"title": "x"}, headers=h["vi"])
    ).status_code == 403
    assert (
        await c.delete("/api/notes/note:nalpha", headers=h["vi"])
    ).status_code == 403
    assert (
        await c.get("/api/notes?notebook_id=notebook:alpha", headers=h["out"])
    ).status_code == 404

    body = {"title": "New", "content": "c", "note_type": "human"}
    in_alpha = {**body, "notebook_id": "notebook:alpha"}
    assert (
        await c.post("/api/notes", json=in_alpha, headers=h["vi"])
    ).status_code == 403
    made = await c.post("/api/notes", json=in_alpha, headers=h["co"])
    assert made.status_code == 200
    row = (await db.query(f"SELECT owner FROM {made.json()['id']}"))[0]
    assert str(row["owner"]) == world["ids"]["co"]
    assert (
        await c.delete("/api/notes/note:nalpha", headers=h["co"])
    ).status_code == 200


# --- search and ask --------------------------------------------------------------


@pytest.mark.asyncio
async def test_search_is_limited_to_readable_notebooks(
    world: Dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list = []

    async def fake_text_search(**kwargs: Any) -> list:
        seen.append(kwargs["notebook_ids"])
        return []

    monkeypatch.setattr(search, "text_search", fake_text_search)
    c, h = world["client"], world["as"]
    body = {"query": "x", "type": "text"}

    assert (await c.post("/api/search", json=body, headers=h["vi"])).status_code == 200
    assert seen.pop() == ["notebook:alpha"]
    await c.post("/api/search", json=body, headers=h["admin"])
    assert seen.pop() == []  # the whole knowledge base

    # Nothing readable: no search at all, not "everything".
    nothing = await c.post("/api/search", json=body, headers=h["out"])
    assert nothing.json()["results"] == [] and seen == []

    scoped = {**body, "notebook_ids": ["notebook:beta"]}
    assert (
        await c.post("/api/search", json=scoped, headers=h["vi"])
    ).status_code == 404


@pytest.mark.asyncio
async def test_ask_refuses_notebooks_the_caller_cannot_read(world: Dict) -> None:
    c, h = world["client"], world["as"]
    body = {
        "question": "?",
        "strategy_model": "model:x",
        "answer_model": "model:x",
        "final_answer_model": "model:x",
        "notebook_ids": ["notebook:beta"],
    }
    for path in ("/api/search/ask", "/api/search/ask/simple"):
        assert (await c.post(path, json=body, headers=h["ed"])).status_code == 404
        nothing = {**body, "notebook_ids": []}
        assert (await c.post(path, json=nothing, headers=h["out"])).status_code == 400


# --- access keys ---------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_read_key_cannot_write(world: Dict) -> None:
    c = world["client"]
    key = await _key(world, "ed", ["read"])
    assert (
        await c.get("/api/notebooks/notebook:alpha", headers=key)
    ).status_code == 200
    assert (
        await c.put("/api/notebooks/notebook:alpha", json={"name": "x"}, headers=key)
    ).status_code == 403
    assert (
        await c.put("/api/sources/source:salpha", json={"title": "x"}, headers=key)
    ).status_code == 403
    assert (
        await c.post("/api/notebooks", json={"name": "x"}, headers=key)
    ).status_code == 403


@pytest.mark.asyncio
async def test_a_key_limited_to_one_notebook(world: Dict) -> None:
    c = world["client"]
    key = await _key(world, "admin", ["read", "write"], ["notebook:beta"])
    assert _ids(await c.get("/api/notebooks", headers=key)) == {"notebook:beta"}
    assert (
        await c.get("/api/notebooks/notebook:alpha", headers=key)
    ).status_code == 404
    assert (await c.get("/api/sources/source:salpha", headers=key)).status_code == 404
    assert _ids(await c.get("/api/sources", headers=key)) == {"source:sbeta"}
    assert (
        await c.put("/api/notebooks/notebook:beta", json={"name": "x"}, headers=key)
    ).status_code == 200


# --- tags, collections, merge, export, rebuild ------------------------------------


@pytest.mark.asyncio
async def test_tags(world: Dict) -> None:
    c, h = world["client"], world["as"]
    tags = {"tags": ["important"]}
    assert (
        await c.put("/api/tags/items/notebook:alpha", json=tags, headers=h["vi"])
    ).status_code == 403
    assert (
        await c.put("/api/tags/items/notebook:beta", json=tags, headers=h["ed"])
    ).status_code == 404
    assert (
        await c.put("/api/tags/items/notebook:alpha", json=tags, headers=h["co"])
    ).status_code == 200
    await c.put("/api/tags/items/notebook:beta", json=tags, headers=h["admin"])
    assert (
        await c.get("/api/tags/items/notebook:alpha", headers=h["vi"])
    ).status_code == 200
    assignments = (await c.get("/api/tags/assignments", headers=h["vi"])).json()
    assert set(assignments) == {"notebook:alpha"}

    tag_id = (await c.get("/api/tags", headers=h["vi"])).json()[0]["id"]
    assert (
        await c.put(f"/api/tags/{tag_id}", json={"name": "x"}, headers=h["ed"])
    ).status_code == 403
    assert (await c.delete(f"/api/tags/{tag_id}", headers=h["ed"])).status_code == 403
    assert (
        await c.delete(f"/api/tags/{tag_id}", headers=h["admin"])
    ).status_code == 200


@pytest.mark.asyncio
async def test_collections(world: Dict) -> None:
    c, h = world["client"], world["as"]
    body = {"name": "Mixed", "notebook_ids": ["notebook:alpha", "notebook:beta"]}
    assert (
        await c.post("/api/collections", json=body, headers=h["ed"])
    ).status_code == 404
    made = await c.post("/api/collections", json=body, headers=h["admin"])
    assert made.status_code == 200
    listed = (await c.get("/api/collections", headers=h["vi"])).json()
    assert listed[0]["notebook_ids"] == ["notebook:alpha"]

    # An editor reorganizing it keeps the notebook they cannot see in it.
    cid = made.json()["id"]
    await c.put(
        f"/api/collections/{cid}",
        json={"notebook_ids": ["notebook:alpha"]},
        headers=h["co"],
    )
    full = (await c.get("/api/collections", headers=h["admin"])).json()
    assert set(full[0]["notebook_ids"]) == {"notebook:alpha", "notebook:beta"}
    assert (
        await c.delete(f"/api/collections/{cid}", headers=h["co"])
    ).status_code == 403


@pytest.mark.asyncio
async def test_merging_needs_ownership_of_the_emptied_notebook(world: Dict) -> None:
    c, h, db = world["client"], world["as"], world["db"]
    await db.query(
        "CREATE notebook:gamma SET name = 'Gamma', description = '', owner = $co",
        {"co": _rid(world["ids"]["co"])},
    )
    body = {"source_notebook_id": "notebook:alpha"}
    # co edits alpha but does not own it: cannot empty it into gamma.
    assert (
        await c.post("/api/notebooks/notebook:gamma/merge", json=body, headers=h["co"])
    ).status_code == 403


@pytest.mark.asyncio
async def test_export_needs_read_and_import_needs_create(world: Dict) -> None:
    c, h = world["client"], world["as"]
    assert (
        await c.get("/api/notebooks/notebook:beta/export", headers=h["ed"])
    ).status_code == 404
    refused = await c.post(
        "/api/notebooks/import",
        files={"file": ("x.zip", b"not a zip", "application/zip")},
        headers=h["vi"],
    )
    assert refused.status_code == 403


@pytest.mark.asyncio
async def test_rebuilding_embeddings_is_for_admins(world: Dict) -> None:
    c, h = world["client"], world["as"]
    response = await c.post("/api/rebuild", json={"mode": "existing"}, headers=h["ed"])
    assert response.status_code == 403


@pytest.mark.asyncio
async def test_insights_follow_their_source(world: Dict) -> None:
    c, h, db = world["client"], world["as"], world["db"]
    await db.query(
        "CREATE source_insight:ia SET source = source:salpha, "
        "insight_type = 'summary', content = 'x'"
    )
    assert (
        await c.get("/api/insights/source_insight:ia", headers=h["vi"])
    ).status_code == 200
    assert (
        await c.get("/api/insights/source_insight:ia", headers=h["out"])
    ).status_code == 404
    assert (
        await c.delete("/api/insights/source_insight:ia", headers=h["vi"])
    ).status_code == 403
    save = {"notebook_id": "notebook:beta"}
    assert (
        await c.post(
            "/api/insights/source_insight:ia/save-as-note", json=save, headers=h["ed"]
        )
    ).status_code == 404
    assert (
        await c.delete("/api/insights/source_insight:ia", headers=h["co"])
    ).status_code == 200


@pytest.mark.asyncio
async def test_embedding_one_item_needs_editor(
    world: Dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    from api.routers import embedding

    async def a_model() -> object:
        return object()

    monkeypatch.setattr(embedding.model_manager, "get_embedding_model", a_model)
    app = accounts_app([embedding.router])
    async with client_for(app) as c:
        vi = await sign_in(c, "vi")
        out = await sign_in(c, "out")
        body = {"item_id": "note:nalpha", "item_type": "note"}
        assert (await c.post("/api/embed", json=body, headers=vi)).status_code == 403
        assert (await c.post("/api/embed", json=body, headers=out)).status_code == 404
