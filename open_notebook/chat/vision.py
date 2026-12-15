"""Image input for chat: checking pasted images and whether a model sees them.

- ``parse_image_data_url`` / ``parse_image_data_urls``: accept only
  ``data:image/(png|jpeg|webp|gif);base64,...`` whose bytes really are that
  format (magic bytes), within a size cap per image
  (``OPEN_NOTEBOOK_CHAT_IMAGE_MAX_MB``, default 5) and at most
  ``MAX_IMAGES_PER_MESSAGE`` (4) per message.
- ``model_supports_vision``: True / False / None (unknown) from a per-model
  override the user set, else from the model's name (a maintained list of
  vision-capable and text-only families).
- ``build_multimodal_content``: LangChain content blocks in the OpenAI
  ``image_url`` form with a base64 data URL. Every chat model class that
  Esperanto's ``to_langchain()`` returns accepts it: ``ChatOpenAI`` (OpenAI,
  OpenAI-compatible, OpenRouter, Azure, Groq, xAI, DeepSeek) natively,
  ``ChatAnthropic`` converts it to a base64 image source,
  ``ChatGoogleGenerativeAI`` (Gemini, Vertex) loads the data URL into an
  inline part, ``ChatOllama`` sends the base64 in ``images``, and
  ``ChatMistralAI`` passes it to Mistral's API, which takes the same form.
"""

import base64
import binascii
import os
import re
from typing import Any, ClassVar, Dict, List, Optional, Tuple, Union

from loguru import logger
from pydantic import Field

from open_notebook.database.repository import ensure_record_id, repo_query
from open_notebook.domain.base import RecordModel
from open_notebook.exceptions import InvalidInputError

IMAGE_MAX_MB_ENV = "OPEN_NOTEBOOK_CHAT_IMAGE_MAX_MB"
DEFAULT_IMAGE_MAX_MB = 5.0
MAX_IMAGES_PER_MESSAGE = 4
ALLOWED_IMAGE_TYPES = ("image/png", "image/jpeg", "image/webp", "image/gif")

_DATA_URL_RE = re.compile(
    r"^data:(?P<mime>image/(?:png|jpeg|jpg|webp|gif));base64,(?P<data>.*)$",
    re.IGNORECASE | re.DOTALL,
)
_B64_STRIP_RE = re.compile(r"\s+")


class ImageInputError(InvalidInputError):
    """A pasted image was refused (format, size, count). HTTP 400."""


def max_image_bytes() -> int:
    """The per-image cap in bytes, from ``OPEN_NOTEBOOK_CHAT_IMAGE_MAX_MB``."""
    raw = os.environ.get(IMAGE_MAX_MB_ENV, "").strip()
    megabytes = DEFAULT_IMAGE_MAX_MB
    if raw:
        try:
            value = float(raw)
            if value > 0:
                megabytes = value
            else:
                raise ValueError
        except ValueError:
            logger.warning(
                f"{IMAGE_MAX_MB_ENV}={raw!r} is not a positive number; "
                f"using {DEFAULT_IMAGE_MAX_MB:g} MB."
            )
    return int(megabytes * 1024 * 1024)


def _format_mb(size: int) -> str:
    return f"{size / (1024 * 1024):.1f} MB"


def sniff_image_type(data: bytes) -> Optional[str]:
    """The image type the bytes start with, or None."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def parse_image_data_url(data_url: str) -> Tuple[str, bytes]:
    """Validate one image data URL and return ``(mime type, bytes)``.

    Raises:
        ImageInputError (an InvalidInputError): not a base64 data URL of a
            PNG, JPEG, WebP or GIF image, over the size cap, empty, or the
            bytes are not the declared type.
    """
    if not isinstance(data_url, str):
        raise ImageInputError("An image must be sent as a data URL")
    limit = max_image_bytes()
    # Base64 is 4/3 of the size; refuse a huge string before decoding it.
    if len(data_url) > (limit * 4) // 3 + 256:
        raise ImageInputError(
            f"The image is larger than the {_format_mb(limit)} limit per image"
        )
    match = _DATA_URL_RE.match(data_url.strip())
    if not match:
        raise ImageInputError(
            "Only PNG, JPEG, WebP and GIF images are accepted, sent as "
            "data:image/...;base64,... URLs"
        )
    mime = match.group("mime").lower()
    if mime == "image/jpg":
        mime = "image/jpeg"
    encoded = _B64_STRIP_RE.sub("", match.group("data"))
    try:
        data = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError) as e:
        raise ImageInputError("The image data is not valid base64") from e
    if not data:
        raise ImageInputError("The image is empty")
    if len(data) > limit:
        raise ImageInputError(
            f"The image is {_format_mb(len(data))}, over the "
            f"{_format_mb(limit)} limit per image"
        )
    actual = sniff_image_type(data)
    if actual != mime:
        raise ImageInputError(
            f"The image says it is {mime} but its content is "
            f"{actual or 'not a supported image'}"
        )
    return mime, data


def parse_image_data_urls(data_urls: List[str]) -> List[Tuple[str, bytes]]:
    """Validate the images of one message (at most ``MAX_IMAGES_PER_MESSAGE``)."""
    if len(data_urls) > MAX_IMAGES_PER_MESSAGE:
        raise ImageInputError(
            f"At most {MAX_IMAGES_PER_MESSAGE} images can be sent with one message"
        )
    return [parse_image_data_url(url) for url in data_urls]


def image_data_url(mime: str, data: bytes) -> str:
    return f"data:{mime};base64,{base64.b64encode(data).decode('ascii')}"


def build_multimodal_content(
    text: str, images: List[Tuple[str, bytes]]
) -> List[Union[str, Dict[Any, Any]]]:
    """LangChain content blocks: the text, then each image as a data URL.

    An empty text is left out (Anthropic rejects empty text blocks).
    """
    blocks: List[Union[str, Dict[Any, Any]]] = []
    if text and text.strip():
        blocks.append({"type": "text", "text": text})
    for mime, data in images:
        blocks.append(
            {"type": "image_url", "image_url": {"url": image_data_url(mime, data)}}
        )
    return blocks


# --- which models see images -------------------------------------------------

# Names that say "vision" themselves; checked first, so a text-only family
# name ("qwen2.5", "llama3.2") with a vision marker still counts as vision.
_VISION_MARKERS = re.compile(
    r"vision|llava|bakllava|(?:^|[^a-z])vl(?:$|[^a-z])|-omni|multimodal|"
    r"minicpm-?v|moondream|pixtral|qvq|internvl|cogvlm|smolvlm|paligemma|"
    r"idefics|molmo|^glm-?4(?:\.\d+)?v"
)
# Known text-only models. Checked before the vision families below.
_TEXT_ONLY = re.compile(
    r"^(?:"
    r"gpt-3\.5|gpt-4(?:-\d{4}|-32k|-0613|-0314|-1106-preview|-0125-preview)*$|"
    r"gpt-oss|o1-mini|o1-preview|o3-mini|text-|davinci|babbage|"
    r"claude-2|claude-instant|"
    r"gemini-1\.0|gemini-pro$|"
    r"gemma3?:(?:270m|1b)|gemma-3-(?:270m|1b)|gemma3n|gemma-3n|"
    r"gemma2|gemma-2|gemma:|gemma$|codegemma|"
    r"llama-?2|llama-?3(?:\.[0-3])?(?:[-:]|$)|meta-llama-3|codellama|"
    r"deepseek-(?:chat|reasoner|r1|v2|v3|coder)|deepseek-?r1|"
    r"qwen(?:\d(?:\.\d)?)?(?:[-:]|$)|qwq|codeqwen|"
    r"phi-?[234]|"
    r"mistral(?::|-7b|-nemo|-large|-tiny|$)|mixtral|codestral|open-mistral|"
    r"command-r|command-a(?!-vision)|command-light|"
    r"granite(?!.*vision)|"
    r"smollm|tinyllama|starcoder|falcon|yi-|olmo|kimi-k2|"
    r"glm-4(?:\.\d+)?(?:[-:]|$)|sonar|grok-3|grok-code|"
    r"nomic|mxbai|all-minilm"
    r")"
)
_VISION_FAMILIES = re.compile(
    r"^(?:"
    r"(?:chatgpt-)?gpt-4o|gpt-4\.1|gpt-4\.5|gpt-4-turbo|gpt-5|o1(?:-|$)|o3|o4|"
    r"claude-|"
    r"gemini|"
    r"gemma-?3|"
    r"llama-?4|llama-3\.2-\d+b-vision|"
    r"mistral-small-?3\.[1-9]|mistral-small-25(?:03|06)|mistral-medium|"
    r"magistral-(?:small|medium)-25(?:09|12)|ministral-3|"
    r"grok-(?:2-vision|4)"
    r")"
)


def _base_name(model_name: str) -> str:
    """``openai/gpt-4o`` -> ``gpt-4o``; ``models/gemini-2.5-pro`` -> ``gemini-2.5-pro``."""
    name = (model_name or "").strip().lower()
    return name.rsplit("/", 1)[-1]


def vision_from_name(provider: str, model_name: str) -> Optional[bool]:
    """Whether a model of this name takes images: True, False or None (unknown)."""
    name = _base_name(model_name)
    if not name:
        return None
    if _VISION_MARKERS.search(name):
        return True
    if _TEXT_ONLY.search(name):
        return False
    if _VISION_FAMILIES.search(name):
        return True
    return None


class VisionOverrides(RecordModel):
    """Per-model "takes images" overrides, at ``open_notebook:vision_overrides``."""

    record_id: ClassVar[str] = "open_notebook:vision_overrides"
    models: Dict[str, bool] = Field(default_factory=dict)


async def load_vision_overrides() -> Dict[str, bool]:
    overrides = await VisionOverrides.get_instance(force_reload=True)
    raw = overrides.models if isinstance(overrides.models, dict) else {}
    return {str(key): bool(value) for key, value in raw.items()}


async def save_vision_overrides(models: Dict[str, bool]) -> Dict[str, bool]:
    """Replace the overrides (a model left out goes back to the name rules)."""
    clean = {str(key): bool(value) for key, value in models.items()}
    # SET replaces the object; the generic MERGE would keep removed keys.
    await repo_query(
        "UPSERT $record SET models = $models",
        {"record": ensure_record_id(VisionOverrides.record_id), "models": clean},
    )
    instance = await VisionOverrides.get_instance()
    object.__setattr__(instance, "models", clean)
    return clean


async def _default_chat_model_id() -> Optional[str]:
    from open_notebook.ai.models import DefaultModels

    defaults = await DefaultModels.get_instance()
    value = getattr(defaults, "default_chat_model", None)
    return str(value) if value else None


async def _model_row(model_id: str) -> Optional[Dict[str, Any]]:
    try:
        record = ensure_record_id(model_id)
    except Exception:
        return None
    rows = await repo_query("SELECT id, name, provider, type FROM $id", {"id": record})
    return rows[0] if rows and isinstance(rows[0], dict) else None


async def vision_support(model_id: Optional[str]) -> Dict[str, Any]:
    """``{model_id, supports_vision, source}`` where source is
    ``override`` / ``name`` / ``unknown``. Resolves the default chat model
    when ``model_id`` is None."""
    resolved = model_id or await _default_chat_model_id()
    if not resolved:
        return {"model_id": None, "supports_vision": None, "source": "unknown"}
    overrides = await load_vision_overrides()
    if resolved in overrides:
        return {
            "model_id": resolved,
            "supports_vision": overrides[resolved],
            "source": "override",
        }
    row = await _model_row(resolved)
    if not row or row.get("type") != "language":
        return {"model_id": resolved, "supports_vision": None, "source": "unknown"}
    verdict = vision_from_name(str(row.get("provider") or ""), str(row.get("name")))
    return {
        "model_id": resolved,
        "supports_vision": verdict,
        "source": "unknown" if verdict is None else "name",
    }


async def model_supports_vision(model_id: Optional[str]) -> Optional[bool]:
    """True / False, or None when unknown (the caller may try and see).

    ``model_id`` None means the default chat model.
    """
    return (await vision_support(model_id))["supports_vision"]
