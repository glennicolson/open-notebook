"""Instrument every model Esperanto creates.

Open Notebook, content-core (speech-to-text) and podcast-creator (outline,
transcript, text-to-speech) all build their models with
``esperanto.AIFactory.create_*``. Wrapping those five factory methods is the
one place that sees every model in the process, whoever asked for it.

For each model created, ``install()`` makes the factory:

1. read the endpoint the instance will call (``destination_for_model``);
2. refuse to hand the model out when local-only mode is on and that endpoint
   is not local (``LocalOnlyError``);
3. wrap the instance's call methods so each call records one usage / egress
   event, and re-checks local-only at call time.

Rerankers (``create_reranker``) get the same build-time check and wrappers on
``rerank`` / ``arerank``.

Language models get a LangChain callback handler on whatever
``to_langchain()`` returns, plus wrappers on ``chat_complete`` /
``achat_complete``. See ADR-020 for why this is a patch on the factory rather
than a wrapper at each call site.
"""

import inspect
import os
import time
from contextvars import ContextVar
from datetime import datetime, timezone
from typing import Any, Callable, Dict, Optional

from loguru import logger

from .destinations import (
    Destination,
    classify_host,
    destination_for_model,
    host_from_url,
)
from .local_only import (
    LocalOnlyError,
    describe_model,
    enforce_destination_blocking,
    refresh_local_only,
)
from .recorder import PendingEvent, record_event

_INSTALLED_FLAG = "_open_notebook_instrumented"
_PROVIDER_HINT = "_open_notebook_provider"
# Set while an instrumented call is running, so a provider whose async method
# delegates to its sync one (or the reverse) is recorded once.
_in_call: ContextVar[bool] = ContextVar("usage_in_model_call", default=False)

# factory method -> (event kind, label used in messages)
_FACTORY_METHODS = {
    "create_language": ("llm", "language"),
    "create_embedding": ("embedding", "embedding"),
    "create_speech_to_text": ("stt", "speech_to_text"),
    "create_text_to_speech": ("tts", "text_to_speech"),
    "create_reranker": ("reranker", "reranker"),
}

Describe = Callable[[tuple, dict, Any], Dict[str, Any]]


def _model_name(model: Any) -> str:
    try:
        return str(model.get_model_name() or "")
    except Exception:
        return str(getattr(model, "model_name", "") or "")


def _provider_name(model: Any) -> str:
    # Not every Esperanto model exposes `provider`; fall back to the name the
    # factory was asked for.
    return str(
        getattr(model, "provider", "")
        or getattr(model, _PROVIDER_HINT, "")
        or "unknown"
    )


def _describe_embedding(args: tuple, kwargs: dict, result: Any) -> Dict[str, Any]:
    texts = args[0] if args else kwargs.get("texts")
    return {"input_payload": texts}


def _describe_tts(args: tuple, kwargs: dict, result: Any) -> Dict[str, Any]:
    text = args[0] if args else kwargs.get("text")
    return {"input_payload": text}


def _describe_stt(args: tuple, kwargs: dict, result: Any) -> Dict[str, Any]:
    audio: Any = args[0] if args else kwargs.get("audio_file")
    size: Optional[int] = None
    try:
        if isinstance(audio, (str, os.PathLike)):
            size = os.path.getsize(audio)
        elif hasattr(audio, "seek") and hasattr(audio, "tell"):
            position = audio.tell()
            audio.seek(0, os.SEEK_END)
            size = audio.tell()
            audio.seek(position)
    except Exception:
        size = None
    return {"bytes_sent": size or 0}


def _describe_rerank(args: tuple, kwargs: dict, result: Any) -> Dict[str, Any]:
    # rerank(query, documents, top_k): both the query and every document are
    # sent to the provider.
    query = args[0] if args else kwargs.get("query")
    documents = args[1] if len(args) > 1 else kwargs.get("documents")
    described: Dict[str, Any] = {"input_payload": [query, *(documents or [])]}
    usage = getattr(result, "usage", None)
    if usage is not None:
        described["input_tokens"] = getattr(usage, "prompt_tokens", None)
    return described


def _describe_chat(args: tuple, kwargs: dict, result: Any) -> Dict[str, Any]:
    messages = args[0] if args else kwargs.get("messages")
    texts = []
    for message in messages or []:
        content = message.get("content") if isinstance(message, dict) else message
        texts.append(content if isinstance(content, str) else str(content))
    described: Dict[str, Any] = {"input_payload": texts}
    usage = getattr(result, "usage", None)
    if usage is not None:
        described["input_tokens"] = getattr(usage, "prompt_tokens", None)
        described["output_tokens"] = getattr(usage, "completion_tokens", None)
    content = getattr(result, "content", None)
    if isinstance(content, str):
        described["output_payload"] = content
    return described


def _record_call(
    model: Any,
    kind: str,
    destination: Destination,
    describe: Describe,
    args: tuple,
    kwargs: dict,
    result: Any,
    error: Optional[BaseException],
    started: float,
    created: datetime,
) -> None:
    try:
        record_event(
            PendingEvent(
                kind=kind,
                provider=_provider_name(model),
                model=_model_name(model),
                dest_host=destination.host,
                dest_is_local=destination.is_local,
                success=error is None,
                error_class=type(error).__name__ if error is not None else None,
                latency_ms=(time.perf_counter() - started) * 1000.0,
                created=created,
                **describe(args, kwargs, result),
            )
        )
    except Exception as e:
        logger.debug(f"Could not record a {kind} call: {e}")


def _wrap_method(
    model: Any, name: str, kind: str, destination: Destination, describe: Describe
) -> None:
    original = getattr(model, name, None)
    if original is None or not callable(original):
        return

    def _guard() -> None:
        enforce_destination_blocking(
            destination,
            kind=kind,
            provider=_provider_name(model),
            model_name=_model_name(model),
        )

    if inspect.iscoroutinefunction(original):

        async def async_wrapper(*args: Any, **kwargs: Any) -> Any:
            if _in_call.get():
                return await original(*args, **kwargs)
            _guard()
            token = _in_call.set(True)
            started, created = time.perf_counter(), datetime.now(timezone.utc)
            try:
                result = await original(*args, **kwargs)
            except BaseException as e:
                _record_call(
                    model,
                    kind,
                    destination,
                    describe,
                    args,
                    kwargs,
                    None,
                    e,
                    started,
                    created,
                )
                raise
            finally:
                _in_call.reset(token)
            _record_call(
                model,
                kind,
                destination,
                describe,
                args,
                kwargs,
                result,
                None,
                started,
                created,
            )
            return result

        setattr(model, name, async_wrapper)
        return

    def sync_wrapper(*args: Any, **kwargs: Any) -> Any:
        if _in_call.get():
            return original(*args, **kwargs)
        _guard()
        token = _in_call.set(True)
        started, created = time.perf_counter(), datetime.now(timezone.utc)
        try:
            result = original(*args, **kwargs)
        except BaseException as e:
            _record_call(
                model,
                kind,
                destination,
                describe,
                args,
                kwargs,
                None,
                e,
                started,
                created,
            )
            raise
        finally:
            _in_call.reset(token)
        _record_call(
            model,
            kind,
            destination,
            describe,
            args,
            kwargs,
            result,
            None,
            started,
            created,
        )
        return result

    setattr(model, name, sync_wrapper)


def _wrap_to_langchain(model: Any, destination: Destination) -> None:
    original = getattr(model, "to_langchain", None)
    if original is None:
        return

    def to_langchain(*args: Any, **kwargs: Any) -> Any:
        lc_model = original(*args, **kwargs)
        try:
            from .langchain_callback import UsageCallbackHandler, attach_usage_handler

            attach_usage_handler(
                lc_model,
                UsageCallbackHandler(
                    provider=_provider_name(model),
                    model=_model_name(model),
                    destination=destination,
                ),
            )
        except Exception as e:
            logger.debug(f"Could not attach the usage handler: {e}")
        return lc_model

    setattr(model, "to_langchain", to_langchain)


def govern_model(model: Any, kind: str, provider: Optional[str] = None) -> Any:
    """Apply the egress policy to a freshly built model and instrument it."""
    if provider:
        try:
            setattr(model, _PROVIDER_HINT, str(provider))
        except Exception:
            pass
    destination = destination_for_model(model)
    # Raises LocalOnlyError when local-only mode forbids this destination.
    enforce_destination_blocking(
        destination,
        kind=kind,
        provider=_provider_name(model),
        model_name=_model_name(model),
    )
    try:
        if getattr(model, _INSTALLED_FLAG, False):
            return model
        if kind == "llm":
            _wrap_to_langchain(model, destination)
            _wrap_method(model, "chat_complete", kind, destination, _describe_chat)
            _wrap_method(model, "achat_complete", kind, destination, _describe_chat)
        elif kind == "embedding":
            _wrap_method(model, "embed", kind, destination, _describe_embedding)
            _wrap_method(model, "aembed", kind, destination, _describe_embedding)
        elif kind == "stt":
            _wrap_method(model, "transcribe", kind, destination, _describe_stt)
            _wrap_method(model, "atranscribe", kind, destination, _describe_stt)
        elif kind == "tts":
            _wrap_method(model, "generate_speech", kind, destination, _describe_tts)
            _wrap_method(model, "agenerate_speech", kind, destination, _describe_tts)
        elif kind == "reranker":
            _wrap_method(model, "rerank", kind, destination, _describe_rerank)
            _wrap_method(model, "arerank", kind, destination, _describe_rerank)
        setattr(model, _INSTALLED_FLAG, True)
    except Exception as e:
        # Instrumentation is best effort; the policy check above is not.
        logger.debug(f"Could not instrument a {kind} model: {e}")
    return model


def _make_factory_wrapper(
    original: Callable[..., Any], kind: str
) -> Callable[..., Any]:
    def wrapper(cls: Any, *args: Any, **kwargs: Any) -> Any:
        provider = args[0] if args else kwargs.get("provider")
        return govern_model(original(cls, *args, **kwargs), kind, provider)

    wrapper.__name__ = getattr(original, "__name__", "create")
    wrapper.__doc__ = getattr(original, "__doc__", None)
    setattr(wrapper, _INSTALLED_FLAG, True)
    return wrapper


def is_installed() -> bool:
    from esperanto import AIFactory

    return all(
        getattr(
            getattr(AIFactory.__dict__.get(name), "__func__", None),
            _INSTALLED_FLAG,
            False,
        )
        for name in _FACTORY_METHODS
        if name in AIFactory.__dict__
    )


def install() -> None:
    """Wrap ``AIFactory.create_*``. Safe to call more than once."""
    from esperanto import AIFactory

    for name, (kind, _label) in _FACTORY_METHODS.items():
        current = AIFactory.__dict__.get(name)
        original = getattr(current, "__func__", None)
        if original is None or getattr(original, _INSTALLED_FLAG, False):
            continue
        setattr(AIFactory, name, classmethod(_make_factory_wrapper(original, kind)))


# Config keys from Credential.to_esperanto_config() that may carry a URL.
_URL_CONFIG_KEYS = (
    "base_url",
    "endpoint",
    "endpoint_llm",
    "endpoint_embedding",
    "endpoint_stt",
    "endpoint_tts",
)

_FACTORY_BY_MODEL_TYPE = {
    "language": "create_language",
    "embedding": "create_embedding",
    "speech_to_text": "create_speech_to_text",
    "text_to_speech": "create_text_to_speech",
    "reranker": "create_reranker",
}


async def prepare_model_egress(config: Optional[Dict[str, Any]] = None) -> bool:
    """Read the local-only setting before a model is built.

    Call this from async code right before ``AIFactory.create_*``: it brings
    the cached flag the factory guard uses up to date (and fails closed if
    the setting cannot be read), and resolves the hosts in ``config`` off the
    event loop so the guard does not block on DNS.

    Returns whether local-only mode is on.
    """
    local_only = await refresh_local_only()
    if local_only:
        for key in _URL_CONFIG_KEYS:
            host = host_from_url((config or {}).get(key))
            if host:
                await classify_host(host)
    return local_only


async def check_model_egress(
    model_type: str, provider: str, model_name: str, config: Dict[str, Any]
) -> None:
    """Refuse a provider config that a library will turn into a model.

    For code that resolves ``(provider, model, config)`` and hands it to a
    library (podcast-creator) instead of building the model itself. When
    local-only mode is on the model is built here once, through the guarded
    factory, purely to find out where it would send data.
    """
    if not await prepare_model_egress(config):
        return
    from esperanto import AIFactory

    method = _FACTORY_BY_MODEL_TYPE.get(model_type)
    if method is None:
        raise LocalOnlyError(
            f"Local-only mode is on and the destination of a '{model_type}' "
            "model cannot be determined, so it was refused."
        )
    try:
        getattr(AIFactory, method)(provider.replace("_", "-"), model_name, dict(config))
    except LocalOnlyError:
        raise
    except Exception as e:
        # Fail closed: an endpoint we cannot read is not known to be local.
        raise LocalOnlyError(
            "Local-only mode is on and the destination of "
            f"{describe_model(model_type, provider, model_name)} could not be "
            f"determined ({type(e).__name__}), so it was refused."
        ) from e
