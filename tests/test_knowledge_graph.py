"""Knowledge graph extraction, retrieval and API over an embedded SurrealDB."""

import json
from typing import Any, AsyncIterator, Dict, List
from unittest.mock import AsyncMock, patch

import httpx
import pytest
import pytest_asyncio

from open_notebook.chat import graph_rag
from open_notebook.chat.graph_rag import (
    MAX_ENTITIES_PER_CHUNK,
    MAX_NAME_CHARS,
    build_graph,
    graph_facts,
    graph_retrieve,
    graph_status,
    graph_view,
    normalize_name,
    parse_extraction,
)
from open_notebook.database.repository import repo_query
from open_notebook.exceptions import ConfigurationError, ExternalServiceError
from tests.memdb import memory_database

CHUNK_ADA = (
    "Ada Lovelace wrote notes on the Analytical Engine designed by Charles Babbage."
)
CHUNK_BABBAGE = (
    "Charles Babbage also designed the Difference Engine before the Analytical Engine."
)
CHUNK_CELL = "Mitochondria produce ATP, the energy currency of the cell."
CHUNK_OUTSIDE = "Grace Hopper wrote the first compiler."

ANSWERS: Dict[str, Dict[str, Any]] = {
    CHUNK_ADA: {
        "entities": [
            {"name": "Ada Lovelace", "type": "person", "description": "Wrote notes."},
            {
                "name": "Analytical Engine",
                "type": "technology",
                "description": "A machine.",
            },
            {
                "name": "Charles Babbage",
                "type": "person",
                "description": "An inventor.",
            },
        ],
        "relations": [
            {
                "source": "Ada Lovelace",
                "target": "Analytical Engine",
                "description": "Ada Lovelace wrote notes on the Analytical Engine.",
                "keywords": "notes, programming",
                "weight": 8,
            },
            {
                "source": "Charles Babbage",
                "target": "Analytical Engine",
                "description": "Babbage designed the Analytical Engine.",
                "keywords": "design, invention",
                "weight": 6,
            },
        ],
    },
    CHUNK_BABBAGE: {
        "entities": [
            {
                "name": "charles  BABBAGE",
                "type": "person",
                "description": "Designed engines.",
            },
            {
                "name": "Difference Engine",
                "type": "technology",
                "description": "An earlier machine.",
            },
        ],
        "relations": [
            # Reverse direction of a known pair: merges into the same relation.
            {
                "source": "Analytical Engine",
                "target": "Charles Babbage",
                "description": "Came after his Difference Engine.",
                "keywords": ["design"],
                "weight": 3,
            },
            {
                "source": "Charles Babbage",
                "target": "Difference Engine",
                "description": "Babbage designed the Difference Engine.",
                "keywords": "design",
                "weight": 5,
            },
        ],
    },
    CHUNK_CELL: {
        "entities": [
            {"name": "Mitochondria", "type": "concept", "description": "Organelles."},
            {"name": "ATP", "type": "concept", "description": "Energy currency."},
        ],
        "relations": [
            {
                "source": "Mitochondria",
                "target": "ATP",
                "description": "Mitochondria produce ATP.",
                "keywords": "energy, production",
                "weight": 9,
            }
        ],
    },
}


class FakeModel:
    """Stands in for generate_text: answers by the chunk it is shown."""

    def __init__(self) -> None:
        self.calls: List[str] = []
        self.fail_on: set = set()
        self.garbage_on: set = set()

    async def __call__(
        self, system_prompt: str, user_text: str, *args, **kwargs
    ) -> str:
        assert "knowledge graph" in system_prompt
        self.calls.append(user_text)
        if user_text in self.fail_on:
            raise ExternalServiceError("provider hiccup")
        if user_text in self.garbage_on:
            return "Sorry, I cannot help with that."

        answer = ANSWERS.get(user_text, {"entities": [], "relations": []})
        return "<think>hmm</think>\n```json\n" + json.dumps(answer) + "\n```"


SETUP = """
CREATE notebook:nb SET name = 'Research', description = '';
CREATE notebook:other SET name = 'Other', description = '';
CREATE source:a SET title = 'Computing history';
CREATE source:b SET title = 'Biology notes';
CREATE source:c SET title = 'Elsewhere';
RELATE source:a->reference->notebook:nb;
RELATE source:b->reference->notebook:nb;
RELATE source:c->reference->notebook:other;
CREATE source_embedding SET source = source:a, order = 0, content = $ada, embedding = [0.1];
CREATE source_embedding SET source = source:a, order = 1, content = $babbage, embedding = [0.1];
CREATE source_embedding SET source = source:b, order = 0, content = $cell, embedding = [0.1];
CREATE source_embedding SET source = source:c, order = 0, content = $outside, embedding = [0.1];
"""


@pytest_asyncio.fixture
async def db() -> AsyncIterator[Any]:
    async with memory_database() as conn:
        await conn.query(
            SETUP,
            {
                "ada": CHUNK_ADA,
                "babbage": CHUNK_BABBAGE,
                "cell": CHUNK_CELL,
                "outside": CHUNK_OUTSIDE,
            },
        )
        with patch(
            "open_notebook.ai.models.model_manager.get_embedding_model",
            AsyncMock(return_value=None),
        ):
            yield conn


@pytest.fixture
def model() -> Any:
    fake = FakeModel()
    with patch.object(graph_rag, "generate_text", fake):
        yield fake


async def _entities() -> Dict[str, Dict[str, Any]]:
    rows = await repo_query("SELECT * FROM kg_entity WHERE notebook = notebook:nb")
    return {r["normalized"]: r for r in rows}


# --- Parsing -------------------------------------------------------------------


def test_parse_good_json():
    result = parse_extraction(json.dumps(ANSWERS[CHUNK_ADA]))
    assert set(result.entities) == {
        "ada lovelace",
        "analytical engine",
        "charles babbage",
    }
    assert result.entities["ada lovelace"]["type"] == "person"
    pair = ("ada lovelace", "analytical engine")
    assert result.relations[pair]["keywords"] == ["notes", "programming"]
    assert result.relations[pair]["weight"] == 8.0


def test_parse_fenced_json_with_thinking_and_prose():
    text = (
        "<think>Let me list them.</think>Here you go:\n```json\n"
        '{"entities": [{"name": "\\"Kyoto\\"", "type": "Place"}], '
        '"relations": [{"source": "Kyoto", "target": "Japan", "weight": "high"}]}\n'
        "```\nHope that helps."
    )
    result = parse_extraction(text)
    assert result.entities["kyoto"]["name"] == "Kyoto"
    assert result.entities["kyoto"]["type"] == "place"
    # A relation to an unlisted entity adds it.
    assert result.entities["japan"]["type"] == "concept"
    assert result.relations[("kyoto", "japan")]["weight"] == 1.0


@pytest.mark.parametrize(
    "text",
    ["", "no json here", "{not json", "[1, 2, 3]", '{"entities": "oops"}', "null"],
)
def test_parse_garbage_gives_nothing(text):
    result = parse_extraction(text)
    assert result.entities == {}
    assert result.relations == {}
    # Only an answer with a JSON object counts as read.
    assert result.parsed is (text in ('{"entities": "oops"}', "[1, 2, 3]"))


def test_parse_caps_counts_names_and_drops_self_links():
    many = [{"name": f"Thing {i}"} for i in range(40)]
    long_name = "word " * 60
    payload = {
        "entities": [{"name": long_name}, *many, {"name": "!!!"}, 42, None],
        "relations": [
            {"source": "Thing 1", "target": "thing  1"},
            {"source": "Thing 1", "target": "Thing 2", "weight": 99},
        ],
    }
    result = parse_extraction(json.dumps(payload))
    assert len(result.entities) == MAX_ENTITIES_PER_CHUNK
    assert all(len(e["name"]) <= MAX_NAME_CHARS for e in result.entities.values())
    assert ("thing 1", "thing 1") not in result.relations
    assert result.relations[("thing 1", "thing 2")]["weight"] == 10.0


def test_parse_bare_list_and_normalize():
    result = parse_extraction('[{"entity": "New   York"}, "Paris"]')
    assert set(result.entities) == {"new york", "paris"}
    assert normalize_name("  New\tYORK ") == "new york"


# --- Building ------------------------------------------------------------------


@pytest.mark.asyncio
async def test_build_upserts_and_merges(db, model):
    status = await build_graph("notebook:nb")
    assert status["status"] == "completed"
    assert status["processed"] == 3
    assert len(model.calls) == 3  # the other notebook's chunk is not read
    entities = await _entities()
    assert set(entities) == {
        "ada lovelace",
        "analytical engine",
        "charles babbage",
        "difference engine",
        "mitochondria",
        "atp",
    }
    babbage = entities["charles babbage"]
    assert babbage["name"] == "Charles Babbage"  # first spelling kept
    assert babbage["mention_count"] == 2
    assert "An inventor." in babbage["description"]
    assert "Designed engines." in babbage["description"]

    relations = await repo_query(
        "SELECT in.normalized AS a, out.normalized AS b, keywords, weight, description "
        "FROM kg_relation WHERE notebook = notebook:nb"
    )
    pairs = {(r["a"], r["b"]): r for r in relations}
    assert len(pairs) == 4
    merged = pairs[("charles babbage", "analytical engine")]
    assert merged["weight"] == 9.0
    assert "Came after" in merged["description"]
    assert merged["keywords"] == "design, invention"

    mentions = await repo_query(
        "SELECT in.normalized AS e, out AS s, chunk_order FROM kg_mention"
    )
    assert {(m["e"], str(m["s"]), m["chunk_order"]) for m in mentions} >= {
        ("charles babbage", "source:a", 0),
        ("charles babbage", "source:a", 1),
        ("atp", "source:b", 0),
    }
    assert status["entities"] == 6 and status["relations"] == 4
    assert status["chunks_total"] == 3 and status["chunks_done"] == 3


@pytest.mark.asyncio
async def test_build_is_incremental_and_rebuild_starts_over(db, model):
    await build_graph("notebook:nb")
    assert len(model.calls) == 3
    again = await build_graph("notebook:nb")
    assert len(model.calls) == 3
    assert again["processed"] == 0 and again["entities"] == 6

    await db.query(
        "CREATE source_embedding SET source = source:b, order = 1, "
        "content = 'ATP powers muscles.', embedding = [0.1];"
    )
    await build_graph("notebook:nb")
    assert model.calls[-1] == "ATP powers muscles."
    assert len(model.calls) == 4

    rebuilt = await build_graph("notebook:nb", rebuild=True)
    assert len(model.calls) == 8
    assert rebuilt["entities"] == 6
    assert (await _entities())["charles babbage"]["mention_count"] == 2


@pytest.mark.asyncio
async def test_build_respects_the_chunk_cap(db, model):
    first = await build_graph("notebook:nb", max_chunks=2)
    assert first["processed"] == 2 and first["remaining"] == 1
    second = await build_graph("notebook:nb", max_chunks=2)
    assert second["processed"] == 1 and second["remaining"] == 0
    assert len(model.calls) == 3


@pytest.mark.asyncio
async def test_failed_chunk_is_skipped_and_retried_later(db, model):
    model.fail_on = {CHUNK_CELL}
    status = await build_graph("notebook:nb")
    assert status["status"] == "completed"
    assert status["failed_chunks"] == 1
    assert "1 of 3" in status["error"]
    assert "atp" not in await _entities()

    model.fail_on = set()
    status = await build_graph("notebook:nb")
    assert model.calls[-1] == CHUNK_CELL
    assert status["failed_chunks"] == 0 and status["error"] is None
    assert "atp" in await _entities()


@pytest.mark.asyncio
async def test_an_answer_without_json_is_a_failed_passage(db, model):
    model.garbage_on = {CHUNK_CELL}
    status = await build_graph("notebook:nb")
    assert status["failed_chunks"] == 1 and status["chunks_done"] == 2


@pytest.mark.asyncio
async def test_all_chunks_failing_raises_and_config_errors_stop(db, model):
    model.fail_on = {CHUNK_ADA, CHUNK_BABBAGE, CHUNK_CELL}
    with pytest.raises(ExternalServiceError):
        await build_graph("notebook:nb")

    with patch.object(
        graph_rag,
        "generate_text",
        AsyncMock(side_effect=ConfigurationError("no model")),
    ):
        with pytest.raises(ConfigurationError):
            await build_graph("notebook:nb")


@pytest.mark.asyncio
async def test_newer_run_cancels_older(db, model):
    run_id = await graph_rag.prepare_build("notebook:nb")
    await graph_rag.prepare_build("notebook:nb")  # replaces run_id
    assert (await build_graph("notebook:nb", run_id=run_id))["status"] == "cancelled"
    assert model.calls == []


@pytest.mark.asyncio
async def test_entity_embeddings_written_when_a_model_is_set(db, model):
    embedder = AsyncMock()
    embedder.aembed = AsyncMock(side_effect=lambda texts: [[1.0, 0.0]] * len(texts))
    with (
        patch(
            "open_notebook.ai.models.model_manager.get_embedding_model",
            AsyncMock(return_value=embedder),
        ),
        patch(
            "open_notebook.utils.embedding.generate_embeddings",
            AsyncMock(side_effect=lambda texts: [[1.0, 0.0]] * len(texts)),
        ),
    ):
        await build_graph("notebook:nb")
        rows = await repo_query("SELECT VALUE embedding FROM kg_entity")
        assert rows and all(r == [1.0, 0.0] for r in rows)
        # Vector matching: every entity is a perfect cosine match here, so
        # even a question with no shared words reaches the graph.
        scores = await graph_rag._vector_entity_scores(
            graph_rag._notebook_rid("notebook:nb"), "unrelated words"
        )
        assert len(scores) == 6 and all(v == 1.0 for v in scores.values())
        passages = await graph_retrieve("unrelated words", "notebook:nb", None, 3)
        assert len(passages) == 3


# --- Retrieval -----------------------------------------------------------------


@pytest.mark.asyncio
async def test_local_retrieval_ranks_entity_chunks(db, model):
    await build_graph("notebook:nb")
    passages = await graph_retrieve(
        "What did Ada Lovelace write?", "notebook:nb", None, 5
    )
    assert passages
    top = passages[0]
    assert top["ref_id"] == "source:a"
    assert top["chunk_order"] == 0
    assert top["content"] == CHUNK_ADA
    assert top["origin"] == "graph"
    assert top["title"] == "Computing history"
    assert 0 < top["score"] <= 1
    assert [p["score"] for p in passages] == sorted(
        (p["score"] for p in passages), reverse=True
    )
    assert all(p["ref_id"] != "source:b" for p in passages)


@pytest.mark.asyncio
async def test_global_retrieval_follows_relation_keywords(db, model):
    await build_graph("notebook:nb")
    passages = await graph_retrieve("energy production", "notebook:nb", None, 5)
    assert [(p["ref_id"], p["chunk_order"]) for p in passages] == [("source:b", 0)]

    design = await graph_retrieve("Who did the design work?", "notebook:nb", None, 5)
    assert {p["ref_id"] for p in design} == {"source:a"}
    assert {p["chunk_order"] for p in design} == {0, 1}


@pytest.mark.asyncio
async def test_retrieval_filters_sources_and_handles_empty(db, model):
    assert await graph_retrieve("Charles Babbage", "notebook:nb", None, 5) == []
    await build_graph("notebook:nb")
    only_b = await graph_retrieve("Charles Babbage", "notebook:nb", ["b"], 5)
    assert only_b == []
    only_a = await graph_retrieve("Charles Babbage", "notebook:nb", ["source:a"], 1)
    assert len(only_a) == 1 and only_a[0]["ref_id"] == "source:a"
    assert await graph_retrieve("zebra quantum", "notebook:nb", None, 5) == []
    assert await graph_retrieve("Charles Babbage", "notebook:nb", None, 0) == []

    # A source removed from the notebook no longer contributes.
    await db.query("DELETE reference WHERE in = source:a")
    assert await graph_retrieve("Charles Babbage", "notebook:nb", None, 5) == []


@pytest.mark.asyncio
async def test_graph_facts(db, model):
    await build_graph("notebook:nb")
    facts = await graph_facts("What did Charles Babbage design?", "notebook:nb", 3)
    assert 0 < len(facts) <= 3
    assert any("Charles Babbage —[design" in f for f in facts)
    entity_only = await graph_facts("Mitochondria", "notebook:nb", 10)
    assert any(f.startswith("Mitochondria —[") for f in entity_only)
    assert await graph_facts("zebra", "notebook:nb") == []


@pytest.mark.asyncio
async def test_view_and_status(db, model):
    assert (await graph_status("notebook:nb"))["status"] == "none"
    await build_graph("notebook:nb")
    view = await graph_view("notebook:nb", limit_entities=3)
    assert len(view["nodes"]) == 3
    # Most-mentioned first (two chunks each), ties by name.
    assert [n["name"] for n in view["nodes"][:2]] == [
        "Analytical Engine",
        "Charles Babbage",
    ]
    assert view["nodes"][0]["mention_count"] == 2
    node_ids = {n["id"] for n in view["nodes"]}
    assert all(
        e["source"] in node_ids and e["target"] in node_ids for e in view["edges"]
    )
    assert view["total_entities"] == 6 and view["total_relations"] == 4


# --- Cleanup -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_notebook_and_source_delete_cleanup(db, model):
    await build_graph("notebook:nb")
    await db.query("DELETE source:b")
    remaining = await repo_query("SELECT VALUE out FROM kg_mention")
    assert "source:b" not in {str(s) for s in remaining}
    # The next build drops entities nothing mentions any more.
    await build_graph("notebook:nb")
    assert "atp" not in await _entities()

    await db.query("DELETE notebook:nb")
    for table in ("kg_entity", "kg_relation", "kg_mention", "kg_build"):
        assert await repo_query(f"SELECT * FROM {table}") == []


# --- API -----------------------------------------------------------------------


@pytest_asyncio.fixture
async def client(db, model) -> AsyncIterator[httpx.AsyncClient]:
    from api.main import app

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
        yield http


@pytest.mark.asyncio
async def test_api_build_status_view_delete(client):
    submit = AsyncMock(return_value="command:abc")
    with patch("api.routers.knowledge_graph.CommandService.submit_command_job", submit):
        response = await client.post(
            "/api/notebooks/notebook:nb/knowledge-graph/build", json={"rebuild": False}
        )
    assert response.status_code == 202, response.text
    body = response.json()
    assert body["status"] == "queued"
    assert body["command_id"] == "command:abc"
    args = submit.call_args.args
    assert args[1] == "build_knowledge_graph"
    assert args[2]["notebook_id"] == "notebook:nb" and args[2]["run_id"]

    # What the worker would do with that submission.
    await build_graph("notebook:nb", run_id=args[2]["run_id"])

    status = await client.get("/api/notebooks/notebook:nb/knowledge-graph/status")
    assert status.json()["status"] == "completed"
    assert status.json()["entities"] == 6

    view = await client.get("/api/notebooks/notebook:nb/knowledge-graph?limit=2")
    assert view.status_code == 200
    assert len(view.json()["nodes"]) == 2

    deleted = await client.delete("/api/notebooks/notebook:nb/knowledge-graph")
    assert deleted.json() == {"deleted": True}
    after = (
        await client.get("/api/notebooks/notebook:nb/knowledge-graph/status")
    ).json()
    assert after["status"] == "none" and after["entities"] == 0


@pytest.mark.asyncio
async def test_api_rebuild_clears_and_submit_failure_is_recorded(client):
    await build_graph("notebook:nb")
    failing = AsyncMock(side_effect=RuntimeError("no worker"))
    with patch(
        "api.routers.knowledge_graph.CommandService.submit_command_job", failing
    ):
        response = await client.post(
            "/api/notebooks/notebook:nb/knowledge-graph/build", json={"rebuild": True}
        )
    assert response.status_code == 500
    status = (
        await client.get("/api/notebooks/notebook:nb/knowledge-graph/status")
    ).json()
    assert status["status"] == "failed"
    assert "worker" in status["error"]
    assert status["entities"] == 0


@pytest.mark.asyncio
async def test_api_unknown_notebook_is_404(client):
    for method, path in [
        ("post", "/api/notebooks/notebook:missing/knowledge-graph/build"),
        ("get", "/api/notebooks/notebook:missing/knowledge-graph/status"),
        ("get", "/api/notebooks/notebook:missing/knowledge-graph"),
        ("delete", "/api/notebooks/notebook:missing/knowledge-graph"),
    ]:
        response = await getattr(client, method)(path)
        assert response.status_code == 404, (method, path, response.text)


# --- Command -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_command_runs_records_failure_and_ignores_deleted_notebooks(db, model):
    from commands.graph_commands import (
        BuildKnowledgeGraphInput,
        build_knowledge_graph_command,
    )

    run_id = await graph_rag.prepare_build("notebook:nb")
    output = await build_knowledge_graph_command(
        BuildKnowledgeGraphInput(notebook_id="notebook:nb", run_id=run_id)
    )
    assert output.success and output.entities == 6 and output.processed == 3

    gone = await build_knowledge_graph_command(
        BuildKnowledgeGraphInput(notebook_id="notebook:missing")
    )
    assert gone.success is False and gone.status == "deleted"

    run_id = await graph_rag.prepare_build("notebook:nb", rebuild=True)
    with patch.object(
        graph_rag,
        "generate_text",
        AsyncMock(side_effect=ConfigurationError("no model")),
    ):
        with pytest.raises(ConfigurationError):
            await build_knowledge_graph_command(
                BuildKnowledgeGraphInput(notebook_id="notebook:nb", run_id=run_id)
            )
    status = await graph_status("notebook:nb")
    assert status["status"] == "failed" and status["error"] == "no model"
