"""The local-only switch: refuse any model or content-processing call whose
destination is not a local address.

State comes from two places:

- ``OPEN_NOTEBOOK_LOCAL_ONLY`` in the environment. When it is on it wins and
  the stored setting cannot turn it off.
- ``local_only_mode`` on the content-settings record, which the UI toggles.

The API and the worker are separate processes, so the stored setting is read
from the database at every async choke point (``refresh_local_only``). The
sync guard that runs when Esperanto builds a model uses the value that read
left behind (``local_only_cached``).

Enforcement fails closed: if the setting cannot be read the call does not
proceed.
"""

import os
from typing import Optional

from loguru import logger

from open_notebook.exceptions import ConfigurationError, DatabaseOperationError

from .destinations import (
    Destination,
    classify_host,
    classify_host_blocking,
    destination_for_url,
    host_from_url,
)

LOCAL_ONLY_ENV = "OPEN_NOTEBOOK_LOCAL_ONLY"
SETTINGS_RECORD_ID = "open_notebook:content_settings"

_OFF_VALUES = frozenset({"", "0", "false", "no", "off"})
_ON_VALUES = frozenset({"1", "true", "yes", "on"})

# Last value read from the database in this process. None until the first read.
_stored_value: Optional[bool] = None

LANGSMITH_DEFAULT_ENDPOINT = "https://api.smith.langchain.com"
# Whether this process turned LangSmith tracing off because of local-only mode.
_tracing_suppressed = False


class LocalOnlyError(ConfigurationError):
    """A call was refused because local-only mode is on.

    A ConfigurationError (HTTP 422, permanent job failure) so existing
    handlers and ``stop_on`` lists treat it correctly; a subclass so callers
    that swallow configuration errors can let this one through.
    """


def find_local_only_error(error: BaseException) -> Optional[LocalOnlyError]:
    """The LocalOnlyError in ``error``'s cause chain, if a library wrapped one."""
    seen: set[int] = set()
    current: Optional[BaseException] = error
    while current is not None and id(current) not in seen:
        if isinstance(current, LocalOnlyError):
            return current
        seen.add(id(current))
        current = current.__cause__ or current.__context__
    return None


def local_only_forced_by_env() -> bool:
    """Whether the environment turns local-only mode on.

    Any value that is not a recognised "off" turns it on, so a typo cannot
    silently leave the switch off.
    """
    raw = os.environ.get(LOCAL_ONLY_ENV)
    if raw is None:
        return False
    value = raw.strip().lower()
    if value in _OFF_VALUES:
        return False
    if value not in _ON_VALUES:
        logger.warning(
            f"{LOCAL_ONLY_ENV}={raw!r} is not a recognised value; "
            "treating it as on. Use true or false."
        )
    return True


async def _load_stored_setting() -> bool:
    """Read ``local_only_mode`` from the settings record."""
    from open_notebook.database.repository import ensure_record_id, repo_query

    result = await repo_query(
        "SELECT * FROM ONLY $record_id",
        {"record_id": ensure_record_id(SETTINGS_RECORD_ID)},
    )
    row = result[0] if isinstance(result, list) and result else result
    if isinstance(row, dict):
        return bool(row.get("local_only_mode"))
    return False


def _langsmith_endpoint() -> str:
    for name in ("LANGSMITH_ENDPOINT", "LANGCHAIN_ENDPOINT"):
        value = os.environ.get(name, "").strip()
        if value:
            return value
    return LANGSMITH_DEFAULT_ENDPOINT


async def _apply_tracing_policy(local_only: bool) -> None:
    """Keep LangSmith tracing from sending prompts off the machine.

    Tracing uploads every prompt and response to the LangSmith endpoint from
    inside LangChain, past the model guards. While local-only mode is on and
    that endpoint is not local, tracing is switched off in this process; it
    comes back when the mode is turned off.
    """
    global _tracing_suppressed
    if not local_only and not _tracing_suppressed:
        return
    try:
        import langsmith
        from langsmith import utils as langsmith_utils
    except ImportError:  # pragma: no cover - langsmith ships with langchain
        return
    if not local_only:
        langsmith.configure(enabled=None)
        _tracing_suppressed = False
        return
    if _tracing_suppressed or not langsmith_utils.tracing_is_enabled():
        return
    endpoint = _langsmith_endpoint()
    host = host_from_url(endpoint) or endpoint
    if await classify_host(host):
        return
    try:
        langsmith.configure(enabled=False)
    except Exception as e:
        raise LocalOnlyError(
            "Local-only mode is on and LangSmith tracing, which would send "
            f"prompts to '{host}', could not be turned off "
            f"({type(e).__name__}). Unset LANGSMITH_TRACING and restart."
        ) from e
    _tracing_suppressed = True
    logger.warning(
        f"Local-only mode is on: LangSmith tracing to '{host}' is switched off "
        "in this process. Unset LANGSMITH_TRACING to remove this warning."
    )


async def refresh_local_only() -> bool:
    """Return whether local-only mode is on, reading the stored setting.

    Raises DatabaseOperationError when the setting cannot be read: the
    caller must not go on to contact a provider without knowing.
    """
    global _stored_value
    if local_only_forced_by_env():
        await _apply_tracing_policy(True)
        return True
    try:
        _stored_value = await _load_stored_setting()
    except Exception as e:
        logger.debug(f"Could not read the local-only setting: {e}")
        raise DatabaseOperationError(
            "Could not verify the local-only setting, so the request was not "
            "sent. Check the database connection and try again."
        ) from e
    await _apply_tracing_policy(_stored_value)
    return _stored_value


def local_only_cached() -> bool:
    """Whether local-only mode is on, without touching the database."""
    return local_only_forced_by_env() or bool(_stored_value)


def remember_stored_value(value: bool) -> None:
    """Record a value this process just wrote to (or read from) the settings."""
    global _stored_value
    _stored_value = bool(value)


def reset_cached_state() -> None:
    """Forget the stored value. For tests."""
    global _stored_value, _tracing_suppressed
    _stored_value = None
    if _tracing_suppressed:
        import langsmith

        langsmith.configure(enabled=None)
        _tracing_suppressed = False


def blocked_error(what: str, host: str) -> LocalOnlyError:
    return LocalOnlyError(
        f"Local-only mode is on: {what} would send data to '{host}', which is "
        "not a local address. Use a provider on this machine or your private "
        "network (for example Ollama or another OpenAI-compatible server), or "
        "turn off local-only mode in Settings → Privacy."
    )


WEB_SEARCH_OFF_MESSAGE = (
    "Local-only mode is on, so web search is off: it would send your question "
    "to search engines on the internet. That holds for a SearXNG on this "
    "machine too, because SearXNG forwards each question to public search "
    "engines. Turn off local-only mode in Settings → Privacy to use it."
)


def web_search_blocked(provider: str, host: str = "") -> LocalOnlyError:
    """The refusal for any web search while local-only mode is on (agents,
    deep research, discovery and chat alike), recorded in the privacy ledger."""
    _record_blocked("fetch", provider, "", host or provider)
    return LocalOnlyError(WEB_SEARCH_OFF_MESSAGE)


def describe_model(kind: str, provider: str, model_name: str) -> str:
    label = f"{provider}/{model_name}" if model_name else provider
    return f"the {kind.replace('_', '-')} model '{label}'"


def _record_blocked(what_kind: str, provider: str, model_name: str, host: str) -> None:
    try:
        from .recorder import PendingEvent, record_event

        record_event(
            PendingEvent(
                kind=what_kind,
                provider=provider,
                model=model_name,
                dest_host=host,
                dest_is_local=False,
                success=False,
                blocked=True,
                error_class=LocalOnlyError.__name__,
            )
        )
    except Exception as e:  # pragma: no cover - recording must never matter
        logger.debug(f"Could not record a blocked call: {e}")


def enforce_destination_blocking(
    destination: Destination, *, kind: str, provider: str, model_name: str = ""
) -> None:
    """Sync guard: raise LocalOnlyError if local-only is on and the
    destination is not local. Resolves the host (blocking) only when
    local-only is on and the host has not been classified yet.
    """
    if not local_only_cached():
        return
    is_local = destination.is_local
    if is_local is None:
        is_local = classify_host_blocking(destination.host)
    if is_local:
        return
    _record_blocked(kind, provider, model_name, destination.host)
    raise blocked_error(describe_model(kind, provider, model_name), destination.host)


async def enforce_destination(
    destination: Destination,
    *,
    kind: str,
    provider: str,
    model_name: str = "",
    what: Optional[str] = None,
) -> None:
    """Async guard: reads the stored setting, then refuses a non-local host."""
    if not await refresh_local_only():
        return
    is_local = destination.is_local
    if is_local is None:
        is_local = await classify_host(destination.host)
    if is_local:
        return
    _record_blocked(kind, provider, model_name, destination.host)
    raise blocked_error(
        what or describe_model(kind, provider, model_name), destination.host
    )


async def guard_outbound_request(request) -> None:
    """httpx request hook: refuse a request to a non-local host in local-only mode.

    Model-list lookups carry no user content, but they do send the API key to
    the provider. In local-only mode nothing may leave for a host that is not
    local, so the request is refused before a connection is opened and the
    refusal is listed in the ledger. A no-op when local-only mode is off.
    """
    from .context import usage_scope

    host = request.url.host or ""
    with usage_scope(feature="model_discovery"):
        await enforce_destination(
            destination_for_url(str(request.url)),
            kind="fetch",
            provider=host,
            what=f"the model list request to '{host}'",
        )


# Pass as ``httpx.AsyncClient(event_hooks=LOCAL_ONLY_REQUEST_HOOKS)``.
LOCAL_ONLY_REQUEST_HOOKS = {"request": [guard_outbound_request]}
