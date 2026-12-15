"""Studio outputs (ADR-033) and output versions (ADR-034).

Image, speech and sandbox calls use fakes: no model, no network, no Docker.
"""

import base64
import io
import json
import struct
import wave
import zlib
from typing import Any, AsyncIterator, Dict, List
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
import pytest_asyncio

from commands.artifact_commands import run_artifact_generation
from open_notebook.ai.image_generation import GeneratedImage, ImageModel
from open_notebook.artifacts.generate import SourceText, passage_keys
from open_notebook.artifacts.producers import SITE_CSP, lock_down_site, site_passages
from open_notebook.artifacts.validation import validate_html_output
from open_notebook.exceptions import ConfigurationError, RateLimitError
from tests.memdb import memory_database
from tests.test_artifacts import SOURCE, FakeModel, provisioned, reset_seed_state


def tiny_png(color: bytes = b"\xc8\x32\x32") -> bytes:
    """A valid 2x2 PNG, built by hand."""

    def chunk(kind: bytes, data: bytes) -> bytes:
        body = kind + data
        return (
            struct.pack(">I", len(data))
            + body
            + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)
        )

    raw = b"".join(b"\x00" + color * 2 for _ in range(2))
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", 2, 2, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )


def silent_wav(seconds: float = 0.4) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(16000)
        out.writeframes(b"\x00\x00" * int(16000 * seconds))
    return buffer.getvalue()


class FakeImageModel:
    """Stands in for ImageModel: counts calls, returns a tiny PNG."""

    def __init__(self) -> None:
        self.prompts: List[str] = []

    async def generate(self, prompt: str, **_kwargs: Any) -> GeneratedImage:
        self.prompts.append(prompt)
        return GeneratedImage(data=tiny_png(), media_type="image/png")


# --- image generation (any provider) -------------------------------------------


@pytest.fixture
def no_ledger():
    with (
        patch(
            "open_notebook.observability.local_only.enforce_destination", AsyncMock()
        ),
        patch("open_notebook.observability.recorder.record_event", MagicMock()),
    ):
        yield


@pytest.mark.asyncio
async def test_openai_compatible_image_server(no_ledger):
    seen: Dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["body"] = json.loads(request.content)
        seen["auth"] = request.headers.get("authorization")
        encoded = base64.b64encode(tiny_png()).decode()
        return httpx.Response(200, json={"data": [{"b64_json": encoded}]})

    model = ImageModel(
        provider="openai_compatible",
        model_name="flux-schnell",
        api_key="test-key",
        base_url="http://10.0.0.5:7860/v1/",
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        image = await model.generate(
            "a lighthouse", size="1536x1024", quality="high", client=client
        )
    assert image.media_type == "image/png" and image.extension == "png"
    assert seen["url"] == "http://10.0.0.5:7860/v1/images/generations"
    assert seen["body"]["size"] == "1536x1024" and seen["body"]["quality"] == "high"
    assert seen["auth"] == "Bearer test-key"


@pytest.mark.asyncio
async def test_dalle_and_google_request_shapes(no_ledger):
    bodies: List[Dict[str, Any]] = []
    encoded = base64.b64encode(tiny_png()).decode()

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append({"url": str(request.url), **json.loads(request.content)})
        if request.url.path.endswith(":predict"):
            return httpx.Response(
                200, json={"predictions": [{"bytesBase64Encoded": encoded}]}
            )
        if request.url.path.endswith(":generateContent"):
            part = {"inlineData": {"mimeType": "image/png", "data": encoded}}
            return httpx.Response(
                200, json={"candidates": [{"content": {"parts": [part]}}]}
            )
        return httpx.Response(200, json={"data": [{"b64_json": encoded}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        await ImageModel("openai", "dall-e-3", "test-key").generate(
            "x", size="1024x1536", quality="high", client=client
        )
        await ImageModel("google", "imagen-4.0-generate-001", "test-key").generate(
            "x", size="1536x1024", client=client
        )
        await ImageModel("google", "gemini-2.5-flash-image", "test-key").generate(
            "x", client=client
        )
    assert bodies[0]["size"] == "1024x1792" and bodies[0]["quality"] == "hd"
    assert bodies[0]["response_format"] == "b64_json"
    assert bodies[1]["parameters"]["aspectRatio"] == "4:3"
    assert bodies[2]["generationConfig"]["responseModalities"] == ["IMAGE"]


@pytest.mark.asyncio
async def test_image_errors_are_typed(no_ledger):
    async def run(status: int) -> None:
        transport = httpx.MockTransport(
            lambda _r: httpx.Response(status, json={"error": {"message": "no"}})
        )
        async with httpx.AsyncClient(transport=transport) as client:
            await ImageModel("openai", "gpt-image-1", "test-key").generate(
                "x", client=client
            )

    with pytest.raises(ConfigurationError):
        await run(401)
    with pytest.raises(RateLimitError):
        await run(429)
    with pytest.raises(ConfigurationError):
        await ImageModel("openai_compatible", "sd", base_url="").generate("x")


# --- interactive pages ------------------------------------------------------------


def test_site_is_locked_down_and_quotes_are_checked():
    page, problems = validate_html_output(
        "Here you go:\n```html\n<!DOCTYPE html><html><head>"
        '<meta http-equiv="refresh" content="0;url=https://example.com">'
        '<base href="https://example.com/"><title>t</title></head><body>'
        '<blockquote data-source-id="source:moon">Apollo 11 landed on the Moon</blockquote>'
        '<blockquote data-source-id="source:moon">made up words</blockquote>'
        "</body></html>\n```"
    )
    assert not problems and page is not None
    assert "refresh" not in page and "<base" not in page
    locked = lock_down_site(page)
    assert locked.index(SITE_CSP) < locked.index("<title>")
    assert "connect-src 'none'" in SITE_CSP and "default-src 'none'" in SITE_CSP
    passages = site_passages(locked, [SOURCE])
    assert len(passages) == 1
    span = SOURCE.text[passages[0]["char_start"] : passages[0]["char_end"]]
    assert span == "Apollo 11 landed on the Moon"
    assert validate_html_output("just prose")[0] is None


def test_passage_keys_come_from_the_schema():
    from tests.test_artifacts import builtin

    assert "panels" in passage_keys(builtin("comic").schema_dict())
    assert "sections" in passage_keys(builtin("infographic").schema_dict())
    assert "nodes" in passage_keys(builtin("diagram").schema_dict())


# --- the API, end to end ------------------------------------------------------------


@pytest_asyncio.fixture
async def client(tmp_path, monkeypatch) -> AsyncIterator[httpx.AsyncClient]:
    from open_notebook.artifacts import files as artifact_files
    from open_notebook.artifacts.settings import OutputSettings

    monkeypatch.setattr(artifact_files, "ARTIFACTS_FOLDER", str(tmp_path / "art"))
    reset_seed_state()
    OutputSettings.clear_instance()
    async with memory_database() as db:
        await db.query(
            """
            CREATE notebook:nb SET name = 'Space', description = '';
            CREATE source:moon SET title = 'Moon landings', full_text = $text;
            CREATE source:table SET title = 'sales.csv',
                full_text = 'region,amount\nnorth,3\nsouth,5\n';
            RELATE source:moon->reference->notebook:nb;
            RELATE source:table->reference->notebook:nb;
            """,
            {"text": SOURCE.text},
        )
        from api.main import app

        submit = AsyncMock(return_value="command:job1")
        with (
            patch("api.routers.artifacts.CommandService.submit_command_job", submit),
            patch("api.routers.outputs.CommandService.submit_command_job", submit),
        ):
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as http:
                yield http
    OutputSettings.clear_instance()
    reset_seed_state()


async def generate(
    client: httpx.AsyncClient, type_name: str, **extra: Any
) -> Dict[str, Any]:
    response = await client.post(
        "/api/artifacts",
        json={"notebook_id": "notebook:nb", "type_id": type_name, **extra},
    )
    assert response.status_code == 202, response.text
    return response.json()


async def fetch(client: httpx.AsyncClient, artifact_id: str) -> Dict[str, Any]:
    return (await client.get(f"/api/artifacts/{artifact_id}")).json()


COMIC = {
    "title": "To the Moon",
    "style": "clean line art, flat colours",
    "characters": [{"name": "Neil", "description": "astronaut in a white suit"}],
    "panels": [
        {
            "scene": "A rocket lifts off.",
            "caption": "July 1969",
            "source_id": "source:moon",
            "quote": "Apollo 11 landed on the Moon",
        },
        {
            "scene": "Neil steps onto grey dust.",
            "dialogue": [{"speaker": "Neil", "text": "Hello"}],
        },
    ],
}


@pytest.mark.asyncio
async def test_comic_versions_revise_and_restore(client: httpx.AsyncClient):
    target = "open_notebook.ai.image_generation.require_image_model"
    with patch(target, AsyncMock(side_effect=ConfigurationError("no image model"))):
        refused = await client.post(
            "/api/artifacts", json={"notebook_id": "notebook:nb", "type_id": "comic"}
        )
    assert refused.status_code == 422

    images = FakeImageModel()
    with patch(target, AsyncMock(return_value=images)):
        artifact = await generate(client, "comic")
        with provisioned(FakeModel([json.dumps(COMIC)])):
            await run_artifact_generation(artifact["id"])
        done = await fetch(client, artifact["id"])
        assert done["status"] == "completed", done["error_message"]
        assert done["version"] == 1 and len(images.prompts) == 2
        assert "astronaut in a white suit" in images.prompts[1]
        roles = sorted(f["role"] for f in done["files"])
        assert roles == ["page", "panel", "panel", "pdf"]
        assert {"png", "pdf", "docx"} <= set(done["export_formats"])
        assert done["data"]["panels"][0]["char_start"] is not None

        png = await client.get(f"/api/artifacts/{artifact['id']}/export?format=png")
        assert png.status_code == 200 and png.content.startswith(b"\x89PNG")
        pdf = await client.get(f"/api/artifacts/{artifact['id']}/export?format=pdf")
        assert pdf.content.startswith(b"%PDF")

        # Revise: only the changed panel is drawn again.
        changed = {**COMIC, "title": "Moonwalk"}
        changed["panels"] = [COMIC["panels"][0], {"scene": "Neil plants a flag."}]
        revised = await client.post(
            f"/api/artifacts/{artifact['id']}/revise",
            json={"instruction": "End on the flag"},
        )
        assert revised.status_code == 202
        model = FakeModel([json.dumps(changed)])
        with provisioned(model):
            await run_artifact_generation(artifact["id"])
        prompt = str(model.calls[0][0].content)
        assert "End on the flag" in prompt and "To the Moon" in prompt
        assert len(images.prompts) == 3

    versions = (await client.get(f"/api/artifacts/{artifact['id']}/versions")).json()
    assert [v["number"] for v in versions] == [2, 1] and versions[0]["current"]
    assert versions[0]["revision_instruction"] == "End on the flag"
    old = (await client.get(f"/api/artifacts/{artifact['id']}/versions/1")).json()
    assert json.loads(old["content"])["title"] == "To the Moon"

    restored = await client.post(f"/api/artifacts/{artifact['id']}/versions/1/restore")
    assert restored.status_code == 200 and restored.json()["version"] == 3
    assert restored.json()["data"]["title"] == "To the Moon"
    versions = (await client.get(f"/api/artifacts/{artifact['id']}/versions")).json()
    assert versions[0]["restored_from"] == 1

    page = next(f for f in restored.json()["files"] if f["role"] == "page")
    served = await client.get(f"/api/artifacts/{artifact['id']}/files/{page['name']}")
    assert served.status_code == 200 and served.headers["content-type"] == "image/png"
    assert "sandbox" in served.headers["content-security-policy"]
    assert (
        await client.get(f"/api/artifacts/{artifact['id']}/files/..%2F..%2Fsecret")
    ).status_code == 404

    from open_notebook.artifacts import files as artifact_files

    folder = artifact_files.artifacts_root() / artifact_files.artifact_key(
        artifact["id"]
    )
    assert folder.is_dir()
    assert (await client.delete(f"/api/artifacts/{artifact['id']}")).status_code == 200
    assert not folder.exists()


@pytest.mark.asyncio
async def test_infographic_works_without_an_image_model(client: httpx.AsyncClient):
    data = {
        "title": "Moon landings",
        "key_numbers": [{"value": "1969", "label": "first landing"}],
        "sections": [{"heading": "First", "text": "Apollo 11.", "icon": "globe"}],
        "illustration_prompt": "the Moon over a desert",
    }
    artifact = await generate(client, "infographic")
    with (
        patch(
            "open_notebook.ai.image_generation.get_image_model",
            AsyncMock(return_value=None),
        ),
        provisioned(FakeModel([json.dumps(data)])),
    ):
        await run_artifact_generation(artifact["id"])
    done = await fetch(client, artifact["id"])
    assert done["status"] == "completed", done["error_message"]
    assert done["meta"]["note"] == "no_image_model"
    svg = await client.get(f"/api/artifacts/{artifact['id']}/export?format=svg")
    assert svg.status_code == 200 and b"<svg" in svg.content and b"1969" in svg.content


@pytest.mark.asyncio
async def test_diagram_and_site_exports(client: httpx.AsyncClient):
    diagram = {
        "title": "Missions",
        "nodes": [{"id": "a", "label": "Apollo 11"}, {"id": "b", "label": "Apollo 17"}],
        "edges": [{"from": "a", "to": "b", "label": "later"}],
    }
    artifact = await generate(client, "diagram")
    with provisioned(FakeModel([json.dumps(diagram)])):
        await run_artifact_generation(artifact["id"])
    scene = await client.get(
        f"/api/artifacts/{artifact['id']}/export?format=excalidraw"
    )
    assert scene.json()["type"] == "excalidraw"
    assert (
        await client.get(f"/api/artifacts/{artifact['id']}/export?format=svg")
    ).status_code == 200

    site = await generate(client, "interactive_site")
    html = "<!DOCTYPE html><html><head><title>Quiz</title></head><body><script>1</script></body></html>"
    with provisioned(FakeModel([html])):
        await run_artifact_generation(site["id"])
    done = await fetch(client, site["id"])
    assert done["status"] == "completed" and SITE_CSP in done["content"]
    exported = await client.get(f"/api/artifacts/{site['id']}/export?format=html")
    assert SITE_CSP in exported.text
    assert (
        await client.get(f"/api/artifacts/{site['id']}/export?format=nope")
    ).status_code == 400


@pytest.mark.asyncio
async def test_video_overview_with_fake_speech(client: httpx.AsyncClient):
    from open_notebook.artifacts.render.video import ffmpeg_path

    if ffmpeg_path() is None:
        pytest.skip("imageio-ffmpeg has no binary for this platform")
    deck = {
        "title": "Moon landings",
        "subtitle": "Six landings in four years",
        "slides": [
            {"title": "Apollo 11", "bullets": ["1969"], "narration": "The first one."},
            {"title": "Apollo 17", "bullets": ["1972"], "narration": "The last one."},
        ],
    }
    tts = MagicMock()
    tts.agenerate_speech = AsyncMock(
        return_value=MagicMock(audio_data=silent_wav(), content_type="audio/wav")
    )
    # Without a speech model the API refuses a video (checked below), so the
    # job is run directly with a fake one.
    refused = await client.post(
        "/api/artifacts",
        json={"notebook_id": "notebook:nb", "type_id": "video_overview"},
    )
    assert refused.status_code == 422
    from open_notebook.domain.artifact import ArtifactType, GeneratedArtifact

    video_type = await ArtifactType.get_by_name("video_overview")
    assert video_type is not None
    record = GeneratedArtifact(
        notebook="notebook:nb",
        type_id=video_type.id,
        type_name="video_overview",
        type_title="Video overview",
        title="Video",
        output_format="json",
        renderer="video",
        source_ids=["source:moon"],
        options={"format": "short"},
    )
    await record.save()
    with (
        patch(
            "open_notebook.artifacts.producers._tts_model",
            AsyncMock(return_value=(tts, "alloy")),
        ),
        provisioned(FakeModel([json.dumps(deck)])),
    ):
        await run_artifact_generation(str(record.id))
    done = await fetch(client, str(record.id))
    assert done["status"] == "completed", done["error_message"]
    assert tts.agenerate_speech.await_count == 3  # title + two slides
    assert done["meta"]["format"] == "short"
    mp4 = await client.get(f"/api/artifacts/{record.id}/export?format=mp4")
    assert mp4.status_code == 200 and b"ftyp" in mp4.content[:64]


@pytest.mark.asyncio
async def test_analysis_needs_the_sandbox_switch(client: httpx.AsyncClient):
    body = {
        "notebook_id": "notebook:nb",
        "type_id": "data_analysis",
        "instructions": "Which region sold most?",
        "options": {"input_source_id": "source:table"},
    }
    assert (await client.post("/api/artifacts", json=body)).status_code == 422
    settings = await client.put("/api/outputs/settings", json={"sandbox_enabled": True})
    assert settings.json()["sandbox_enabled"] is True
    artifact = (await client.post("/api/artifacts", json=body)).json()

    from open_notebook.sandbox import SandboxResult

    result = SandboxResult(
        ok=True,
        stdout="south 5\n",
        stderr="",
        error=None,
        images={"chart.png": tiny_png()},
        table={"columns": ["region", "amount"], "rows": [["south", 5], ["north", 3]]},
        timed_out=False,
        exit_code=0,
    )
    run = AsyncMock(return_value=result)
    code = {"code": "import pandas as pd\nprint(1)", "approach": "sum by region"}
    with (
        patch("open_notebook.sandbox.run_python", run),
        provisioned(FakeModel([json.dumps(code)])),
        patch(
            "open_notebook.ai.provision.provision_langchain_model",
            AsyncMock(return_value=FakeModel(["South sold most (5)."])),
        ),
    ):
        await run_artifact_generation(artifact["id"])
    done = await fetch(client, artifact["id"])
    assert done["status"] == "completed", done["error_message"]
    assert done["data"]["explanation"] == "South sold most (5)."
    assert done["data"]["code"].startswith("import pandas")
    assert run.await_args is not None
    files = run.await_args.args[1]
    assert list(files) == ["sales.csv"] and b"south,5" in files["sales.csv"]
    csv_export = await client.get(f"/api/artifacts/{artifact['id']}/export?format=csv")
    assert csv_export.text.splitlines()[1] == "south,5"


@pytest.mark.asyncio
async def test_file_edit_from_an_upload_keeps_the_original(client: httpx.AsyncClient):
    from docx import Document

    original = io.BytesIO()
    document = Document()
    document.add_paragraph("The meeting is on Monday.")
    document.add_paragraph("Bring the report.")
    document.save(original)
    upload = original.getvalue()

    response = await client.post(
        "/api/artifacts/upload",
        data={
            "notebook_id": "notebook:nb",
            "type_id": "file_edit",
            "instructions": "Move the meeting to Tuesday",
        },
        files={"file": ("plan.docx", upload, "application/octet-stream")},
    )
    assert response.status_code == 202, response.text
    artifact = response.json()
    assert artifact["options"]["input_file"] == {"name": "plan.docx"}

    plan = {
        "summary": "Moved the meeting.",
        "edits": [{"index": 0, "new_text": "The meeting is on Tuesday."}],
    }
    with provisioned(FakeModel([json.dumps(plan)])):
        await run_artifact_generation(artifact["id"])
    done = await fetch(client, artifact["id"])
    assert done["status"] == "completed", done["error_message"]
    assert done["data"]["changes"] and done["export_formats"][0] == "markdown"
    edited = await client.get(f"/api/artifacts/{artifact['id']}/export?format=original")
    assert edited.status_code == 200
    assert "plan-edited.docx" in edited.headers["content-disposition"]
    assert b"w:ins" in _docx_xml(edited.content)

    from open_notebook.artifacts import files as artifact_files

    folder = artifact_files.artifacts_root() / artifact_files.artifact_key(
        artifact["id"]
    )
    assert (folder / "v0" / "plan.docx").read_bytes() == upload

    refused = await client.post(
        "/api/artifacts/upload",
        data={
            "notebook_id": "notebook:nb",
            "type_id": "file_edit",
            "instructions": "x",
        },
        files={"file": ("run.sh", b"echo", "text/plain")},
    )
    assert refused.status_code == 400


def _docx_xml(data: bytes) -> bytes:
    import zipfile

    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        return archive.read("word/document.xml")


@pytest.mark.asyncio
async def test_sandbox_status_and_build(client: httpx.AsyncClient):
    status = {
        "docker_available": False,
        "image": "open-notebook-sandbox:x",
        "image_ready": False,
    }
    with patch("open_notebook.sandbox.sandbox_status", AsyncMock(return_value=status)):
        shown = (await client.get("/api/outputs/sandbox")).json()
    assert shown["enabled"] is False and shown["docker_available"] is False

    with patch(
        "open_notebook.sandbox.DockerClient.available", AsyncMock(return_value=False)
    ):
        assert (await client.post("/api/outputs/sandbox/build")).status_code == 400
    with (
        patch(
            "open_notebook.sandbox.DockerClient.available", AsyncMock(return_value=True)
        ),
        patch("open_notebook.sandbox.sandbox_status", AsyncMock(return_value=status)),
    ):
        built = await client.post("/api/outputs/sandbox/build")
    assert built.status_code == 200 and built.json()["build_status"] == "queued"
    capabilities = (await client.get("/api/outputs/capabilities")).json()
    assert capabilities["image_model"] is False


@pytest.mark.asyncio
async def test_bundle_carries_output_files(client: httpx.AsyncClient, tmp_path):
    diagram = {
        "title": "Missions",
        "nodes": [{"id": "a", "label": "Apollo 11"}, {"id": "b", "label": "Apollo 17"}],
        "edges": [],
    }
    artifact = await generate(client, "diagram")
    with provisioned(FakeModel([json.dumps(diagram)])):
        await run_artifact_generation(artifact["id"])

    from open_notebook.portability.bundle import export_notebook

    target = tmp_path / "bundle.zip"
    data = await export_notebook("notebook:nb", str(target))
    exported = next(a for a in data["artifacts"] if a["id"] == artifact["id"])
    assert {f["file"] for f in exported["files"]} == {
        "studio-files/1/diagram.excalidraw",
        "studio-files/1/diagram.svg",
    }
    assert "local_files" not in exported


def test_source_text_is_still_a_dataclass():
    # Producers build SourceText lists for revisions and analysis.
    assert SourceText(id="source:x", title="", text="").id == "source:x"


@pytest.mark.asyncio
async def test_only_the_newest_versions_are_kept(tmp_path, monkeypatch):
    from open_notebook.artifacts import files as artifact_files
    from open_notebook.artifacts import versions
    from open_notebook.domain.artifact import ArtifactVersion

    monkeypatch.setattr(artifact_files, "ARTIFACTS_FOLDER", str(tmp_path / "art"))
    monkeypatch.setenv(versions.KEEP_ENV, "2")
    assert versions.versions_to_keep() == 2
    monkeypatch.setenv(versions.KEEP_ENV, "0")
    assert versions.versions_to_keep() == versions.MIN_KEEP
    monkeypatch.setenv(versions.KEEP_ENV, "lots")
    assert versions.versions_to_keep() == versions.DEFAULT_KEEP
    monkeypatch.setenv(versions.KEEP_ENV, "2")

    artifact_id = "generated_artifact:keep"
    async with memory_database():
        records = {}
        for number in (1, 2, 3):
            records[number] = artifact_files.write_file(
                artifact_id, number, "page.png", b"png", "page"
            )
        # Version 4 restores version 1 and shares its files.
        rows = [(1, records[1]), (2, records[2]), (3, records[3]), (4, records[1])]
        for number, record in rows:
            await ArtifactVersion(
                artifact=artifact_id, number=number, title=f"v{number}", files=[record]
            ).save()

        assert await versions.prune_artifact_versions(artifact_id) == 2
        left = await ArtifactVersion.for_artifact(artifact_id)
        assert [v.number for v in left] == [4, 3]
        root = artifact_files.artifacts_root() / artifact_files.artifact_key(
            artifact_id
        )
        assert (root / "v1").is_dir()  # still used by version 4
        assert not (root / "v2").exists()
        assert (root / "v3").is_dir()
        assert await versions.prune_artifact_versions(artifact_id) == 0
