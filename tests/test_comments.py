"""Comments, mentions and notifications (migration 58), on the real app with
an embedded database and real accounts."""

from typing import Any, AsyncIterator, Dict, List

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from api import access_keys, auth_login, users
from open_notebook.collab import comments as store
from tests.accounts_db import PASSWORD, accounts_db, bearer, sign_in

__all__ = ["accounts_db"]

NB = "/api/notebooks/notebook:alpha"


@pytest_asyncio.fixture
async def people(accounts_db: Any) -> AsyncIterator[Dict[str, Any]]:
    from api.main import app
    from open_notebook.database.repository import ensure_record_id

    admin = await auth_login.create_login("admin", PASSWORD)
    ids = {"admin": admin.id}
    for name, role in (
        ("ed", "editor"),
        ("vi", "viewer"),
        ("co", "editor"),
        ("out", "editor"),
    ):
        user, _ = await users.create_user(name, role, password=PASSWORD)
        ids[name] = user.id
    rid = {k: ensure_record_id(v) for k, v in ids.items()}
    await accounts_db.query(
        "CREATE notebook:alpha SET name = 'Alpha', description = '', owner = $ed;"
        "CREATE notebook:beta SET name = 'Beta', description = '', owner = $out;"
        "CREATE notebook_share SET notebook = notebook:alpha, user = $vi, role = 'viewer';"
        "CREATE notebook_share SET notebook = notebook:alpha, user = $co, role = 'editor';"
        "CREATE note:n1 SET title = 'N', content = 'x', owner = $ed;"
        "RELATE note:n1->artifact->notebook:alpha;"
        "CREATE note:nbeta SET title = 'B', content = 'x', owner = $out;"
        "RELATE note:nbeta->artifact->notebook:beta;"
        "CREATE source:s1 SET title = 'S', topics = [], owner = $ed;"
        "RELATE source:s1->reference->notebook:alpha;"
        "CREATE generated_artifact:a1 SET title = 'A', notebook = 'notebook:alpha',"
        " type_name = 'summary', type_title = 'Summary', output_format = 'markdown',"
        " renderer = 'markdown', status = 'completed', content = 'x';"
        "CREATE chat_session:c1 SET title = 'Chat', owner = $ed;"
        "RELATE chat_session:c1->refers_to->notebook:alpha;",
        rid,
    )
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        heads = {name: await sign_in(client, name) for name in ids}
        yield {"client": client, "as": heads, "ids": ids}


async def _start(people: Dict[str, Any], who: str, **body: Any) -> Any:
    payload = {"target_kind": "note", "target_id": "note:n1", "body": "Hi"}
    payload.update(body)
    return await people["client"].post(
        f"{NB}/comments", json=payload, headers=people["as"][who]
    )


@pytest.mark.asyncio
async def test_a_viewer_comments_and_an_outsider_sees_nothing(people: Any) -> None:
    client = people["client"]
    created = await _start(people, "vi", body="A question")
    assert created.status_code == 200, created.text
    thread = created.json()
    assert thread["author_name"] == "vi" and thread["is_mine"]
    assert thread["can_edit"] and thread["can_delete"]

    listed = await client.get(
        f"{NB}/comments",
        params={"target_kind": "note", "target_id": "note:n1"},
        headers=people["as"]["ed"],
    )
    assert [t["id"] for t in listed.json()["threads"]] == [thread["id"]]
    # The owner may delete it, not edit it.
    mine = listed.json()["threads"][0]
    assert mine["can_delete"] and not mine["can_edit"]

    for path in (f"{NB}/comments", f"{NB}/mentionable", f"{NB}/comments/counts"):
        assert (await client.get(path, headers=people["as"]["out"])).status_code == 404
    assert (await _start(people, "out")).status_code == 404
    reply = await client.post(
        f"/api/comments/{thread['id']}/replies",
        json={"body": "x"},
        headers=people["as"]["out"],
    )
    assert reply.status_code == 404


@pytest.mark.asyncio
async def test_targets_must_be_in_the_notebook(people: Any) -> None:
    assert (await _start(people, "ed", target_id="note:nbeta")).status_code == 404
    assert (
        await _start(people, "ed", target_kind="source", target_id="note:n1")
    ).status_code == 404
    ok = await _start(
        people,
        "ed",
        target_kind="source",
        target_id="source:s1",
        anchor={"quote": "a passage", "prefix": "before ", "start": 4, "end": 13},
    )
    assert ok.status_code == 200 and ok.json()["anchor"]["quote"] == "a passage"
    art = await _start(people, "co", target_kind="artifact", target_id="a1")
    assert art.status_code == 200
    assert art.json()["target_id"] == "generated_artifact:a1"


@pytest.mark.asyncio
async def test_chat_answer_comments_follow_the_chat(people: Any) -> None:
    client = people["client"]
    target = "chat_session:c1#msg-1"
    ok = await _start(people, "ed", target_kind="chat_message", target_id=target)
    assert ok.status_code == 200, ok.text
    # Chats are personal: co can read the notebook but not ed's chat.
    refused = await _start(people, "co", target_kind="chat_message", target_id=target)
    assert refused.status_code == 404
    listed = await client.get(f"{NB}/comments", headers=people["as"]["co"])
    assert listed.json()["threads"] == []
    counts = await client.get(f"{NB}/comments/counts", headers=people["as"]["co"])
    assert counts.json()["counts"] == []
    thread_id = ok.json()["id"]
    assert (
        await client.post(
            f"/api/comments/{thread_id}/resolve", headers=people["as"]["co"]
        )
    ).status_code == 404
    # And nobody but ed may be mentioned there.
    mention = await _start(
        people,
        "ed",
        target_kind="chat_message",
        target_id=target,
        mentions=[people["ids"]["vi"]],
    )
    assert mention.status_code == 400


@pytest.mark.asyncio
async def test_edit_and_delete_only_your_own(people: Any) -> None:
    client = people["client"]
    thread = (await _start(people, "co", body="first")).json()
    edited = await client.patch(
        f"/api/comments/{thread['id']}",
        json={"body": "changed"},
        headers=people["as"]["vi"],
    )
    assert edited.status_code == 403
    edited = await client.patch(
        f"/api/comments/{thread['id']}",
        json={"body": "changed"},
        headers=people["as"]["co"],
    )
    assert edited.status_code == 200 and edited.json()["edited_at"]
    assert (
        await client.delete(f"/api/comments/{thread['id']}", headers=people["as"]["vi"])
    ).status_code == 403
    reply = await client.post(
        f"/api/comments/{thread['id']}/replies",
        json={"body": "a reply"},
        headers=people["as"]["vi"],
    )
    assert reply.status_code == 200
    # The notebook owner removes the thread, replies and all.
    gone = await client.delete(
        f"/api/comments/{thread['id']}", headers=people["as"]["ed"]
    )
    assert gone.status_code == 200
    assert await store.list_comments("notebook:alpha") == []


@pytest.mark.asyncio
async def test_resolve_and_reopen(people: Any) -> None:
    client = people["client"]
    thread = (await _start(people, "ed")).json()
    reply = (
        await client.post(
            f"/api/comments/{thread['id']}/replies",
            json={"body": "done?"},
            headers=people["as"]["co"],
        )
    ).json()
    resolved = await client.post(
        f"/api/comments/{reply['id']}/resolve", headers=people["as"]["vi"]
    )
    assert resolved.status_code == 200
    body = resolved.json()
    assert body["id"] == thread["id"] and body["resolved"]
    assert len(body["replies"]) == 1
    counts = await client.get(f"{NB}/comments/counts", headers=people["as"]["ed"])
    assert counts.json()["counts"] == [
        {"target_kind": "note", "target_id": "note:n1", "open": 0, "total": 1}
    ]
    reopened = await client.post(
        f"/api/comments/{thread['id']}/reopen", headers=people["as"]["ed"]
    )
    assert reopened.json()["resolved"] is False


@pytest.mark.asyncio
async def test_mentions_only_people_who_can_see_the_notebook(people: Any) -> None:
    client = people["client"]
    found = await client.get(f"{NB}/mentionable", headers=people["as"]["vi"])
    names = {p["username"] for p in found.json()["people"]}
    assert names == {"admin", "ed", "vi", "co"}
    filtered = await client.get(
        f"{NB}/mentionable", params={"q": "@c"}, headers=people["as"]["vi"]
    )
    assert [p["username"] for p in filtered.json()["people"]] == ["co"]
    refused = await _start(people, "ed", mentions=[people["ids"]["out"]])
    assert refused.status_code == 400
    ok = await _start(people, "ed", body="@co look", mentions=[people["ids"]["co"]])
    assert ok.status_code == 200
    assert [m["username"] for m in ok.json()["mentions"]] == ["co"]


@pytest.mark.asyncio
async def test_mentions_and_replies_notify(people: Any) -> None:
    client = people["client"]
    heads = people["as"]
    thread = (
        await _start(
            people, "ed", body="@vi please check", mentions=[people["ids"]["vi"]]
        )
    ).json()
    count = await client.get("/api/notifications/unread-count", headers=heads["vi"])
    assert count.json() == {"unread": 1}
    assert (
        await client.get("/api/notifications/unread-count", headers=heads["ed"])
    ).json() == {"unread": 0}

    listed = (await client.get("/api/notifications", headers=heads["vi"])).json()
    note = listed["notifications"][0]
    assert note["kind"] == "mention" and note["actor_name"] == "ed"
    assert note["notebook_name"] == "Alpha" and note["thread_id"] == thread["id"]
    assert note["excerpt"] == "@vi please check"

    # vi replies: ed (the thread's author) is told; vi is not told of their own.
    await client.post(
        f"/api/comments/{thread['id']}/replies",
        json={"body": "on it"},
        headers=heads["vi"],
    )
    ed_list = (await client.get("/api/notifications", headers=heads["ed"])).json()
    assert [n["kind"] for n in ed_list["notifications"]] == ["reply"]
    assert ed_list["notifications"][0]["thread_id"] == thread["id"]

    # co replies too: both ed and vi hear about it.
    await client.post(
        f"/api/comments/{thread['id']}/replies",
        json={"body": "me too"},
        headers=heads["co"],
    )
    assert (
        await client.get("/api/notifications/unread-count", headers=heads["vi"])
    ).json() == {"unread": 2}

    # Others' notifications cannot be marked read.
    first = ed_list["notifications"][0]["id"]
    assert (
        await client.post(f"/api/notifications/{first}/read", headers=heads["vi"])
    ).status_code == 404
    assert (
        await client.post(f"/api/notifications/{first}/read", headers=heads["ed"])
    ).status_code == 200
    unread = await client.get(
        "/api/notifications", params={"unread_only": True}, headers=heads["ed"]
    )
    assert len(unread.json()["notifications"]) == 1
    await client.post("/api/notifications/read-all", headers=heads["vi"])
    assert (
        await client.get("/api/notifications/unread-count", headers=heads["vi"])
    ).json() == {"unread": 0}


@pytest.mark.asyncio
async def test_losing_access_hides_notifications(people: Any, accounts_db: Any) -> None:
    client = people["client"]
    await _start(people, "ed", body="hey", mentions=[people["ids"]["co"]])
    assert (
        await client.get("/api/notifications/unread-count", headers=people["as"]["co"])
    ).json() == {"unread": 1}
    await accounts_db.query("DELETE notebook_share WHERE role = 'editor'")
    assert (
        await client.get("/api/notifications/unread-count", headers=people["as"]["co"])
    ).json() == {"unread": 0}
    listed = await client.get("/api/notifications", headers=people["as"]["co"])
    assert listed.json()["notifications"] == []


@pytest.mark.asyncio
async def test_a_read_only_key_cannot_comment(people: Any) -> None:
    client = people["client"]
    vi = await users.require_user(people["ids"]["vi"])
    _, token = await access_keys.create_access_key(vi.id, vi.role, "read", ["read"])
    key = bearer(token)
    assert (await client.get(f"{NB}/comments", headers=key)).status_code == 200
    refused = await client.post(
        f"{NB}/comments",
        json={"target_kind": "note", "target_id": "note:n1", "body": "x"},
        headers=key,
    )
    assert refused.status_code == 403
    listed = await client.get(f"{NB}/comments", headers=key)
    assert listed.json()["can_comment"] is False


@pytest.mark.asyncio
async def test_empty_and_malformed_input(people: Any) -> None:
    assert (await _start(people, "ed", body="   ")).status_code == 400
    bad = await _start(people, "ed", target_kind="chat_message", target_id="nohash")
    assert bad.status_code == 400
    missing = await people["client"].patch(
        "/api/comments/comment:nope", json={"body": "x"}, headers=people["as"]["ed"]
    )
    assert missing.status_code == 404
    wrong_table = await people["client"].delete(
        "/api/comments/note:n1", headers=people["as"]["ed"]
    )
    assert wrong_table.status_code == 404


def test_group_threads_and_excerpt() -> None:
    rows: List[Dict[str, Any]] = [
        {"id": "comment:a", "parent_id": None, "created": "2026-01-01"},
        {"id": "comment:b", "parent_id": None, "created": "2026-01-02"},
        {"id": "comment:c", "parent_id": "comment:a", "created": "2026-01-03"},
        {"id": "comment:d", "parent_id": "comment:gone", "created": "2026-01-04"},
    ]
    threads = store.group_threads(rows)
    assert [t["id"] for t in threads] == ["comment:b", "comment:a"]
    assert [r["id"] for r in threads[1]["replies"]] == ["comment:c"]
    assert store.excerpt("x " * 200).endswith("…")
    assert len(store.excerpt("x " * 200)) <= store.EXCERPT_LENGTH
    assert store.split_chat_target("chat_session:a#m1") == ("chat_session:a", "m1")
