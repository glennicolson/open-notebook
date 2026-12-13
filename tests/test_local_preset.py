"""OPEN_NOTEBOOK_LOCAL_PRESET=ollama: first-run bootstrap of a local setup.

Runs against an embedded SurrealDB with every migration applied, through the
real Credential / Model / DefaultModels code; only the call to Ollama is faked.
"""

from contextlib import asynccontextmanager
from typing import Any, AsyncIterator, List

import pytest
import pytest_asyncio
from surrealdb import AsyncSurreal

from api import local_preset
from open_notebook.ai.models import DefaultModels
from open_notebook.database import repository
from open_notebook.database.async_migrate import AsyncMigrationManager
from open_notebook.database.repository import parse_record_ids
from open_notebook.domain.credential import Credential
from open_notebook.exceptions import ConfigurationError
from open_notebook.utils import encryption as enc
from open_notebook.utils.encryption import DEFAULT_ENCRYPTION_KEY

OLLAMA_URL = "http://ollama:11434"
PULLED = [
    {"name": "llama3.2:latest", "provider": "ollama", "model_type": "language"},
    {"name": "qwen3:4b", "provider": "ollama", "model_type": "language"},
    {
        "name": "nomic-embed-text:latest",
        "provider": "ollama",
        "model_type": "embedding",
    },
]


def _use_key(monkeypatch: pytest.MonkeyPatch, key: str) -> None:
    monkeypatch.delenv("OPEN_NOTEBOOK_ENCRYPTION_KEY_FILE", raising=False)
    monkeypatch.setenv("OPEN_NOTEBOOK_ENCRYPTION_KEY", key)
    monkeypatch.setattr(enc, "_ENCRYPTION_KEY", None)
    monkeypatch.setattr(enc, "_FERNET", None)
    monkeypatch.setattr(enc, "_FERNET_LEGACY", None)


@pytest_asyncio.fixture
async def db(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[Any]:
    """An embedded, fully migrated database behind every repo_* function."""
    conn: Any
    async with AsyncSurreal("mem://") as conn:
        await conn.use("local_preset", "test")
        for migration in AsyncMigrationManager().up_migrations:
            await conn.query(migration.sql)

        @asynccontextmanager
        async def embedded_connection() -> AsyncIterator[Any]:
            yield conn

        monkeypatch.setattr(repository, "db_connection", embedded_connection)
        monkeypatch.setenv("OLLAMA_API_BASE", OLLAMA_URL)
        monkeypatch.setenv(local_preset.PRESET_ENV, "ollama")
        monkeypatch.delenv(local_preset.CHAT_MODEL_ENV, raising=False)
        monkeypatch.delenv(local_preset.EMBEDDING_MODEL_ENV, raising=False)
        _use_key(monkeypatch, "a-private-key-nobody-else-has")

        async def reachable(url: str, provider: str) -> None:
            return None

        monkeypatch.setattr(local_preset, "validate_url", reachable)
        yield conn


@pytest.fixture
def ollama(monkeypatch: pytest.MonkeyPatch) -> List[dict]:
    """What Ollama reports; tests change the list to pull or remove models."""
    available: List[dict] = [dict(m) for m in PULLED]
    asked: List[dict] = []

    async def fake_discover(provider: str, config: dict) -> List[dict]:
        assert provider == "ollama"
        asked.append(config)
        return [dict(m) for m in available]

    monkeypatch.setattr(local_preset, "discover_with_config", fake_discover)
    available_and_calls: Any = available
    available_and_calls_calls = asked
    fake_discover.calls = available_and_calls_calls  # type: ignore[attr-defined]
    return available_and_calls


async def _rows(db: Any, table: str) -> List[dict]:
    return parse_record_ids(await db.query(f"SELECT * FROM {table}"))


async def _default_names(db: Any) -> dict:
    defaults = await DefaultModels.get_instance()
    models = {row["id"]: row["name"] for row in await _rows(db, "model")}
    return {
        "chat": models.get(defaults.default_chat_model),  # type: ignore[attr-defined]
        "embedding": models.get(defaults.default_embedding_model),  # type: ignore[attr-defined]
    }


class TestPresetSelection:
    @pytest.mark.parametrize(
        "value,expected",
        [("ollama", "ollama"), (" Ollama ", "ollama"), ("", None), ("lmstudio", None)],
    )
    def test_only_known_presets_are_enabled(
        self, monkeypatch: pytest.MonkeyPatch, value: str, expected: Any
    ) -> None:
        monkeypatch.setenv(local_preset.PRESET_ENV, value)
        assert local_preset.get_local_preset() == expected

    def test_unset_means_disabled(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv(local_preset.PRESET_ENV, raising=False)
        assert local_preset.get_local_preset() is None
        assert local_preset.start_local_preset() is None

    @pytest.mark.parametrize(
        "name,wanted,expected",
        [
            ("llama3.2:latest", "llama3.2", True),
            ("llama3.2:latest", "LLAMA3.2", True),
            ("llama3.2:latest", "llama3.2:latest", True),
            ("qwen3:4b", "qwen3", True),
            ("qwen3:4b", "qwen3:8b", False),
            ("llama3.2:latest", "llama3", False),
            ("llama3.2:latest", "", False),
        ],
    )
    def test_model_name_matching(self, name: str, wanted: str, expected: bool) -> None:
        assert local_preset._matches(name, wanted) is expected


class TestApplyOllamaPreset:
    @pytest.mark.asyncio
    async def test_first_run_sets_up_everything(
        self, db: Any, ollama: List[dict]
    ) -> None:
        result = await local_preset.apply_ollama_preset()

        assert result.complete is True
        assert result.credential_created is True
        assert sorted(result.models_registered) == [
            "llama3.2:latest",
            "nomic-embed-text:latest",
            "qwen3:4b",
        ]

        credentials = await _rows(db, "credential")
        assert len(credentials) == 1
        assert credentials[0]["provider"] == "ollama"
        assert credentials[0]["base_url"] == OLLAMA_URL
        assert credentials[0]["name"] == local_preset.PRESET_CREDENTIAL_NAME

        models = await _rows(db, "model")
        assert {(m["name"], m["type"]) for m in models} == {
            ("llama3.2:latest", "language"),
            ("qwen3:4b", "language"),
            ("nomic-embed-text:latest", "embedding"),
        }
        assert {m["credential"] for m in models} == {credentials[0]["id"]}

        assert await _default_names(db) == {
            "chat": "llama3.2:latest",
            "embedding": "nomic-embed-text:latest",
        }

    @pytest.mark.asyncio
    async def test_preferred_models_from_the_environment(
        self, db: Any, ollama: List[dict], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv(local_preset.CHAT_MODEL_ENV, "qwen3:4b")
        monkeypatch.setenv(local_preset.EMBEDDING_MODEL_ENV, "nomic-embed-text")

        result = await local_preset.apply_ollama_preset()

        assert result.defaults_assigned == {
            "default_chat_model": "qwen3:4b",
            "default_embedding_model": "nomic-embed-text:latest",
        }
        assert (await _default_names(db))["chat"] == "qwen3:4b"

    @pytest.mark.asyncio
    async def test_second_run_changes_nothing(
        self, db: Any, ollama: List[dict]
    ) -> None:
        await local_preset.apply_ollama_preset()
        before = (
            await _rows(db, "credential"),
            await _rows(db, "model"),
            await _default_names(db),
        )
        calls_before = len(local_preset.discover_with_config.calls)  # type: ignore[attr-defined]

        result = await local_preset.apply_ollama_preset()

        assert result.complete is True
        assert result.credential_created is False
        assert result.models_registered == []
        assert result.defaults_assigned == {}
        after = (
            await _rows(db, "credential"),
            await _rows(db, "model"),
            await _default_names(db),
        )
        assert after == before
        # Fully set up: Ollama is not even contacted.
        assert len(local_preset.discover_with_config.calls) == calls_before  # type: ignore[attr-defined]

    @pytest.mark.asyncio
    async def test_models_pulled_later_are_picked_up(
        self, db: Any, ollama: List[dict]
    ) -> None:
        ollama.clear()

        first = await local_preset.apply_ollama_preset()

        assert first.complete is False
        assert first.credential_created is True
        assert first.missing == ["default_chat_model", "default_embedding_model"]
        assert await _rows(db, "model") == []

        # The chat model finishes downloading, the embedding model has not.
        ollama.append(PULLED[0])
        second = await local_preset.apply_ollama_preset()
        assert second.complete is False
        assert second.credential_created is False
        assert second.missing == ["default_embedding_model"]
        assert (await _default_names(db))["chat"] == "llama3.2:latest"

        ollama.append(PULLED[2])
        third = await local_preset.apply_ollama_preset()
        assert third.complete is True
        assert len(await _rows(db, "credential")) == 1
        assert await _default_names(db) == {
            "chat": "llama3.2:latest",
            "embedding": "nomic-embed-text:latest",
        }

    @pytest.mark.asyncio
    async def test_existing_setup_is_left_alone(
        self, db: Any, ollama: List[dict]
    ) -> None:
        mine = Credential(
            name="My Ollama",
            provider="ollama",
            modalities=["language", "embedding"],
            base_url="http://my-server:11434",
        )
        await mine.save()
        await db.query(
            "CREATE model:mychat SET name = 'my-chat', provider = 'openai', "
            "type = 'language'"
        )
        await db.query(
            "UPSERT open_notebook:default_models SET default_chat_model = 'model:mychat'"
        )

        result = await local_preset.apply_ollama_preset()

        assert result.credential_created is False
        credentials = await _rows(db, "credential")
        assert [c["name"] for c in credentials] == ["My Ollama"]
        # Discovery used the user's own server, and new models link to it.
        assert local_preset.discover_with_config.calls[-1] == {  # type: ignore[attr-defined]
            "base_url": "http://my-server:11434"
        }
        defaults = await _default_names(db)
        assert defaults["chat"] == "my-chat"
        assert defaults["embedding"] == "nomic-embed-text:latest"
        assert result.defaults_assigned == {
            "default_embedding_model": "nomic-embed-text:latest"
        }

    @pytest.mark.asyncio
    async def test_nothing_is_stored_under_the_example_encryption_key(
        self, db: Any, ollama: List[dict], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _use_key(monkeypatch, DEFAULT_ENCRYPTION_KEY)

        with pytest.raises(ConfigurationError):
            await local_preset.apply_ollama_preset()

        assert await _rows(db, "credential") == []
        assert await _rows(db, "model") == []

    @pytest.mark.asyncio
    async def test_an_unset_encryption_key_is_a_configuration_error(
        self, db: Any, ollama: List[dict], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("OPEN_NOTEBOOK_ENCRYPTION_KEY", raising=False)
        monkeypatch.setattr(enc, "_ENCRYPTION_KEY", None)

        with pytest.raises(ConfigurationError):
            await local_preset.apply_ollama_preset()

        assert await _rows(db, "credential") == []


class TestRunLocalPreset:
    @pytest.mark.asyncio
    async def test_disabled_without_the_variable(
        self, db: Any, ollama: List[dict], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv(local_preset.PRESET_ENV, raising=False)

        assert await local_preset.run_local_preset(attempts=1, delay=0) is None
        assert await _rows(db, "credential") == []

    @pytest.mark.asyncio
    async def test_waits_for_models_then_finishes(
        self, db: Any, ollama: List[dict], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        ollama.clear()
        passes = 0
        real_apply = local_preset.apply_ollama_preset

        async def apply_and_pull() -> local_preset.PresetResult:
            nonlocal passes
            passes += 1
            if passes == 3:
                ollama.extend(dict(m) for m in PULLED)
            return await real_apply()

        monkeypatch.setattr(local_preset, "apply_ollama_preset", apply_and_pull)

        result = await local_preset.run_local_preset(attempts=10, delay=0)

        assert result is not None and result.complete is True
        assert passes == 3
        assert (await _default_names(db))["chat"] == "llama3.2:latest"

    @pytest.mark.asyncio
    async def test_gives_up_quietly_when_models_never_arrive(
        self, db: Any, ollama: List[dict]
    ) -> None:
        ollama.clear()

        result = await local_preset.run_local_preset(attempts=3, delay=0)

        assert result is not None and result.complete is False
        assert len(local_preset.discover_with_config.calls) == 3  # type: ignore[attr-defined]

    @pytest.mark.asyncio
    async def test_example_key_stops_without_retrying_or_raising(
        self, db: Any, ollama: List[dict], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _use_key(monkeypatch, DEFAULT_ENCRYPTION_KEY)
        passes = 0
        real_apply = local_preset.apply_ollama_preset

        async def counted() -> local_preset.PresetResult:
            nonlocal passes
            passes += 1
            return await real_apply()

        monkeypatch.setattr(local_preset, "apply_ollama_preset", counted)

        assert await local_preset.run_local_preset(attempts=5, delay=0) is None
        assert passes == 1

    @pytest.mark.asyncio
    async def test_unexpected_errors_are_retried_not_raised(
        self, db: Any, ollama: List[dict], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        passes = 0
        real_apply = local_preset.apply_ollama_preset

        async def flaky() -> local_preset.PresetResult:
            nonlocal passes
            passes += 1
            if passes == 1:
                raise ConnectionError("database not ready")
            return await real_apply()

        monkeypatch.setattr(local_preset, "apply_ollama_preset", flaky)

        result = await local_preset.run_local_preset(attempts=3, delay=0)

        assert result is not None and result.complete is True
        assert passes == 2
