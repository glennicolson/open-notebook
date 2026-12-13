"""Ask keeps the search hits it answered from and verifies the final answer
against them after `complete` (ADR-019)."""

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from api.routers.search import stream_ask_response, verify_ask_answer
from open_notebook.domain.citation import CitationSettings
from open_notebook.graphs.ask import supplied_passages
from tests.memdb import memory_database

SOURCE_TEXT = (
    "Chapter one covers tides.\n\nSpring tides happen at full and new moon, when the sun "
    "and moon pull along the same line.\n\nNeap tides happen at the quarter moons."
)
CHUNK = "Spring tides happen at full and new moon, when the sun and moon pull along the same line."


def test_supplied_passages_keeps_only_what_the_verifier_needs():
    rows = supplied_passages(
        [
            {
                "id": "source:t",
                "parent_id": "source:t",
                "title": "Tides",
                "similarity": 0.9,
                "matches": [CHUNK, None],
            },
            {"title": "no id"},
            "junk",
        ]
    )
    assert rows == [
        {
            "id": "source:t",
            "parent_id": "source:t",
            "title": "Tides",
            "matches": [CHUNK],
        }
    ]


@pytest.mark.asyncio
async def test_ask_answer_is_verified_against_the_matched_chunk():
    CitationSettings.clear_instance()
    async with memory_database() as db:
        await db.query(
            "CREATE source:t SET title = 'Tides', full_text = $text",
            {"text": SOURCE_TEXT},
        )
        with patch(
            "open_notebook.ai.models.model_manager.get_embedding_model",
            AsyncMock(return_value=None),
        ):
            result = await verify_ask_answer(
                "Spring tides happen at full and new moon [source:t]. Neap tides are weaker [source:gone].",
                [
                    {
                        "id": "source:t",
                        "parent_id": "source:t",
                        "title": "Tides",
                        "matches": [CHUNK],
                    }
                ],
            )
    assert result is not None
    first, second = result["sentences"]
    assert first["status"] == "supported"
    start, end = first["match"]["char_start"], first["match"]["char_end"]
    assert SOURCE_TEXT[start:end] == first["match"]["text"]
    assert first["citations"][0]["in_context"] is True
    assert second["status"] == "citation_not_found"
    CitationSettings.clear_instance()


@pytest.mark.asyncio
async def test_verification_is_skipped_quietly_when_disabled_or_broken():
    assert await verify_ask_answer(None, []) is None
    CitationSettings.clear_instance()
    async with memory_database():
        settings = await CitationSettings.get_instance()
        settings.enabled = False
        await settings.update()
        assert await verify_ask_answer("Tides rise [source:t].", []) is None
    CitationSettings.clear_instance()
    with patch(
        "open_notebook.citations.service.ledger_for_search_results",
        AsyncMock(side_effect=RuntimeError("db")),
    ):
        with patch.object(
            CitationSettings,
            "get_instance",
            AsyncMock(return_value=SimpleNamespace(enabled=True)),
        ):
            assert await verify_ask_answer("Tides rise [source:t].", []) is None


@pytest.mark.asyncio
async def test_stream_emits_verification_after_complete():
    async def fake_astream(**kwargs):
        yield {
            "agent": {
                "strategy": SimpleNamespace(
                    reasoning="r",
                    searches=[SimpleNamespace(term="t", instructions="i")],
                )
            }
        }
        yield {
            "provide_answer": {
                "answers": ["partial"],
                "passages": [{"id": "source:t", "matches": [CHUNK]}],
            }
        }
        yield {"provide_answer": {"answers": []}}
        yield {"write_final_answer": {"final_answer": "Final [source:t]."}}

    model = SimpleNamespace(id="model:x")
    verify = AsyncMock(return_value={"summary": {"cited_sentences": 1}})
    with (
        patch("api.routers.search.ask_graph", SimpleNamespace(astream=fake_astream)),
        patch("api.routers.search.verify_ask_answer", verify),
    ):
        events = [
            json.loads(line[len("data: ") :])
            async for line in stream_ask_response("q", model, model, model, [])  # type: ignore[arg-type]
        ]
    assert [e["type"] for e in events] == [
        "strategy",
        "answer",
        "final_answer",
        "complete",
        "verification",
    ]
    assert events[-1]["result"] == {"summary": {"cited_sentences": 1}}
    verify.assert_awaited_once_with(
        "Final [source:t].", [{"id": "source:t", "matches": [CHUNK]}]
    )
