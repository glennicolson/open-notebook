"""Featured notebooks, the gallery and notebook copies (ADR-044), on the real
app with an embedded database and real accounts."""

import os
from pathlib import Path
from typing import Any, AsyncIterator, Dict

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from api import auth_login, users
from tests.accounts_db import PASSWORD, accounts_db, sign_in

__all__ = ["accounts_db"]


@pytest.fixture(autouse=True)
def _folders(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Dict[str, Path]:
    """Uploads and Studio files in a temporary folder."""
    from open_notebook.artifacts import files as artifact_files
    from open_notebook.gallery import duplicate

    uploads = tmp_path / "uploads"
    artifacts = tmp_path / "artifacts"
    uploads.mkdir()
    artifacts.mkdir()
    monkeypatch.setattr(duplicate, "UPLOADS_FOLDER", str(uploads))
    monkeypatch.setattr(artifact_files, "ARTIFACTS_FOLDER", str(artifacts))
    return {"uploads": uploads, "artifacts": artifacts}


@pytest.fixture(autouse=True)
def _no_jobs(monkeypatch: pytest.MonkeyPatch) -> None:
    import open_notebook.domain.notebook as domain

    monkeypatch.setattr(domain, "submit_command", lambda *a, **k: "command:none")


@pytest_asyncio.fixture
async def world(accounts_db: Any, _folders: Dict[str, Path]) -> AsyncIterator[Dict]:
    from api.main import app
    from open_notebook.artifacts import files as artifact_files
    from open_notebook.database.repository import ensure_record_id

    db = accounts_db
    admin = await auth_login.create_login("admin", PASSWORD)
    ids = {"admin": admin.id}
    for name, role in (("ed", "editor"), ("eve", "editor"), ("vi", "viewer")):
        user, _ = await users.create_user(name, role, password=PASSWORD)
        ids[name] = user.id
    rid = {k: ensure_record_id(v) for k, v in ids.items()}

    upload = _folders["uploads"] / "paper.pdf"
    upload.write_bytes(b"%PDF original bytes")
    studio = artifact_files.write_file(
        "generated_artifact:aalpha", 1, "chart.png", b"png bytes", "output"
    )
    await db.query(
        "CREATE notebook:alpha SET name = 'Alpha', description = 'About alpha',"
        " owner = $ed;"
        "CREATE source:salpha SET title = 'Paper', topics = [], owner = $ed,"
        " full_text = 'full text', asset = { file_path: $upload };"
        "RELATE source:salpha->reference->notebook:alpha;"
        "CREATE source_insight SET source = source:salpha, insight_type = 'summary',"
        " content = 'insight', embedding = [0.1, 0.2];"
        "CREATE source_embedding SET source = source:salpha, order = 0,"
        " content = 'chunk', embedding = [0.3, 0.4];"
        "CREATE note:nalpha SET title = 'Note', content = 'See [source:salpha]',"
        " owner = $ed, embedding = [0.5];"
        "RELATE note:nalpha->artifact->notebook:alpha;"
        "CREATE generated_artifact:aalpha SET title = 'Chart',"
        " notebook = notebook:alpha, type_name = 'summary', status = 'completed',"
        " content = 'from [source:salpha]', source_ids = ['source:salpha'],"
        " files = [$studio], created_by = $edid;"
        "CREATE artifact_version SET artifact = generated_artifact:aalpha, number = 1,"
        " content = 'v1', files = [$studio];"
        "CREATE generated_artifact:arun SET title = 'Running', notebook = notebook:alpha,"
        " status = 'running';"
        "CREATE chat_session:calpha SET title = 'Ed chat', owner = $ed;"
        "RELATE chat_session:calpha->refers_to->notebook:alpha;"
        "CREATE chat_checkpoint SET thread_id = 'chat_session:calpha',"
        " checkpoint_ns = '', checkpoint_id = 'c1', type = 'json', checkpoint = 'e30=';"
        "CREATE tag:t1 SET name = 'physics';"
        "RELATE notebook:alpha->tagged->tag:t1;",
        {**rid, "edid": ids["ed"], "upload": str(upload), "studio": studio},
    )
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        heads = {
            name: await sign_in(client, name) for name in ("admin", "ed", "eve", "vi")
        }
        yield {"client": client, "as": heads, "ids": ids, "db": db, **_folders}


# --- featured ----------------------------------------------------------------------


@pytest.mark.asyncio
async def test_featured_notebook_is_read_only_to_everyone(world: Dict) -> None:
    client, h = world["client"], world["as"]
    assert (
        await client.get("/api/notebooks/notebook:alpha", headers=h["eve"])
    ).status_code == 404

    # Only the owner may feature it.
    r = await client.put(
        "/api/notebooks/notebook:alpha/featured",
        json={"featured": True},
        headers=h["eve"],
    )
    assert r.status_code == 404
    r = await client.put(
        "/api/notebooks/notebook:alpha/featured",
        json={"featured": True},
        headers=h["ed"],
    )
    assert r.status_code == 200 and r.json()["featured"] is True

    for who in ("eve", "vi"):
        assert (
            await client.get("/api/notebooks/notebook:alpha", headers=h[who])
        ).status_code == 200
        assert (
            await client.get("/api/notes/note:nalpha", headers=h[who])
        ).status_code == 200
        # Read only.
        r = await client.put(
            "/api/notebooks/notebook:alpha", json={"name": "Mine"}, headers=h[who]
        )
        assert r.status_code == 403
        # Not mixed into their own notebook list.
        listed = {
            n["id"] for n in (await client.get("/api/notebooks", headers=h[who])).json()
        }
        assert "notebook:alpha" not in listed

    gallery = (await client.get("/api/gallery", headers=h["eve"])).json()
    assert [f["notebook_id"] for f in gallery["featured"]] == ["notebook:alpha"]
    assert gallery["featured"][0]["owner_name"] == "ed"
    assert gallery["can_copy"] is True
    assert (await client.get("/api/gallery", headers=h["vi"])).json()[
        "can_copy"
    ] is False

    await client.put(
        "/api/notebooks/notebook:alpha/featured",
        json={"featured": False},
        headers=h["ed"],
    )
    assert (
        await client.get("/api/notebooks/notebook:alpha", headers=h["eve"])
    ).status_code == 404


# --- the public gallery --------------------------------------------------------------


@pytest.mark.asyncio
async def test_public_gallery_is_off_until_an_admin_turns_it_on(world: Dict) -> None:
    client, h = world["client"], world["as"]
    assert (await client.get("/api/gallery/public")).status_code == 404

    r = await client.post(
        "/api/notebooks/notebook:alpha/gallery",
        json={"title": "Alpha notes", "summary": "What we learned"},
        headers=h["ed"],
    )
    assert r.status_code == 200, r.text
    entry = r.json()["entry"]
    assert entry["title"] == "Alpha notes" and entry["url_path"].startswith(
        "/shared/onl_"
    )
    # Still off.
    assert (await client.get("/api/gallery/public")).status_code == 404
    # Not for anyone but admins to switch on.
    r = await client.put(
        "/api/admin/gallery/settings", json={"public_enabled": True}, headers=h["ed"]
    )
    assert r.status_code == 403
    r = await client.put(
        "/api/admin/gallery/settings",
        json={"public_enabled": True, "title": "Our library"},
        headers=h["admin"],
    )
    assert r.status_code == 200

    page = await client.get("/api/gallery/public")
    assert page.status_code == 200
    assert page.headers["X-Robots-Tag"].startswith("noindex")
    body = page.json()
    assert body["title"] == "Our library"
    assert [e["title"] for e in body["entries"]] == ["Alpha notes"]
    assert "notebook_id" not in body["entries"][0]
    token_path = body["entries"][0]["url_path"]
    shared = await client.get(f"/api{token_path}")
    assert shared.status_code == 200 and shared.json()["notebook_name"] == "Alpha"

    # Admins hide an entry: gone from the public page, still in their list.
    admin_view = (await client.get("/api/admin/gallery", headers=h["admin"])).json()
    entry_id = admin_view["entries"][0]["id"]
    r = await client.patch(
        f"/api/admin/gallery/entries/{entry_id}",
        json={"hidden": True, "pinned": True},
        headers=h["admin"],
    )
    assert r.status_code == 200 and r.json()["hidden"] is True
    assert (await client.get("/api/gallery/public")).json()["entries"] == []
    assert (await client.get("/api/gallery", headers=h["eve"])).json()["entries"] == []
    assert (
        len((await client.get("/api/gallery", headers=h["admin"])).json()["entries"])
        == 1
    )

    # Unpublishing revokes the gallery link.
    await client.patch(
        f"/api/admin/gallery/entries/{entry_id}",
        json={"hidden": False},
        headers=h["admin"],
    )
    r = await client.delete("/api/notebooks/notebook:alpha/gallery", headers=h["ed"])
    assert r.status_code == 200 and r.json()["entry"] is None
    assert (await client.get(f"/api{token_path}")).status_code == 404
    assert (await client.get("/api/gallery/public")).json()["entries"] == []


@pytest.mark.asyncio
async def test_a_revoked_gallery_link_takes_the_entry_off_the_page(world: Dict) -> None:
    client, h = world["client"], world["as"]
    await client.put(
        "/api/admin/gallery/settings", json={"public_enabled": True}, headers=h["admin"]
    )
    await client.post("/api/notebooks/notebook:alpha/gallery", json={}, headers=h["ed"])
    links = (
        await client.get("/api/notebooks/notebook:alpha/share-links", headers=h["ed"])
    ).json()["links"]
    await client.delete(f"/api/share-links/{links[0]['id']}", headers=h["ed"])
    assert (await client.get("/api/gallery/public")).json()["entries"] == []
    # Publishing again makes a new link.
    r = await client.post(
        "/api/notebooks/notebook:alpha/gallery", json={}, headers=h["ed"]
    )
    assert r.json()["entry"]["url_path"]
    assert len((await client.get("/api/gallery/public")).json()["entries"]) == 1


@pytest.mark.asyncio
async def test_admin_removes_an_entry_and_its_link(world: Dict) -> None:
    client, h = world["client"], world["as"]
    await client.post("/api/notebooks/notebook:alpha/gallery", json={}, headers=h["ed"])
    entry = (await client.get("/api/admin/gallery", headers=h["admin"])).json()[
        "entries"
    ][0]
    r = await client.delete(
        f"/api/admin/gallery/entries/{entry['id']}", headers=h["admin"]
    )
    assert r.status_code == 200 and r.json()["entries"] == []
    assert (await client.get(f"/api{entry['url_path']}")).status_code == 404


# --- copies --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_duplicate_copies_everything_with_real_files(world: Dict) -> None:
    client, h, db = world["client"], world["as"], world["db"]
    r = await client.post(
        "/api/notebooks/notebook:alpha/duplicate", json={}, headers=h["ed"]
    )
    assert r.status_code == 200, r.text
    copy = r.json()
    assert copy["name"] == "Alpha (copy)"
    assert (
        copy["sources"],
        copy["notes"],
        copy["artifacts"],
        copy["chat_sessions"],
    ) == (
        1,
        1,
        1,
        1,
    )
    new_nb = copy["notebook_id"]
    assert new_nb != "notebook:alpha"

    nb = (await db.query(f"SELECT * FROM {new_nb}"))[0]
    assert str(nb["owner"]) == world["ids"]["ed"]
    assert nb["copied_from"] == "notebook:alpha" and nb["description"] == "About alpha"

    sources = await db.query(
        f"SELECT * FROM source WHERE id INSIDE (SELECT VALUE in FROM reference WHERE out = {new_nb})"
    )
    assert len(sources) == 1 and str(sources[0]["id"]) != "source:salpha"
    new_source = str(sources[0]["id"])
    copied_path = Path(sources[0]["asset"]["file_path"])
    original_path = world["uploads"] / "paper.pdf"
    assert copied_path != original_path and copied_path.is_file()
    assert not copied_path.is_symlink()
    assert os.stat(copied_path).st_ino != os.stat(original_path).st_ino
    assert copied_path.read_bytes() == original_path.read_bytes()
    # The original keeps its own file.
    original = (await db.query("SELECT * FROM source:salpha"))[0]
    assert original["asset"]["file_path"] == str(original_path)

    chunks = await db.query(
        f"SELECT * FROM source_embedding WHERE source = {new_source}"
    )
    insights = await db.query(
        f"SELECT * FROM source_insight WHERE source = {new_source}"
    )
    assert len(chunks) == 1 and len(insights) == 1

    notes = await db.query(
        f"SELECT * FROM note WHERE id INSIDE (SELECT VALUE in FROM artifact WHERE out = {new_nb})"
    )
    assert notes[0]["content"] == f"See [{new_source}]"

    artifacts = await db.query(
        f"SELECT * FROM generated_artifact WHERE notebook = {new_nb}"
    )
    assert len(artifacts) == 1  # the running one is not copied
    artifact = artifacts[0]
    assert artifact["source_ids"] == [new_source]
    from open_notebook.artifacts import files as artifact_files

    new_file = artifact_files.resolve_file(artifact["files"][0])
    old_file = artifact_files.resolve_file({"path": "aalpha/v1/chart.png"})
    assert new_file is not None and old_file is not None and new_file != old_file
    assert new_file.read_bytes() == b"png bytes"
    versions = await db.query(
        f"SELECT * FROM artifact_version WHERE artifact = {artifact['id']}"
    )
    assert versions[0]["files"][0]["path"] == artifact["files"][0]["path"]

    sessions = await db.query(
        f"SELECT * FROM chat_session WHERE id INSIDE (SELECT VALUE in FROM refers_to WHERE out = {new_nb})"
    )
    assert len(sessions) == 1
    checkpoints = await db.query(
        "SELECT * FROM chat_checkpoint WHERE thread_id = $t",
        {"t": str(sessions[0]["id"])},
    )
    assert len(checkpoints) == 1
    tags = await db.query(f"SELECT VALUE out FROM tagged WHERE in = {new_nb}")
    assert [str(t) for t in tags] == ["tag:t1"]

    # Deleting the copy leaves the original's file alone.
    r = await client.delete(
        f"/api/notebooks/{new_nb}?delete_exclusive_sources=true", headers=h["ed"]
    )
    assert r.status_code == 200
    assert original_path.is_file()


@pytest.mark.asyncio
async def test_duplicate_without_chats(world: Dict) -> None:
    client, h = world["client"], world["as"]
    r = await client.post(
        "/api/notebooks/notebook:alpha/duplicate",
        json={"include_chats": False, "name": "Fresh start"},
        headers=h["ed"],
    )
    assert r.json()["chat_sessions"] == 0 and r.json()["name"] == "Fresh start"


@pytest.mark.asyncio
async def test_copying_a_featured_notebook_into_your_own_space(world: Dict) -> None:
    client, h, db = world["client"], world["as"], world["db"]
    # Not readable yet: no copy.
    r = await client.post(
        "/api/notebooks/notebook:alpha/duplicate", json={}, headers=h["eve"]
    )
    assert r.status_code == 404
    await client.put(
        "/api/notebooks/notebook:alpha/featured",
        json={"featured": True},
        headers=h["ed"],
    )
    r = await client.post(
        "/api/notebooks/notebook:alpha/duplicate", json={}, headers=h["eve"]
    )
    assert r.status_code == 200, r.text
    copy = r.json()
    # Ed's chat is personal: it does not travel to Eve's copy.
    assert copy["chat_sessions"] == 0 and copy["sources"] == 1
    listed = {
        n["id"] for n in (await client.get("/api/notebooks", headers=h["eve"])).json()
    }
    assert copy["notebook_id"] in listed
    nb = (await db.query(f"SELECT owner, featured FROM {copy['notebook_id']}"))[0]
    assert str(nb["owner"]) == world["ids"]["eve"] and nb["featured"] is False
    # She can change her copy; Ed has no access to it.
    r = await client.put(
        f"/api/notebooks/{copy['notebook_id']}",
        json={"name": "Eve's"},
        headers=h["eve"],
    )
    assert r.status_code == 200
    assert (
        await client.get(f"/api/notebooks/{copy['notebook_id']}", headers=h["ed"])
    ).status_code == 404

    # A viewer account cannot own notebooks.
    r = await client.post(
        "/api/notebooks/notebook:alpha/duplicate", json={}, headers=h["vi"]
    )
    assert r.status_code == 403


@pytest.mark.asyncio
async def test_a_failed_copy_leaves_nothing_behind(
    world: Dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    from open_notebook.gallery import duplicate

    client, h, db = world["client"], world["as"], world["db"]
    before = await db.query("SELECT count() FROM notebook GROUP ALL")
    files_before = set(os.listdir(world["uploads"]))

    async def broken(*args: Any, **kwargs: Any) -> int:
        raise RuntimeError("disk on fire")

    monkeypatch.setattr(duplicate, "_copy_chats", broken)
    with pytest.raises(RuntimeError):
        await client.post(
            "/api/notebooks/notebook:alpha/duplicate", json={}, headers=h["ed"]
        )
    after = await db.query("SELECT count() FROM notebook GROUP ALL")
    assert after == before
    assert set(os.listdir(world["uploads"])) == files_before
    sources = await db.query("SELECT count() FROM source GROUP ALL")
    assert sources[0]["count"] == 1


# --- access keys ------------------------------------------------------------------------


def test_access_keys_cannot_feature_or_publish() -> None:
    from api.auth import key_may_request
    from api.principal import KIND_ACCESS_KEY, Principal

    key = Principal(kind=KIND_ACCESS_KEY, role="admin", user_id="user:k", key_id="k")
    for path in (
        "/api/notebooks/notebook:a/featured",
        "/api/notebooks/notebook:a/gallery",
    ):
        assert key_may_request(key, "PUT", path)
        assert key_may_request(key, "POST", path)
