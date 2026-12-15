"""Shareable bundles: export, preview and import of transformations, artifact
types and podcast profiles (ADR-041)."""

# Mocks and MCP results are loosely typed; a wrong shape fails the test anyway.
# mypy: disable-error-code="union-attr,index,attr-defined,arg-type,operator"

import copy

import pytest
from fastapi.testclient import TestClient

from open_notebook.clients import bundles
from open_notebook.exceptions import InvalidInputError
from tests.memdb import memory_database

SEED = """
CREATE model:llm SET name = 'gpt-test', provider = 'openai', type = 'language';
CREATE model:tts SET name = 'tts-test', provider = 'openai', type = 'text_to_speech';
CREATE transformation:t1 SET name = 'Key quotes', title = 'Key quotes',
  description = 'Pull quotes', prompt = 'List the key quotes.', apply_default = true,
  model_id = model:llm;
CREATE artifact_type:custom SET name = 'glossary', title = 'Glossary', description = '',
  prompt = 'Write a glossary.', output_format = 'markdown', renderer = 'markdown',
  builtin = false;
CREATE speaker_profile:s1 SET name = 'Duo', description = 'Two hosts',
  voice_model = model:tts,
  speakers = [
    { name: 'Ana', voice_id: 'alloy', backstory: 'Scientist', personality: 'Curious' },
    { name: 'Ben', voice_id: 'echo', backstory: 'Reporter', personality: 'Calm' }
  ];
CREATE episode_profile:e1 SET name = 'Deep dive', description = '',
  speaker_config = speaker_profile:s1, outline_llm = model:llm, transcript_llm = model:llm,
  default_briefing = 'Explain it.', num_segments = 4;
"""


MINE = {
    "transformations": ["transformation:t1"],
    "artifact_types": ["artifact_type:custom"],
    "speaker_profiles": ["speaker_profile:s1"],
    "episode_profiles": ["episode_profile:e1"],
}


async def _seeded(db):
    await db.query(SEED)


def _named(items, name):
    return next(i for i in items if i["name"] == name)


@pytest.mark.asyncio
async def test_export_carries_model_hints_not_ids():
    async with memory_database() as db:
        await _seeded(db)
        everything = await bundles.export_bundle("My kit", "Shared prompts")
        bundle = await bundles.export_bundle("My kit", selection=MINE)
    assert bundle["format"] == bundles.BUNDLE_FORMAT and bundle["version"] == 1
    items = bundle["items"]
    assert items["transformations"][0]["model_hint"] == {
        "provider": "openai",
        "name": "gpt-test",
        "type": "language",
    }
    assert "model:" not in str(bundle)
    assert items["episode_profiles"][0]["speaker_profile"] == "Duo"
    # "Everything" leaves out the built-in artifact types.
    assert [t["name"] for t in everything["items"]["artifact_types"]] == ["glossary"]
    assert _named(everything["items"]["transformations"], "Key quotes")


@pytest.mark.asyncio
async def test_round_trip_into_an_empty_install_matches_models_by_name():
    async with memory_database() as source_db:
        await _seeded(source_db)
        bundle = await bundles.export_bundle("Kit", selection=MINE)
    async with memory_database("other", "other") as db:
        await db.query(
            "CREATE model:mine SET name = 'gpt-test', provider = 'openai', type = 'language';"
        )
        plan = await bundles.preview_bundle(bundle)
        assert {p["action"] for p in plan} == {"create"}
        results = await bundles.import_bundle(bundle)
        assert {r["status"] for r in results} == {"created"}

        t = (await db.query("SELECT * FROM transformation WHERE name = 'Key quotes'"))[
            0
        ]
        assert t["apply_default"] is False  # imported prompts never run by default
        assert str(t["model_id"]) == "model:mine"
        speaker = (await db.query("SELECT * FROM speaker_profile WHERE name = 'Duo'"))[
            0
        ]
        assert "voice_model" not in speaker or speaker["voice_model"] is None
        episode = (
            await db.query("SELECT * FROM episode_profile WHERE name = 'Deep dive'")
        )[0]
        assert str(episode["speaker_config"]) == str(speaker["id"])
        assert str(episode["outline_llm"]) == "model:mine"


@pytest.mark.asyncio
async def test_conflicts_skip_replace_or_rename():
    async with memory_database() as db:
        await _seeded(db)
        bundle = await bundles.export_bundle(
            "Kit", selection={"transformations": ["transformation:t1"]}
        )
        bundle["items"]["transformations"][0]["prompt"] = "New prompt."
        plan = await bundles.preview_bundle(bundle)
        assert plan == [
            {
                "kind": "transformations",
                "name": "Key quotes",
                "title": "Key quotes",
                "action": "conflict",
            }
        ]
        skipped = await bundles.import_bundle(bundle, "skip")
        assert skipped[0]["status"] == "skipped"
        renamed = await bundles.import_bundle(bundle, "rename")
        assert (
            renamed[0]["status"] == "renamed"
            and renamed[0]["new_name"] == "Key quotes 2"
        )
        replaced = await bundles.import_bundle(bundle, "replace")
        assert replaced[0]["status"] == "replaced"
        prompts = await db.query(
            "SELECT VALUE prompt FROM transformation WHERE name = 'Key quotes'"
        )
        assert prompts == ["New prompt."]


@pytest.mark.asyncio
async def test_invalid_items_are_reported_and_do_not_stop_others():
    async with memory_database():
        bundle = {
            "format": bundles.BUNDLE_FORMAT,
            "version": 1,
            "items": {
                "transformations": [
                    {"name": "Good one", "title": "Good", "prompt": "Do it."},
                    {"name": "../bad", "title": "Bad", "prompt": "x"},
                    {"name": "No prompt", "title": "x"},
                ],
                "speaker_profiles": [{"name": "Crowd", "speakers": []}],
                "unknown_kind": [{"name": "ignored"}],
            },
        }
        results = await bundles.import_bundle(bundle)
    by_name = {r["name"]: r["status"] for r in results}
    assert by_name == {
        "Good one": "created",
        "../bad": "invalid",
        "No prompt": "invalid",
        "Crowd": "invalid",
    }


@pytest.mark.asyncio
async def test_selected_items_only():
    async with memory_database() as db:
        await _seeded(db)
        bundle = await bundles.export_bundle("Kit", selection=MINE)
    async with memory_database("other", "other"):
        results = await bundles.import_bundle(bundle, selected=["speaker_profiles:Duo"])
    assert [(r["kind"], r["status"]) for r in results] == [
        ("speaker_profiles", "created")
    ]


@pytest.mark.parametrize(
    "bad",
    [
        [],
        {"format": "something-else", "version": 1, "items": {}},
        {"format": bundles.BUNDLE_FORMAT, "version": 99, "items": {}},
        {"format": bundles.BUNDLE_FORMAT, "version": 1},
        {
            "format": bundles.BUNDLE_FORMAT,
            "version": 1,
            "items": {"transformations": {}},
        },
    ],
)
def test_rejects_malformed_bundles(bad):
    with pytest.raises(InvalidInputError):
        bundles.parse_bundle(copy.deepcopy(bad))


def test_rejects_oversized_bundles():
    bundle = {
        "format": bundles.BUNDLE_FORMAT,
        "version": 1,
        "items": {
            "transformations": [{"prompt": "x" * (bundles.MAX_BUNDLE_BYTES + 1)}]
        },
    }
    with pytest.raises(InvalidInputError):
        bundles.parse_bundle(bundle)


@pytest.mark.asyncio
async def test_http_endpoints():
    from api.main import app

    async with memory_database() as db:
        await _seeded(db)
        client = TestClient(app)
        catalog = client.get("/api/bundles/catalog").json()
        assert "Key quotes" in {i["name"] for i in catalog["transformations"]}
        bundle = client.post(
            "/api/bundles/export", json={"name": "Kit", "selection": MINE}
        ).json()
        preview = client.post("/api/bundles/preview", json={"bundle": bundle}).json()
        assert {p["action"] for p in preview} == {"conflict"}
        result = client.post(
            "/api/bundles/import", json={"bundle": bundle, "on_conflict": "skip"}
        ).json()
        assert {r["status"] for r in result} == {"skipped"}
        bad = client.post("/api/bundles/preview", json={"bundle": {"format": "x"}})
        assert bad.status_code == 400


AGENT_SEED = """
CREATE model:llm SET name = 'gpt-test', provider = 'openai', type = 'language';
CREATE agent:a1 SET name = 'Fact checker (beta)', description = 'Checks claims',
  instructions = 'Check every claim against the sources.', model_id = 'model:llm',
  allowed_tools = ['search_library', 'web_search'], notebook_ids = ['notebook:x'],
  max_steps = 6;
"""


@pytest.mark.asyncio
async def test_agents_travel_in_the_agents_export_format():
    from open_notebook.agents.store import export_agent

    async with memory_database() as db:
        await db.query(AGENT_SEED)
        bundle = await bundles.export_bundle(
            "Agents", selection={"agents": ["agent:a1"]}
        )
        own = export_agent((await db.query("SELECT * FROM agent:a1"))[0])["agent"]
        catalog = await bundles.catalog()
    [item] = bundle["items"]["agents"]
    assert {k: v for k, v in own.items() if k != "model_id"} == {
        k: v for k, v in item.items() if k != "model_hint"
    }
    assert item["model_hint"] == {
        "provider": "openai",
        "name": "gpt-test",
        "type": "language",
    }
    assert "model:" not in str(bundle) and "notebook:" not in str(bundle)
    assert [c["name"] for c in catalog["agents"]] == ["Fact checker (beta)"]

    async with memory_database("other", "other") as db:
        await db.query(
            "CREATE model:mine SET name = 'gpt-test', provider = 'openai', type = 'language';"
        )
        assert [p["action"] for p in await bundles.preview_bundle(bundle)] == ["create"]
        [result] = await bundles.import_bundle(bundle)
        assert result["status"] == "created"
        agent = (await db.query("SELECT * FROM agent"))[0]
        assert agent["model_id"] == "model:mine"
        assert agent["allowed_tools"] == ["search_library", "web_search"]
        assert agent["notebook_ids"] == [] and agent["max_steps"] == 6

        renamed = await bundles.import_bundle(bundle, on_conflict="rename")
        assert renamed[0]["status"] == "renamed"
        assert renamed[0]["new_name"] == "Fact checker (beta) 2"

        bundle["items"]["agents"][0]["instructions"] = "Be brief."
        await db.query("UPDATE agent SET notebook_ids = ['notebook:here']")
        replaced = await bundles.import_bundle(bundle, on_conflict="replace")
        assert replaced[0]["status"] == "replaced"
        rows = await db.query("SELECT * FROM agent WHERE name = 'Fact checker (beta)'")
        assert rows[0]["instructions"] == "Be brief."
        assert rows[0]["notebook_ids"] == ["notebook:here"]  # local scope kept


@pytest.mark.asyncio
async def test_invalid_agents_are_reported():
    bundle = {
        "format": bundles.BUNDLE_FORMAT,
        "version": 1,
        "items": {
            "agents": [
                {"name": "", "instructions": "x"},
                {"name": "Tools", "allowed_tools": "web_search"},
                {"name": "Steps", "max_steps": "many"},
                {"name": "Fine", "instructions": "ok", "max_steps": 99},
            ]
        },
    }
    async with memory_database():
        results = await bundles.import_bundle(bundle)
        rows = await bundles.catalog()
    assert [r["status"] for r in results] == [
        "invalid",
        "invalid",
        "invalid",
        "created",
    ]
    assert [c["name"] for c in rows["agents"]] == ["Fine"]
