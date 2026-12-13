"""Usage events: what is recorded for a model call, and what is not (ADR-017)."""

import asyncio
import hashlib
import socket
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from esperanto import AIFactory
from langchain_core.language_models.fake_chat_models import (
    FakeListChatModel,
    GenericFakeChatModel,
)
from langchain_core.messages import AIMessage

import open_notebook.ai.models  # noqa: F401  (installs the Esperanto hook)
from open_notebook.observability import destinations, local_only, recorder
from open_notebook.observability.context import (
    UsageContext,
    current_usage_context,
    usage_scope,
)
from open_notebook.observability.destinations import Destination
from open_notebook.observability.extraction import record_extraction_egress
from open_notebook.observability.langchain_callback import (
    UsageCallbackHandler,
    attach_usage_handler,
    find_usage_handler,
)
from open_notebook.observability.local_only import LocalOnlyError
from open_notebook.observability.recorder import (
    PendingEvent,
    build_row,
    clamp_retention_days,
    record_event,
)

SECRET = "the patient's diagnosis is confidential"
LOCAL = Destination(host="127.0.0.1", is_local=True, url="http://127.0.0.1:11434")
CLOUD = Destination(host="api.openai.com", is_local=False, url="https://api.openai.com")


@pytest.fixture(autouse=True)
def _no_real_dns(monkeypatch):
    def getaddrinfo(host, *args, **kwargs):
        return [(socket.AF_INET, 0, 0, "", ("93.184.216.34", 0))]

    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)
    destinations.clear_classification_cache()
    yield
    destinations.clear_classification_cache()


# --- the stored row --------------------------------------------------------


def test_row_never_contains_the_content():
    row = build_row(
        PendingEvent(
            kind="llm",
            provider="openai",
            model="gpt-4o",
            dest_host="api.openai.com",
            dest_is_local=False,
            input_payload=[SECRET, "second message"],
            output_payload="an answer that is also private",
        )
    )
    flat = repr(row)
    assert SECRET not in flat
    assert "second message" not in flat
    assert "also private" not in flat
    assert row["chars_sent"] == len(SECRET) + len("second message")
    assert row["bytes_sent"] == row["chars_sent"]
    assert len(row["content_hash"]) == 16


def test_content_hash_is_a_short_stable_digest():
    digest = hashlib.sha256()
    digest.update(SECRET.encode())
    digest.update(b"\x00")
    row = build_row(PendingEvent(kind="embedding", input_payload=SECRET))
    assert row["content_hash"] == digest.hexdigest()[:16]
    again = build_row(PendingEvent(kind="embedding", input_payload=SECRET))
    assert again["content_hash"] == row["content_hash"]


def test_bytes_count_utf8_not_characters():
    row = build_row(
        PendingEvent(kind="tts", dest_host="127.0.0.1", input_payload="héllo ✓")
    )
    assert row["chars_sent"] == 7
    assert row["bytes_sent"] == len("héllo ✓".encode("utf-8"))


def test_reported_tokens_are_kept_and_not_flagged():
    row = build_row(
        PendingEvent(
            kind="llm",
            dest_host="127.0.0.1",
            input_tokens=120,
            output_tokens=30,
            input_payload="some prompt",
            output_payload="some answer",
        )
    )
    assert (row["input_tokens"], row["output_tokens"]) == (120, 30)
    assert row["tokens_estimated"] is False


def test_missing_tokens_are_estimated_and_flagged():
    row = build_row(
        PendingEvent(
            kind="llm",
            dest_host="127.0.0.1",
            input_payload="one two three four five six seven eight",
            output_payload="nine ten",
        )
    )
    assert row["input_tokens"] > 0
    assert row["output_tokens"] > 0
    assert row["tokens_estimated"] is True


def test_speech_models_get_no_token_estimate():
    row = build_row(
        PendingEvent(kind="tts", dest_host="127.0.0.1", input_payload="say this")
    )
    assert row["input_tokens"] == 0
    assert row["tokens_estimated"] is False


def test_unclassified_host_is_resolved_when_the_row_is_built():
    row = build_row(PendingEvent(kind="llm", dest_host="api.openai.com"))
    assert row["dest_is_local"] is False
    assert row["egress"] is True


def test_in_process_model_is_not_egress():
    row = build_row(
        PendingEvent(
            kind="embedding", dest_host=destinations.IN_PROCESS_HOST, dest_is_local=True
        )
    )
    assert row["egress"] is False
    assert row["dest_is_local"] is True


def test_blocked_event_is_not_egress():
    row = build_row(
        PendingEvent(
            kind="llm",
            dest_host="api.openai.com",
            dest_is_local=False,
            blocked=True,
            success=False,
            input_payload="never sent",
        )
    )
    assert row["egress"] is False
    assert row["blocked"] is True
    assert row["input_tokens"] == 0


def test_optional_fields_are_left_out_when_empty():
    row = build_row(PendingEvent(kind="llm", dest_host="127.0.0.1"))
    for name in ("error_class", "content_hash", "notebook_id", "source_id", "note_id"):
        assert name not in row
    assert row["feature"] == "llm"
    assert row["provider"] == "unknown"


def test_retention_is_clamped():
    assert clamp_retention_days(None) == recorder.DEFAULT_RETENTION_DAYS
    assert clamp_retention_days("abc") == recorder.DEFAULT_RETENTION_DAYS
    assert clamp_retention_days(0) == recorder.MIN_RETENTION_DAYS
    assert clamp_retention_days(10**9) == recorder.MAX_RETENTION_DAYS
    assert clamp_retention_days("30") == 30


# --- record_event: attribution, opt-out, never failing ----------------------


def test_event_takes_attribution_from_the_scope(_isolated_observability):
    with usage_scope(feature="chat", notebook_id="notebook:1"):
        with usage_scope(source_id="source:9"):
            record_event(PendingEvent(kind="llm", dest_host="127.0.0.1"))
    row = _isolated_observability[-1]
    assert row["feature"] == "chat"
    assert row["notebook_id"] == "notebook:1"
    assert row["source_id"] == "source:9"
    assert current_usage_context() == UsageContext()


def test_explicit_attribution_wins_over_the_scope(_isolated_observability):
    with usage_scope(feature="chat"):
        record_event(PendingEvent(kind="llm", feature="insight", dest_host="127.0.0.1"))
    assert _isolated_observability[-1]["feature"] == "insight"


@pytest.mark.parametrize("value", ["false", "0", "off", "no"])
def test_env_opt_out_records_nothing(monkeypatch, _isolated_observability, value):
    monkeypatch.setenv(recorder.TRACKING_ENV, value)
    record_event(PendingEvent(kind="llm", dest_host="127.0.0.1"))
    assert _isolated_observability == []


def test_record_event_never_raises():
    def _broken_sink(row):
        raise RuntimeError("disk full")

    recorder.set_sink(_broken_sink)
    record_event(PendingEvent(kind="llm", dest_host="127.0.0.1"))


def test_writer_swallows_a_dead_database(monkeypatch):
    """With no sink the event goes to the writer thread; a failing database
    must neither raise in the caller nor leave the queue stuck."""

    class _Refuses:
        async def __aenter__(self):
            raise ConnectionRefusedError("no database")

        async def __aexit__(self, *exc):
            return False

    recorder.set_sink(None)
    with patch("open_notebook.database.repository.db_connection", lambda: _Refuses()):
        record_event(PendingEvent(kind="llm", dest_host="127.0.0.1"))
        assert recorder.flush(5.0) is True


def test_writer_inserts_rows_and_prunes(monkeypatch):
    calls: dict = {"insert": [], "query": []}

    class _Connection:
        async def query(self, sql, params=None):
            calls["query"].append((sql, params))
            if "SELECT" in sql:
                return [{"usage_tracking_enabled": True, "usage_retention_days": 7}]
            return []

        async def insert(self, table, rows):
            calls["insert"].append((table, rows))
            return rows

    class _Context:
        async def __aenter__(self):
            return _Connection()

        async def __aexit__(self, *exc):
            return False

    writer = recorder._Writer()
    monkeypatch.setattr(recorder, "_writer", writer)
    recorder.set_sink(None)
    with patch("open_notebook.database.repository.db_connection", lambda: _Context()):
        record_event(
            PendingEvent(kind="llm", dest_host="127.0.0.1", input_payload=SECRET)
        )
        assert recorder.flush(5.0) is True

    (table, rows) = calls["insert"][0]
    assert table == recorder.USAGE_TABLE
    assert SECRET not in repr(rows)
    prune = [q for q in calls["query"] if q[0].startswith("DELETE")]
    assert len(prune) == 1
    assert "$cutoff" in prune[0][0]
    age = rows[0]["created"] - prune[0][1]["cutoff"]
    assert 6.9 < age.total_seconds() / 86400 < 7.1


def test_writer_skips_the_insert_when_recording_is_switched_off(monkeypatch):
    inserted = []

    class _Connection:
        async def query(self, sql, params=None):
            return [{"usage_tracking_enabled": False}]

        async def insert(self, table, rows):
            inserted.append(rows)

    class _Context:
        async def __aenter__(self):
            return _Connection()

        async def __aexit__(self, *exc):
            return False

    monkeypatch.setattr(recorder, "_writer", recorder._Writer())
    recorder.set_sink(None)
    with patch("open_notebook.database.repository.db_connection", lambda: _Context()):
        record_event(PendingEvent(kind="llm", dest_host="127.0.0.1"))
        assert recorder.flush(5.0) is True
    assert inserted == []


# --- the LangChain handler ---------------------------------------------------


def _handler(destination=LOCAL, context=None):
    return UsageCallbackHandler(
        provider="ollama", model="llama3", destination=destination, context=context
    )


@pytest.mark.asyncio
async def test_handler_uses_provider_reported_tokens(_isolated_observability):
    message = AIMessage(
        content="42",
        usage_metadata={"input_tokens": 11, "output_tokens": 3, "total_tokens": 14},
    )
    model = GenericFakeChatModel(messages=iter([message]))
    attach_usage_handler(model, _handler())
    await model.ainvoke(SECRET)

    (row,) = _isolated_observability
    assert (row["kind"], row["provider"], row["model"]) == ("llm", "ollama", "llama3")
    assert (row["input_tokens"], row["output_tokens"]) == (11, 3)
    assert row["tokens_estimated"] is False
    assert row["success"] is True
    assert row["latency_ms"] >= 0
    assert row["chars_sent"] == len(SECRET)
    assert SECRET not in repr(row)


@pytest.mark.asyncio
async def test_handler_estimates_when_the_provider_reports_nothing(
    _isolated_observability,
):
    model = FakeListChatModel(responses=["a short answer"])
    attach_usage_handler(model, _handler())
    await model.ainvoke("a short question")

    (row,) = _isolated_observability
    assert row["tokens_estimated"] is True
    assert row["input_tokens"] > 0
    assert row["output_tokens"] > 0


def test_handler_records_sync_and_streamed_calls(_isolated_observability):
    model = FakeListChatModel(responses=["one", "two"])
    attach_usage_handler(model, _handler())
    model.invoke("first")
    assert "".join(str(chunk.content) for chunk in model.stream("second")) == "two"
    assert len(_isolated_observability) == 2
    assert all(row["success"] for row in _isolated_observability)


@pytest.mark.asyncio
async def test_handler_records_the_error_class(_isolated_observability):
    class _Failing(FakeListChatModel):
        def _call(self, *args, **kwargs):
            raise TimeoutError("provider timed out")

    model = _Failing(responses=["unused"])
    attach_usage_handler(model, _handler())
    with pytest.raises(TimeoutError):
        await model.ainvoke("hello")

    (row,) = _isolated_observability
    assert row["success"] is False
    assert row["error_class"] == "TimeoutError"


@pytest.mark.asyncio
async def test_handler_context_and_scope_are_merged(_isolated_observability):
    model = FakeListChatModel(responses=["ok"])
    attach_usage_handler(
        model, _handler(context=UsageContext(feature="ask", source_id=None))
    )
    with usage_scope(feature="podcast", notebook_id="notebook:7"):
        await model.ainvoke("hello")
    (row,) = _isolated_observability
    # The handler's own feature wins; the scope fills what it left empty.
    assert row["feature"] == "ask"
    assert row["notebook_id"] == "notebook:7"


@pytest.mark.asyncio
async def test_handler_refuses_a_cloud_call_in_local_only_mode(
    monkeypatch, _isolated_observability
):
    model = FakeListChatModel(responses=["must not be produced"])
    attach_usage_handler(model, _handler(destination=CLOUD))
    monkeypatch.setenv(local_only.LOCAL_ONLY_ENV, "true")
    with pytest.raises(LocalOnlyError, match="api.openai.com"):
        await model.ainvoke(SECRET)
    assert [row["blocked"] for row in _isolated_observability] == [True]
    assert _isolated_observability[0]["chars_sent"] == 0


def test_attaching_twice_keeps_one_handler():
    model = FakeListChatModel(responses=["ok"])
    first, second = _handler(), _handler()
    attach_usage_handler(model, first)
    attach_usage_handler(model, second)
    assert model.callbacks == [second]
    assert find_usage_handler(model) is second


# --- the Esperanto hook: embedding, speech, chat -----------------------------


@pytest.mark.asyncio
async def test_embedding_call_is_recorded(_isolated_observability):
    model = AIFactory.create_embedding(
        "ollama", "nomic-embed-text", {"base_url": "http://127.0.0.1:11434"}
    )
    # Replace the transport underneath the instrumented method.
    inner = AsyncMock(return_value=[[0.1, 0.2]])
    with patch.object(type(model), "aembed", inner):
        fresh = AIFactory.create_embedding(
            "ollama", "nomic-embed-text", {"base_url": "http://127.0.0.1:11434"}
        )
        with usage_scope(feature="embedding", source_id="source:3"):
            assert await fresh.aembed([SECRET, "another chunk"]) == [[0.1, 0.2]]

    (row,) = _isolated_observability
    assert (row["kind"], row["provider"]) == ("embedding", "ollama")
    assert row["model"] == "nomic-embed-text"
    assert row["dest_host"] == "127.0.0.1"
    assert row["dest_is_local"] is True
    assert row["source_id"] == "source:3"
    assert row["chars_sent"] == len(SECRET) + len("another chunk")
    assert row["tokens_estimated"] is True
    assert SECRET not in repr(row)


@pytest.mark.asyncio
async def test_failed_embedding_call_is_recorded_and_reraised(
    _isolated_observability,
):
    with patch(
        "esperanto.providers.embedding.ollama.OllamaEmbeddingModel.aembed",
        AsyncMock(side_effect=ConnectionError("refused")),
    ):
        model = AIFactory.create_embedding(
            "ollama", "nomic-embed-text", {"base_url": "http://127.0.0.1:11434"}
        )
        with pytest.raises(ConnectionError):
            await model.aembed(["text"])
    (row,) = _isolated_observability
    assert row["success"] is False
    assert row["error_class"] == "ConnectionError"


@pytest.mark.asyncio
async def test_text_to_speech_call_is_recorded(_isolated_observability):
    config = {"api_key": "k", "base_url": "http://127.0.0.1:8880/v1"}
    probe = AIFactory.create_text_to_speech("openai-compatible", "kokoro", config)
    with patch.object(
        type(probe), "agenerate_speech", AsyncMock(return_value=b"audio")
    ):
        model = AIFactory.create_text_to_speech("openai-compatible", "kokoro", config)
        with usage_scope(feature="podcast"):
            await model.agenerate_speech("Welcome to the show", voice="af")
    (row,) = _isolated_observability
    assert row["kind"] == "tts"
    assert row["feature"] == "podcast"
    assert row["dest_host"] == "127.0.0.1"
    assert row["chars_sent"] == len("Welcome to the show")
    assert row["input_tokens"] == 0


@pytest.mark.asyncio
async def test_speech_to_text_call_records_the_file_size(
    _isolated_observability, tmp_path
):
    audio = tmp_path / "talk.mp3"
    audio.write_bytes(b"\x00" * 2048)
    config = {"api_key": "k", "base_url": "http://127.0.0.1:9000/v1"}
    probe = AIFactory.create_speech_to_text("openai-compatible", "whisper", config)
    with patch.object(
        type(probe),
        "atranscribe",
        AsyncMock(return_value=SimpleNamespace(text="hello")),
    ):
        model = AIFactory.create_speech_to_text("openai-compatible", "whisper", config)
        await model.atranscribe(str(audio))
    (row,) = _isolated_observability
    assert row["kind"] == "stt"
    assert row["bytes_sent"] == 2048
    assert row["feature"] == "speech_to_text"
    assert "content_hash" not in row


@pytest.mark.asyncio
async def test_direct_chat_completion_is_recorded(_isolated_observability):
    config = {"base_url": "http://127.0.0.1:11434"}
    probe = AIFactory.create_language("ollama", "llama3", config)
    response = SimpleNamespace(
        content="fine",
        usage=SimpleNamespace(prompt_tokens=9, completion_tokens=2),
    )
    with patch.object(type(probe), "achat_complete", AsyncMock(return_value=response)):
        model = AIFactory.create_language("ollama", "llama3", config)
        await model.achat_complete([{"role": "user", "content": SECRET}])
    (row,) = _isolated_observability
    assert row["kind"] == "llm"
    assert (row["input_tokens"], row["output_tokens"]) == (9, 2)
    assert row["tokens_estimated"] is False
    assert SECRET not in repr(row)


def test_langchain_model_from_the_factory_carries_the_handler():
    model = AIFactory.create_language(
        "ollama", "llama3", {"base_url": "http://127.0.0.1:11434"}
    )
    handler = find_usage_handler(model.to_langchain())
    assert handler is not None
    assert (handler.provider, handler.model) == ("ollama", "llama3")
    assert handler.destination.host == "127.0.0.1"


# --- provisioning: attribution of graph calls --------------------------------


def _esperanto_model():
    return AIFactory.create_language(
        "ollama", "llama3", {"base_url": "http://127.0.0.1:11434"}
    )


@pytest.mark.asyncio
async def test_provisioned_model_is_attributed():
    from open_notebook.ai import provision

    with patch.object(
        provision.model_manager,
        "get_default_model",
        new=AsyncMock(return_value=_esperanto_model()),
    ):
        lc_model = await provision.provision_langchain_model(
            "hello",
            None,
            "chat",
            feature="chat",
            notebook_id="notebook:1",
            source_id="source:2",
        )
    handler = find_usage_handler(lc_model)
    assert handler is not None
    assert handler.context == UsageContext(
        feature="chat", notebook_id="notebook:1", source_id="source:2"
    )


@pytest.mark.asyncio
async def test_attribution_arguments_are_not_passed_to_the_model():
    """feature / *_id are ours; they must not reach the model as kwargs."""
    from open_notebook.ai import provision

    get_default = AsyncMock(return_value=_esperanto_model())
    with patch.object(provision.model_manager, "get_default_model", new=get_default):
        await provision.provision_langchain_model(
            "hello", None, "chat", feature="chat", notebook_id="n", max_tokens=100
        )
    assert get_default.call_args.kwargs == {"max_tokens": 100}


# --- content extraction ledger entries ---------------------------------------


def test_url_fetch_through_jina_is_recorded_against_jina(
    monkeypatch, _isolated_observability
):
    monkeypatch.delenv("FIRECRAWL_API_KEY", raising=False)
    import time

    with usage_scope(feature="source_processing", source_id="source:5"):
        record_extraction_egress(
            {"url": "https://example.com/private/report?id=7"},
            {"url_engine": "auto"},
            started=time.perf_counter(),
        )
    (row,) = _isolated_observability
    assert (row["kind"], row["provider"]) == ("fetch", "jina")
    assert row["dest_host"] == "r.jina.ai"
    assert row["dest_is_local"] is False
    assert row["source_id"] == "source:5"
    # The address is what was sent: its size is recorded, not the address.
    assert row["chars_sent"] == len("https://example.com/private/report?id=7")
    assert "example.com" not in repr(row)


def test_direct_fetch_is_recorded_against_the_site(_isolated_observability):
    import time

    record_extraction_egress(
        {"url": "https://example.com/a"},
        {"url_engine": "simple"},
        started=time.perf_counter(),
    )
    (row,) = _isolated_observability
    assert (row["provider"], row["dest_host"]) == ("simple", "example.com")


def test_youtube_is_recorded_as_a_direct_fetch(_isolated_observability):
    import time

    record_extraction_egress(
        {"url": "https://www.youtube.com/watch?v=abc"},
        {"url_engine": "jina"},
        started=time.perf_counter(),
    )
    (row,) = _isolated_observability
    assert (row["provider"], row["dest_host"]) == ("youtube", "www.youtube.com")


def test_failed_fetch_is_recorded_with_its_error(_isolated_observability):
    import time

    record_extraction_egress(
        {"url": "https://example.com/a"},
        {"url_engine": "simple"},
        started=time.perf_counter(),
        error=TimeoutError("slow"),
    )
    (row,) = _isolated_observability
    assert row["success"] is False
    assert row["error_class"] == "TimeoutError"


def test_docling_vision_is_recorded_with_the_file_size(
    _isolated_observability, tmp_path
):
    import time

    document = tmp_path / "report.pdf"
    document.write_bytes(b"%PDF" + b"\x00" * 996)
    record_extraction_egress(
        {"file_path": str(document)},
        {
            "docling_vision": True,
            "docling_vision_url": "http://192.168.1.20:1234/v1/chat/completions",
            "docling_vision_model": "qwen2.5-vl",
        },
        started=time.perf_counter(),
    )
    (row,) = _isolated_observability
    assert (row["kind"], row["provider"]) == ("extraction", "docling_vision")
    assert row["dest_host"] == "192.168.1.20"
    assert row["dest_is_local"] is True
    assert row["bytes_sent"] == 1000
    assert row["model"] == "qwen2.5-vl"


def test_plain_file_upload_records_no_egress(_isolated_observability, tmp_path):
    import time

    document = tmp_path / "notes.txt"
    document.write_text("local only")
    record_extraction_egress(
        {"file_path": str(document)}, {}, started=time.perf_counter()
    )
    assert _isolated_observability == []


@pytest.mark.asyncio
async def test_scope_does_not_leak_between_concurrent_tasks(_isolated_observability):
    async def job(feature: str) -> None:
        with usage_scope(feature=feature):
            await asyncio.sleep(0)
            record_event(PendingEvent(kind="llm", dest_host="127.0.0.1"))

    await asyncio.gather(job("chat"), job("ask"), job("podcast"))
    assert sorted(row["feature"] for row in _isolated_observability) == [
        "ask",
        "chat",
        "podcast",
    ]
