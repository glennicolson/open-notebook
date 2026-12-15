"""Model calls made by background features are attributed in the usage log.

Artifacts, briefings, discovery and the citation entailment check were added
alongside usage recording (ADR-017) and called the model without saying who
they were: their rows showed up as a bare "llm" with no notebook, so the Usage
page could not say what a notebook's Studio or briefings cost.
"""

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from open_notebook.observability.context import UsageContext, current_usage_context


@pytest.mark.asyncio
async def test_artifact_generation_runs_in_an_artifact_scope():
    from commands import artifact_commands

    seen: list[UsageContext] = []

    async def generate(*_args, **_kwargs):
        seen.append(current_usage_context())
        return "# Briefing"

    artifact = SimpleNamespace(
        id="generated_artifact:a1",
        version=0,
        options={},
        files=[],
        meta={},
        title="Briefing",
        revision_instruction=None,
        created_by=None,
        progress=None,
        notebook="notebook:n1",
        type_id="artifact_type:t1",
        type_name="briefing",
        source_ids=["source:s1"],
        instructions=None,
        model_id=None,
        status="queued",
        error_message=None,
        content=None,
        output_format=None,
        renderer=None,
        save=AsyncMock(),
    )
    artifact_type = SimpleNamespace(output_format="markdown", renderer="markdown")
    with (
        patch.object(
            artifact_commands.GeneratedArtifact, "get", AsyncMock(return_value=artifact)
        ),
        patch.object(
            artifact_commands.ArtifactType, "get", AsyncMock(return_value=artifact_type)
        ),
        patch.object(
            artifact_commands, "load_source_texts", AsyncMock(return_value=[])
        ),
        patch("open_notebook.artifacts.producers.generate_content", generate),
        patch.object(
            artifact_commands, "next_version_number", AsyncMock(return_value=1)
        ),
        patch.object(artifact_commands.ArtifactVersion, "save", AsyncMock()),
    ):
        result = await artifact_commands.run_artifact_generation(
            "generated_artifact:a1"
        )

    assert result.status == "completed"
    assert seen == [UsageContext(feature="artifact", notebook_id="notebook:n1")]
    # The scope ends with the generation.
    assert current_usage_context() == UsageContext()


@pytest.mark.asyncio
async def test_briefing_runs_in_a_briefing_scope(monkeypatch):
    from datetime import datetime, timezone

    from open_notebook.briefings import service

    seen: list[UsageContext] = []

    async def generate(_system_prompt, _user_text):
        seen.append(current_usage_context())
        return "## What's new\n- **Paper**: a finding."

    class FakeNote:
        def __init__(self, **_fields):
            self.id = "note:1"

        async def save(self):
            return None

        async def add_to_notebook(self, _notebook_id):
            return None

    briefing = {
        "id": "briefing:b1",
        "notebook": "notebook:n1",
        "enabled": True,
        "timezone": "UTC",
        "last_briefing_at": None,
    }
    monkeypatch.setattr(service, "get_briefing_by_id", AsyncMock(return_value=briefing))
    monkeypatch.setattr(
        service,
        "new_sources_since",
        AsyncMock(return_value=[{"id": "source:s1", "title": "Paper", "excerpt": "x"}]),
    )
    monkeypatch.setattr(service, "_record", AsyncMock())
    monkeypatch.setattr(service, "Note", FakeNote)
    monkeypatch.setattr(
        service.Notebook,
        "get",
        AsyncMock(return_value=SimpleNamespace(name="Climate", description="")),
    )

    result = await service.run_briefing(
        "briefing:b1",
        now=datetime(2026, 6, 1, tzinfo=timezone.utc),
        generate=generate,
    )

    assert result["status"] == "ok"
    assert seen == [UsageContext(feature="briefing", notebook_id="notebook:n1")]


@pytest.mark.asyncio
async def test_discovery_query_proposal_runs_in_a_discovery_scope(monkeypatch):
    from open_notebook.discovery import service
    from open_notebook.discovery.providers import SearchProvider

    seen: list[UsageContext] = []

    async def propose(_question, _titles):
        seen.append(current_usage_context())
        return ["one query"]

    class Quiet(SearchProvider):
        name, label = "quiet", "Quiet"

        async def search(self, query, limit, settings, client=None):
            return []

    monkeypatch.setattr(service, "PROVIDERS", {"quiet": Quiet()})
    monkeypatch.setattr(service, "notebook_titles", AsyncMock(return_value=[]))
    monkeypatch.setattr(
        service, "notebook_source_keys", AsyncMock(return_value=(set(), set()))
    )

    await service.run_discovery(
        "notebook:n1", "topic", ["quiet"], {}, use_llm=True, propose=propose
    )

    assert seen == [UsageContext(feature="discovery", notebook_id="notebook:n1")]


@pytest.mark.asyncio
async def test_entailment_check_names_itself():
    from open_notebook.citations import entailment
    from open_notebook.citations.verifier import EntailmentItem

    model = SimpleNamespace(
        ainvoke=AsyncMock(
            return_value=SimpleNamespace(
                content='{"verdicts": [{"index": 0, "verdict": "supported"}]}'
            )
        )
    )
    provision = AsyncMock(return_value=model)
    with patch.object(entailment, "provision_langchain_model", provision):
        verdicts = await entailment.make_entailment_fn(None)(
            [EntailmentItem(claim="A claim.", evidence=["A claim."])]
        )

    assert verdicts == ["supported"]
    assert provision.await_args is not None
    assert provision.await_args.kwargs["feature"] == "citation_check"
