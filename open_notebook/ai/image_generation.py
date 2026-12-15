"""Image-generation models: the `image_generation` model type (ADR-033).

Esperanto has no image models, so the three request shapes in use today are
spoken here directly over HTTP:

- ``openai``: the Images API (``POST /v1/images/generations``), for
  gpt-image and DALL-E models;
- ``openai_compatible``: the same API on a server the user runs or chooses
  (LocalAI, a ComfyUI / Stable Diffusion / FLUX bridge, a gateway), at the
  credential's base URL;
- ``google``: Gemini image models (``generateContent`` with an IMAGE
  response) and Imagen models (``predict``), with an AI Studio key.

A model of this type is an ordinary ``model`` record with
``type = "image_generation"`` and a credential, so it is set up, tested and
picked as the default (``default_image_model``) like every other model.
Every call goes through the local-only check and is listed in the privacy
ledger, like the calls Esperanto makes.
"""

from __future__ import annotations

import base64
import os
import time
from dataclasses import dataclass
from typing import Any, Dict, Optional, Tuple

import httpx
from loguru import logger

from open_notebook.exceptions import (
    ConfigurationError,
    ExternalServiceError,
    NetworkError,
    RateLimitError,
)

IMAGE_MODEL_TYPE = "image_generation"
IMAGE_PROVIDERS = ("openai", "openai_compatible", "google")
IMAGE_SIZES = ("1024x1024", "1536x1024", "1024x1536")
IMAGE_QUALITIES = ("auto", "low", "medium", "high")
#: Generating one image can take a while on a local GPU.
IMAGE_TIMEOUT_SECONDS = float(os.environ.get("OPEN_NOTEBOOK_IMAGE_TIMEOUT", "300"))
MAX_IMAGE_BYTES = 20 * 1024 * 1024
MAX_PROMPT_CHARS = 3800

_OPENAI_URL = "https://api.openai.com/v1"
_GOOGLE_URL = "https://generativelanguage.googleapis.com/v1beta"
_ASPECT = {"1024x1024": "1:1", "1536x1024": "3:2", "1024x1536": "2:3"}
_IMAGEN_ASPECT = {"1024x1024": "1:1", "1536x1024": "4:3", "1024x1536": "3:4"}


@dataclass
class GeneratedImage:
    data: bytes
    media_type: str

    @property
    def extension(self) -> str:
        return {"image/jpeg": "jpg", "image/webp": "webp"}.get(self.media_type, "png")


def sniff_image_type(data: bytes) -> Optional[str]:
    """The media type of PNG, JPEG or WebP bytes; None for anything else."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


@dataclass
class ImageModel:
    """A configured image model: where to send the request and how."""

    provider: str
    model_name: str
    api_key: str = ""
    base_url: str = ""
    model_id: Optional[str] = None

    def endpoint(self) -> str:
        if self.provider == "google":
            return (self.base_url or _GOOGLE_URL).rstrip("/")
        if self.provider == "openai":
            return (self.base_url or _OPENAI_URL).rstrip("/")
        return self.base_url.rstrip("/")

    async def generate(
        self,
        prompt: str,
        *,
        size: str = "1024x1024",
        quality: str = "auto",
        client: Optional[httpx.AsyncClient] = None,
    ) -> GeneratedImage:
        """Generate one image. Raises typed errors with a readable message."""
        from open_notebook.observability.destinations import destination_for_url
        from open_notebook.observability.local_only import enforce_destination
        from open_notebook.observability.recorder import PendingEvent, record_event

        prompt = (prompt or "").strip()[:MAX_PROMPT_CHARS]
        if not prompt:
            raise ConfigurationError("An image prompt is empty")
        size = size if size in IMAGE_SIZES else "1024x1024"
        quality = quality if quality in IMAGE_QUALITIES else "auto"
        url = self.endpoint()
        if not url:
            raise ConfigurationError(
                f"The image model '{self.model_name}' has no server address. "
                "Set a base URL on its credential."
            )
        destination = destination_for_url(url)
        await enforce_destination(
            destination,
            kind="image",
            provider=self.provider,
            model_name=self.model_name,
        )
        started = time.perf_counter()
        error: Optional[BaseException] = None
        image: Optional[GeneratedImage] = None
        try:
            if client is None:
                async with httpx.AsyncClient(
                    timeout=IMAGE_TIMEOUT_SECONDS, follow_redirects=False
                ) as owned:
                    image = await self._request(owned, url, prompt, size, quality)
            else:
                image = await self._request(client, url, prompt, size, quality)
            return image
        except BaseException as e:
            error = e
            raise
        finally:
            try:
                record_event(
                    PendingEvent(
                        kind="image",
                        provider=self.provider,
                        model=self.model_name,
                        feature="image_generation",
                        dest_host=destination.host,
                        dest_is_local=destination.is_local,
                        success=error is None,
                        error_class=type(error).__name__ if error else None,
                        latency_ms=(time.perf_counter() - started) * 1000.0,
                        input_payload=prompt,
                        bytes_sent=len(prompt.encode("utf-8")),
                    )
                )
            except Exception as e:  # pragma: no cover - recording never matters
                logger.debug(f"Could not record an image call: {e}")

    async def _request(
        self,
        client: httpx.AsyncClient,
        url: str,
        prompt: str,
        size: str,
        quality: str,
    ) -> GeneratedImage:
        if self.provider == "google":
            if self.model_name.lower().startswith("imagen"):
                return await self._imagen(client, url, prompt, size)
            return await self._gemini(client, url, prompt, size)
        return await self._openai(client, url, prompt, size, quality)

    async def _post(
        self,
        client: httpx.AsyncClient,
        url: str,
        body: Dict[str, Any],
        headers: Dict[str, str],
    ) -> Dict[str, Any]:
        try:
            response = await client.post(url, json=body, headers=headers)
        except httpx.TimeoutException as e:
            raise NetworkError(
                f"The image model '{self.model_name}' did not answer in "
                f"{int(IMAGE_TIMEOUT_SECONDS)} seconds"
            ) from e
        except httpx.HTTPError as e:
            raise NetworkError(
                f"Could not reach the image model '{self.model_name}': {e}"
            ) from e
        if response.status_code == 429:
            raise RateLimitError(
                f"The image model '{self.model_name}' is rate limited; try again later"
            )
        if response.status_code in (401, 403):
            raise ConfigurationError(
                f"The image model '{self.model_name}' refused the API key "
                f"(HTTP {response.status_code}). Check its credential."
            )
        if response.status_code >= 400:
            detail = response.text[:300].replace("\n", " ")
            raise ExternalServiceError(
                f"The image model '{self.model_name}' returned HTTP "
                f"{response.status_code}: {detail}"
            )
        if len(response.content) > MAX_IMAGE_BYTES * 2:
            raise ExternalServiceError("The image model returned too much data")
        try:
            payload = response.json()
        except ValueError as e:
            raise ExternalServiceError(
                f"The image model '{self.model_name}' did not answer with JSON"
            ) from e
        if not isinstance(payload, dict):
            raise ExternalServiceError("The image model's answer has no image")
        return payload

    async def _openai(
        self,
        client: httpx.AsyncClient,
        url: str,
        prompt: str,
        size: str,
        quality: str,
    ) -> GeneratedImage:
        body: Dict[str, Any] = {"model": self.model_name, "prompt": prompt, "n": 1}
        name = self.model_name.lower()
        if name.startswith("dall-e"):
            body["response_format"] = "b64_json"
            body["size"] = "1024x1024" if name == "dall-e-2" else _dalle_size(size)
            if name == "dall-e-3":
                body["quality"] = "hd" if quality == "high" else "standard"
        else:
            body["size"] = size
            if self.provider == "openai" or quality != "auto":
                body["quality"] = quality
        headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
        payload = await self._post(client, f"{url}/images/generations", body, headers)
        items = payload.get("data") or []
        first = items[0] if isinstance(items, list) and items else {}
        encoded = first.get("b64_json") if isinstance(first, dict) else None
        if not encoded:
            raise ExternalServiceError(
                f"The image model '{self.model_name}' answered without image data. "
                "Servers that only return a link are not supported: enable "
                "base64 output (response_format b64_json) on the server."
            )
        return _decode(encoded)

    async def _gemini(
        self, client: httpx.AsyncClient, url: str, prompt: str, size: str
    ) -> GeneratedImage:
        body = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {
                "responseModalities": ["IMAGE"],
                "imageConfig": {"aspectRatio": _ASPECT[size]},
            },
        }
        payload = await self._post(
            client,
            f"{url}/models/{self.model_name}:generateContent",
            body,
            {"x-goog-api-key": self.api_key},
        )
        for candidate in payload.get("candidates") or []:
            content = candidate.get("content") if isinstance(candidate, dict) else None
            for part in (content or {}).get("parts") or []:
                inline = part.get("inlineData") or part.get("inline_data")
                if isinstance(inline, dict) and inline.get("data"):
                    return _decode(str(inline["data"]))
        raise ExternalServiceError(
            f"The image model '{self.model_name}' answered without an image "
            "(the request may have been blocked by the provider's safety filter)"
        )

    async def _imagen(
        self, client: httpx.AsyncClient, url: str, prompt: str, size: str
    ) -> GeneratedImage:
        body = {
            "instances": [{"prompt": prompt}],
            "parameters": {"sampleCount": 1, "aspectRatio": _IMAGEN_ASPECT[size]},
        }
        payload = await self._post(
            client,
            f"{url}/models/{self.model_name}:predict",
            body,
            {"x-goog-api-key": self.api_key},
        )
        for prediction in payload.get("predictions") or []:
            if isinstance(prediction, dict) and prediction.get("bytesBase64Encoded"):
                return _decode(str(prediction["bytesBase64Encoded"]))
        raise ExternalServiceError(
            f"The image model '{self.model_name}' answered without an image "
            "(the request may have been blocked by the provider's safety filter)"
        )


def _dalle_size(size: str) -> str:
    return {"1536x1024": "1792x1024", "1024x1536": "1024x1792"}.get(size, size)


def _decode(encoded: str) -> GeneratedImage:
    try:
        data = base64.b64decode(encoded, validate=False)
    except (ValueError, TypeError) as e:
        raise ExternalServiceError("The image model returned unreadable data") from e
    if len(data) > MAX_IMAGE_BYTES:
        raise ExternalServiceError("The generated image is too large")
    media_type = sniff_image_type(data)
    if media_type is None:
        raise ExternalServiceError(
            "The image model returned something that is not a PNG, JPEG or WebP image"
        )
    return GeneratedImage(data=data, media_type=media_type)


def _env_config(provider: str) -> Tuple[str, str]:
    """API key and base URL from environment variables (the fallback)."""
    if provider == "google":
        key = os.environ.get("GOOGLE_API_KEY") or os.environ.get("GEMINI_API_KEY", "")
        return key, os.environ.get("GEMINI_API_BASE_URL", "")
    if provider == "openai":
        return os.environ.get("OPENAI_API_KEY", ""), ""
    base = os.environ.get("OPENAI_COMPATIBLE_BASE_URL_IMAGE") or os.environ.get(
        "OPENAI_COMPATIBLE_BASE_URL", ""
    )
    key = os.environ.get("OPENAI_COMPATIBLE_API_KEY_IMAGE") or os.environ.get(
        "OPENAI_COMPATIBLE_API_KEY", ""
    )
    return key, base


async def load_image_model(model_id: str) -> ImageModel:
    """Build the image model for a `model` record of type image_generation."""
    from open_notebook.ai.key_provider import provision_provider_keys
    from open_notebook.ai.models import Model, _revalidate_config_urls

    try:
        model = await Model.get(model_id)
    except Exception as e:
        raise ConfigurationError(f"Image model {model_id} not found") from e
    if model.type != IMAGE_MODEL_TYPE:
        raise ConfigurationError(f"Model '{model.name}' is not an image model")
    provider = model.provider.replace("-", "_")
    if provider not in IMAGE_PROVIDERS:
        raise ConfigurationError(
            f"Image generation is not available for the provider '{model.provider}'. "
            f"Use one of: {', '.join(IMAGE_PROVIDERS)}."
        )
    api_key, base_url = "", ""
    credential = await model.get_credential_obj() if model.credential else None
    if credential is not None:
        config = credential.to_esperanto_config()
        await _revalidate_config_urls(config, provider)
        api_key = str(config.get("api_key") or "")
        base_url = str(config.get("base_url") or "")
    else:
        await provision_provider_keys(provider)
        api_key, base_url = _env_config(provider)
        if base_url:
            await _revalidate_config_urls({"base_url": base_url}, provider)
    if provider != "openai_compatible" and not api_key:
        raise ConfigurationError(
            f"The image model '{model.name}' has no API key. Add a {provider} "
            "credential under Settings → Models."
        )
    return ImageModel(
        provider=provider,
        model_name=model.name,
        api_key=api_key,
        base_url=base_url,
        model_id=str(model.id),
    )


NO_IMAGE_MODEL_MESSAGE = (
    "No image model is set. Add an image-generation model (OpenAI, Google or an "
    "OpenAI-compatible image server) under Settings → Models and choose it as the "
    "default image model."
)


async def get_image_model(model_id: Optional[str] = None) -> Optional[ImageModel]:
    """The given image model, else the default one; None when none is set."""
    if not model_id:
        from open_notebook.ai.models import DefaultModels

        defaults = await DefaultModels.get_instance()
        model_id = getattr(defaults, "default_image_model", None)
    if not model_id:
        return None
    return await load_image_model(model_id)


async def require_image_model(model_id: Optional[str] = None) -> ImageModel:
    model = await get_image_model(model_id)
    if model is None:
        raise ConfigurationError(NO_IMAGE_MODEL_MESSAGE)
    return model
