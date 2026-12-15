"""Library items published to the instance (ADR-044): agents, transformations,
artifact types and podcast profiles are private to their creator until
published; others may then use or copy them, and only the owner edits them."""

from typing import Any, AsyncIterator, Dict

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from api import auth_login, users
from tests.accounts_db import PASSWORD, accounts_db, sign_in

__all__ = ["accounts_db"]

TRANSFORMATION = {
    "name": "pull_quotes",
    "title": "Pull quotes",
    "description": "The quotes worth keeping",
    "prompt": "List the key quotes.",
}
SPEAKERS = {
    "name": "Two hosts",
    "speakers": [
        {"name": "Host", "voice_id": "v", "backstory": "b", "personality": "p"}
    ],
}
ARTIFACT_TYPE = {
    "name": "one_pager",
    "title": "One pager",
    "prompt": "Write a one-page summary.",
    "output_format": "markdown",
    "renderer": "markdown",
}


@pytest_asyncio.fixture
async def people(accounts_db: Any) -> AsyncIterator[Dict[str, Any]]:
    from api.main import app

    await auth_login.create_login("admin", PASSWORD)
    ids = {}
    for name, role in (("ed", "editor"), ("out", "editor"), ("vi", "viewer")):
        user, _ = await users.create_user(name, role, password=PASSWORD)
        ids[name] = user.id
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        heads = {
            name: await sign_in(client, name) for name in ("admin", "ed", "out", "vi")
        }
        yield {"client": client, "as": heads, "ids": ids, "db": accounts_db}


def _ids(response: Any) -> set:
    assert response.status_code == 200, response.text
    return {item["id"] for item in response.json()}


@pytest.mark.asyncio
async def test_a_new_transformation_is_its_creators_until_published(
    people: Dict[str, Any],
) -> None:
    client: AsyncClient = people["client"]
    ed, out, vi = (people["as"][n] for n in ("ed", "out", "vi"))

    made = await client.post("/api/transformations", json=TRANSFORMATION, headers=ed)
    assert made.status_code == 200, made.text
    body = made.json()
    tid = body["id"]
    assert body["sharing"]["visibility"] == "private"
    assert body["sharing"]["is_mine"] and body["sharing"]["can_edit"]

    # Nobody else sees, reads or runs it.
    assert tid not in _ids(await client.get("/api/transformations", headers=out))
    assert (
        await client.get(f"/api/transformations/{tid}", headers=out)
    ).status_code == 404
    run = await client.post(
        "/api/transformations/execute",
        json={"transformation_id": tid, "input_text": "x"},
        headers=out,
    )
    assert run.status_code == 404

    # Published: everyone sees it and the owner's name; only the owner edits it.
    shared = await client.put(
        f"/api/shared-items/transformations/{tid}/visibility",
        json={"visibility": "instance"},
        headers=ed,
    )
    assert shared.status_code == 200, shared.text
    listed = {
        t["id"]: t
        for t in (await client.get("/api/transformations", headers=vi)).json()
    }
    assert listed[tid]["sharing"]["owner_name"] == "ed"
    assert listed[tid]["sharing"]["can_edit"] is False
    change = await client.put(
        f"/api/transformations/{tid}", json={"title": "Mine now"}, headers=out
    )
    assert change.status_code == 403
    assert (
        await client.delete(f"/api/transformations/{tid}", headers=out)
    ).status_code == 403
    unpublish = await client.put(
        f"/api/shared-items/transformations/{tid}/visibility",
        json={"visibility": "private"},
        headers=out,
    )
    assert unpublish.status_code == 403
    assert (
        await client.put(
            f"/api/transformations/{tid}", json={"title": "Better"}, headers=ed
        )
    ).status_code == 200


@pytest.mark.asyncio
async def test_others_copy_a_shared_item_into_their_own(people: Dict[str, Any]) -> None:
    client: AsyncClient = people["client"]
    ed, out, vi = (people["as"][n] for n in ("ed", "out", "vi"))
    tid = (
        await client.post(
            "/api/transformations",
            json={**TRANSFORMATION, "visibility": "instance"},
            headers=ed,
        )
    ).json()["id"]

    copied = await client.post(
        f"/api/shared-items/transformations/{tid}/copy", headers=out
    )
    assert copied.status_code == 201, copied.text
    copy = copied.json()
    assert copy["sharing"]["visibility"] == "private"
    assert copy["sharing"]["owner_id"] == people["ids"]["out"]
    assert copy["sharing"]["copied_from"] == tid
    assert copy["name"] != TRANSFORMATION["name"]
    # The copy is out's to change; ed does not even see it.
    assert (
        await client.put(
            f"/api/transformations/{copy['id']}", json={"title": "Out's"}, headers=out
        )
    ).status_code == 200
    assert copy["id"] not in _ids(await client.get("/api/transformations", headers=ed))
    # A viewer uses shared items but makes none, copies included.
    assert (
        await client.post(f"/api/shared-items/transformations/{tid}/copy", headers=vi)
    ).status_code == 403
    assert (
        await client.post("/api/transformations", json=TRANSFORMATION, headers=vi)
    ).status_code == 403


@pytest.mark.asyncio
async def test_a_private_item_cannot_be_copied_by_others(
    people: Dict[str, Any],
) -> None:
    client: AsyncClient = people["client"]
    ed, out = people["as"]["ed"], people["as"]["out"]
    tid = (
        await client.post("/api/transformations", json=TRANSFORMATION, headers=ed)
    ).json()["id"]
    response = await client.post(
        f"/api/shared-items/transformations/{tid}/copy", headers=out
    )
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_admins_tidy_but_do_not_rewrite_others_items(
    people: Dict[str, Any],
) -> None:
    client: AsyncClient = people["client"]
    ed, admin = people["as"]["ed"], people["as"]["admin"]
    tid = (
        await client.post(
            "/api/transformations",
            json={**TRANSFORMATION, "visibility": "instance"},
            headers=ed,
        )
    ).json()["id"]
    assert tid in _ids(await client.get("/api/transformations", headers=admin))
    rewrite = await client.put(
        f"/api/transformations/{tid}", json={"title": "Admin's"}, headers=admin
    )
    assert rewrite.status_code == 403
    unpublish = await client.put(
        f"/api/shared-items/transformations/{tid}/visibility",
        json={"visibility": "private"},
        headers=admin,
    )
    assert unpublish.status_code == 200
    republish = await client.put(
        f"/api/shared-items/transformations/{tid}/visibility",
        json={"visibility": "instance"},
        headers=admin,
    )
    assert republish.status_code == 403  # an admin never publishes others' items
    assert (
        await client.delete(f"/api/transformations/{tid}", headers=admin)
    ).status_code == 200


@pytest.mark.asyncio
async def test_items_from_before_accounts_stay_the_instances(
    people: Dict[str, Any],
) -> None:
    client: AsyncClient = people["client"]
    db = people["db"]
    await db.query(
        "CREATE transformation:legacy SET name = 'old', title = 'Old', "
        "description = '', prompt = 'p', apply_default = false"
    )
    await db.query("UPDATE transformation:legacy SET visibility = NONE")
    for who in ("ed", "out", "vi"):
        assert "transformation:legacy" in _ids(
            await client.get("/api/transformations", headers=people["as"][who])
        )
    assert (
        await client.put(
            "/api/transformations/transformation:legacy",
            json={"title": "x"},
            headers=people["as"]["ed"],
        )
    ).status_code == 403
    assert (
        await client.put(
            "/api/transformations/transformation:legacy",
            json={"title": "x"},
            headers=people["as"]["admin"],
        )
    ).status_code == 200


@pytest.mark.asyncio
async def test_private_agents_types_and_profiles_stay_private(
    people: Dict[str, Any],
) -> None:
    client: AsyncClient = people["client"]
    ed, out = people["as"]["ed"], people["as"]["out"]

    agent = await client.post("/api/agents", json={"name": "Scout"}, headers=ed)
    assert agent.status_code == 200, agent.text
    aid = agent.json()["id"]
    assert agent.json()["sharing"]["visibility"] == "private"
    assert aid not in _ids(await client.get("/api/agents", headers=out))
    assert (await client.get(f"/api/agents/{aid}", headers=out)).status_code == 404
    run = await client.post("/api/agents/runs", json={"agent_id": aid}, headers=out)
    assert run.status_code == 404

    atype = await client.post("/api/artifact-types", json=ARTIFACT_TYPE, headers=ed)
    assert atype.status_code == 201, atype.text
    type_id = atype.json()["id"]
    assert type_id not in _ids(await client.get("/api/artifact-types", headers=out))
    assert (
        await client.get(f"/api/artifact-types/{type_id}", headers=out)
    ).status_code == 404

    speaker = await client.post("/api/speaker-profiles", json=SPEAKERS, headers=ed)
    assert speaker.status_code == 200, speaker.text
    sid = speaker.json()["id"]
    assert sid not in _ids(await client.get("/api/speaker-profiles", headers=out))
    assert (
        await client.get("/api/speaker-profiles/Two hosts", headers=out)
    ).status_code == 404
    assert (
        await client.post(f"/api/speaker-profiles/{sid}/duplicate", headers=out)
    ).status_code == 404

    # Published, each is there for others, who may copy it.
    for kind, item in (
        ("agents", aid),
        ("artifact-types", type_id),
        ("speaker-profiles", sid),
    ):
        published = await client.put(
            f"/api/shared-items/{kind}/{item}/visibility",
            json={"visibility": "instance"},
            headers=ed,
        )
        assert published.status_code == 200, (kind, published.text)
        copy = await client.post(f"/api/shared-items/{kind}/{item}/copy", headers=out)
        assert copy.status_code == 201, (kind, copy.text)
        assert copy.json()["sharing"]["is_mine"] is True
    assert aid in _ids(await client.get("/api/agents", headers=out))
    assert (
        await client.put(f"/api/agents/{aid}", json={"name": "Mine"}, headers=out)
    ).status_code == 403
    assert (
        await client.post("/api/agents/runs", json={"agent_id": aid}, headers=out)
    ).status_code == 200


@pytest.mark.asyncio
async def test_bundles_hold_only_what_the_caller_may_see(
    people: Dict[str, Any],
) -> None:
    client: AsyncClient = people["client"]
    ed, out = people["as"]["ed"], people["as"]["out"]
    tid = (
        await client.post("/api/transformations", json=TRANSFORMATION, headers=ed)
    ).json()["id"]
    catalog = (await client.get("/api/bundles/catalog", headers=out)).json()
    assert tid not in {t["id"] for t in catalog["transformations"]}
    exported = await client.post(
        "/api/bundles/export",
        json={"selection": {"transformations": [tid]}},
        headers=out,
    )
    assert exported.status_code == 200
    assert not exported.json()["items"].get("transformations")
    mine = await client.post(
        "/api/bundles/export",
        json={"selection": {"transformations": [tid]}},
        headers=ed,
    )
    assert len(mine.json()["items"]["transformations"]) == 1


@pytest.mark.asyncio
async def test_default_transformations_skip_other_peoples_private_ones(
    people: Dict[str, Any],
) -> None:
    from api.principal import KIND_USER, Principal, use_principal
    from open_notebook.ingest import default_transformation_ids

    db = people["db"]
    await db.query(
        "CREATE transformation:edsown SET name = 'a', title = 'A', description = '',"
        " prompt = 'p', apply_default = true, created_by = $ed, visibility = 'private';"
        "CREATE transformation:shared SET name = 'b', title = 'B', description = '',"
        " prompt = 'p', apply_default = true, created_by = $ed, visibility = 'instance';"
        "CREATE transformation:old SET name = 'c', title = 'C', description = '',"
        " prompt = 'p', apply_default = true;",
        {"ed": people["ids"]["ed"]},
    )
    await db.query("UPDATE transformation:old SET visibility = NONE")

    def as_user(name: str) -> Any:
        return use_principal(
            Principal(kind=KIND_USER, role="editor", user_id=people["ids"][name])
        )

    with as_user("out"):
        used = set(await default_transformation_ids())
        assert {"transformation:shared", "transformation:old"} <= used
        assert "transformation:edsown" not in used
    with as_user("ed"):
        assert "transformation:edsown" in await default_transformation_ids()
