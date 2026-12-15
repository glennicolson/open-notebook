"""Pluggable artifacts: type definitions, validation with one repair, export."""

import csv
import io
import json
from typing import Any, AsyncIterator, List
from unittest.mock import AsyncMock, patch

import httpx
import pytest
import pytest_asyncio

from commands.artifact_commands import run_artifact_generation
from open_notebook.artifacts.builtin import BUILTIN_TYPES
from open_notebook.artifacts.errors import ArtifactValidationError
from open_notebook.artifacts.export import csv_cell, export_artifact, to_markdown
from open_notebook.artifacts.generate import (
    SourceText,
    attach_passages,
    build_sources_block,
    generate_content,
)
from open_notebook.artifacts.validation import (
    check_type_definition,
    parse_json_output,
    sanitize_mindmap,
    validate_json_output,
    validate_mermaid_output,
)
from open_notebook.domain.artifact import (
    ArtifactType,
    GeneratedArtifact,
    reset_seed_state,
)
from open_notebook.exceptions import IncompleteGenerationError, InvalidInputError
from tests.memdb import memory_database

SOURCE = SourceText(
    id="source:moon",
    title="Moon landings",
    text=(
        "Apollo 11 landed on the Moon on 20 July 1969. Neil Armstrong was the first person to "
        "walk on its surface. Apollo 17, in December 1972, was the last crewed landing."
    ),
)


def builtin(name: str) -> ArtifactType:
    definition = next(d for d in BUILTIN_TYPES if d["name"] == name)
    schema = definition.get("json_schema")
    return ArtifactType(
        **{**definition, "json_schema": json.dumps(schema) if schema else None},
        builtin=True,
    )


class FakeModel:
    """Answers with canned replies, in order, and records what it was sent."""

    def __init__(self, replies: List[str], finish_reason: str = "stop"):
        self.replies = list(replies)
        self.calls: List[Any] = []
        self.finish_reason = finish_reason

    async def ainvoke(self, messages: Any) -> Any:
        self.calls.append(messages)
        reply, reason = self.replies.pop(0), self.finish_reason

        class Message:
            content = reply
            response_metadata = {"finish_reason": reason}

        return Message()


def provisioned(model: FakeModel) -> Any:
    return patch(
        "open_notebook.artifacts.generate.provision_langchain_model",
        AsyncMock(return_value=model),
    )


class TestDefinitions:
    def test_builtin_types_are_valid_definitions(self):
        names = [d["name"] for d in BUILTIN_TYPES]
        assert names == [
            "mind_map", "timeline", "slide_deck", "briefing", "study_guide", "faq",
            "comparison_table", "flashcards", "quiz", "report", "infographic",
            "comic", "video_overview", "interactive_site", "diagram",
            "data_analysis", "file_edit",
        ]  # fmt: skip
        for definition in BUILTIN_TYPES:
            check_type_definition(
                definition["output_format"],
                definition["renderer"],
                definition.get("json_schema"),
            )

    @pytest.mark.parametrize(
        "output_format, renderer, schema",
        [
            ("pdf", "markdown", None),
            ("markdown", "slides", None),
            ("markdown", "markdown", {"type": "object"}),
            ("json", "table", None),
            ("json", "table", {"type": "array"}),
            (
                "json",
                "table",
                {"type": "object", "properties": {"a": {"type": "nonsense"}}},
            ),
        ],
    )
    def test_bad_definitions_are_rejected(self, output_format, renderer, schema):
        with pytest.raises(InvalidInputError):
            check_type_definition(output_format, renderer, schema)


class TestValidation:
    def test_json_is_found_inside_fences_and_prose(self):
        assert parse_json_output('Here you go:\n```json\n{"a": 1}\n```\nEnjoy!') == (
            {"a": 1},
            [],
        )
        assert parse_json_output('Sure. {"a": {"b": 2}} Hope that helps') == (
            {"a": {"b": 2}},
            [],
        )
        assert parse_json_output("no json here")[0] is None

    def test_schema_errors_name_the_path(self):
        schema = builtin("timeline").schema_dict() or {}
        data, problems = validate_json_output(
            '{"title": "T", "events": [{"date": "1969"}]}', schema, "timeline"
        )
        assert data is None
        assert problems == ["events/0: 'title' is a required property"]

    def test_table_rows_must_match_the_columns(self):
        schema = builtin("comparison_table").schema_dict() or {}
        raw = json.dumps(
            {"title": "T", "columns": ["a", "b"], "rows": [["1", "2"], ["only one"]]}
        )
        assert validate_json_output(raw, schema, "table")[1] == [
            "rows/1: has 1 cells but the table has 2 columns"
        ]

    def test_quiz_answers_must_be_answerable(self):
        schema = builtin("quiz").schema_dict() or {}
        raw = json.dumps(
            {
                "questions": [
                    {
                        "type": "multiple_choice",
                        "question": "Q?",
                        "options": ["a", "b"],
                        "answer": "c",
                    },
                    {"type": "fill_blank", "question": "No blank here", "answer": "x"},
                    {"type": "short_answer", "question": "Q?", "answer": "x"},
                ]
            }
        )
        problems = validate_json_output(raw, schema, "quiz")[1]
        assert len(problems) == 2
        assert "one of the options" in problems[0] and "___" in problems[1]

    def test_mindmap_is_made_safe_for_mermaid(self):
        raw = "```mermaid\nmindmap\n  root((Moon (the) landings))\n    Apollo 11 [1969]\n      - Armstrong\n    Apollo 17\n```"
        source, problems = validate_mermaid_output(raw)
        assert problems == []
        assert (
            source
            == "mindmap\n  root((Moon the landings))\n    Apollo 11 1969\n      Armstrong\n    Apollo 17"
        )

    def test_mindmap_keeps_one_root(self):
        assert sanitize_mindmap("mindmap\nMoon\nApollo 11\n  Armstrong\nApollo 17") == (
            "mindmap\n  root((Moon))\n    Apollo 11\n      Armstrong\n    Apollo 17"
        )

    def test_not_a_diagram_is_rejected(self):
        assert validate_mermaid_output("Here is your mind map!")[0] is None
        assert validate_mermaid_output("mindmap\n  root((Only a root))")[0] is None


class TestGeneration:
    @pytest.mark.asyncio
    async def test_markdown_passes_through(self):
        model = FakeModel(
            ["<think>plan</think># Briefing\n\nApollo 11 landed in 1969."]
        )
        with provisioned(model):
            content = await generate_content(builtin("briefing"), [SOURCE])
        assert content == "# Briefing\n\nApollo 11 landed in 1969."
        system, human = model.calls[0]
        assert "Briefing document" in system.content
        assert '<source id="source:moon" title="Moon landings">' in human.content

    @pytest.mark.asyncio
    async def test_invalid_json_gets_one_repair_with_the_errors(self):
        good = {
            "title": "Moon",
            "events": [{"date": "1969", "title": "Apollo 11 lands"}],
        }
        model = FakeModel(['{"title": "Moon", "events": []}', json.dumps(good)])
        with provisioned(model) as provision:
            content = await generate_content(builtin("timeline"), [SOURCE])
        assert json.loads(content)["events"][0]["title"] == "Apollo 11 lands"
        assert len(model.calls) == 2
        repair = model.calls[1][-1].content
        assert "events: [] should be non-empty" in repair
        assert provision.await_args is not None
        # No provider JSON mode: on local servers it switches a reasoning
        # model's thinking off and the reply ignores the schema.
        assert "structured" not in provision.await_args.kwargs

    @pytest.mark.asyncio
    async def test_a_reply_that_only_echoes_placeholders_is_repaired(self):
        echoed = {
            "title": "...",
            "events": [{"date": "...", "title": "...", "description": "..."}],
        }
        good = {
            "title": "Moon",
            "events": [{"date": "1969", "title": "Apollo 11 lands"}],
        }
        model = FakeModel([json.dumps(echoed), json.dumps(good)])
        with provisioned(model):
            content = await generate_content(builtin("timeline"), [SOURCE])
        assert json.loads(content)["title"] == "Moon"
        assert "placeholders" in model.calls[1][-1].content

    def test_placeholder_check_leaves_real_content_alone(self):
        from open_notebook.artifacts.validation import placeholder_errors

        assert placeholder_errors({"title": "Moon", "events": [{"date": "1969"}]}) == []
        assert placeholder_errors({"count": 3}) == []
        assert placeholder_errors({"title": "<title>", "body": "…"}) != []
        # one unfinished field in otherwise real content is not an echo
        assert placeholder_errors({"a": "Apollo", "b": "Luna", "c": "..."}) == []

    @pytest.mark.asyncio
    async def test_second_failure_is_a_typed_error(self):
        model = FakeModel(["not json", '{"title": 5}'])
        with provisioned(model), pytest.raises(ArtifactValidationError) as raised:
            await generate_content(builtin("timeline"), [SOURCE])
        assert len(model.calls) == 2
        assert raised.value.problems
        assert "did not match the expected format" in str(raised.value)

    @pytest.mark.asyncio
    async def test_truncated_and_empty_output_are_reported(self):
        with provisioned(FakeModel(["# Half a brie"], finish_reason="length")):
            with pytest.raises(IncompleteGenerationError):
                await generate_content(builtin("briefing"), [SOURCE])
        with provisioned(FakeModel(["<think>only thinking</think>"])):
            with pytest.raises(IncompleteGenerationError):
                await generate_content(builtin("briefing"), [SOURCE])

    @pytest.mark.asyncio
    async def test_sources_without_text_are_refused(self):
        with pytest.raises(InvalidInputError):
            await generate_content(
                builtin("briefing"), [SourceText("source:x", "Empty", "  ")]
            )

    @pytest.mark.asyncio
    async def test_user_text_cannot_inject_template_code(self):
        artifact_type = builtin("briefing")
        artifact_type.prompt = (
            "Summarise. {{ 7 * 7 }} {% for x in range(3) %}boom{% endfor %}"
        )
        model = FakeModel(["ok"])
        with provisioned(model):
            await generate_content(artifact_type, [SOURCE], instructions="{{ config }}")
        system = model.calls[0][0].content
        assert (
            "{{ 7 * 7 }}" in system and "49" not in system and "{{ config }}" in system
        )

    def test_quotes_become_offsets_and_bad_ones_are_dropped(self):
        other = SourceText(
            "source:mars", "Mars", "No crewed mission has landed on Mars."
        )
        data = attach_passages(
            {
                "cards": [
                    {
                        "front": "When?",
                        "back": "1969",
                        "source_id": "source:moon",
                        "quote": "landed on the moon on 20 July 1969",
                    },
                    {
                        "front": "Who?",
                        "back": "Armstrong",
                        "source_id": "source:nope",
                        "quote": "Neil Armstrong was the first person",
                    },
                    {
                        "front": "Made up",
                        "back": "x",
                        "source_id": "source:moon",
                        "quote": "the cheese was delicious and plentiful",
                    },
                ]
            },
            [SOURCE, other],
        )
        first, second, third = data["cards"]
        assert (
            SOURCE.text[first["char_start"] : first["char_end"]]
            == "landed on the Moon on 20 July 1969"
        )
        assert second["source_id"] == "source:moon" and second["char_start"] > 0
        assert (
            "quote" not in third
            and "char_start" not in third
            and third["source_id"] == "source:moon"
        )

    def test_long_sources_share_the_budget(self):
        big = SourceText("source:a", "A", "alpha " * 5000)
        small = SourceText("source:b", "B", "beta " * 100)
        block = build_sources_block([big, small], budget=6000)
        assert len(block) < 9000
        assert "source truncated" in block and "beta beta" in block


def artifact_of(name: str, content: str) -> GeneratedArtifact:
    artifact_type = builtin(name)
    return GeneratedArtifact(
        notebook="notebook:n",
        type_name=name,
        type_title=artifact_type.title,
        title="Moon: landings / 1969",
        status="completed",
        output_format=artifact_type.output_format,
        renderer=artifact_type.renderer,
        content=content,
    )


DECK = json.dumps(
    {
        "title": "Moon <landings>",
        "subtitle": "1969 to 1972",
        "slides": [
            {
                "title": "Apollo 11",
                "bullets": ["Landed 20 July 1969", "<script>alert(1)</script>"],
                "notes": "Say hi",
            },
            {"title": "Apollo 17", "bullets": ["Last crewed landing"]},
        ],
    }
)


class TestExport:
    def test_slides_to_markdown_and_self_contained_html(self):
        artifact = artifact_of("slide_deck", DECK)
        markdown = to_markdown(artifact)
        assert (
            "## Apollo 11" in markdown
            and "- Landed 20 July 1969" in markdown
            and "> Say hi" in markdown
        )
        body, media_type, filename = export_artifact(artifact, "html")
        page = body.decode("utf-8")
        assert (
            media_type.startswith("text/html") and filename == "Moon-landings-1969.html"
        )
        assert page.count('<section class="slide">') == 3
        assert (
            "&lt;script&gt;alert(1)&lt;/script&gt;" in page
            and "<script>alert(1)" not in page
        )
        assert "http://" not in page and "https://" not in page and "ArrowRight" in page

    def test_slides_to_pptx_reads_back(self):
        from pptx import Presentation

        body, media_type, filename = export_artifact(
            artifact_of("slide_deck", DECK), "pptx"
        )
        assert filename.endswith(".pptx") and "presentationml" in media_type
        slides = list(Presentation(io.BytesIO(body)).slides)
        assert [slide.shapes.title.text for slide in slides] == [
            "Moon <landings>",
            "Apollo 11",
            "Apollo 17",
        ]
        assert slides[1].notes_slide.notes_text_frame.text == "Say hi"

    def test_table_to_csv_neutralises_formulas(self):
        table = json.dumps(
            {
                "title": "T",
                "columns": ["Mission", "Year"],
                "rows": [["Apollo 11", "1969"], ["=HYPERLINK(1)", "-5"]],
            }
        )
        body, _, filename = export_artifact(
            artifact_of("comparison_table", table), "csv"
        )
        rows = list(csv.reader(io.StringIO(body.decode("utf-8-sig"))))
        assert rows == [
            ["Mission", "Year"],
            ["Apollo 11", "1969"],
            ["'=HYPERLINK(1)", "'-5"],
        ]
        assert filename.endswith(".csv") and csv_cell("plain") == "plain"
        assert "| Mission | Year |" in to_markdown(
            artifact_of("comparison_table", table)
        )

    def test_formats_depend_on_the_renderer(self):
        with pytest.raises(InvalidInputError):
            export_artifact(artifact_of("briefing", "# Hi"), "csv")
        assert export_artifact(
            artifact_of("mind_map", "mindmap\n  root((A))\n    B"), "markdown"
        )[0].startswith(b"# Moon: landings / 1969\n\n```mermaid\nmindmap")
        unfinished = artifact_of("briefing", "# Hi")
        unfinished.status = "running"
        with pytest.raises(InvalidInputError):
            export_artifact(unfinished, "markdown")


@pytest_asyncio.fixture
async def client() -> AsyncIterator[httpx.AsyncClient]:
    reset_seed_state()
    async with memory_database() as db:
        await db.query(
            """
            CREATE notebook:nb SET name = 'Space', description = '';
            CREATE source:moon SET title = 'Moon landings', full_text = $text;
            CREATE source:other SET title = 'Elsewhere', full_text = 'Unrelated.';
            RELATE source:moon->reference->notebook:nb;
            """,
            {"text": SOURCE.text},
        )
        from api.main import app

        submit = AsyncMock(return_value="command:job1")
        with patch("api.routers.artifacts.CommandService.submit_command_job", submit):
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as http:
                http.submit = submit  # type: ignore[attr-defined]
                yield http
    reset_seed_state()


@pytest.mark.asyncio
async def test_types_are_seeded_once_and_stay_deleted(client: httpx.AsyncClient):
    types = (await client.get("/api/artifact-types")).json()
    assert len(types) == len(BUILTIN_TYPES) and all(t["builtin"] for t in types)
    quiz = next(t for t in types if t["name"] == "quiz")
    assert quiz["json_schema"]["required"] == ["questions"]

    assert (await client.delete(f"/api/artifact-types/{quiz['id']}")).status_code == 200
    reset_seed_state()  # a restart must not resurrect it
    assert (
        len((await client.get("/api/artifact-types")).json()) == len(BUILTIN_TYPES) - 1
    )
    restored = (await client.post("/api/artifact-types/restore-defaults")).json()
    assert len(restored) == len(BUILTIN_TYPES)


@pytest.mark.asyncio
async def test_custom_type_crud_and_validation(client: httpx.AsyncClient):
    body = {
        "name": "glossary",
        "title": "Glossary",
        "prompt": "List the terms.",
        "output_format": "json",
        "renderer": "table",
        "json_schema": {
            "type": "object",
            "required": ["columns", "rows"],
            "properties": {"columns": {"type": "array"}, "rows": {"type": "array"}},
        },
    }
    created = await client.post("/api/artifact-types", json=body)
    assert created.status_code == 201, created.text
    type_id = created.json()["id"]
    assert (
        await client.post("/api/artifact-types", json=body)
    ).status_code == 400  # duplicate name
    assert (
        await client.post("/api/artifact-types", json={**body, "name": "Bad Name"})
    ).status_code == 422
    assert (
        await client.post(
            "/api/artifact-types", json={**body, "name": "g2", "renderer": "mermaid"}
        )
    ).status_code == 400

    updated = await client.put(
        f"/api/artifact-types/{type_id}",
        json={"output_format": "markdown", "renderer": "markdown"},
    )
    assert updated.status_code == 200 and updated.json()["json_schema"] is None
    assert (
        await client.put(f"/api/artifact-types/{type_id}", json={"renderer": "slides"})
    ).status_code == 400
    assert (
        await client.get("/api/artifact-types/artifact_type:missing")
    ).status_code == 404
    formats = (await client.get("/api/artifact-types/formats")).json()
    assert formats["renderers"]["mermaid"] == ["mermaid"]


@pytest.mark.asyncio
async def test_generate_runs_in_the_background_and_can_be_regenerated(
    client: httpx.AsyncClient,
):
    assert (
        await client.post(
            "/api/artifacts",
            json={
                "notebook_id": "notebook:nb",
                "type_id": "timeline",
                "source_ids": ["source:other"],
            },
        )
    ).status_code == 400
    queued = await client.post(
        "/api/artifacts",
        json={
            "notebook_id": "notebook:nb",
            "type_id": "timeline",
            "instructions": " Only 1969 ",
        },
    )
    assert queued.status_code == 202, queued.text
    artifact = queued.json()
    assert artifact["status"] == "queued" and artifact["command_id"] == "command:job1"
    assert (
        artifact["source_ids"] == ["source:moon"]
        and artifact["instructions"] == "Only 1969"
    )
    submit: Any = getattr(client, "submit")
    submit.assert_awaited_with(
        "open_notebook", "generate_artifact", {"artifact_id": artifact["id"]}
    )
    assert (
        await client.post(f"/api/artifacts/{artifact['id']}/regenerate")
    ).status_code == 400

    # What the worker does with the job.
    good = {
        "title": "Moon",
        "events": [
            {
                "date": "20 July 1969",
                "title": "Apollo 11 lands",
                "source_id": "source:moon",
                "quote": "Apollo 11 landed on the Moon",
            }
        ],
    }
    with provisioned(FakeModel([json.dumps(good)])):
        await run_artifact_generation(artifact["id"])
    done = (await client.get(f"/api/artifacts/{artifact['id']}")).json()
    assert done["status"] == "completed" and done["export_formats"] == [
        "markdown",
        "docx",
        "pdf",
        "json",
        "csv",
    ]
    event = done["data"]["events"][0]
    assert (
        SOURCE.text[event["char_start"] : event["char_end"]]
        == "Apollo 11 landed on the Moon"
    )

    listed = (
        await client.get("/api/artifacts", params={"notebook_id": "notebook:nb"})
    ).json()
    assert [a["id"] for a in listed] == [artifact["id"]] and listed[0][
        "content"
    ] is None
    exported = await client.get(
        f"/api/artifacts/{artifact['id']}/export", params={"format": "csv"}
    )
    assert (
        exported.status_code == 200
        and "attachment" in exported.headers["content-disposition"]
    )
    assert "Apollo 11 lands" in exported.text

    # A failed run is recorded on the artifact, with a readable reason.
    assert (
        await client.post(f"/api/artifacts/{artifact['id']}/regenerate")
    ).status_code == 202
    with provisioned(FakeModel(["nope", "still nope"])):
        await run_artifact_generation(artifact["id"])
    failed = (await client.get(f"/api/artifacts/{artifact['id']}")).json()
    assert failed["status"] == "failed" and "expected format" in failed["error_message"]

    assert (await client.delete(f"/api/artifacts/{artifact['id']}")).status_code == 200
    assert (await client.get(f"/api/artifacts/{artifact['id']}")).status_code == 404


@pytest.mark.asyncio
async def test_worker_down_marks_the_artifact_failed(client: httpx.AsyncClient):
    client.submit.side_effect = RuntimeError("no worker")  # type: ignore[attr-defined]
    response = await client.post(
        "/api/artifacts", json={"notebook_id": "notebook:nb", "type_id": "briefing"}
    )
    assert response.status_code == 500 and "worker" in response.json()["detail"]
    listed = (
        await client.get("/api/artifacts", params={"notebook_id": "notebook:nb"})
    ).json()
    assert listed[0]["status"] == "failed" and "worker" in listed[0]["error_message"]


@pytest.mark.asyncio
async def test_deleting_the_notebook_removes_its_artifacts(client: httpx.AsyncClient):
    from open_notebook.database.repository import repo_query

    await client.post(
        "/api/artifacts", json={"notebook_id": "notebook:nb", "type_id": "briefing"}
    )
    assert await repo_query("SELECT * FROM generated_artifact")
    await repo_query("DELETE notebook:nb")
    assert await repo_query("SELECT * FROM generated_artifact") == []
