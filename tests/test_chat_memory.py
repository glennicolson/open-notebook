"""Long-term chat memory: detection, storage, ranking, forget, API, local-only."""

import re
import zlib
from types import SimpleNamespace
from typing import AsyncIterator, List
from unittest.mock import AsyncMock, patch

import httpx
import pytest
import pytest_asyncio

from open_notebook.chat import memory
from open_notebook.chat.memory import (
    MemorySettings,
    capture_from_message,
    detect_forget_request,
    detect_memory_request,
    memories_for_prompt,
)
from open_notebook.observability import local_only
from open_notebook.observability.context import current_usage_context
from tests.memdb import memory_database

# --- detection ---------------------------------------------------------------


@pytest.mark.parametrize(
    "message, fact",
    [
        ("Remember that I prefer metric units.", "I prefer metric units"),
        ("please remember that my dog is called Rex", "My dog is called Rex"),
        ("Please remember: I teach chemistry", "I teach chemistry"),
        ("Remember I am allergic to peanuts", "I am allergic to peanuts"),
        ("remember my name is Sam!", "My name is Sam"),
        ("Can you remember that I'm vegetarian?", "I'm vegetarian"),
        ("Could you please remember that we meet on Mondays?", "We meet on Mondays"),
        ("Don't forget that I live in Leeds.", "I live in Leeds"),
        ("do not forget: the deadline is in May", "The deadline is in May"),
        ("Note that I work night shifts.", "I work night shifts"),
        ("Keep in mind that I am a beginner", "I am a beginner"),
        ("Make a note that the thesis is due in June", "The thesis is due in June"),
        ("Ok, remember that I like short answers.", "I like short answers"),
        (
            "Thanks for that. Please remember that I cite in APA style. "
            "What does chapter 2 say?",
            "I cite in APA style",
        ),
        ("For future reference, I use British spelling", "I use British spelling"),
        ("Memorize that my lab is room 204", "My lab is room 204"),
        ("Merk dir, dass ich Vegetarier bin.", "Ich Vegetarier bin"),
        ("Bitte merk dir: ich wohne in Köln", "Ich wohne in Köln"),
        ("Vergiss nicht, dass ich Lehrerin bin", "Ich Lehrerin bin"),
        ("Souviens-toi que je suis végétarien.", "Je suis végétarien"),
        ("N'oublie pas que j'habite à Lyon", "J'habite à Lyon"),
        ("Recuerda que soy vegetariano.", "Soy vegetariano"),
        ("No olvides que vivo en Madrid", "Vivo en Madrid"),
        ("Ricorda che sono vegetariano", "Sono vegetariano"),
        ("Lembre-se de que eu moro em Lisboa", "Eu moro em Lisboa"),
        ("Zapamiętaj, że jestem wegetarianinem", "Jestem wegetarianinem"),
        ("Запомни, что я вегетарианец", "Я вегетарианец"),
        ("请记住：我是素食者", "我是素食者"),
    ],
)
def test_detects_explicit_remember_requests(message, fact):
    assert detect_memory_request(message) == fact


@pytest.mark.parametrize(
    "message",
    [
        "Do you remember the paper?",
        "do you remember what I said about the paper",
        "Remember the paper we discussed?",
        "Remember the paper we discussed",
        "I remember that the paper said otherwise.",
        "What did I ask you to remember?",
        "Summarize the remembered events in chapter 3",
        "Note that the author disagrees with Smith.",
        "¿Recuerdas que hablamos del artículo?",
        "Erinnerst du dich an das Paper?",
        "Te souviens-tu de l'article ?",
        "",
        "   ",
        "Remember that",
    ],
)
def test_ignores_questions_and_ordinary_messages(message):
    assert detect_memory_request(message) is None


@pytest.mark.parametrize(
    "message, target",
    [
        ("Forget that I live in Leeds.", "I live in Leeds"),
        ("Please forget about my dog", "My dog"),
        ("forget what I said about the deadline", "The deadline"),
        ("Can you forget that I'm vegetarian?", "I'm vegetarian"),
        ("Stop remembering that I teach chemistry", "I teach chemistry"),
        ("Vergiss, dass ich in Köln wohne", "Ich in Köln wohne"),
        ("Oublie que je suis végétarien", "Je suis végétarien"),
        ("Olvida que vivo en Madrid", "Vivo en Madrid"),
    ],
)
def test_detects_forget_requests(message, target):
    assert detect_forget_request(message) == target


@pytest.mark.parametrize(
    "message",
    [
        "Don't forget that I live in Leeds",
        "Vergiss nicht, dass ich Lehrerin bin",
        "Forget it",
        "forget everything",
        "Did you forget my name?",
        "I forgot the title of the paper",
        "Olvidaste mi nombre",
    ],
)
def test_forget_detection_negatives(message):
    assert detect_forget_request(message) is None


def test_long_facts_are_cut_to_the_limit():
    fact = detect_memory_request("Remember that " + "word " * 400)
    assert fact is not None and len(fact) <= memory.MAX_MEMORY_CHARS


# --- fixtures ----------------------------------------------------------------


def _clear_singletons() -> None:
    from open_notebook.ai.models import DefaultModels

    MemorySettings.clear_instance()
    DefaultModels.clear_instance()


@pytest_asyncio.fixture
async def db() -> AsyncIterator[object]:
    _clear_singletons()
    async with memory_database() as connection:
        yield connection
    _clear_singletons()


async def _set(**values) -> None:
    settings = await memory.load_settings()
    for key, value in values.items():
        setattr(settings, key, value)
    await settings.update()


@pytest.fixture
def no_embedding():
    """No embedding model configured: embedding fails, memory still works."""

    async def _fail(text, **kwargs):
        raise ValueError("No embedding model configured")

    with patch("open_notebook.utils.embedding.generate_embedding", new=_fail):
        yield


# A bag-of-concepts embedder: words in a group share one dimension, so the
# vector path can find "vegetarian" from a question about dinner.
_GROUPS = [
    {"dog", "puppy", "canine", "pet", "rex"},
    {"vegetarian", "meat", "eat", "diet", "meal", "dinner", "cook", "recipe"},
    {"leeds", "city", "live", "town", "where"},
    {"metric", "units", "measure", "kilometres", "miles"},
]


def _fake_vector(text: str) -> List[float]:
    vector = [0.0] * 16
    for word in re.findall(r"\w+", text.lower()):
        for i, group in enumerate(_GROUPS):
            if word in group:
                vector[i] += 1.0
                break
        else:
            vector[4 + zlib.crc32(word.encode()) % 12] += 0.1
    return vector


@pytest.fixture
def fake_embedder():
    calls: List[str] = []
    features: List[str] = []

    async def _embed(text, **kwargs):
        calls.append(text)
        features.append(current_usage_context().feature or "")
        return _fake_vector(text)

    with patch("open_notebook.utils.embedding.generate_embedding", new=_embed):
        yield SimpleNamespace(calls=calls, features=features)


# --- storage -----------------------------------------------------------------


@pytest.mark.asyncio
async def test_settings_default_to_off(db):
    settings = await memory.load_settings()
    assert settings.enabled is False
    assert settings.auto_capture is True
    assert settings.max_in_prompt == 5


@pytest.mark.asyncio
async def test_disabled_memory_stores_and_returns_nothing(db, fake_embedder):
    result = await capture_from_message("Remember that I live in Leeds", "chat:1")
    assert result is None
    assert await memory.list_memories() == []
    await memory.add_memory("I like tea")  # manual add is allowed while off
    assert await memories_for_prompt("tea?") == []
    assert fake_embedder.calls == []  # nothing sent before opting in


@pytest.mark.asyncio
async def test_auto_capture_off_stores_nothing(db, no_embedding):
    await _set(enabled=True, auto_capture=False)
    assert await capture_from_message("Remember that I live in Leeds", None) is None
    assert await memory.list_memories() == []


@pytest.mark.asyncio
async def test_capture_crud_and_dedupe(db, fake_embedder):
    await _set(enabled=True)
    saved = await capture_from_message(
        "Please remember that I live in Leeds.", "chat_session:abc", user=None
    )
    assert saved is not None and saved["action"] == "saved"
    assert saved["memory"]["content"] == "I live in Leeds"
    assert fake_embedder.features == ["memory"]

    again = await capture_from_message("remember that i live in leeds!", "x")
    assert again is not None and again["action"] == "duplicate"
    assert again["memory"]["id"] == saved["memory"]["id"]

    rows = await memory.list_memories()
    assert len(rows) == 1
    row = rows[0]
    assert row["origin"] == "chat_session:abc"
    assert row["has_embedding"] is True
    assert "embedding" not in row

    edited = await memory.update_memory(row["id"], content="I live in York")
    assert edited["content"] == "I live in York" and edited["has_embedding"]
    disabled = await memory.update_memory(row["id"], enabled=False)
    assert disabled["enabled"] is False
    assert await memories_for_prompt("where do I live?") == []

    # A duplicate of a disabled memory switches it back on.
    dup = await memory.add_memory("I live in York.")
    assert dup["duplicate"] is True and dup["enabled"] is True

    assert [r["content"] for r in await memory.list_memories(q="YORK")] == [
        "I live in York"
    ]
    assert await memory.list_memories(q="paris") == []

    await memory.delete_memory(row["id"])
    assert await memory.list_memories() == []
    with pytest.raises(memory.NotFoundError):
        await memory.delete_memory(row["id"])


@pytest.mark.asyncio
async def test_validation_and_foreign_ids(db, no_embedding):
    with pytest.raises(memory.InvalidInputError):
        await memory.add_memory("  ")
    with pytest.raises(memory.InvalidInputError):
        await memory.add_memory("x" * (memory.MAX_MEMORY_CHARS + 1))
    for bad in ("notebook:abc", "chat_memory:a b", "source:x; DELETE chat_memory"):
        with pytest.raises(memory.NotFoundError):
            await memory.get_memory(bad)


@pytest.mark.asyncio
async def test_memories_are_scoped_by_user(db, no_embedding):
    await memory.add_memory("Alice likes jazz", user="user:alice")
    await memory.add_memory("Bob likes opera", user="user:bob")
    alice = await memory.list_memories(user="user:alice")
    assert [m["content"] for m in alice] == ["Alice likes jazz"]
    assert len(await memory.list_memories()) == 2
    bob_id = (await memory.list_memories(user="user:bob"))[0]["id"]
    with pytest.raises(memory.NotFoundError):
        await memory.delete_memory(bob_id, user="user:alice")
    assert await memory.delete_all_memories(user="user:alice") == 1
    assert [m["content"] for m in await memory.list_memories()] == ["Bob likes opera"]


@pytest.mark.asyncio
async def test_forget_deletes_the_best_match(db, no_embedding):
    await _set(enabled=True)
    await memory.add_memory("I live in Leeds")
    await memory.add_memory("My dog is called Rex")

    result = await capture_from_message("Forget that I live in Leeds.", "chat:1")
    assert result is not None and result["action"] == "forgotten"
    assert result["memory"]["content"] == "I live in Leeds"
    assert [m["content"] for m in await memory.list_memories()] == [
        "My dog is called Rex"
    ]

    nothing = await capture_from_message("Forget the previous approach", "chat:1")
    assert nothing == {"action": "not_found", "query": "The previous approach"}
    assert len(await memory.list_memories()) == 1


# --- ranking -----------------------------------------------------------------


@pytest.mark.asyncio
async def test_bm25_ranking_without_embeddings(db, no_embedding):
    await _set(enabled=True)
    for fact in (
        "I prefer metric units",
        "My dog is called Rex",
        "I work as a nurse",
        "I cite in APA style",
    ):
        await memory.add_memory(fact)
    top = await memories_for_prompt("Which citation style, APA or MLA?", limit=2)
    assert top[0]["content"] == "I cite in APA style"
    assert set(top[0]) == {"id", "content"}
    assert len(top) == 2

    # Unmatched questions fall back to the newest memories.
    recent = await memories_for_prompt("hello there", limit=2)
    assert [m["content"] for m in recent] == [
        "I cite in APA style",
        "I work as a nurse",
    ]

    await _set(max_in_prompt=3)
    assert len(await memories_for_prompt("anything")) == 3


@pytest.mark.asyncio
async def test_vector_ranking_with_fake_embedder(db, fake_embedder):
    await _set(enabled=True)
    for fact in (
        "I am vegetarian",
        "My dog is called Rex",
        "I live in Leeds",
        "I prefer metric units",
    ):
        await memory.add_memory(fact)
    fake_embedder.calls.clear()
    top = await memories_for_prompt("What should I cook for dinner tonight?", limit=1)
    assert [m["content"] for m in top] == ["I am vegetarian"]
    assert fake_embedder.calls == ["What should I cook for dinner tonight?"]
    assert set(fake_embedder.features) == {"memory"}

    # Everything fits: no extra embedding call is made.
    fake_embedder.calls.clear()
    assert len(await memories_for_prompt("cook dinner", limit=10)) == 4
    assert fake_embedder.calls == []


@pytest.mark.asyncio
async def test_memories_for_prompt_never_raises(db):
    with patch.object(memory, "load_settings", side_effect=RuntimeError("db down")):
        assert await memories_for_prompt("hi") == []
        assert await capture_from_message("Remember that I like tea", None) is None


# --- local-only ----------------------------------------------------------------


@pytest.mark.asyncio
async def test_local_only_blocks_the_embedding_but_keeps_the_memory(
    db, monkeypatch, _isolated_observability
):
    async def _stored_on() -> bool:
        return True

    monkeypatch.setattr(local_only, "_load_stored_setting", _stored_on)
    await _set(enabled=True)
    record = SimpleNamespace(
        id="model:emb",
        name="text-embedding-3-small",
        provider="openai",
        type="embedding",
        credential=None,
    )
    defaults = SimpleNamespace(default_embedding_model="model:emb")
    from open_notebook.ai.models import model_manager

    with (
        patch.object(
            model_manager, "get_defaults", new=AsyncMock(return_value=defaults)
        ),
        patch("open_notebook.ai.models.Model.get", new=AsyncMock(return_value=record)),
        patch("open_notebook.ai.key_provider.provision_provider_keys", new=AsyncMock()),
        patch.dict("os.environ", {"OPENAI_API_KEY": "test-key"}),
    ):
        result = await capture_from_message("Remember that I like tea", "chat:1")

    assert result is not None and result["action"] == "saved"
    rows = await memory.list_memories()
    assert rows[0]["content"] == "I like tea" and rows[0]["has_embedding"] is False
    blocked = [e for e in _isolated_observability if e.get("blocked")]
    assert blocked and blocked[0]["dest_host"] == "api.openai.com"


# --- API -----------------------------------------------------------------------


@pytest_asyncio.fixture
async def client(db, no_embedding) -> AsyncIterator[httpx.AsyncClient]:
    from api.main import app

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as http:
        yield http


@pytest.mark.asyncio
async def test_api_round_trip(client: httpx.AsyncClient):
    r = await client.get("/api/memory/settings")
    assert r.status_code == 200
    assert r.json() == {"enabled": False, "auto_capture": True, "max_in_prompt": 5}

    r = await client.put("/api/memory/settings", json={"enabled": True})
    assert r.status_code == 200 and r.json()["enabled"] is True
    r = await client.put("/api/memory/settings", json={"max_in_prompt": 99})
    assert r.status_code == 422

    r = await client.post("/api/memory", json={"content": "I prefer short answers"})
    assert r.status_code == 200
    created = r.json()
    assert created["duplicate"] is False and created["origin"] == "manual"
    r = await client.post("/api/memory", json={"content": "I prefer short answers."})
    assert r.json()["duplicate"] is True
    r = await client.post("/api/memory", json={"content": "x" * 1001})
    assert r.status_code == 422

    r = await client.get("/api/memory")
    assert [m["content"] for m in r.json()] == ["I prefer short answers"]
    r = await client.get("/api/memory", params={"q": "short"})
    assert len(r.json()) == 1

    memory_id = created["id"]
    r = await client.put(f"/api/memory/{memory_id}", json={"enabled": False})
    assert r.status_code == 200 and r.json()["enabled"] is False
    r = await client.put(f"/api/memory/{memory_id}", json={})
    assert r.status_code == 400
    r = await client.put("/api/memory/notebook:x", json={"enabled": True})
    assert r.status_code == 404

    await client.post("/api/memory", json={"content": "I use British spelling"})
    r = await client.delete(f"/api/memory/{memory_id}")
    assert r.status_code == 200
    r = await client.delete(f"/api/memory/{memory_id}")
    assert r.status_code == 404

    r = await client.delete("/api/memory")
    assert r.status_code == 400
    r = await client.delete("/api/memory", params={"confirm": "true"})
    assert r.status_code == 200 and r.json() == {"deleted": 1}
    assert (await client.get("/api/memory")).json() == []
