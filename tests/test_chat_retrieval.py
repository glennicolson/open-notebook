"""Hybrid chat retrieval (ADR-031): fusion, scores, threshold, rerank, settings,
presets and the turn pipeline."""

from typing import Any, List, Optional
from unittest.mock import AsyncMock, patch

import pytest

from open_notebook.chat import retrieval
from open_notebook.chat.fusion import max_rrf_score, rrf_fuse, rrf_scores
from open_notebook.chat.pipeline import TurnOptions, library_passages, prepare_turn
from open_notebook.chat.retrieval import (
    context_item_ids,
    hybrid_retrieve,
    passages_to_context,
    question_keywords,
)
from open_notebook.chat.settings import (
    NotebookChatOptions,
    PresetInput,
    create_preset,
    delete_preset,
    effective_settings,
    get_notebook_options,
    list_presets,
    save_notebook_options,
)
from open_notebook.exceptions import InvalidInputError, NotFoundError
from tests.memdb import memory_database

# --- fusion ------------------------------------------------------------------


def test_rrf_puts_items_found_by_both_rankers_first():
    fused = rrf_fuse([["a", "b", "c"], ["c", "d", "a"]])
    keys = [k for k, _ in fused]
    assert keys[:2] == ["a", "c"]
    assert set(keys) == {"a", "b", "c", "d"}


def test_rrf_scores_follow_the_formula_and_ties_keep_first_appearance():
    scores = rrf_scores([["x", "y"]], k=60)
    assert scores["x"] == pytest.approx(1 / 61)
    assert scores["y"] == pytest.approx(1 / 62)
    assert [k for k, _ in rrf_fuse([["p"], ["q"]])] == ["p", "q"]
    assert max_rrf_score(2, k=60) == pytest.approx(2 / 61)


def test_rrf_ignores_duplicates_within_one_ranking():
    scores = rrf_scores([["a", "a", "b"]])
    assert scores["a"] == pytest.approx(1 / 61)


def test_question_keywords_drop_stopwords_and_short_words():
    words = question_keywords("What does the survey say about quasars and pulsars?")
    assert "quasars" in words and "pulsars" in words
    assert "what" not in words and "the" not in words


# --- hybrid retrieval on a real (in-memory) database -------------------------

SEED = """
CREATE notebook:nb SET name = 'Astro';
CREATE source:a SET title = 'Quasar survey', full_text = 'Intro. quasar jets are bright. Outro.';
CREATE source:b SET title = 'Garden notes', full_text = 'tomatoes need sun';
RELATE source:a->reference->notebook:nb;
RELATE source:b->reference->notebook:nb;
CREATE source_embedding:a0 SET source = source:a, order = 0, content = 'quasar jets are bright', embedding = [1.0, 0.0];
CREATE source_embedding:a1 SET source = source:a, order = 1, content = 'the survey covers many galaxies', embedding = [0.8, 0.6];
CREATE source_embedding:b0 SET source = source:b, order = 0, content = 'tomatoes need sun', embedding = [0.0, 1.0];
"""


def _embedder(vector: Optional[List[float]]):
    return patch.object(retrieval, "_embed_question", AsyncMock(return_value=vector))


@pytest.mark.asyncio
async def test_hybrid_ranks_the_matching_chunk_first_with_scores_and_offsets():
    async with memory_database() as db:
        await db.query(SEED)
        with _embedder([1.0, 0.0]):
            result = await hybrid_retrieve(
                "quasar jets", source_ids=["source:a", "source:b"], top_k=3
            )
    first = result.passages[0]
    assert first["chunk_id"] == "source_embedding:a0"
    assert first["ref_id"] == "source:a" and first["title"] == "Quasar survey"
    assert first["score"] == pytest.approx(1.0)
    assert first["vector_score"] == pytest.approx(1.0)
    assert first["text_score"] is not None and first["fused_score"] > 0
    # The passage is located in the source text for the citation panel.
    assert (first["start"], first["end"]) == (7, 29)
    kinds = [s.kind for s in result.steps]
    assert kinds[:3] == ["scope", "vector", "text"] and "fusion" in kinds
    assert result.absolute_scores and not result.low_relevance


@pytest.mark.asyncio
async def test_threshold_drops_weak_passages_and_flags_low_relevance():
    async with memory_database() as db:
        await db.query(SEED)
        with _embedder([0.0, 1.0]):
            result = await hybrid_retrieve(
                "quasar jets", source_ids=["source:a"], top_k=5, min_score=0.7
            )
    # Both chunks of source:a (0.0 and 0.6) are below 0.7 for this question.
    assert result.passages == []
    assert any(s.kind == "threshold" for s in result.steps)
    assert result.low_relevance


@pytest.mark.asyncio
async def test_without_an_embedding_model_text_search_still_answers():
    async with memory_database() as db:
        await db.query(SEED)
        with _embedder(None):
            result = await hybrid_retrieve(
                "tomatoes", source_ids=["source:a", "source:b"], min_score=0.9
            )
    assert [p["chunk_id"] for p in result.passages] == ["source_embedding:b0"]
    # Text-only scores are relative, so the threshold does not apply.
    assert not result.absolute_scores
    assert result.passages[0]["score"] == pytest.approx(1.0)
    assert any("no embedding model" in s.detail for s in result.steps)


@pytest.mark.asyncio
async def test_reranker_scores_reorder_and_replace_the_shown_score():
    async with memory_database() as db:
        await db.query(SEED)

        async def fake_rerank(query: str, documents: List[str], **kwargs: Any):
            return [0.9 if "galaxies" in d else 0.1 for d in documents]

        with (
            _embedder([1.0, 0.0]),
            patch("open_notebook.chat.rerank.rerank", fake_rerank),
        ):
            result = await hybrid_retrieve(
                "survey", source_ids=["source:a"], rerank_mode="model"
            )
    assert result.passages[0]["chunk_id"] == "source_embedding:a1"
    assert result.passages[0]["score"] == pytest.approx(0.9)
    assert result.passages[0]["rerank_score"] == pytest.approx(0.9)
    assert any(s.kind == "rerank" for s in result.steps)


@pytest.mark.asyncio
async def test_a_reranker_failure_keeps_the_fused_order():
    async with memory_database() as db:
        await db.query(SEED)
        with (
            _embedder([1.0, 0.0]),
            patch(
                "open_notebook.chat.rerank.rerank",
                AsyncMock(side_effect=RuntimeError("down")),
            ),
        ):
            result = await hybrid_retrieve(
                "quasar", source_ids=["source:a"], rerank_mode="model"
            )
    assert result.passages[0]["chunk_id"] == "source_embedding:a0"
    assert any(s.detail == "no reranker available" for s in result.steps)


@pytest.mark.asyncio
async def test_graph_ranking_is_fused_in_and_merges_with_known_chunks():
    graph = [
        {"ref_id": "source:b", "chunk_order": 0, "content": "tomatoes need sun"},
        {"ref_id": "source:z", "chunk_order": 3, "content": "only the graph saw"},
    ]
    async with memory_database() as db:
        await db.query(SEED)
        with _embedder([1.0, 0.0]):
            result = await hybrid_retrieve(
                "quasar",
                source_ids=["source:a", "source:b"],
                top_k=10,
                extra_rankings=[graph],
            )
    origins = {p["ref_id"]: p["origin"] for p in result.passages}
    assert origins["source:z"] == "graph"
    # source:b chunk 0 was also found by vector search: one passage, not two.
    assert sum(1 for p in result.passages if p["ref_id"] == "source:b") == 1


@pytest.mark.asyncio
async def test_nothing_to_search_is_low_relevance():
    result = await hybrid_retrieve("anything", source_ids=[])
    assert result.passages == [] and result.low_relevance


def test_passages_become_a_compact_context_and_ids_round_trip():
    passages = [
        {"ref_id": "source:a", "title": "A", "content": "one"},
        {"ref_id": "source:a", "title": "A", "content": "two"},
        {"ref_id": "note:n", "title": "N", "content": "note text"},
    ]
    context = passages_to_context(passages)
    assert context["sources"] == [
        {"id": "source:a", "title": "A", "excerpts": ["one", "two"]}
    ]
    assert context["notes"][0]["id"] == "note:n"
    assert context_item_ids(context) == (["source:a"], ["note:n"])


def test_library_passages_carry_their_scores():
    passages = library_passages(
        {"sources": [{"id": "source:a", "excerpts": ["x", "y"], "scores": [0.8]}]}
    )
    assert [p["score"] for p in passages] == [0.8, None]


# --- settings and presets ----------------------------------------------------


@pytest.mark.asyncio
async def test_notebook_options_override_the_default_and_presets_supply_instructions():
    async with memory_database() as db:
        await db.query("CREATE notebook:nb SET name = 'Astro';")
        assert (await effective_settings("notebook:nb")).retrieval_mode == "auto"

        preset = await create_preset(
            PresetInput(name="Tutor", instructions="Explain step by step."),
            created_by=None,
        )
        await save_notebook_options(
            "notebook:nb",
            NotebookChatOptions(
                retrieval_mode="hybrid",
                threshold="high",
                documents_only=True,
                instructions="Ignored while a preset is chosen.",
                preset_id=preset["id"],
            ),
        )
        effective = await effective_settings("notebook:nb")
        assert effective.retrieval_mode == "hybrid"
        assert effective.min_score == pytest.approx(0.5)
        assert effective.documents_only
        assert effective.instructions == "Explain step by step."

        # Saving again updates the same row.
        await save_notebook_options("notebook:nb", NotebookChatOptions(top_k=3))
        options = await get_notebook_options("notebook:nb")
        assert options.top_k == 3 and options.retrieval_mode is None

        assert [p["name"] for p in await list_presets()] == ["Tutor"]
        await delete_preset(preset["id"])
        assert await list_presets() == []


@pytest.mark.asyncio
async def test_options_for_an_unknown_notebook_are_refused():
    async with memory_database():
        with pytest.raises(NotFoundError):
            await save_notebook_options("notebook:missing", NotebookChatOptions())


def test_preset_id_must_name_a_preset():
    with pytest.raises(ValueError):
        NotebookChatOptions(preset_id="notebook:nb")


# --- the turn pipeline --------------------------------------------------------


@pytest.fixture
def quiet_extras():
    """No memory, routing or web services in these tests."""
    with (
        patch(
            "open_notebook.chat.pipeline._memories",
            AsyncMock(return_value=([], None)),
        ),
        patch("open_notebook.chat.routing.route", AsyncMock(return_value=None)),
    ):
        yield


@pytest.mark.asyncio
async def test_auto_mode_sends_whole_sources_when_they_fit(quiet_extras):
    async with memory_database() as db:
        await db.query(SEED)
        context = {"sources": [{"id": "source:a", "title": "Q", "full_text": "short"}]}
        prepared = await prepare_turn(
            question="quasar?",
            context=context,
            notebook_id="notebook:nb",
            session_id=None,
        )
    assert prepared.context == context
    assert prepared.meta["retrieval"]["mode"] == "full"
    assert prepared.meta["passages"][0]["origin"] == "full"


@pytest.mark.asyncio
async def test_auto_mode_retrieves_when_sources_do_not_fit(quiet_extras):
    async with memory_database() as db:
        await db.query(SEED)
        await save_notebook_options("notebook:nb", NotebookChatOptions())
        big = {"sources": [{"id": "source:a", "title": "Q", "full_text": "x " * 60000}]}
        with _embedder([1.0, 0.0]):
            prepared = await prepare_turn(
                question="quasar jets",
                context=big,
                notebook_id="notebook:nb",
                session_id=None,
                options=TurnOptions(response_length="short", response_style="eli5"),
            )
    assert prepared.meta["retrieval"]["mode"] == "hybrid"
    assert prepared.meta["retrieval"]["steps"][0]["kind"] == "auto"
    assert prepared.context["sources"][0]["excerpts"][0] == "quasar jets are bright"
    assert "full_text" not in str(prepared.context)
    assert "short" in prepared.prompt["length_instruction"]
    assert prepared.prompt["style_instruction"]


@pytest.mark.asyncio
async def test_hybrid_with_nothing_ticked_searches_the_whole_notebook(quiet_extras):
    async with memory_database() as db:
        await db.query(SEED)
        with _embedder([0.0, 1.0]):
            prepared = await prepare_turn(
                question="tomatoes",
                context={},
                notebook_id="notebook:nb",
                session_id=None,
                options=TurnOptions(retrieval_mode="hybrid"),
            )
    assert prepared.meta["passages"][0]["ref_id"] == "source:b"


@pytest.mark.asyncio
async def test_images_for_a_model_without_vision_are_refused(quiet_extras):
    png = (
        "data:image/png;base64,"
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA"
        "60e6kgAAAABJRU5ErkJggg=="
    )
    async with memory_database():
        with patch(
            "open_notebook.chat.vision.model_supports_vision",
            AsyncMock(return_value=False),
        ):
            with pytest.raises(InvalidInputError):
                await prepare_turn(
                    question="what is this?",
                    context={},
                    notebook_id=None,
                    session_id=None,
                    options=TurnOptions(images=[png], retrieval_mode="full"),
                )


@pytest.mark.asyncio
async def test_web_search_results_become_web_passages_and_local_only_is_a_notice(
    quiet_extras,
):
    from open_notebook.chat.web import WebSearchLocalOnlyError

    results = [
        {"ref_id": "web:1", "title": "T", "url": "https://example.org", "snippet": "s"}
    ]
    async with memory_database():
        with patch(
            "open_notebook.chat.web.web_search_for_chat",
            AsyncMock(return_value=results),
        ):
            prepared = await prepare_turn(
                question="news?",
                context={},
                notebook_id=None,
                session_id=None,
                options=TurnOptions(web_search=True, retrieval_mode="full"),
            )
        assert prepared.meta["web"] == results
        assert prepared.meta["passages"][-1]["origin"] == "web"
        assert "web:1" in prepared.prompt["web_context"]

        with patch(
            "open_notebook.chat.web.web_search_for_chat",
            AsyncMock(side_effect=WebSearchLocalOnlyError("local only")),
        ):
            prepared = await prepare_turn(
                question="news?",
                context={},
                notebook_id=None,
                session_id=None,
                options=TurnOptions(web_search=True, retrieval_mode="full"),
            )
        assert prepared.meta["notices"] == ["web_local_only"]


@pytest.mark.asyncio
async def test_the_router_picks_the_model_only_without_an_explicit_choice():
    from open_notebook.chat.routing import RouteDecision

    decision = RouteDecision(
        model_id="model:fast",
        model_name="fast",
        provider="openai",
        tier="fast",
        reason="short question",
        classifier="rules",
    )
    async with memory_database():
        with (
            patch(
                "open_notebook.chat.pipeline._memories",
                AsyncMock(return_value=(["I like tea"], None)),
            ),
            patch("open_notebook.chat.routing.route", AsyncMock(return_value=decision)),
        ):
            routed = await prepare_turn(
                question="hi", context={}, notebook_id=None, session_id=None
            )
            explicit = await prepare_turn(
                question="hi",
                context={},
                notebook_id=None,
                session_id=None,
                explicit_model="model:mine",
            )
    assert routed.model_id == "model:fast" and routed.meta["route"]["tier"] == "fast"
    assert routed.prompt["memories"] == ["I like tea"]
    assert explicit.model_id == "model:mine" and "route" not in explicit.meta
