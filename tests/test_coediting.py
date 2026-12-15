"""Real-time co-editing of notes and notebook presence (ADR-043)."""

import asyncio
import base64
from typing import Any, AsyncIterator, Dict, List

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from pycrdt import Doc, Text

from api import auth_login, users
from open_notebook.coediting import hub as hubs
from open_notebook.coediting import presence
from open_notebook.coediting.awareness import (
    AwarenessEntry,
    decode_update,
    encode_update,
    stamp_user,
)
from open_notebook.exceptions import InvalidInputError
from tests.accounts_db import PASSWORD, accounts_db, sign_in
from tests.memdb import memory_database

__all__ = ["accounts_db"]


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


@pytest.fixture(autouse=True)
def _no_embedding(monkeypatch: pytest.MonkeyPatch) -> None:
    import open_notebook.domain.notebook as domain

    monkeypatch.setattr(domain, "submit_command", lambda *a, **k: "command:none")


@pytest.fixture(autouse=True)
def _fresh_state() -> Any:
    hubs._hubs.clear()
    presence.reset()
    yield
    hubs._hubs.clear()
    presence.reset()
    presence.set_clock(__import__("time").monotonic)


# --- awareness codec -----------------------------------------------------------


def test_awareness_round_trip() -> None:
    entries = [
        AwarenessEntry(12345678, 3, {"user": {"name": "a"}, "cursor": None}),
        AwarenessEntry(7, 1, None),
    ]
    decoded = decode_update(encode_update(entries))
    assert [(e.client_id, e.clock, e.state) for e in decoded] == [
        (12345678, 3, {"user": {"name": "a"}, "cursor": None}),
        (7, 1, None),
    ]


def test_awareness_rejects_garbage() -> None:
    for bad in (b"", b"\x01\x05", b"\x01\x01\x01\x05abc", b"\x01\x01\x01\x01[]"):
        with pytest.raises(InvalidInputError):
            decode_update(bad)


def test_a_claimed_name_is_replaced_by_the_account() -> None:
    state = {"user": {"name": "the admin", "color": "var(--chart-1)"}, "x": 1}
    stamped = stamp_user(state, {"name": "ed", "id": "user:ed"})
    assert stamped is not None
    assert stamped["user"] == {
        "name": "ed",
        "id": "user:ed",
        "color": "var(--chart-1)",
        "colorLight": "",
    }
    assert stamped["x"] == 1
    assert stamp_user(None, {"name": "ed"}) is None


# --- the hub ------------------------------------------------------------------------


@pytest_asyncio.fixture
async def note_db() -> AsyncIterator[Any]:
    async with memory_database() as db:
        await db.query(
            "CREATE notebook:nb SET name = 'N', description = '';"
            "CREATE note:n1 SET title = 'T', content = 'Hello', note_type = 'human';"
            "RELATE note:n1->artifact->notebook:nb;"
        )
        yield db
        await hubs.close_all()


def client_from_sync(message: Dict[str, Any]) -> Doc:
    assert message["type"] == "sync"
    doc: Doc = Doc()
    doc.get("content", type=Text)
    doc.apply_update(base64.b64decode(message["update"]))
    return doc


def edit(doc: Doc, fn: Any) -> bytes:
    """Run an edit on a client document; return the Yjs update it made."""
    before = doc.get_state()
    fn(doc.get("content", type=Text))
    return doc.get_update(before)


def drain(editor: hubs.Editor) -> List[Dict[str, Any]]:
    out = []
    while not editor.queue.empty():
        out.append(editor.queue.get_nowait())
    return out


async def note_content(db: Any) -> str:
    rows = await db.query("SELECT VALUE content FROM note:n1")
    return rows[0]


@pytest.mark.asyncio
async def test_two_editors_converge_without_losing_an_edit(note_db: Any) -> None:
    hub = await hubs.get_hub("note:n1")
    alice = hub.join("user:a", "Alice")
    bob = hub.join("user:b", "Bob")
    doc_a = client_from_sync(drain(alice)[0])
    doc_b = client_from_sync(drain(bob)[0])
    assert str(doc_a.get("content", type=Text)) == "Hello"

    # Both type at the same moment, neither having seen the other's change.
    up_a = edit(doc_a, lambda t: t.insert(0, "Dear all. "))
    up_b = edit(doc_b, lambda t: t.insert(len(t), " World"))
    hub.apply_update(bob, up_b)
    hub.apply_update(alice, up_a)

    # Each gets the other's update (never its own back).
    for msg in drain(alice):
        doc_a.apply_update(base64.b64decode(msg["update"]))
    for msg in drain(bob):
        doc_b.apply_update(base64.b64decode(msg["update"]))

    expected = "Dear all. Hello World"
    assert str(hub.text) == expected
    assert str(doc_a.get("content", type=Text)) == expected
    assert str(doc_b.get("content", type=Text)) == expected

    # A third editor joining later starts from the merged document.
    carol = hub.join("user:c", "Carol")
    assert str(client_from_sync(drain(carol)[0]).get("content", type=Text)) == expected

    # Saved: the text to the note, the Yjs state to note_collab.
    await hub.save()
    assert await note_content(note_db) == expected
    rows = await note_db.query("SELECT state FROM note_collab WHERE note = note:n1")
    saved: Doc = Doc()
    saved.apply_update(base64.b64decode(rows[0]["state"]))
    assert str(saved.get("content", type=Text)) == expected


@pytest.mark.asyncio
async def test_a_reopened_session_keeps_the_merged_history(note_db: Any) -> None:
    hub = await hubs.get_hub("note:n1")
    ed = hub.join("user:a", "A")
    doc = client_from_sync(drain(ed)[0])
    hub.apply_update(ed, edit(doc, lambda t: t.insert(5, ",")))
    await hub.leave(ed)
    await hubs.close_hub(hub)
    assert await note_content(note_db) == "Hello,"

    # A client that was offline during the close still merges into the
    # reloaded document: same history, so its edit is not duplicated.
    again = await hubs.get_hub("note:n1")
    assert again is not hub
    late = edit(doc, lambda t: t.insert(len(t), "!"))
    ed2 = again.join("user:a", "A")
    again.apply_update(ed2, late)
    assert str(again.text) == "Hello,!"


@pytest.mark.asyncio
async def test_text_changed_outside_the_editor_wins_on_load(note_db: Any) -> None:
    hub = await hubs.get_hub("note:n1")
    await hubs.close_hub(hub)
    await note_db.query("UPDATE note:n1 SET content = 'Rewritten by an agent'")
    hub = await hubs.get_hub("note:n1")
    assert str(hub.text) == "Rewritten by an agent"


@pytest.mark.asyncio
async def test_a_save_through_the_api_reaches_live_editors(note_db: Any) -> None:
    hub = await hubs.get_hub("note:n1")
    ed = hub.join("user:a", "A")
    doc = client_from_sync(drain(ed)[0])
    await hubs.note_saved_elsewhere("note:n1", "New text")
    (msg,) = drain(ed)
    doc.apply_update(base64.b64decode(msg["update"]))
    assert str(doc.get("content", type=Text)) == "New text"


@pytest.mark.asyncio
async def test_a_blank_document_does_not_blank_the_note(note_db: Any) -> None:
    hub = await hubs.get_hub("note:n1")
    ed = hub.join(None, "A")
    doc = client_from_sync(drain(ed)[0])
    hub.apply_update(ed, edit(doc, lambda t: t.__delitem__(slice(0, len(t)))))
    await hub.save()
    assert await note_content(note_db) == "Hello"


@pytest.mark.asyncio
async def test_bad_updates_are_refused(note_db: Any) -> None:
    hub = await hubs.get_hub("note:n1")
    ed = hub.join("user:a", "A")
    with pytest.raises(InvalidInputError):
        hub.apply_update(ed, b"\x00\x01\x02 not yjs")
    with pytest.raises(InvalidInputError):
        hub.apply_update(ed, b"x" * (hubs.MAX_UPDATE_BYTES + 1))
    with pytest.raises(InvalidInputError):
        hubs.b64decode("not base64!!", 100)
    with pytest.raises(InvalidInputError):
        hub.editor(ed.connection_id, "user:someone-else")


@pytest.mark.asyncio
async def test_cursors_carry_the_signed_in_name_and_leave_with_the_tab(
    note_db: Any,
) -> None:
    hub = await hubs.get_hub("note:n1")
    alice = hub.join("user:a", "Alice")
    bob = hub.join("user:b", "Bob")
    drain(alice), drain(bob)
    claim = encode_update(
        [AwarenessEntry(11, 1, {"user": {"name": "Bob", "color": "c"}})]
    )
    hub.apply_awareness(alice, claim)
    (msg,) = drain(bob)
    (entry,) = decode_update(base64.b64decode(msg["update"]))
    assert entry.state is not None and entry.state["user"]["name"] == "Alice"

    # Bob cannot move Alice's cursor (client id 11 belongs to her tab).
    hub.apply_awareness(bob, encode_update([AwarenessEntry(11, 2, {"x": 1})]))
    assert drain(alice) == []

    # A newcomer sees the cursors already there.
    carol = hub.join("user:c", "Carol")
    sync = drain(carol)[0]
    (seen,) = decode_update(base64.b64decode(sync["awareness"]))
    assert seen.client_id == 11

    await hub.leave(alice)
    (gone,) = drain(bob)
    (removed,) = decode_update(base64.b64decode(gone["update"]))
    assert removed.client_id == 11 and removed.state is None


@pytest.mark.asyncio
async def test_saves_are_debounced(
    note_db: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(hubs, "SAVE_DELAY_SECONDS", 0.05)
    hub = await hubs.get_hub("note:n1")
    ed = hub.join("user:a", "A")
    doc = client_from_sync(drain(ed)[0])
    for ch in "abc":
        hub.apply_update(ed, edit(doc, lambda t, ch=ch: t.insert(len(t), ch)))
    assert await note_content(note_db) == "Hello"
    await asyncio.sleep(0.2)
    assert await note_content(note_db) == "Helloabc"


# --- presence -------------------------------------------------------------------------


def test_presence_expires_and_groups_tabs() -> None:
    now = [1000.0]
    presence.set_clock(lambda: now[0])
    presence.heartbeat("notebook:x", "t1", "user:a", "Alice", "note:1")
    presence.heartbeat("notebook:x", "t2", "user:a", "Alice", "note:2")
    presence.heartbeat("notebook:x", "t3", "user:b", "Bob")
    people = presence.viewers("notebook:x")
    assert [p["name"] for p in people] == ["Alice", "Bob"]
    assert people[0]["tabs"] == 2
    viewing = people[0]["viewing"]
    assert isinstance(viewing, list) and sorted(viewing) == ["note:1", "note:2"]

    now[0] += presence.EXPIRE_SECONDS - 1
    presence.heartbeat("notebook:x", "t3", "user:b", "Bob")
    now[0] += 2
    assert [p["name"] for p in presence.viewers("notebook:x")] == ["Bob"]

    # Someone else cannot remove Bob's tab by reusing its id.
    presence.leave("notebook:x", "t3", "user:a")
    assert len(presence.viewers("notebook:x")) == 1
    presence.leave("notebook:x", "t3", "user:b")
    assert presence.viewers("notebook:x") == []


# --- routes and permissions ---------------------------------------------------------


@pytest_asyncio.fixture
async def people(accounts_db: Any) -> AsyncIterator[Dict[str, Any]]:
    from api.main import app
    from open_notebook.database.repository import ensure_record_id

    admin = await auth_login.create_login("admin", PASSWORD)
    ids = {"admin": admin.id}
    for name, role in (("ed", "editor"), ("co", "editor"), ("vi", "viewer")):
        user, _ = await users.create_user(name, role, password=PASSWORD)
        ids[name] = user.id
    rid = {k: ensure_record_id(v) for k, v in ids.items()}
    await accounts_db.query(
        "CREATE notebook:nb SET name = 'N', description = '', owner = $ed;"
        "CREATE notebook_share SET notebook = notebook:nb, user = $co, role = 'editor';"
        "CREATE notebook_share SET notebook = notebook:nb, user = $vi, role = 'viewer';"
        "CREATE note:n1 SET title = 'T', content = 'Hello', note_type = 'human',"
        " owner = $ed;"
        "RELATE note:n1->artifact->notebook:nb;",
        rid,
    )
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        heads = {n: await sign_in(client, n) for n in ("ed", "co", "vi")}
        yield {"client": client, "as": heads, "ids": ids}
    await hubs.close_all()


@pytest.mark.asyncio
async def test_only_editors_join_and_push(people: Dict[str, Any]) -> None:
    client: AsyncClient = people["client"]
    body = {"connection_id": "x", "update": b64(b"\x00\x00")}
    viewer = await client.post(
        "/api/notes/note:n1/collab/push", json=body, headers=people["as"]["vi"]
    )
    assert viewer.status_code == 403
    stream = await client.get(
        "/api/notes/note:n1/collab/stream", headers=people["as"]["vi"]
    )
    assert stream.status_code == 403
    # An editor without a session open is told to reload, not let in silently.
    editor = await client.post(
        "/api/notes/note:n1/collab/push", json=body, headers=people["as"]["co"]
    )
    assert editor.status_code == 400
    # Viewers may still see who is editing.
    listed = await client.get(
        "/api/notes/note:n1/collab/editors", headers=people["as"]["vi"]
    )
    assert listed.status_code == 200 and listed.json() == []


@pytest.mark.asyncio
async def test_a_push_reaches_the_other_editor(people: Dict[str, Any]) -> None:
    client: AsyncClient = people["client"]
    hub = await hubs.get_hub("note:n1")
    # Tabs as the stream route makes them: one per signed-in editor.
    ed_tab = hub.join(people["ids"]["ed"], "ed")
    co_tab = hub.join(people["ids"]["co"], "co")
    doc = client_from_sync(drain(ed_tab)[0])
    drain(co_tab)
    update = edit(doc, lambda t: t.insert(5, " there"))
    response = await client.post(
        "/api/notes/note:n1/collab/push",
        json={"connection_id": ed_tab.connection_id, "update": b64(update)},
        headers=people["as"]["ed"],
    )
    assert response.status_code == 200, response.text
    (msg,) = drain(co_tab)
    assert base64.b64decode(msg["update"]) == update
    # Someone else's connection id is not theirs to write with.
    stolen = await client.post(
        "/api/notes/note:n1/collab/push",
        json={"connection_id": ed_tab.connection_id, "update": b64(update)},
        headers=people["as"]["co"],
    )
    assert stolen.status_code == 400
    editors = await client.get(
        "/api/notes/note:n1/collab/editors", headers=people["as"]["vi"]
    )
    assert sorted(e["name"] for e in editors.json()) == ["co", "ed"]


@pytest.mark.asyncio
async def test_the_stream_starts_with_the_merged_document(
    people: Dict[str, Any],
) -> None:
    from api.routers.coediting import _events

    hub = await hubs.get_hub("note:n1")
    tab = hub.join(people["ids"]["ed"], "ed")

    class Req:
        calls = 0

        async def is_disconnected(self) -> bool:
            self.calls += 1
            return self.calls > 1

    frames = [frame async for frame in _events(Req(), hub, tab)]  # type: ignore[arg-type]
    assert frames[0].startswith("data: ") and '"type": "sync"' in frames[0]
    assert tab.connection_id not in hub.editors  # leaving closes the tab


@pytest.mark.asyncio
async def test_presence_needs_a_reader(people: Dict[str, Any]) -> None:
    client: AsyncClient = people["client"]
    beat = {"client_id": "tab-1", "viewing": "note:n1"}
    first = await client.post(
        "/api/notebooks/notebook:nb/presence", json=beat, headers=people["as"]["vi"]
    )
    assert first.status_code == 200
    second = await client.post(
        "/api/notebooks/notebook:nb/presence",
        json={"client_id": "tab-2", "viewing": "<script>"},
        headers=people["as"]["ed"],
    )
    viewers = {v["name"]: v for v in second.json()}
    assert set(viewers) == {"ed", "vi"}
    assert viewers["ed"]["is_you"] and viewers["ed"]["viewing"] == []
    assert viewers["vi"]["viewing"] == ["note:n1"]
    left = await client.post(
        "/api/notebooks/notebook:nb/presence/leave",
        json={"client_id": "tab-1"},
        headers=people["as"]["vi"],
    )
    assert left.status_code == 200
    listed = await client.get(
        "/api/notebooks/notebook:nb/presence", headers=people["as"]["co"]
    )
    assert [v["name"] for v in listed.json()] == ["ed"]


@pytest.mark.asyncio
async def test_saving_a_note_through_the_api_updates_the_live_session(
    people: Dict[str, Any],
) -> None:
    client: AsyncClient = people["client"]
    hub = await hubs.get_hub("note:n1")
    tab = hub.join(people["ids"]["co"], "co")
    doc = client_from_sync(drain(tab)[0])
    response = await client.put(
        "/api/notes/note:n1",
        json={"content": "Written by an agent"},
        headers=people["as"]["ed"],
    )
    assert response.status_code == 200, response.text
    for message in drain(tab):
        doc.apply_update(base64.b64decode(message["update"]))
    assert str(doc.get("content", type=Text)) == "Written by an agent"
