"""Model discovery with an explicit credential config, and registering the
models the user picked."""

from typing import Dict, List

import httpx
from loguru import logger

from open_notebook.ai.connection_tester import normalize_anthropic_compatible_base_url
from open_notebook.ai.model_discovery import (
    ANTHROPIC_FALLBACK_MODELS,
    audio_seed,
    classify_model_type,
    fetch_anthropic_model_ids,
)
from open_notebook.ai.provider_registry import PROVIDERS
from open_notebook.domain.credential import Credential
from open_notebook.observability.local_only import LOCAL_ONLY_REQUEST_HOOKS
from open_notebook.utils.ssl_config import httpx_verify_setting
from open_notebook.utils.url_validation import prepare_pinned_http_target


async def discover_with_config(provider: str, config: dict) -> List[dict]:
    """
    Discover models using explicit config instead of env vars.

    Returns model names only — no type classification.
    The user chooses the model type when registering.
    """
    api_key = config.get("api_key")
    base_url = config.get("base_url")

    def models_endpoint(url: str) -> str:
        trimmed = url.rstrip("/")
        if trimmed.endswith("/models"):
            return trimmed
        return f"{trimmed}/models"

    # Static model lists for providers without a listing API
    STATIC_MODELS: Dict[str, List[str]] = {
        "voyage": [
            "voyage-3",
            "voyage-3-lite",
            "voyage-code-3",
            "voyage-finance-2",
            "voyage-law-2",
            "voyage-multilingual-2",
            # rerankers
            "rerank-2.5",
            "rerank-2.5-lite",
            "rerank-2",
            "rerank-2-lite",
        ],
        "jina": [
            "jina-embeddings-v3",
            "jina-embeddings-v4",
            # rerankers
            "jina-reranker-v2-base-multilingual",
            "jina-reranker-m0",
            "jina-colbert-v2",
        ],
        "elevenlabs": [
            "eleven_multilingual_v2",
            "eleven_turbo_v2_5",
            "eleven_turbo_v2",
            "eleven_monolingual_v1",
            "scribe_v1",  # speech-to-text
        ],
        "deepgram": [
            # TTS (Aura) voices
            "aura-2-thalia-en",
            "aura-2-andromeda-en",
            "aura-2-helena-en",
            "aura-2-apollo-en",
            "aura-2-arcas-en",
            "aura-2-asteria-en",
            "aura-2-athena-en",
            "aura-2-hera-en",
            "aura-2-hermes-en",
            "aura-2-atlas-en",
            # STT (Nova / Whisper) transcription models
            "nova-3",
            "nova-2",
            "whisper-large",
            "whisper-medium",
            "whisper-small",
            "whisper-base",
            "whisper-tiny",
        ],
    }

    if provider in STATIC_MODELS:
        if not api_key and provider != "ollama":
            return []
        return [{"name": m, "provider": provider} for m in STATIC_MODELS[provider]]

    if provider == "anthropic":
        if not api_key:
            return []
        try:
            model_names = await fetch_anthropic_model_ids(api_key)
        except Exception as e:
            logger.warning(
                f"Failed to discover Anthropic models, using static fallback: {e}"
            )
            model_names = list(ANTHROPIC_FALLBACK_MODELS)
        return [{"name": m, "provider": "anthropic"} for m in model_names]

    # API-based discovery URLs (OpenAI-style /models endpoints), from the registry
    url_map = {
        name: spec.openai_compat_discovery_url
        for name, spec in PROVIDERS.items()
        if spec.openai_compat_discovery_url
    }

    if provider == "ollama":
        ollama_url = base_url or "http://localhost:11434"
        try:
            # Pin DNS at request time so httpx cannot re-resolve to a
            # metadata address after validation (DNS rebinding TOCTOU).
            target = await prepare_pinned_http_target(
                f"{ollama_url.rstrip('/')}/api/tags", "ollama"
            )
            headers = dict(target.headers)
            async with httpx.AsyncClient(
                verify=httpx_verify_setting(), event_hooks=LOCAL_ONLY_REQUEST_HOOKS
            ) as client:
                response = await client.get(
                    target.url,
                    headers=headers,
                    timeout=10.0,
                    extensions=target.extensions,
                )
                response.raise_for_status()
                data = response.json()
                return [
                    {
                        "name": m.get("name", ""),
                        "provider": "ollama",
                        "model_type": classify_model_type(m.get("name", ""), "ollama"),
                    }
                    for m in data.get("models", [])
                    if m.get("name")
                ]
        except Exception as e:
            logger.warning(f"Failed to discover Ollama models: {e}")
            return []

    if provider == "openai_compatible":
        if not base_url:
            return []
        try:
            # Pin DNS at request time so httpx cannot re-resolve to a
            # metadata address after validation (DNS rebinding TOCTOU).
            target = await prepare_pinned_http_target(
                models_endpoint(base_url), "openai_compatible"
            )
            headers = dict(target.headers)
            if api_key:
                headers["Authorization"] = f"Bearer {api_key}"
            async with httpx.AsyncClient(
                verify=httpx_verify_setting(), event_hooks=LOCAL_ONLY_REQUEST_HOOKS
            ) as client:
                response = await client.get(
                    target.url,
                    headers=headers,
                    timeout=30.0,
                    extensions=target.extensions,
                )
                response.raise_for_status()
                data = response.json()
                return [
                    {"name": m.get("id", ""), "provider": "openai_compatible"}
                    for m in data.get("data", [])
                    if m.get("id")
                ]
        except Exception as e:
            logger.warning(f"Failed to discover openai_compatible models: {e}")
            return []

    if provider == "anthropic_compatible":
        if not base_url or not api_key:
            return []
        try:
            normalized_base_url = normalize_anthropic_compatible_base_url(base_url)
            models_url = f"{normalized_base_url}/models"
            # Pin DNS at request time (DNS-rebinding TOCTOU), mirroring the
            # openai_compatible discovery path above.
            target = await prepare_pinned_http_target(
                models_url, "anthropic_compatible"
            )
            headers = dict(target.headers)
            headers["x-api-key"] = api_key
            headers["anthropic-version"] = "2023-06-01"
            async with httpx.AsyncClient(
                verify=httpx_verify_setting(), event_hooks=LOCAL_ONLY_REQUEST_HOOKS
            ) as client:
                response = await client.get(
                    target.url,
                    headers=headers,
                    timeout=30.0,
                    extensions=target.extensions,
                )
                response.raise_for_status()
                data = response.json()
                return [
                    {"name": m.get("id", ""), "provider": "anthropic_compatible"}
                    for m in data.get("data", [])
                    if m.get("id")
                ]
        except Exception as e:
            logger.warning(f"Failed to discover anthropic_compatible models: {e}")
            return []

    if provider == "omlx":
        omlx_url = base_url or "http://localhost:11435/v1"
        try:
            target = await prepare_pinned_http_target(models_endpoint(omlx_url), "omlx")
            headers = dict(target.headers)
            if api_key:
                headers["Authorization"] = f"Bearer {api_key}"
            async with httpx.AsyncClient(
                verify=httpx_verify_setting(), event_hooks=LOCAL_ONLY_REQUEST_HOOKS
            ) as client:
                response = await client.get(
                    target.url,
                    headers=headers,
                    timeout=30.0,
                    extensions=target.extensions,
                )
                response.raise_for_status()
                data = response.json()
                return [
                    {"name": m.get("id", ""), "provider": "omlx"}
                    for m in data.get("data", [])
                    if m.get("id")
                ]
        except Exception as e:
            logger.warning(f"Failed to discover omlx models: {e}")
            return []

    if provider == "azure":
        endpoint = config.get("endpoint")
        api_version = config.get("api_version", PROVIDERS["azure"].default_api_version)
        if not endpoint or not api_key:
            return []
        try:
            # Pin DNS at request time so httpx cannot re-resolve to a
            # metadata address after validation (DNS rebinding TOCTOU).
            url = f"{endpoint.rstrip('/')}/openai/models?api-version={api_version}"
            target = await prepare_pinned_http_target(url, "azure")
            headers = dict(target.headers)
            headers["api-key"] = api_key
            async with httpx.AsyncClient(
                verify=httpx_verify_setting(), event_hooks=LOCAL_ONLY_REQUEST_HOOKS
            ) as client:
                response = await client.get(
                    target.url,
                    headers=headers,
                    timeout=30.0,
                    extensions=target.extensions,
                )
                response.raise_for_status()
                data = response.json()
                return [
                    {"name": m.get("id", ""), "provider": "azure"}
                    for m in data.get("data", [])
                    if m.get("id")
                ]
        except Exception as e:
            logger.warning(f"Failed to discover Azure models: {e}")
            return []

    if provider == "vertex":
        # Vertex AI requires service-account OAuth2 for model listing.
        # Return a curated static list of well-known Vertex models instead.
        VERTEX_MODELS = [
            "gemini-3.5-flash",
            "gemini-2.5-flash",
            "gemini-2.5-flash-lite",
            "text-embedding-005",
        ]
        return [{"name": m, "provider": "vertex"} for m in VERTEX_MODELS]

    if provider == "google":
        try:
            headers = {"X-Goog-Api-Key": api_key} if api_key else {}
            async with httpx.AsyncClient(
                verify=httpx_verify_setting(), event_hooks=LOCAL_ONLY_REQUEST_HOOKS
            ) as client:
                response = await client.get(
                    "https://generativelanguage.googleapis.com/v1/models",
                    headers=headers,
                    timeout=30.0,
                )
                response.raise_for_status()
                data = response.json()
                return [
                    {
                        "name": model.get("name", "").replace("models/", ""),
                        "provider": "google",
                        "description": model.get("displayName"),
                    }
                    for model in data.get("models", [])
                    if model.get("name")
                ]
        except Exception as e:
            logger.warning(f"Failed to discover Google models: {e}")
            return []

    if provider == "cohere":
        # Cohere is not OpenAI-compatible; use esperanto's bespoke discovery.
        if not api_key:
            return []
        try:
            import asyncio

            from esperanto import AIFactory

            models = await asyncio.to_thread(
                AIFactory.get_provider_models, "cohere", api_key=api_key
            )
            return [
                {"name": m.id, "provider": "cohere"}
                for m in models
                if m.type in ("language", "embedding", "reranker")
            ]
        except Exception as e:
            logger.warning(f"Failed to discover Cohere models: {e}")
            return []

    # Standard OpenAI-style API discovery
    discovery_url = url_map.get(provider)
    user_supplied_url = False
    # A credential's base URL override is also where its models are listed:
    # OpenAI (gateways) and providers that declare a *_BASE_URL override, e.g.
    # SiliconFlow's mainland-China api.siliconflow.cn. Other providers keep
    # their registry URL, which may carry provider-specific query params.
    spec = PROVIDERS.get(provider)
    honors_base_url = provider == "openai" or bool(spec and spec.base_url_env)
    if base_url and base_url.strip() and discovery_url and honors_base_url:
        discovery_url = models_endpoint(base_url.strip())
        user_supplied_url = True
    if not discovery_url or not api_key:
        return []

    try:
        headers = {"Authorization": f"Bearer {api_key}"}
        if user_supplied_url:
            # Pin DNS at request time so httpx cannot re-resolve a
            # user-supplied host to a metadata address after validation
            # (DNS rebinding TOCTOU) — mirrors the openai_compatible path.
            target = await prepare_pinned_http_target(discovery_url, provider)
            request_url = target.url
            headers.update(target.headers)
            extensions = target.extensions
        else:
            request_url = discovery_url
            extensions = {}
        async with httpx.AsyncClient(
            verify=httpx_verify_setting(), event_hooks=LOCAL_ONLY_REQUEST_HOOKS
        ) as client:
            response = await client.get(
                request_url,
                headers=headers,
                timeout=30.0,
                extensions=extensions,
            )
            response.raise_for_status()
            data = response.json()

            discovered = [
                {
                    "name": m.get("id", ""),
                    "provider": provider,
                    "description": m.get("name"),
                }
                for m in data.get("data", [])
                if m.get("id")
            ]
            # Some /models listings (OpenRouter, MiniMax) don't surface their
            # TTS/STT catalog, so seed the audio model ids esperanto supports
            # (only on top of a successful listing).
            if discovered:
                seen = {m["name"] for m in discovered}
                for name, _model_type in audio_seed(provider):
                    if name not in seen:
                        discovered.append({"name": name, "provider": provider})
                        seen.add(name)
            return discovered
    except Exception as e:
        logger.warning(f"Failed to discover {provider} models: {e}")
        return []


async def register_models(credential_id: str, models_data: list) -> dict:
    """
    Register discovered models and link them to a credential.

    Args:
        credential_id: The credential ID to link models to
        models_data: List of dicts with name, provider, model_type

    Returns:
        dict with created and existing counts
    """
    cred = await Credential.get(credential_id)

    from open_notebook.ai.models import Model
    from open_notebook.database.repository import repo_query

    # Batch fetch existing models for this provider
    existing_models = await repo_query(
        "SELECT string::lowercase(name) as name, string::lowercase(type) as type FROM model "
        "WHERE string::lowercase(provider) = $provider",
        {"provider": cred.provider.lower()},
    )
    existing_keys = {(m["name"], m["type"]) for m in existing_models}

    created = 0
    existing = 0

    for model_data in models_data:
        key = (model_data.name.lower(), model_data.model_type.lower())
        if key in existing_keys:
            existing += 1
            continue

        new_model = Model(
            name=model_data.name,
            provider=model_data.provider or cred.provider,
            type=model_data.model_type,
            credential=cred.id,
        )
        await new_model.save()
        created += 1

    return {"created": created, "existing": existing}
