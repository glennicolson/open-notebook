"""Citation verification API against an embedded SurrealDB (ADR-022)."""

from typing import Any, AsyncIterator
from unittest.mock import AsyncMock, patch

import httpx
import pytest
import pytest_asyncio

from open_notebook.domain.citation import CitationSettings
from tests.memdb import memory_database

SOURCE_TEXT = (
    "The lighthouse at Cape Verity was first lit in 1874. Its lamp burned whale oil until "
    "1902, when it was converted to kerosene.\n\nKeepers rotated every three months because "
    "the rock had no fresh water."
)


@pytest_asyncio.fixture
async def client() -> AsyncIterator[httpx.AsyncClient]:
    CitationSettings.clear_instance()
    async with memory_database() as db:
        await db.query(
            """
            CREATE notebook:nb SET name = 'Lights', description = '';
            CREATE source:light SET title = 'Cape Verity', full_text = $text;
            CREATE source_insight:sum SET source = source:light, insight_type = 'summary',
                content = 'A history of the Cape Verity lighthouse and its keepers.';
            CREATE note:mine SET title = 'Visit', content = 'We visited the lighthouse in spring.';
            RELATE source:light->reference->notebook:nb;
            RELATE note:mine->artifact->notebook:nb;
            CREATE chat_session:s1 SET title = 'Chat';
            """,
            {"text": SOURCE_TEXT},
        )
        from api.main import app

        transport = httpx.ASGITransport(app=app)
        with patch(
            "open_notebook.ai.models.model_manager.get_embedding_model",
            AsyncMock(return_value=None),
        ):
            async with httpx.AsyncClient(
                transport=transport, base_url="http://test"
            ) as http:
                yield http
    CitationSettings.clear_instance()


ANSWER = (
    "The Cape Verity lighthouse was first lit in 1874 [source:light]. "
    'Its keepers said "the rock sings at night" [source:light]. '
    "Keepers were paid in gold coins [source:ghost]."
)


@pytest.mark.asyncio
async def test_verify_with_notebook_context_returns_statuses_and_offsets(client):
    response = await client.post(
        "/api/citations/verify",
        json={
            "answer": ANSWER,
            "notebook_id": "notebook:nb",
            "context_config": {
                "sources": {"source:light": "full content"},
                "notes": {},
            },
            "include_passages": True,
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert [s["status"] for s in body["sentences"]] == [
        "supported",
        "unsupported",
        "citation_not_found",
    ]
    match = body["sentences"][0]["match"]
    assert SOURCE_TEXT[match["char_start"] : match["char_end"]] == match["text"]
    assert body["sentences"][1]["flags"] == ["quote_not_found"]
    assert body["summary"]["cited_sentences"] == 3
    assert body["stored"] is False
    assert {p["ref_id"] for p in body["passages"]} == {
        "source:light",
        "source_insight:sum",
    }
    assert all(p["id"].startswith(p["ref_id"] + "#") for p in body["passages"])


@pytest.mark.asyncio
async def test_cited_record_outside_the_context_is_loaded_and_marked(
    client: httpx.AsyncClient,
):
    response = await client.post(
        "/api/citations/verify",
        json={"answer": "The lamp burned whale oil until 1902 [source:light]."},
    )
    sentence = response.json()["sentences"][0]
    assert sentence["status"] == "supported"
    assert sentence["citations"][0]["in_context"] is False
    assert "not_in_context" in sentence["flags"]


@pytest.mark.asyncio
async def test_source_chat_and_explicit_passages(client: httpx.AsyncClient):
    by_source = await client.post(
        "/api/citations/verify",
        json={
            "answer": "Keepers rotated every three months [source:light].",
            "source_id": "source:light",
        },
    )
    assert by_source.json()["sentences"][0]["citations"][0]["in_context"] is True

    explicit = await client.post(
        "/api/citations/verify",
        json={
            "answer": "Otters hold hands while sleeping [note:custom].",
            "passages": [
                {
                    "ref_id": "note:custom",
                    "text": "Sea otters hold hands while they sleep.",
                }
            ],
        },
    )
    assert explicit.json()["sentences"][0]["status"] == "supported"

    bad = await client.post(
        "/api/citations/verify",
        json={
            "answer": "x [note:a].",
            "passages": [{"ref_id": "podcast:1", "text": "nope"}],
        },
    )
    assert bad.status_code == 400


@pytest.mark.asyncio
async def test_results_are_stored_per_session_and_found_by_answer_text(
    client: httpx.AsyncClient,
):
    first = await client.post(
        "/api/citations/verify",
        json={
            "answer": ANSWER,
            "source_id": "source:light",
            "session_id": "chat_session:s1",
            "message_id": "m1",
        },
    )
    assert first.json()["stored"] is True
    # Verifying the same answer again updates the row instead of adding one.
    await client.post(
        "/api/citations/verify",
        json={"answer": ANSWER, "source_id": "source:light", "session_id": "s1"},
    )
    listed = (
        await client.get("/api/citations/verifications", params={"session_id": "s1"})
    ).json()
    assert len(listed) == 1
    assert listed[0]["result"]["summary"]["cited_sentences"] == 3

    lookup = await client.post(
        "/api/citations/verifications/lookup",
        json={
            "session_id": "chat_session:s1",
            "answers": ["never verified", ANSWER + "  "],
        },
    )
    results = lookup.json()["results"]
    assert results[0] is None
    assert results[1]["summary"]["supported"] == 1


@pytest.mark.asyncio
async def test_stale_passages_from_a_resync_reach_the_stored_results(
    client: httpx.AsyncClient,
):
    from open_notebook import resync
    from open_notebook.database.repository import repo_query

    body = {"answer": ANSWER, "source_id": "source:light", "session_id": "s1"}
    verified = (await client.post("/api/citations/verify", json=body)).json()
    passage = next(
        c["match"]["passage_id"]
        for s in verified["sentences"]
        for c in s["citations"]
        if c.get("match")
    )
    assert verified["stale_passages"] == []
    stored = await repo_query("SELECT result FROM citation_verification")
    assert "stale_passages" not in stored[0]["result"]

    # A re-sync changed the text the citation points into.
    start, end = (int(n) for n in passage.split("#")[1].split("-"))
    assert await resync.mark_stale_citations("source:light", [[start, end]]) == 1

    lookup = await client.post(
        "/api/citations/verifications/lookup",
        json={"session_id": "s1", "answers": [ANSWER]},
    )
    assert lookup.json()["results"][0]["stale_passages"] == [passage]
    listed = (
        await client.get("/api/citations/verifications", params={"session_id": "s1"})
    ).json()
    assert listed[0]["result"]["stale_passages"] == [passage]

    # Verifying again checks the current text: nothing is stale any more.
    await client.post("/api/citations/verify", json=body)
    lookup = await client.post(
        "/api/citations/verifications/lookup",
        json={"session_id": "s1", "answers": [ANSWER]},
    )
    assert lookup.json()["results"][0]["stale_passages"] == []


@pytest.mark.asyncio
async def test_deleting_the_chat_session_removes_its_verifications(
    client: httpx.AsyncClient,
):
    from open_notebook.database.repository import repo_query

    await client.post(
        "/api/citations/verify",
        json={"answer": ANSWER, "session_id": "chat_session:s1"},
    )
    assert await repo_query("SELECT * FROM citation_verification")
    await repo_query("DELETE chat_session:s1")
    assert await repo_query("SELECT * FROM citation_verification") == []


@pytest.mark.asyncio
async def test_explicit_delete(client: httpx.AsyncClient):
    await client.post(
        "/api/citations/verify", json={"answer": ANSWER, "session_id": "s1"}
    )
    assert (
        await client.delete("/api/citations/verifications", params={"session_id": "s1"})
    ).status_code == 200
    assert (
        await client.get("/api/citations/verifications", params={"session_id": "s1"})
    ).json() == []


@pytest.mark.asyncio
async def test_unknown_notebook_is_404_and_empty_answer_is_422(
    client: httpx.AsyncClient,
):
    missing = await client.post(
        "/api/citations/verify",
        json={"answer": "x [source:light].", "notebook_id": "notebook:none"},
    )
    assert missing.status_code == 404
    assert (
        await client.post("/api/citations/verify", json={"answer": ""})
    ).status_code == 422


@pytest.mark.asyncio
async def test_settings_round_trip_and_entailment_tier(client: httpx.AsyncClient):
    defaults = (await client.get("/api/citations/settings")).json()
    assert defaults == {
        "enabled": True,
        "use_embeddings": True,
        "flag_uncited": True,
        "llm_entailment": False,
        "entailment_model": None,
    }
    updated = await client.put(
        "/api/citations/settings", json={"llm_entailment": True, "flag_uncited": False}
    )
    assert updated.json()["llm_entailment"] is True
    assert (await client.get("/api/citations/settings")).json()["flag_uncited"] is False

    class FakeModel:
        async def ainvoke(self, prompt: Any) -> Any:
            assert "CLAIM: The Cape Verity lighthouse was first lit in 1874." in prompt

            class Message:
                content = (
                    '{"verdicts": [{"index": 0, "verdict": "partially_supported"}]}'
                )

            return Message()

    with patch(
        "open_notebook.citations.entailment.provision_langchain_model",
        AsyncMock(return_value=FakeModel()),
    ) as provision:
        response = await client.post(
            "/api/citations/verify",
            json={
                "answer": "The Cape Verity lighthouse was first lit in 1874 [source:light]."
            },
        )
    body = response.json()
    assert body["tiers"] == ["lexical", "llm"]
    assert body["sentences"][0]["status"] == "partially_supported"
    assert body["sentences"][0]["method"] == "llm"
    assert provision.await_args is not None
    assert provision.await_args.args[2] == "tools"


@pytest.mark.asyncio
async def test_embedding_model_is_used_when_configured(client: httpx.AsyncClient):
    async def fake_embeddings(texts: list[str]) -> list[list[float]]:
        return [[1.0, 0.0] for _ in texts]

    with (
        patch(
            "open_notebook.ai.models.model_manager.get_embedding_model",
            AsyncMock(return_value=object()),
        ),
        patch("open_notebook.utils.embedding.generate_embeddings", fake_embeddings),
    ):
        response = await client.post(
            "/api/citations/verify",
            json={
                "answer": "The lighthouse lamp used animal fat as fuel at first [source:light]."
            },
        )
    body = response.json()
    assert "embedding" in body["tiers"]
    assert body["sentences"][0]["method"] == "lexical+embedding"
