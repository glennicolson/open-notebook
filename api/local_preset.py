"""
Local preset: a working, fully local setup without clicking through the UI.

With `OPEN_NOTEBOOK_LOCAL_PRESET=ollama` the API, after its migrations,

1. creates an Ollama provider configuration pointing at `OLLAMA_API_BASE`
   (unless one exists),
2. registers the chat and embedding models that Ollama actually has, and
3. fills the two required default slots (chat, embedding) if they are empty.

It only ever adds: existing configurations, models and defaults are left
alone, so it is safe to run on every start. Once both defaults are set it
does nothing at all. `scripts/install.sh --local` sets the variable.

Models are pulled into Ollama by something else (the installer, or
`ollama pull`), usually while the API is already up, so the preset keeps
trying in the background for a while instead of failing on the first start.
"""

import asyncio
import os
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from loguru import logger

from api.credentials_service import (
    discover_with_config,
    get_default_modalities,
    require_encryption_key,
)
from open_notebook.ai.models import DefaultModels, Model
from open_notebook.database.repository import repo_query
from open_notebook.domain.credential import Credential
from open_notebook.exceptions import ConfigurationError
from open_notebook.utils.url_validation import validate_url

PRESET_ENV = "OPEN_NOTEBOOK_LOCAL_PRESET"
CHAT_MODEL_ENV = "OPEN_NOTEBOOK_LOCAL_CHAT_MODEL"
EMBEDDING_MODEL_ENV = "OPEN_NOTEBOOK_LOCAL_EMBEDDING_MODEL"

SUPPORTED_PRESETS = ("ollama",)
DEFAULT_OLLAMA_URL = "http://localhost:11434"
PRESET_CREDENTIAL_NAME = "Local Ollama"

# Keep trying for 20 minutes: a first `ollama pull` of a few GB takes a while.
RETRY_SECONDS = 20.0
RETRY_ATTEMPTS = 60

# (default slot, model type, env var naming the preferred model)
_SLOTS = (
    ("default_chat_model", "language", CHAT_MODEL_ENV),
    ("default_embedding_model", "embedding", EMBEDDING_MODEL_ENV),
)


@dataclass
class PresetResult:
    """What one pass of the preset did."""

    complete: bool
    credential_created: bool = False
    models_registered: List[str] = field(default_factory=list)
    defaults_assigned: Dict[str, str] = field(default_factory=dict)
    missing: List[str] = field(default_factory=list)


def get_local_preset() -> Optional[str]:
    """The configured preset, or None when unset or not one we know."""
    value = os.environ.get(PRESET_ENV, "").strip().lower()
    if not value:
        return None
    if value not in SUPPORTED_PRESETS:
        logger.warning(
            f"{PRESET_ENV}={value!r} is not a known preset "
            f"(supported: {', '.join(SUPPORTED_PRESETS)}); ignoring it."
        )
        return None
    return value


def _matches(model_name: str, wanted: str) -> bool:
    """`llama3.2` selects `llama3.2:latest`; `qwen3:4b` selects only itself."""
    name, wanted = model_name.lower(), wanted.strip().lower()
    if not wanted:
        return False
    return name == wanted or (":" not in wanted and name.split(":", 1)[0] == wanted)


def _pick(models: List[dict], wanted: str) -> Optional[dict]:
    """The model named by the env var if Ollama has it, else the first one."""
    for model in models:
        if _matches(str(model.get("name", "")), wanted):
            return model
    return models[0] if models else None


async def _ensure_ollama_credential(base_url: str) -> tuple[Credential, bool]:
    existing = await Credential.get_by_provider("ollama")
    if existing:
        return existing[0], False

    try:
        require_encryption_key()
        await validate_url(base_url, "ollama")
    except ValueError as e:
        raise ConfigurationError(str(e)) from e

    credential = Credential(
        name=PRESET_CREDENTIAL_NAME,
        provider="ollama",
        modalities=get_default_modalities("ollama"),
        base_url=base_url,
    )
    # Raises ConfigurationError while the encryption key is the public example.
    await credential.save()
    logger.info(f"Local preset: added the Ollama configuration ({base_url})")
    return credential, True


async def apply_ollama_preset() -> PresetResult:
    """One idempotent pass. `complete` is True once chat and embedding are set."""
    defaults = await DefaultModels.get_instance()
    if all(getattr(defaults, slot, None) for slot, _, _ in _SLOTS):
        return PresetResult(complete=True)

    base_url = (os.environ.get("OLLAMA_API_BASE") or DEFAULT_OLLAMA_URL).strip()
    credential, created = await _ensure_ollama_credential(base_url)
    result = PresetResult(complete=False, credential_created=created)

    # What Ollama has right now; empty when it is unreachable or has no models.
    discovered = await discover_with_config(
        "ollama", {"base_url": credential.base_url or base_url}
    )
    wanted_types = {model_type for _, model_type, _ in _SLOTS}
    rows = await repo_query(
        "SELECT * FROM model WHERE string::lowercase(provider) = 'ollama'", {}
    )
    known = {(str(r.get("name", "")).lower(), r.get("type")) for r in rows}

    for item in discovered:
        name, model_type = item["name"], item["model_type"]
        if model_type not in wanted_types or (name.lower(), model_type) in known:
            continue
        model = Model(
            name=name, provider="ollama", type=model_type, credential=credential.id
        )
        await model.save()
        known.add((name.lower(), model_type))
        rows.append({"id": model.id, "name": name, "type": model_type})
        result.models_registered.append(name)

    for slot, model_type, env_var in _SLOTS:
        if getattr(defaults, slot, None):
            continue
        candidates = [r for r in rows if r.get("type") == model_type]
        chosen = _pick(candidates, os.environ.get(env_var, ""))
        if chosen is None:
            result.missing.append(slot)
            continue
        setattr(defaults, slot, str(chosen["id"]))
        result.defaults_assigned[slot] = str(chosen["name"])

    if result.defaults_assigned:
        await defaults.update()
    result.complete = not result.missing
    return result


async def run_local_preset(
    attempts: int = RETRY_ATTEMPTS, delay: float = RETRY_SECONDS
) -> Optional[PresetResult]:
    """Apply the configured preset, waiting for Ollama and its models.

    Never raises: the preset is a convenience and must not take the API down.
    """
    if get_local_preset() is None:
        return None

    result: Optional[PresetResult] = None
    for attempt in range(1, attempts + 1):
        try:
            result = await apply_ollama_preset()
        except ConfigurationError as e:
            # Not something waiting fixes (no or example encryption key).
            logger.warning(f"Local preset not applied: {e}")
            return None
        except Exception as e:
            logger.warning(f"Local preset attempt {attempt} failed: {e}")
            result = None

        if result is not None:
            if result.models_registered:
                logger.info(
                    "Local preset: registered Ollama models "
                    f"{', '.join(result.models_registered)}"
                )
            for slot, name in result.defaults_assigned.items():
                logger.info(f"Local preset: {slot} set to {name}")
            if result.complete:
                logger.success("Local preset: chat and embedding models are set.")
                return result
            if attempt == 1:
                logger.info(
                    "Local preset: waiting for Ollama to have a chat model and "
                    "an embedding model (still missing: "
                    f"{', '.join(result.missing)}). Pull them with `ollama pull`."
                )

        if attempt < attempts:
            await asyncio.sleep(delay)

    logger.warning(
        "Local preset: gave up waiting for Ollama models. Pull a chat and an "
        "embedding model, then restart Open Notebook or add them under "
        "Settings → Models."
    )
    return result


def start_local_preset() -> Optional["asyncio.Task[Optional[PresetResult]]"]:
    """Start the preset in the background; None when no preset is configured."""
    if get_local_preset() is None:
        return None
    logger.info(f"Local preset '{get_local_preset()}' enabled.")
    return asyncio.create_task(run_local_preset(), name="local-preset")
