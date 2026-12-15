"""Image input checks for chat (open_notebook/chat/vision.py)."""

import base64

import httpx
import pytest
import pytest_asyncio
from langchain_core.messages import HumanMessage

from open_notebook.chat import vision
from open_notebook.chat.vision import (
    MAX_IMAGES_PER_MESSAGE,
    ImageInputError,
    VisionOverrides,
    build_multimodal_content,
    model_supports_vision,
    parse_image_data_url,
    parse_image_data_urls,
    sniff_image_type,
    vision_from_name,
)
from open_notebook.exceptions import InvalidInputError
from tests.memdb import memory_database

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR" + b"\x00" * 40
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 40
GIF = b"GIF89a" + b"\x00" * 40
WEBP = b"RIFF\x24\x00\x00\x00WEBPVP8 " + b"\x00" * 40


def data_url(mime: str, data: bytes) -> str:
    return f"data:{mime};base64,{base64.b64encode(data).decode()}"


@pytest.fixture(autouse=True)
def _fresh_overrides(monkeypatch):
    monkeypatch.delenv(vision.IMAGE_MAX_MB_ENV, raising=False)
    VisionOverrides.clear_instance()
    yield
    VisionOverrides.clear_instance()


# --- data URLs --------------------------------------------------------------------


class TestParse:
    @pytest.mark.parametrize(
        "mime, data",
        [
            ("image/png", PNG),
            ("image/jpeg", JPEG),
            ("image/gif", GIF),
            ("image/webp", WEBP),
        ],
    )
    def test_accepts_supported_types(self, mime, data):
        assert parse_image_data_url(data_url(mime, data)) == (mime, data)

    def test_jpg_alias_and_case(self):
        assert parse_image_data_url(data_url("IMAGE/JPG", JPEG)) == (
            "image/jpeg",
            JPEG,
        )

    def test_wrong_magic_bytes(self):
        with pytest.raises(ImageInputError) as info:
            parse_image_data_url(data_url("image/png", JPEG))
        assert "image/jpeg" in str(info.value)

    def test_not_an_image_at_all(self):
        with pytest.raises(ImageInputError, match="not a supported image"):
            parse_image_data_url(data_url("image/png", b"<svg onload=alert(1)>"))

    @pytest.mark.parametrize(
        "value",
        [
            data_url("image/svg+xml", b"<svg/>"),
            data_url("image/bmp", b"BM" + b"\x00" * 10),
            data_url("text/html", b"<html>"),
            "data:image/png," + "abc",
            "https://example.org/cat.png",
            "",
            "data:image/png;base64,",
        ],
    )
    def test_rejects_other_forms(self, value):
        with pytest.raises(InvalidInputError):
            parse_image_data_url(value)

    def test_invalid_base64(self):
        with pytest.raises(ImageInputError, match="base64"):
            parse_image_data_url("data:image/png;base64,@@@not-base64@@@")

    def test_non_string(self):
        with pytest.raises(ImageInputError):
            parse_image_data_url(None)  # type: ignore[arg-type]

    def test_oversize_is_rejected(self, monkeypatch):
        monkeypatch.setenv(vision.IMAGE_MAX_MB_ENV, "0.001")  # ~1 KB
        big = PNG + b"\x00" * 2000
        with pytest.raises(ImageInputError, match="limit"):
            parse_image_data_url(data_url("image/png", big))

    def test_oversize_checked_before_decoding(self, monkeypatch):
        monkeypatch.setenv(vision.IMAGE_MAX_MB_ENV, "0.001")
        huge = "data:image/png;base64," + "A" * 100_000
        with pytest.raises(ImageInputError, match="limit"):
            parse_image_data_url(huge)

    def test_default_cap_is_five_megabytes(self):
        assert vision.max_image_bytes() == 5 * 1024 * 1024

    @pytest.mark.parametrize("raw", ["abc", "-1", "0"])
    def test_bad_cap_setting_falls_back_to_default(self, monkeypatch, raw):
        monkeypatch.setenv(vision.IMAGE_MAX_MB_ENV, raw)
        assert vision.max_image_bytes() == 5 * 1024 * 1024

    def test_image_count_limit(self):
        urls = [data_url("image/png", PNG)] * MAX_IMAGES_PER_MESSAGE
        assert len(parse_image_data_urls(urls)) == MAX_IMAGES_PER_MESSAGE
        with pytest.raises(ImageInputError, match="At most 4"):
            parse_image_data_urls(urls + [urls[0]])

    def test_sniff(self):
        assert sniff_image_type(b"") is None
        assert sniff_image_type(b"RIFF\x00\x00\x00\x00WAVE") is None


# --- content blocks ---------------------------------------------------------------


class TestContentBlocks:
    def test_blocks(self):
        blocks = build_multimodal_content("What is this?", [("image/png", PNG)])
        assert blocks == [
            {"type": "text", "text": "What is this?"},
            {"type": "image_url", "image_url": {"url": data_url("image/png", PNG)}},
        ]

    def test_empty_text_left_out(self):
        blocks = build_multimodal_content("  ", [("image/png", PNG)])
        assert [b["type"] for b in blocks if isinstance(b, dict)] == ["image_url"]
        assert len(blocks) == 1

    def _message(self):
        return HumanMessage(
            content=build_multimodal_content(
                "Describe", [("image/png", PNG), ("image/jpeg", JPEG)]
            )
        )

    def test_openai_accepts(self):
        from langchain_openai.chat_models.base import _convert_message_to_dict

        payload = _convert_message_to_dict(self._message())
        assert payload["content"][1]["image_url"]["url"].startswith(
            "data:image/png;base64,"
        )

    def test_anthropic_converts_to_base64_source(self):
        from langchain_anthropic.chat_models import _format_messages

        _, messages = _format_messages([self._message()])
        image = messages[0]["content"][1]
        assert image["type"] == "image"
        assert image["source"] == {
            "type": "base64",
            "media_type": "image/png",
            "data": base64.b64encode(PNG).decode(),
        }

    def test_ollama_sends_base64_images(self):
        from langchain_ollama import ChatOllama

        model = ChatOllama(model="llava")
        converted = model._convert_messages_to_ollama_messages([self._message()])
        assert converted[0]["images"] == [
            base64.b64encode(PNG).decode(),
            base64.b64encode(JPEG).decode(),
        ]
        assert "Describe" in converted[0]["content"]

    def test_google_loads_inline_data(self):
        from langchain_google_genai.chat_models import _convert_to_parts

        parts = _convert_to_parts(self._message().content)
        inline = [p for p in parts if getattr(p, "inline_data", None)]
        assert len(inline) == 2
        blob = inline[0].inline_data
        assert blob is not None
        assert (blob.mime_type, blob.data) == ("image/png", PNG)


# --- which models see images ------------------------------------------------------


@pytest.mark.parametrize(
    "provider, name, expected",
    [
        ("openai", "gpt-4o", True),
        ("openai", "gpt-4o-mini", True),
        ("openai", "gpt-4.1-nano", True),
        ("openai", "gpt-5", True),
        ("openai", "gpt-4-turbo", True),
        ("openai", "o3", True),
        ("openai", "o4-mini", True),
        ("openai", "o3-mini", False),
        ("openai", "o1-mini", False),
        ("openai", "gpt-3.5-turbo", False),
        ("openai", "gpt-4", False),
        ("openai", "gpt-oss-20b", False),
        ("anthropic", "claude-3-5-sonnet-20241022", True),
        ("anthropic", "claude-sonnet-4-5", True),
        ("anthropic", "claude-opus-4-1-20250805", True),
        ("anthropic", "claude-2.1", False),
        ("google", "gemini-2.5-flash", True),
        ("google", "models/gemini-1.5-pro", True),
        ("google", "gemini-pro", False),
        ("ollama", "llava:13b", True),
        ("ollama", "bakllava", True),
        ("ollama", "qwen2.5vl:7b", True),
        ("ollama", "qwen3-vl:8b", True),
        ("ollama", "qwen3:8b", False),
        ("ollama", "qwen2.5:14b", False),
        ("ollama", "gemma3:12b", True),
        ("ollama", "gemma3:1b", False),
        ("ollama", "llama3.2-vision:11b", True),
        ("ollama", "llama3.2:3b", False),
        ("ollama", "llama3.1:8b", False),
        ("ollama", "llama4:scout", True),
        ("ollama", "mistral-small3.1:24b", True),
        ("mistral", "pixtral-12b-2409", True),
        ("mistral", "mistral-large-latest", False),
        ("ollama", "minicpm-v", True),
        ("ollama", "moondream", True),
        ("ollama", "granite3.2-vision", True),
        ("ollama", "granite3.3:8b", False),
        ("ollama", "deepseek-r1:14b", False),
        ("ollama", "phi4", False),
        ("openrouter", "openai/gpt-4o", True),
        ("openai_compatible", "mlx-community/Qwen2.5-VL-7B-Instruct-4bit", True),
        ("openai_compatible", "mlx-community/gemma-3-27b-it-4bit", True),
        ("groq", "llama-3.3-70b-versatile", False),
        ("ollama", "some-new-model", None),
        ("ollama", "", None),
    ],
)
def test_vision_from_name(provider, name, expected):
    assert vision_from_name(provider, name) is expected


async def _model(db, key: str, name: str, provider: str = "ollama", kind="language"):
    await db.query(
        "CREATE type::thing('model', $key) SET name = $name, provider = $provider, "
        "type = $type",
        {"key": key, "name": name, "provider": provider, "type": kind},
    )
    return f"model:{key}"


class TestModelSupportsVision:
    @pytest.mark.asyncio
    async def test_by_name_and_unknown(self):
        async with memory_database() as db:
            llava = await _model(db, "llava", "llava:7b")
            text = await _model(db, "text", "llama3.1:8b")
            odd = await _model(db, "odd", "house-model")
            emb = await _model(db, "emb", "nomic-embed-text", kind="embedding")
            assert await model_supports_vision(llava) is True
            assert await model_supports_vision(text) is False
            assert await model_supports_vision(odd) is None
            assert await model_supports_vision(emb) is None
            assert await model_supports_vision("model:missing") is None

    @pytest.mark.asyncio
    async def test_none_resolves_default_chat_model(self):
        async with memory_database() as db:
            assert await model_supports_vision(None) is None
            llava = await _model(db, "llava", "llava:7b")
            await db.query(
                "UPSERT open_notebook:default_models SET default_chat_model = $m",
                {"m": llava},
            )
            assert await model_supports_vision(None) is True

    @pytest.mark.asyncio
    async def test_override_wins_and_can_be_removed(self):
        async with memory_database() as db:
            text = await _model(db, "text", "llama3.1:8b")
            odd = await _model(db, "odd", "house-model")
            await vision.save_vision_overrides({text: True, odd: False})
            VisionOverrides.clear_instance()
            assert await model_supports_vision(text) is True
            assert await model_supports_vision(odd) is False
            await vision.save_vision_overrides({odd: True})
            VisionOverrides.clear_instance()
            assert await vision.load_vision_overrides() == {odd: True}
            assert await model_supports_vision(text) is False


# --- API --------------------------------------------------------------------------


@pytest_asyncio.fixture
async def api():
    from api.main import app

    async with memory_database() as db:
        ids = {
            "llava": await _model(db, "llava", "llava:7b"),
            "text": await _model(db, "text", "llama3.1:8b"),
            "emb": await _model(db, "emb", "embed", kind="embedding"),
        }
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as http:
            http.ids = ids  # type: ignore[attr-defined]
            yield http


class TestApi:
    @pytest.mark.asyncio
    async def test_overrides_round_trip(self, api):
        text, emb = api.ids["text"], api.ids["emb"]
        assert (await api.get("/api/chat/vision-overrides")).json() == {"models": {}}

        bad = await api.put("/api/chat/vision-overrides", json={"models": {emb: True}})
        assert bad.status_code == 400

        missing = await api.put(
            "/api/chat/vision-overrides", json={"models": {"model:nope": True}}
        )
        assert missing.status_code == 400

        ok = await api.put("/api/chat/vision-overrides", json={"models": {text: True}})
        assert ok.status_code == 200 and ok.json() == {"models": {text: True}}
        assert (await api.get("/api/chat/vision-overrides")).json() == {
            "models": {text: True}
        }

        support = await api.get("/api/chat/vision-support", params={"model_id": text})
        assert support.json() == {
            "model_id": text,
            "supports_vision": True,
            "source": "override",
        }

    @pytest.mark.asyncio
    async def test_support_by_name(self, api):
        support = await api.get(
            "/api/chat/vision-support", params={"model_id": api.ids["llava"]}
        )
        assert support.json()["supports_vision"] is True
        assert support.json()["source"] == "name"
        default = await api.get("/api/chat/vision-support")
        assert default.json() == {
            "model_id": None,
            "supports_vision": None,
            "source": "unknown",
        }
