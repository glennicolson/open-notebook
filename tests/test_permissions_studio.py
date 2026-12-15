"""Who may use chats, citations, artifacts, study, podcasts, feeds and profiles
(ADR-029), through the HTTP API with real accounts on an embedded database.

The cast: ``admin``; ``ed`` (editor) owns notebook ``alpha``, shared with
``co`` as editor and ``vi`` as viewer; ``out`` (editor) has no access to it;
``admin`` owns ``beta``. Chats are personal: each person sees only their own.
"""

from typing import Any, AsyncIterator, Dict, List

import pytest
import pytest_asyncio

from api import access_keys, auth_login, users
from api.command_service import CommandService
from api.podcast_service import PodcastService
from api.routers import (
    artifacts,
    chat,
    citations,
    episode_profiles,
    library_chat,
    podcast_feeds,
    podcasts,
    source_chat,
    speaker_profiles,
    study,
)
from open_notebook.podcasts.models import PodcastEpisode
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
    chat.router,
    source_chat.router,
    library_chat.router,
    citations.router,
    artifacts.router,
    study.router,
    podcasts.router,
    podcast_feeds.router,
    episode_profiles.router,
    speaker_profiles.router,
]


@pytest.fixture(autouse=True)
def _no_jobs(monkeypatch: pytest.MonkeyPatch) -> None:
    """Nothing reaches the worker or a model here."""
    import open_notebook.domain.notebook as domain

    monkeypatch.setattr(domain, "submit_command", lambda *a, **k: "command:none")

    async def submit(*args: Any, **kwargs: Any) -> str:
        return "command:job"

    monkeypatch.setattr(CommandService, "submit_command_job", submit)


def _rid(text: str) -> Any:
    from open_notebook.database.repository import ensure_record_id

    return ensure_record_id(text)


@pytest_asyncio.fixture
async def world(accounts_db: Any) -> AsyncIterator[Dict[str, Any]]:
    db = accounts_db
    admin = await auth_login.create_login("admin", PASSWORD)
    ids = {"admin": admin.id}
    for name, role in (
        ("ed", "editor"),
        ("co", "editor"),
        ("vi", "viewer"),
        ("out", "editor"),
    ):
        user, _ = await users.create_user(name, role, password=PASSWORD)
        ids[name] = user.id

    await db.query(
        "CREATE notebook:alpha SET name = 'Alpha', description = '', owner = $ed;"
        "CREATE notebook:beta SET name = 'Beta', description = '', owner = $admin;"
        "CREATE notebook_share SET notebook = notebook:alpha, user = $co, role = 'editor';"
        "CREATE notebook_share SET notebook = notebook:alpha, user = $vi, role = 'viewer';"
        "CREATE source:salpha SET title = 'In alpha', topics = [], owner = $ed,"
        " full_text = 'The alpha source says the sky is green.';"
        "RELATE source:salpha->reference->notebook:alpha;"
        "CREATE source:sbeta SET title = 'In beta', topics = [], owner = $admin,"
        " full_text = 'The beta source holds a secret.';"
        "RELATE source:sbeta->reference->notebook:beta;"
        # Chats: ed's and vi's in alpha, one from before accounts, a source
        # chat of ed's and a library chat of ed's.
        "CREATE chat_session:ced SET title = 'ed chat', owner = $ed;"
        "RELATE chat_session:ced->refers_to->notebook:alpha;"
        "CREATE chat_session:cvi SET title = 'vi chat', owner = $vi;"
        "RELATE chat_session:cvi->refers_to->notebook:alpha;"
        "CREATE chat_session:cold SET title = 'old chat';"
        "RELATE chat_session:cold->refers_to->notebook:alpha;"
        "CREATE chat_session:csrc SET title = 'source chat', owner = $ed;"
        "RELATE chat_session:csrc->refers_to->source:salpha;"
        "CREATE chat_session:clib SET title = 'library chat', owner = $ed,"
        " scope = { kind: 'notebooks', notebook_ids: ['notebook:alpha'] };"
        # Artifacts and study.
        "CREATE generated_artifact:aalpha SET notebook = notebook:alpha,"
        " type_name = 'summary', type_title = 'Summary', title = 'A',"
        " status = 'completed', output_format = 'markdown', renderer = 'markdown',"
        " content = '# A', source_ids = ['source:salpha'];"
        "CREATE generated_artifact:abeta SET notebook = notebook:beta,"
        " type_name = 'summary', type_title = 'Summary', title = 'B',"
        " status = 'completed', output_format = 'markdown', renderer = 'markdown',"
        " content = '# B', source_ids = ['source:sbeta'];"
        "CREATE flashcard:falpha SET notebook = notebook:alpha,"
        " artifact = generated_artifact:aalpha, front = 'Q', back = 'A', tags = [],"
        " suspended = false, state = 'new', reps = 0, lapses = 0;"
        "CREATE flashcard:fbeta SET notebook = notebook:beta, front = 'Q2',"
        " back = 'A2', tags = [], suspended = false, state = 'new', reps = 0,"
        " lapses = 0;"
        # Podcasts: one episode of alpha, one without a notebook.
        "CREATE episode:ealpha SET name = 'Alpha show', episode_profile = {name: 'p'},"
        " speaker_profile = {name: 's'}, briefing = 'b', content = 'c',"
        " audio_file = 'alpha.mp3', notebook = notebook:alpha,"
        " command = command:failed;"
        "CREATE episode:eloose SET name = 'Loose show', episode_profile = {name: 'p'},"
        " speaker_profile = {name: 's'}, briefing = 'b', content = 'c',"
        " audio_file = 'loose.mp3';",
        {k: _rid(v) for k, v in ids.items()},
    )
    async with client_for(accounts_app(ROUTERS)) as client:
        heads = {name: await sign_in(client, name) for name in ids}
        yield {"client": client, "ids": ids, "as": heads, "db": db}


async def _read_key(world: Dict[str, Any], user: str) -> dict:
    u = await users.require_user(world["ids"][user])
    _, token = await access_keys.create_access_key(u.id, u.role, "k", ["read"])
    return bearer(token)


def _ids(response: Any) -> set:
    return {item["id"] for item in response.json()}


async def _get(world: Dict, who: str, url: str, **kw: Any) -> Any:
    return await world["client"].get(url, headers=world["as"][who], **kw)


async def _post(world: Dict, who: str, url: str, body: Any = None) -> Any:
    return await world["client"].post(url, headers=world["as"][who], json=body)


# --- notebook chat ---------------------------------------------------------------


@pytest.mark.asyncio
async def test_chat_list_shows_only_own_sessions(world: Dict) -> None:
    url = "/api/chat/sessions?notebook_id=notebook:alpha"
    assert _ids(await _get(world, "ed", url)) == {"chat_session:ced"}
    assert _ids(await _get(world, "vi", url)) == {"chat_session:cvi"}
    # Chats from before accounts: the admin's.
    assert _ids(await _get(world, "admin", url)) == {"chat_session:cold"}
    assert (await _get(world, "out", url)).status_code == 404


@pytest.mark.asyncio
async def test_viewer_starts_own_chat_and_it_is_theirs(world: Dict) -> None:
    created = await _post(
        world, "vi", "/api/chat/sessions", {"notebook_id": "notebook:alpha"}
    )
    assert created.status_code == 200, created.text
    rows = await world["db"].query(
        "SELECT VALUE owner FROM $id", {"id": _rid(created.json()["id"])}
    )
    assert str(rows[0]) == world["ids"]["vi"]
    refused = await _post(
        world, "out", "/api/chat/sessions", {"notebook_id": "notebook:alpha"}
    )
    assert refused.status_code == 404


@pytest.mark.asyncio
async def test_someone_elses_chat_is_not_found(world: Dict) -> None:
    client = world["client"]
    for who in ("vi", "co", "admin", "out"):
        got = await _get(world, who, "/api/chat/sessions/chat_session:ced")
        assert got.status_code == 404, who
    renamed = await client.put(
        "/api/chat/sessions/chat_session:ced",
        headers=world["as"]["co"],
        json={"title": "mine now"},
    )
    assert renamed.status_code == 404
    deleted = await client.delete(
        "/api/chat/sessions/chat_session:ced", headers=world["as"]["vi"]
    )
    assert deleted.status_code == 404
    own = await client.put(
        "/api/chat/sessions/chat_session:ced",
        headers=world["as"]["ed"],
        json={"title": "renamed"},
    )
    assert own.status_code == 200, own.text


@pytest.mark.asyncio
async def test_notebook_chat_route_refuses_others_source_and_library_chats(
    world: Dict,
) -> None:
    for session in ("chat_session:csrc", "chat_session:clib"):
        assert (
            await _get(world, "vi", f"/api/chat/sessions/{session}")
        ).status_code == 404
    sent = await _post(
        world,
        "vi",
        "/api/chat/execute",
        {"session_id": "chat_session:csrc", "message": "hi", "context": {}},
    )
    assert sent.status_code == 404


@pytest.mark.asyncio
async def test_read_only_key_reads_own_chat_but_cannot_change_it(world: Dict) -> None:
    client = world["client"]
    key = await _read_key(world, "ed")
    listed = await client.get(
        "/api/chat/sessions?notebook_id=notebook:alpha", headers=key
    )
    assert _ids(listed) == {"chat_session:ced"}
    created = await client.post(
        "/api/chat/sessions", headers=key, json={"notebook_id": "notebook:alpha"}
    )
    assert created.status_code == 403
    deleted = await client.delete("/api/chat/sessions/chat_session:ced", headers=key)
    assert deleted.status_code == 403


@pytest.mark.asyncio
async def test_chat_context_needs_every_item_readable(world: Dict) -> None:
    body = {"notebook_id": "notebook:alpha", "context_config": {"sources": {}}}
    assert (await _post(world, "out", "/api/chat/context", body)).status_code == 404
    body["context_config"] = {"sources": {"source:sbeta": "full content"}}
    assert (await _post(world, "ed", "/api/chat/context", body)).status_code == 404


# --- source chat -----------------------------------------------------------------


@pytest.mark.asyncio
async def test_source_chat_is_personal_and_needs_the_source(world: Dict) -> None:
    url = "/api/sources/salpha/chat/sessions"
    assert _ids(await _get(world, "ed", url)) == {"chat_session:csrc"}
    assert _ids(await _get(world, "vi", url)) == set()
    assert (await _get(world, "out", url)).status_code == 404
    other = await _get(world, "vi", f"{url}/csrc")
    assert other.status_code == 404
    refused = await _post(
        world, "vi", "/api/sources/sbeta/chat/sessions", {"source_id": "source:sbeta"}
    )
    assert refused.status_code == 404


# --- library chat ----------------------------------------------------------------


@pytest.mark.asyncio
async def test_library_chat_scope_and_ownership(world: Dict) -> None:
    client = world["client"]
    beta = {"scope": {"kind": "notebooks", "notebook_ids": ["notebook:beta"]}}
    assert (
        await _post(world, "ed", "/api/library-chat/sessions", beta)
    ).status_code == 404
    alpha = {"scope": {"kind": "notebooks", "notebook_ids": ["notebook:alpha"]}}
    made = await _post(world, "vi", "/api/library-chat/sessions", alpha)
    assert made.status_code == 200, made.text
    assert _ids(await _get(world, "vi", "/api/library-chat/sessions")) == {
        made.json()["id"]
    }
    assert _ids(await _get(world, "ed", "/api/library-chat/sessions")) == {
        "chat_session:clib"
    }
    got = await client.get("/api/library-chat/sessions/clib", headers=world["as"]["vi"])
    assert got.status_code == 404


@pytest.mark.asyncio
async def test_library_context_reaches_only_readable_notebooks(
    world: Dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: List[Any] = []

    async def fake_context(question: str, scope: Any) -> Dict[str, Any]:
        seen.append(scope)
        return {"sources": [], "notes": [], "scope": scope.model_dump()}

    monkeypatch.setattr(library_chat, "build_library_context", fake_context)
    whole = {"question": "what?", "scope": {"kind": "library"}}
    response = await _post(world, "vi", "/api/library-chat/context", whole)
    assert response.status_code == 200, response.text
    assert seen[-1].kind == "notebooks"
    assert seen[-1].notebook_ids == ["notebook:alpha"]

    nothing = await _post(world, "out", "/api/library-chat/context", whole)
    assert nothing.status_code == 200
    assert nothing.json()["source_count"] == 0
    assert len(seen) == 1  # nothing to search for out

    named = {"question": "q", "scope": {"kind": "notebooks", "notebook_ids": ["beta"]}}
    assert (
        await _post(world, "vi", "/api/library-chat/context", named)
    ).status_code == 404


# --- citations -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_citations_never_load_unreadable_records(
    world: Dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    from open_notebook.citations import VerificationResult

    ledgers: List[set] = []

    async def fake_run(answer: str, ledger: Any, **kwargs: Any) -> Any:
        ledgers.append(set(ledger.ref_ids()))
        return VerificationResult.model_validate(
            {"citations": [], "claims": [], "summary": {}}
        )

    monkeypatch.setattr(citations, "run_verification", fake_run)
    answer = "Green sky [source:salpha]. A secret [source:sbeta]."
    response = await _post(world, "vi", "/api/citations/verify", {"answer": answer})
    assert response.status_code == 200, response.text
    assert ledgers[-1] == {"source:salpha"}

    refused = await _post(
        world,
        "vi",
        "/api/citations/verify",
        {"answer": answer, "source_id": "source:sbeta"},
    )
    assert refused.status_code == 404


@pytest.mark.asyncio
async def test_citation_settings_and_stored_results(world: Dict) -> None:
    client = world["client"]
    put = await client.put(
        "/api/citations/settings", headers=world["as"]["ed"], json={"enabled": True}
    )
    assert put.status_code == 403
    put = await client.put(
        "/api/citations/settings", headers=world["as"]["admin"], json={"enabled": True}
    )
    assert put.status_code == 200, put.text
    others = await _get(
        world, "vi", "/api/citations/verifications?session_id=chat_session:ced"
    )
    assert others.status_code == 404
    own = await _get(
        world, "ed", "/api/citations/verifications?session_id=chat_session:ced"
    )
    assert own.status_code == 200


# --- artifacts -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_artifact_types_are_read_by_all_and_changed_by_admins(
    world: Dict,
) -> None:
    client = world["client"]
    await _post(world, "admin", "/api/artifact-types/restore-defaults")
    listed = await _get(world, "vi", "/api/artifact-types")
    assert listed.status_code == 200 and listed.json()
    type_id = listed.json()[0]["id"]
    body = {"title": "Mine", "name": "mine", "prompt": "Write it."}
    # Editors make their own types (ADR-044); viewers only use them, and the
    # built-in ones, owned by nobody, are changed by admins only.
    assert (await _post(world, "vi", "/api/artifact-types", body)).status_code == 403
    deleted = await client.delete(
        f"/api/artifact-types/{type_id}", headers=world["as"]["ed"]
    )
    assert deleted.status_code == 403
    restored = await _post(world, "co", "/api/artifact-types/restore-defaults")
    assert restored.status_code == 403
    restored = await _post(world, "admin", "/api/artifact-types/restore-defaults")
    assert restored.status_code == 200


@pytest.mark.asyncio
async def test_artifacts_follow_their_notebook(world: Dict) -> None:
    client = world["client"]
    url = "/api/artifacts?notebook_id=notebook:alpha"
    assert _ids(await _get(world, "vi", url)) == {"generated_artifact:aalpha"}
    assert (await _get(world, "out", url)).status_code == 404
    one = "/api/artifacts/generated_artifact:aalpha"
    assert (await _get(world, "vi", one)).status_code == 200
    assert (await _get(world, "out", one)).status_code == 404
    assert (await _get(world, "vi", f"{one}/export")).status_code == 200
    assert (
        await _get(world, "ed", "/api/artifacts/generated_artifact:abeta")
    ).status_code == 404
    assert (await _post(world, "vi", f"{one}/regenerate")).status_code == 403
    assert (await client.delete(one, headers=world["as"]["vi"])).status_code == 403
    assert (await client.delete(one, headers=world["as"]["co"])).status_code == 200


@pytest.mark.asyncio
async def test_generating_an_artifact_needs_editor(world: Dict) -> None:
    types = (await _post(world, "admin", "/api/artifact-types/restore-defaults")).json()
    body = {"notebook_id": "notebook:alpha", "type_id": types[0]["id"]}
    assert (await _post(world, "vi", "/api/artifacts", body)).status_code == 403
    assert (await _post(world, "out", "/api/artifacts", body)).status_code == 404
    made = await _post(world, "co", "/api/artifacts", body)
    assert made.status_code == 202, made.text
    key = await _read_key(world, "ed")
    keyed = await world["client"].post("/api/artifacts", headers=key, json=body)
    assert keyed.status_code == 403


# --- study -----------------------------------------------------------------------


@pytest.mark.asyncio
async def test_cards_by_artifact_id_bind_as_a_record(world: Dict) -> None:
    for artifact_id in ("generated_artifact:aalpha", "aalpha"):
        cards = await _get(world, "vi", f"/api/study/cards?artifact_id={artifact_id}")
        assert cards.status_code == 200, cards.text
        assert _ids(cards) == {"flashcard:falpha"}
    refused = await _get(world, "out", "/api/study/cards?artifact_id=aalpha")
    assert refused.status_code == 404


@pytest.mark.asyncio
async def test_card_lists_and_summary_hide_unreadable_notebooks(world: Dict) -> None:
    assert _ids(await _get(world, "vi", "/api/study/cards")) == {"flashcard:falpha"}
    assert _ids(await _get(world, "out", "/api/study/cards")) == set()
    assert _ids(await _get(world, "admin", "/api/study/cards")) == {
        "flashcard:falpha",
        "flashcard:fbeta",
    }
    summary = (await _get(world, "out", "/api/study/summary")).json()
    assert summary["notebooks"] == []
    queue = await _get(world, "vi", "/api/study/queue")
    assert {c["notebook_id"] for c in queue.json()} <= {"notebook:alpha"}
    assert (
        await _get(world, "out", "/api/study/export?notebook_id=notebook:alpha")
    ).status_code == 404


@pytest.mark.asyncio
async def test_changing_cards_needs_editor(world: Dict) -> None:
    client = world["client"]
    review = {"rating": 3}
    url = "/api/study/cards/flashcard:falpha"
    assert (await _post(world, "vi", f"{url}/review", review)).status_code == 403
    assert (await _post(world, "out", f"{url}/review", review)).status_code == 404
    assert (await _post(world, "co", f"{url}/review", review)).status_code == 200
    updated = await client.put(url, headers=world["as"]["vi"], json={"front": "x"})
    assert updated.status_code == 403
    card = {"notebook_id": "notebook:alpha", "front": "F", "back": "B"}
    assert (await _post(world, "vi", "/api/study/cards", card)).status_code == 403
    assert (await _post(world, "ed", "/api/study/cards", card)).status_code == 201


# --- podcasts --------------------------------------------------------------------


@pytest.mark.asyncio
async def test_episode_list_and_get_follow_the_notebook(world: Dict) -> None:
    assert _ids(await _get(world, "vi", "/api/podcasts/episodes")) == {"episode:ealpha"}
    assert _ids(await _get(world, "out", "/api/podcasts/episodes")) == set()
    assert _ids(await _get(world, "admin", "/api/podcasts/episodes")) == {
        "episode:ealpha",
        "episode:eloose",
    }
    assert (
        await _get(world, "vi", "/api/podcasts/episodes/episode:ealpha")
    ).status_code == 200
    assert (
        await _get(world, "out", "/api/podcasts/episodes/episode:ealpha")
    ).status_code == 404
    # No notebook: admins only.
    assert (
        await _get(world, "ed", "/api/podcasts/episodes/episode:eloose")
    ).status_code == 404
    assert (
        await _get(world, "admin", "/api/podcasts/episodes/episode:eloose")
    ).status_code == 200
    assert (
        await _get(world, "out", "/api/podcasts/episodes/episode:ealpha/audio")
    ).status_code == 404


@pytest.mark.asyncio
async def test_deleting_an_episode_needs_editor(world: Dict) -> None:
    client = world["client"]
    url = "/api/podcasts/episodes/episode:ealpha"
    assert (await client.delete(url, headers=world["as"]["vi"])).status_code == 403
    assert (await client.delete(url, headers=world["as"]["out"])).status_code == 404
    assert (await client.delete(url, headers=world["as"]["co"])).status_code == 200


@pytest.mark.asyncio
async def test_generating_a_podcast_needs_editor_or_admin(
    world: Dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: List[Dict[str, Any]] = []

    async def submit(**kwargs: Any) -> str:
        calls.append(kwargs)
        return "command:podcast"

    monkeypatch.setattr(PodcastService, "submit_generation_job", submit)
    body = {
        "episode_profile": "p",
        "speaker_profile": "s",
        "episode_name": "n",
        "notebook_id": "notebook:alpha",
    }
    url = "/api/podcasts/generate"
    assert (await _post(world, "vi", url, body)).status_code == 403
    assert (await _post(world, "out", url, body)).status_code == 404
    assert (await _post(world, "co", url, body)).status_code == 200
    loose = {**body, "notebook_id": None, "content": "text"}
    assert (await _post(world, "ed", url, loose)).status_code == 403
    assert (await _post(world, "admin", url, loose)).status_code == 200
    assert len(calls) == 2


@pytest.mark.asyncio
async def test_retry_keeps_the_episode_notebook(
    world: Dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: List[Dict[str, Any]] = []

    async def submit(**kwargs: Any) -> str:
        calls.append(kwargs)
        return "command:again"

    async def failed(self: Any) -> dict:
        return {"status": "failed", "error_message": "boom"}

    monkeypatch.setattr(PodcastService, "submit_generation_job", submit)
    monkeypatch.setattr(PodcastEpisode, "get_job_detail", failed)
    url = "/api/podcasts/episodes/episode:ealpha/retry"
    assert (await _post(world, "vi", url)).status_code == 403
    retried = await _post(world, "co", url)
    assert retried.status_code == 200, retried.text
    assert calls[0]["notebook_id"] == "notebook:alpha"


# --- podcast feeds ---------------------------------------------------------------


@pytest.mark.asyncio
async def test_feed_of_a_notebook_is_its_owners(world: Dict) -> None:
    url = "/api/podcasts/feeds"
    body = {"notebook_id": "notebook:alpha"}
    assert (await _post(world, "co", url, body)).status_code == 403
    assert (await _post(world, "vi", url, body)).status_code == 403
    assert (await _post(world, "out", url, body)).status_code == 404
    made = await _post(world, "ed", url, body)
    assert made.status_code == 200, made.text
    assert made.json()["url"]
    assert (await _post(world, "ed", url, {})).status_code == 403
    everything = await _post(world, "admin", url, {})
    assert everything.status_code == 200

    assert _ids(await _get(world, "ed", url)) == {made.json()["id"]}
    assert _ids(await _get(world, "co", url)) == set()
    assert _ids(await _get(world, "admin", url)) == {
        made.json()["id"],
        everything.json()["id"],
    }


@pytest.mark.asyncio
async def test_rotating_and_revoking_feeds(world: Dict) -> None:
    client = world["client"]
    everything = (await _post(world, "admin", "/api/podcasts/feeds", {})).json()
    alpha = (
        await _post(
            world, "ed", "/api/podcasts/feeds", {"notebook_id": "notebook:alpha"}
        )
    ).json()
    rotate_all = f"/api/podcasts/feeds/{everything['id']}/rotate"
    assert (await _post(world, "ed", rotate_all)).status_code == 404
    assert (await _post(world, "admin", rotate_all)).status_code == 200
    revoke_alpha = f"/api/podcasts/feeds/{alpha['id']}"
    assert (
        await client.delete(revoke_alpha, headers=world["as"]["co"])
    ).status_code == 403
    assert (
        await client.delete(revoke_alpha, headers=world["as"]["out"])
    ).status_code == 404
    assert (
        await client.delete(revoke_alpha, headers=world["as"]["ed"])
    ).status_code == 200


# --- profiles --------------------------------------------------------------------


@pytest.mark.asyncio
async def test_profiles_are_read_by_all_and_changed_by_admins(world: Dict) -> None:
    client = world["client"]
    # Profiles are owned library items (ADR-044): viewers use them and make
    # none; nobody changes or copies a profile they cannot see.
    bodies = {
        "/api/episode-profiles": {
            "name": "e",
            "speaker_config": "speaker_profile:x",
            "default_briefing": "b",
        },
        "/api/speaker-profiles": {
            "name": "s",
            "speakers": [
                {"name": "H", "voice_id": "v", "backstory": "b", "personality": "p"}
            ],
        },
    }
    for path in ("/api/episode-profiles", "/api/speaker-profiles"):
        assert (await _get(world, "vi", path)).status_code == 200
        assert (await _post(world, "vi", path, bodies[path])).status_code == 403
        assert (
            await client.put(f"{path}/x", headers=world["as"]["ed"], json=bodies[path])
        ).status_code in (403, 404)
        assert (
            await client.delete(f"{path}/x", headers=world["as"]["co"])
        ).status_code in (403, 404)
        assert (await _post(world, "ed", f"{path}/x/duplicate")).status_code in (
            403,
            404,
        )
        # An admin gets past the check (and on to the missing profile).
        assert (
            await client.delete(f"{path}/x", headers=world["as"]["admin"])
        ).status_code != 403
