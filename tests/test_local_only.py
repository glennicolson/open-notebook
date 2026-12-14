"""Local-only mode: non-local destinations are refused at every choke point.

The central claims (ADR-020): with local-only on, a cloud provider is
refused and a loopback Ollama / OpenAI-compatible endpoint is allowed, for
every modality, whoever builds the model.
"""

import socket
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from esperanto import AIFactory

# Importing the model layer installs the Esperanto hook, as the API and the
# worker do.
import open_notebook.ai.models  # noqa: F401
from open_notebook.ai.models import ModelManager
from open_notebook.exceptions import ConfigurationError, DatabaseOperationError
from open_notebook.observability import destinations, esperanto_hook, local_only
from open_notebook.observability.extraction import apply_local_only_policy
from open_notebook.observability.local_only import LocalOnlyError


@pytest.fixture(autouse=True)
def _no_real_dns(monkeypatch):
    """Resolve known names deterministically; everything else is public."""
    table = {
        "ollama": "172.18.0.4",
        "host.docker.internal": "192.168.65.2",
        "firecrawl.lan": "10.0.0.7",
    }

    def getaddrinfo(host, *args, **kwargs):
        return [(socket.AF_INET, 0, 0, "", (table.get(host, "93.184.216.34"), 0))]

    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)
    destinations.clear_classification_cache()
    yield
    destinations.clear_classification_cache()


@pytest.fixture
def local_only_on(monkeypatch):
    monkeypatch.setenv(local_only.LOCAL_ONLY_ENV, "true")


@pytest.fixture
def stored_local_only_on(monkeypatch):
    """Local-only switched on in the settings record, not the environment."""

    async def _stored_on() -> bool:
        return True

    monkeypatch.setattr(local_only, "_load_stored_setting", _stored_on)


# --- the switch itself ---------------------------------------------------


def test_hook_is_installed_on_the_factory():
    assert esperanto_hook.is_installed()


@pytest.mark.parametrize("value", ["true", "1", "yes", "on", "TRUE", " On "])
def test_env_turns_local_only_on(monkeypatch, value):
    monkeypatch.setenv(local_only.LOCAL_ONLY_ENV, value)
    assert local_only.local_only_forced_by_env() is True
    assert local_only.local_only_cached() is True


@pytest.mark.parametrize("value", ["false", "0", "no", "off", ""])
def test_env_off_values_leave_the_setting_in_charge(monkeypatch, value):
    monkeypatch.setenv(local_only.LOCAL_ONLY_ENV, value)
    assert local_only.local_only_forced_by_env() is False


def test_unrecognised_env_value_fails_closed(monkeypatch):
    """A typo must not silently leave the switch off."""
    monkeypatch.setenv(local_only.LOCAL_ONLY_ENV, "treu")
    assert local_only.local_only_forced_by_env() is True


@pytest.mark.asyncio
async def test_stored_setting_is_read_and_cached(stored_local_only_on):
    assert local_only.local_only_cached() is False
    assert await local_only.refresh_local_only() is True
    assert local_only.local_only_cached() is True


@pytest.mark.asyncio
async def test_env_wins_over_stored_setting(local_only_on):
    # The stored setting (patched to "off" by conftest) is not even consulted.
    assert await local_only.refresh_local_only() is True


@pytest.mark.asyncio
async def test_unreadable_setting_fails_closed(monkeypatch):
    async def _broken() -> bool:
        raise RuntimeError("database is down")

    monkeypatch.setattr(local_only, "_load_stored_setting", _broken)
    with pytest.raises(DatabaseOperationError, match="local-only setting"):
        await local_only.refresh_local_only()


@pytest.mark.asyncio
async def test_model_is_not_built_when_setting_is_unreadable(monkeypatch):
    """The provisioning choke point stops before the factory is reached."""

    async def _broken() -> bool:
        raise RuntimeError("database is down")

    monkeypatch.setattr(local_only, "_load_stored_setting", _broken)
    model = SimpleNamespace(
        id="model:1", name="gpt-4o", provider="openai", type="language", credential=None
    )
    with (
        patch("open_notebook.ai.models.Model.get", new=AsyncMock(return_value=model)),
        patch("open_notebook.ai.key_provider.provision_provider_keys", new=AsyncMock()),
        patch.object(AIFactory, "create_language") as create,
    ):
        with pytest.raises(DatabaseOperationError):
            await ModelManager().get_model("model:1")
    create.assert_not_called()


# --- the factory guard: every modality, whoever builds the model ----------

CLOUD_MODELS = [
    ("create_language", "openai", "gpt-4o", {"api_key": "k"}, "api.openai.com"),
    ("create_language", "anthropic", "claude-x", {"api_key": "k"}, "api.anthropic.com"),
    (
        "create_language",
        "google",
        "gemini-x",
        {"api_key": "k"},
        "generativelanguage.googleapis.com",
    ),
    (
        "create_language",
        "openai-compatible",
        "m",
        {"api_key": "k", "base_url": "https://llm.example.com/v1"},
        "llm.example.com",
    ),
    (
        "create_embedding",
        "openai",
        "text-embedding-3-small",
        {"api_key": "k"},
        "api.openai.com",
    ),
    ("create_text_to_speech", "openai", "tts-1", {"api_key": "k"}, "api.openai.com"),
    (
        "create_speech_to_text",
        "openai",
        "whisper-1",
        {"api_key": "k"},
        "api.openai.com",
    ),
]

LOCAL_MODELS = [
    ("create_language", "ollama", "llama3", {"base_url": "http://127.0.0.1:11434"}),
    ("create_language", "ollama", "llama3", {"base_url": "http://localhost:11434"}),
    ("create_language", "ollama", "llama3", {"base_url": "http://ollama:11434"}),
    (
        "create_language",
        "openai-compatible",
        "local-model",
        {"api_key": "k", "base_url": "http://localhost:1234/v1"},
    ),
    (
        "create_language",
        "openai-compatible",
        "local-model",
        {"api_key": "k", "base_url": "http://host.docker.internal:1234/v1"},
    ),
    (
        "create_language",
        "openai-compatible",
        "local-model",
        {"api_key": "k", "base_url": "http://192.168.1.20:8000/v1"},
    ),
    ("create_embedding", "ollama", "nomic-embed-text", {}),
    (
        "create_speech_to_text",
        "openai-compatible",
        "whisper",
        {"api_key": "k", "base_url": "http://127.0.0.1:9000/v1"},
    ),
    (
        "create_text_to_speech",
        "openai-compatible",
        "kokoro",
        {"api_key": "k", "base_url": "http://127.0.0.1:8880/v1"},
    ),
]


@pytest.mark.parametrize("method,provider,model,config,host", CLOUD_MODELS)
def test_cloud_provider_is_refused(
    local_only_on, method, provider, model, config, host
):
    with pytest.raises(LocalOnlyError) as error:
        getattr(AIFactory, method)(provider, model, config)
    message = str(error.value)
    assert host in message
    assert provider in message
    # A ConfigurationError: HTTP 422 from the API, permanent failure for jobs.
    assert isinstance(error.value, ConfigurationError)


@pytest.mark.parametrize("method,provider,model,config", LOCAL_MODELS)
def test_local_endpoint_is_allowed(local_only_on, method, provider, model, config):
    assert getattr(AIFactory, method)(provider, model, config) is not None


@pytest.mark.parametrize("method,provider,model,config,host", CLOUD_MODELS)
def test_cloud_provider_is_allowed_when_local_only_is_off(
    method, provider, model, config, host
):
    assert getattr(AIFactory, method)(provider, model, config) is not None


def test_refusal_is_recorded_in_the_ledger(local_only_on, _isolated_observability):
    with pytest.raises(LocalOnlyError):
        AIFactory.create_language("openai", "gpt-4o", {"api_key": "k"})
    blocked = [row for row in _isolated_observability if row["blocked"]]
    assert len(blocked) == 1
    assert blocked[0]["dest_host"] == "api.openai.com"
    assert blocked[0]["dest_is_local"] is False
    assert blocked[0]["egress"] is False
    assert blocked[0]["success"] is False


@pytest.mark.asyncio
async def test_model_built_before_the_switch_is_refused_at_call_time(monkeypatch):
    """Turning local-only on must also stop models already in memory."""
    model = AIFactory.create_embedding(
        "openai", "text-embedding-3-small", {"api_key": "k"}
    )
    monkeypatch.setenv(local_only.LOCAL_ONLY_ENV, "true")
    with pytest.raises(LocalOnlyError, match="api.openai.com"):
        await model.aembed(["private text"])


@pytest.mark.asyncio
async def test_langchain_model_built_before_the_switch_is_refused(monkeypatch):
    lc_model = AIFactory.create_language(
        "openai", "gpt-4o", {"api_key": "k"}
    ).to_langchain()
    monkeypatch.setenv(local_only.LOCAL_ONLY_ENV, "true")
    with pytest.raises(LocalOnlyError, match="api.openai.com"):
        await lc_model.ainvoke("private text")


# --- the provisioning choke points ---------------------------------------


def _model_record(provider: str, model_type: str = "language", name: str = "m"):
    return SimpleNamespace(
        id="model:1", name=name, provider=provider, type=model_type, credential=None
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "model_type", ["language", "embedding", "speech_to_text", "text_to_speech"]
)
async def test_model_manager_refuses_cloud_models(stored_local_only_on, model_type):
    record = _model_record("openai", model_type)
    with (
        patch("open_notebook.ai.models.Model.get", new=AsyncMock(return_value=record)),
        patch("open_notebook.ai.key_provider.provision_provider_keys", new=AsyncMock()),
        patch.dict("os.environ", {"OPENAI_API_KEY": "k"}),
    ):
        with pytest.raises(LocalOnlyError, match="api.openai.com"):
            await ModelManager().get_model("model:1")


@pytest.mark.asyncio
async def test_model_manager_allows_loopback_ollama(stored_local_only_on):
    record = _model_record("ollama", "language", "llama3")
    with (
        patch("open_notebook.ai.models.Model.get", new=AsyncMock(return_value=record)),
        patch("open_notebook.ai.key_provider.provision_provider_keys", new=AsyncMock()),
        patch.dict("os.environ", {"OLLAMA_API_BASE": "http://127.0.0.1:11434"}),
    ):
        model = await ModelManager().get_model("model:1")
    assert model is not None


@pytest.mark.asyncio
async def test_default_model_lookup_does_not_hide_the_refusal(stored_local_only_on):
    """get_default_model swallows configuration errors; not this one."""
    manager = ModelManager()
    defaults = SimpleNamespace(default_chat_model="model:1")
    with (
        patch.object(manager, "get_defaults", new=AsyncMock(return_value=defaults)),
        patch(
            "open_notebook.ai.models.Model.get",
            new=AsyncMock(return_value=_model_record("openai")),
        ),
        patch("open_notebook.ai.key_provider.provision_provider_keys", new=AsyncMock()),
        patch.dict("os.environ", {"OPENAI_API_KEY": "k"}),
    ):
        with pytest.raises(LocalOnlyError, match="api.openai.com"):
            await manager.get_default_model("chat")


@pytest.mark.asyncio
async def test_provision_langchain_model_refuses_cloud_models(stored_local_only_on):
    from open_notebook.ai.provision import provision_langchain_model

    with (
        patch(
            "open_notebook.ai.models.Model.get",
            new=AsyncMock(return_value=_model_record("openai")),
        ),
        patch("open_notebook.ai.key_provider.provision_provider_keys", new=AsyncMock()),
        patch.dict("os.environ", {"OPENAI_API_KEY": "k"}),
    ):
        with pytest.raises(ConfigurationError, match="Local-only mode is on"):
            await provision_langchain_model("hello", "model:1", "chat")


@pytest.mark.asyncio
async def test_embedding_refusal_is_not_retried(stored_local_only_on):
    """generate_embeddings must surface the typed error, not retry 3 times."""
    from open_notebook.utils import embedding

    with (
        patch(
            "open_notebook.ai.models.model_manager.get_defaults",
            new=AsyncMock(
                return_value=SimpleNamespace(default_embedding_model="model:1")
            ),
        ),
        patch(
            "open_notebook.ai.models.Model.get",
            new=AsyncMock(return_value=_model_record("openai", "embedding")),
        ),
        patch("open_notebook.ai.key_provider.provision_provider_keys", new=AsyncMock()),
        patch.dict("os.environ", {"OPENAI_API_KEY": "k"}),
        patch.object(embedding.asyncio, "sleep", new=AsyncMock()) as sleep,
    ):
        with pytest.raises(LocalOnlyError):
            await embedding.generate_embeddings(["private text"])
    sleep.assert_not_called()


@pytest.mark.asyncio
async def test_call_time_refusal_passes_through_embedding_retries(monkeypatch):
    from open_notebook.utils import embedding

    model = AIFactory.create_embedding(
        "openai", "text-embedding-3-small", {"api_key": "k"}
    )
    monkeypatch.setenv(local_only.LOCAL_ONLY_ENV, "true")
    with (
        patch(
            "open_notebook.ai.models.model_manager.get_embedding_model",
            new=AsyncMock(return_value=model),
        ),
        patch.object(embedding.asyncio, "sleep", new=AsyncMock()) as sleep,
    ):
        with pytest.raises(LocalOnlyError):
            await embedding.generate_embeddings(["private text"])
    sleep.assert_not_called()


# --- podcasts: the config handed to podcast-creator ------------------------


@pytest.mark.asyncio
async def test_podcast_model_config_refuses_cloud_tts(stored_local_only_on):
    from open_notebook.podcasts.models import _resolve_model_config

    record = _model_record("openai", "text_to_speech", "tts-1")
    with (
        patch("open_notebook.ai.models.Model.get", new=AsyncMock(return_value=record)),
        patch("open_notebook.ai.key_provider.provision_provider_keys", new=AsyncMock()),
        patch.dict("os.environ", {"OPENAI_API_KEY": "k"}),
    ):
        with pytest.raises(LocalOnlyError, match="api.openai.com"):
            await _resolve_model_config("model:1")


@pytest.mark.asyncio
async def test_podcast_model_config_allows_local_llm(stored_local_only_on):
    from open_notebook.podcasts.models import _resolve_model_config

    record = _model_record("ollama", "language", "llama3")
    with (
        patch("open_notebook.ai.models.Model.get", new=AsyncMock(return_value=record)),
        patch("open_notebook.ai.key_provider.provision_provider_keys", new=AsyncMock()),
        patch.dict("os.environ", {"OLLAMA_API_BASE": "http://localhost:11434"}),
    ):
        provider, name, _config = await _resolve_model_config("model:1")
    assert (provider, name) == ("ollama", "llama3")


@pytest.mark.asyncio
async def test_unreadable_destination_fails_closed(stored_local_only_on):
    """A model the factory cannot build has no known destination: refuse it."""
    with pytest.raises(LocalOnlyError, match="could not be determined"):
        await esperanto_hook.check_model_egress("language", "no-such-provider", "m", {})
    with pytest.raises(LocalOnlyError, match="cannot be determined"):
        await esperanto_hook.check_model_egress("", "openai", "m", {})


@pytest.mark.asyncio
async def test_check_model_egress_is_a_no_op_when_off():
    await esperanto_hook.check_model_egress("language", "openai", "gpt-4o", {})


# --- content extraction ----------------------------------------------------


@pytest.mark.asyncio
async def test_auto_url_engine_becomes_direct_fetch(stored_local_only_on):
    """The user's URL is still fetched, but not through a hosted engine."""
    config_kwargs = {"url_engine": "auto"}
    await apply_local_only_policy({"url": "https://example.com/a"}, config_kwargs)
    assert config_kwargs["url_engine"] == "simple"


@pytest.mark.asyncio
async def test_unset_url_engine_becomes_direct_fetch(stored_local_only_on):
    config_kwargs: dict = {}
    await apply_local_only_policy({"url": "https://example.com/a"}, config_kwargs)
    assert config_kwargs["url_engine"] == "simple"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "engine,host", [("jina", "r.jina.ai"), ("firecrawl", "api.firecrawl.dev")]
)
async def test_hosted_url_engine_is_refused(
    stored_local_only_on, monkeypatch, engine, host
):
    monkeypatch.delenv("FIRECRAWL_API_URL", raising=False)
    monkeypatch.delenv("CCORE_FIRECRAWL_API_URL", raising=False)
    with pytest.raises(LocalOnlyError) as error:
        await apply_local_only_policy(
            {"url": "https://example.com/a"}, {"url_engine": engine}
        )
    assert host in str(error.value)
    assert engine in str(error.value)


@pytest.mark.asyncio
async def test_self_hosted_firecrawl_is_allowed(stored_local_only_on, monkeypatch):
    monkeypatch.setenv("FIRECRAWL_API_URL", "http://firecrawl.lan:3002")
    config_kwargs = {"url_engine": "firecrawl"}
    await apply_local_only_policy({"url": "https://example.com/a"}, config_kwargs)
    assert config_kwargs["url_engine"] == "firecrawl"


@pytest.mark.asyncio
async def test_crawl4ai_local_browser_is_allowed(stored_local_only_on, monkeypatch):
    monkeypatch.delenv("CRAWL4AI_API_URL", raising=False)
    monkeypatch.delenv("CCORE_CRAWL4AI_API_URL", raising=False)
    await apply_local_only_policy(
        {"url": "https://example.com/a"}, {"url_engine": "crawl4ai"}
    )


@pytest.mark.asyncio
async def test_remote_crawl4ai_server_is_refused(stored_local_only_on, monkeypatch):
    monkeypatch.setenv("CRAWL4AI_API_URL", "https://crawl.example.com")
    with pytest.raises(LocalOnlyError, match="crawl.example.com"):
        await apply_local_only_policy(
            {"url": "https://example.com/a"}, {"url_engine": "crawl4ai"}
        )


@pytest.mark.asyncio
async def test_remote_docling_vision_endpoint_is_refused(stored_local_only_on):
    with pytest.raises(LocalOnlyError, match="vision.example.com"):
        await apply_local_only_policy(
            {"file_path": "/data/uploads/report.pdf"},
            {
                "docling_vision": True,
                "docling_vision_url": "https://vision.example.com/v1/chat/completions",
            },
        )


@pytest.mark.asyncio
async def test_remote_docling_vision_from_worker_env_is_refused(
    stored_local_only_on, monkeypatch
):
    """The CCORE_ variable is content-core's fallback; it is checked too."""
    monkeypatch.setenv(
        "CCORE_DOCLING_VISION_URL", "https://vision.example.com/v1/chat/completions"
    )
    with pytest.raises(LocalOnlyError, match="vision.example.com"):
        await apply_local_only_policy(
            {"file_path": "/data/uploads/report.pdf"}, {"docling_vision": True}
        )


@pytest.mark.asyncio
async def test_local_docling_vision_endpoint_is_allowed(stored_local_only_on):
    await apply_local_only_policy(
        {"file_path": "/data/uploads/report.pdf"},
        {
            "docling_vision": True,
            "docling_vision_url": "http://127.0.0.1:1234/v1/chat/completions",
        },
    )


@pytest.mark.asyncio
async def test_extraction_policy_is_a_no_op_when_off():
    config_kwargs = {"url_engine": "jina"}
    await apply_local_only_policy({"url": "https://example.com/a"}, config_kwargs)
    assert config_kwargs == {"url_engine": "jina"}


@pytest.mark.asyncio
async def test_content_process_surfaces_a_refused_stt_model(stored_local_only_on):
    """content-core wraps the refusal; the node re-raises the original."""
    import content_core as cc

    from open_notebook.graphs import source as source_graph

    refusal = local_only.blocked_error(
        "the speech-to-text model 'openai/whisper-1'", "api.openai.com"
    )
    wrapped = cc.ConfigurationError("Could not create speech-to-text model")
    wrapped.__cause__ = refusal

    settings = SimpleNamespace(
        youtube_preferred_languages=None,
        default_content_processing_engine_url="simple",
        default_content_processing_engine_doc="simple",
        docling_ocr=None,
        docling_formulas=None,
        docling_vision=False,
    )
    with (
        patch.object(
            source_graph.ContentSettings,
            "get_instance",
            new=AsyncMock(return_value=settings),
        ),
        patch.object(source_graph, "validate_content_state", new=AsyncMock()),
        patch.object(
            source_graph.ModelManager,
            "get_defaults",
            new=AsyncMock(
                return_value=SimpleNamespace(default_speech_to_text_model=None)
            ),
        ),
        patch.object(
            source_graph, "extract_content", new=AsyncMock(side_effect=wrapped)
        ),
    ):
        with pytest.raises(LocalOnlyError, match="api.openai.com"):
            await source_graph.content_process(
                {  # type: ignore[typeddict-item]
                    "content_state": {"file_path": "/data/uploads/talk.mp3"},
                    "source_id": "source:1",
                }
            )


@pytest.mark.asyncio
async def test_model_connection_test_reports_the_refusal(local_only_on):
    """Not "connection error": the test was refused, nothing was sent."""
    from open_notebook.ai.connection_tester import test_individual_model

    record = _model_record("openai", "language", "gpt-4o")
    with (
        patch("open_notebook.ai.models.Model.get", new=AsyncMock(return_value=record)),
        patch("open_notebook.ai.key_provider.provision_provider_keys", new=AsyncMock()),
        patch.dict("os.environ", {"OPENAI_API_KEY": "k"}),
    ):
        success, message = await test_individual_model(record)
    assert success is False
    assert "Local-only mode is on" in message
    assert "api.openai.com" in message


@pytest.mark.asyncio
async def test_credential_test_reads_the_stored_setting_first(stored_local_only_on):
    """A fresh process has no cached setting: the credential test must read
    it before building a model, or a cloud provider would be contacted."""
    from api import credentials_service

    local_only.reset_cached_state()
    credential = SimpleNamespace(
        provider="openai", to_esperanto_config=lambda: {"api_key": "k"}
    )
    with patch.object(
        credentials_service.Credential, "get", new=AsyncMock(return_value=credential)
    ):
        result = await credentials_service.test_credential("credential:1")
    assert result["success"] is False
    assert "Local-only mode is on" in result["message"]
    assert "api.openai.com" in result["message"]


# --- LangSmith tracing ---------------------------------------------------


@pytest.fixture
def langsmith_tracing_on(monkeypatch):
    from langsmith import utils as langsmith_utils

    monkeypatch.setenv("LANGSMITH_TRACING", "true")
    monkeypatch.delenv("LANGSMITH_ENDPOINT", raising=False)
    monkeypatch.delenv("LANGCHAIN_ENDPOINT", raising=False)
    langsmith_utils.get_env_var.cache_clear()  # type: ignore[attr-defined]
    assert langsmith_utils.tracing_is_enabled() is True
    yield langsmith_utils
    local_only.reset_cached_state()
    monkeypatch.undo()
    langsmith_utils.get_env_var.cache_clear()  # type: ignore[attr-defined]


@pytest.mark.asyncio
async def test_local_only_switches_off_remote_langsmith_tracing(
    stored_local_only_on, langsmith_tracing_on
):
    """Tracing uploads prompts from inside LangChain, past the model guards."""
    assert await local_only.refresh_local_only() is True
    assert langsmith_tracing_on.tracing_is_enabled() is False


@pytest.mark.asyncio
async def test_tracing_comes_back_when_local_only_is_turned_off(
    monkeypatch, langsmith_tracing_on
):
    stored = {"value": True}

    async def _stored() -> bool:
        return stored["value"]

    monkeypatch.setattr(local_only, "_load_stored_setting", _stored)
    await local_only.refresh_local_only()
    assert langsmith_tracing_on.tracing_is_enabled() is False

    stored["value"] = False
    assert await local_only.refresh_local_only() is False
    assert langsmith_tracing_on.tracing_is_enabled() is True


@pytest.mark.asyncio
async def test_self_hosted_langsmith_on_a_local_address_keeps_tracing(
    local_only_on, langsmith_tracing_on, monkeypatch
):
    monkeypatch.setenv("LANGSMITH_ENDPOINT", "http://127.0.0.1:1984")
    assert await local_only.refresh_local_only() is True
    assert langsmith_tracing_on.tracing_is_enabled() is True


@pytest.mark.asyncio
async def test_tracing_is_untouched_when_local_only_is_off(langsmith_tracing_on):
    assert await local_only.refresh_local_only() is False
    assert langsmith_tracing_on.tracing_is_enabled() is True


# --- a URL on this machine or network never goes to a hosted reader -------------


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1:8791/page.html",
        "http://localhost:3000/docs",
        "http://192.168.1.20/wiki/Plans",
        "http://firecrawl.lan/internal",
    ],
)
async def test_a_private_url_is_fetched_directly_with_the_auto_engine(url):
    """Local-only mode is off here: this holds in every mode."""
    from open_notebook.observability.extraction import keep_private_urls_local

    for config_kwargs in ({"url_engine": "auto"}, {}):
        await keep_private_urls_local({"url": url}, config_kwargs)
        assert config_kwargs["url_engine"] == "simple"


@pytest.mark.asyncio
async def test_a_public_url_keeps_the_auto_engine():
    from open_notebook.observability.extraction import keep_private_urls_local

    config_kwargs = {"url_engine": "auto"}
    await keep_private_urls_local({"url": "https://example.com/a"}, config_kwargs)
    assert config_kwargs["url_engine"] == "auto"


@pytest.mark.asyncio
async def test_an_engine_chosen_by_name_is_left_alone_for_a_private_url():
    from open_notebook.observability.extraction import keep_private_urls_local

    config_kwargs = {"url_engine": "crawl4ai"}
    await keep_private_urls_local({"url": "http://192.168.1.20/wiki"}, config_kwargs)
    assert config_kwargs["url_engine"] == "crawl4ai"
