"""Fire-and-forget writer for usage / egress events.

``record_event`` is the only thing the request path touches: it stamps the
event and puts it on an in-memory queue. A daemon thread with its own event
loop does everything else (sizes, hash, token estimate, DNS classification,
the database write, retention pruning), so recording can neither slow a
request nor fail it. Every error is swallowed and logged at debug.

The text of a prompt is held in memory only long enough to measure it. What
is stored is its length, its byte size and a short hash. Never the text.
"""

import asyncio
import atexit
import hashlib
import os
import queue
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, Iterable, List, Optional

from loguru import logger

from .context import UsageContext, current_usage_context
from .destinations import IN_PROCESS_HOST, UNKNOWN_HOST, classify_host_blocking

USAGE_TABLE = "usage_event"
TRACKING_ENV = "OPEN_NOTEBOOK_USAGE_TRACKING"
DEFAULT_RETENTION_DAYS = 90
MIN_RETENTION_DAYS = 1
MAX_RETENTION_DAYS = 3650
SETTINGS_RECORD_ID = "open_notebook:content_settings"

_OFF_VALUES = frozenset({"0", "false", "no", "off"})

_QUEUE_MAX = 10_000
_BATCH_MAX = 100
_SETTINGS_TTL_SECONDS = 30.0
_PRUNE_INTERVAL_SECONDS = 3600.0
# Text longer than this is not tokenised for the estimate; chars / 4 is used.
_TOKEN_ESTIMATE_MAX_CHARS = 400_000

# Default feature label per kind when no scope and no explicit feature is set.
_DEFAULT_FEATURE = {
    "llm": "llm",
    "embedding": "embedding",
    "tts": "text_to_speech",
    "stt": "speech_to_text",
    "fetch": "source_fetch",
    "extraction": "source_processing",
}


@dataclass
class PendingEvent:
    """An event as the request path sees it. Lives in memory only."""

    kind: str  # llm | embedding | tts | stt | fetch | extraction
    provider: str = ""
    model: str = ""
    feature: Optional[str] = None
    dest_host: str = UNKNOWN_HOST
    dest_is_local: Optional[bool] = None
    success: bool = True
    blocked: bool = False
    error_class: Optional[str] = None
    latency_ms: Optional[float] = None
    input_tokens: Optional[int] = None
    output_tokens: Optional[int] = None
    # Text that was sent / received. Measured, hashed, then dropped.
    input_payload: Any = None
    output_payload: Any = None
    # Size of what was sent when it is not text (an audio file).
    bytes_sent: Optional[int] = None
    notebook_id: Optional[str] = None
    source_id: Optional[str] = None
    note_id: Optional[str] = None
    # The account whose request made the call (None: worker, no accounts).
    user_id: Optional[str] = None
    created: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    def apply_context(self, context: UsageContext) -> None:
        """Fill the attribution fields the caller did not set."""
        self.feature = self.feature or context.feature
        self.notebook_id = self.notebook_id or context.notebook_id
        self.source_id = self.source_id or context.source_id
        self.note_id = self.note_id or context.note_id


def tracking_disabled_by_env() -> bool:
    return os.environ.get(TRACKING_ENV, "").strip().lower() in _OFF_VALUES


def _iter_texts(payload: Any) -> Iterable[str]:
    if payload is None:
        return
    if isinstance(payload, str):
        yield payload
    elif isinstance(payload, (list, tuple)):
        for item in payload:
            yield from _iter_texts(item)
    else:
        yield str(payload)


def _estimate_tokens(texts: List[str]) -> int:
    total_chars = sum(len(t) for t in texts)
    if total_chars == 0:
        return 0
    if total_chars > _TOKEN_ESTIMATE_MAX_CHARS:
        return total_chars // 4
    try:
        from open_notebook.utils.token_utils import token_count

        return sum(token_count(t) for t in texts)
    except Exception:
        return total_chars // 4


def build_row(event: PendingEvent) -> Dict[str, Any]:
    """Turn a pending event into the row that is stored.

    This is where the payload text is reduced to sizes and a hash.
    """
    inputs = list(_iter_texts(event.input_payload))
    outputs = list(_iter_texts(event.output_payload))

    chars_sent = sum(len(t) for t in inputs)
    if event.bytes_sent is not None:
        bytes_sent = int(event.bytes_sent)
    else:
        bytes_sent = sum(len(t.encode("utf-8", "replace")) for t in inputs)

    content_hash: Optional[str] = None
    if inputs:
        digest = hashlib.sha256()
        for text in inputs:
            digest.update(text.encode("utf-8", "replace"))
            digest.update(b"\x00")
        content_hash = digest.hexdigest()[:16]

    estimated = False
    input_tokens = event.input_tokens
    output_tokens = event.output_tokens
    if event.kind in ("llm", "embedding") and not event.blocked:
        if input_tokens is None and inputs:
            input_tokens = _estimate_tokens(inputs)
            estimated = True
        if output_tokens is None and outputs:
            output_tokens = _estimate_tokens(outputs)
            estimated = True

    host = event.dest_host or UNKNOWN_HOST
    is_local = event.dest_is_local
    if is_local is None:
        is_local = classify_host_blocking(host)

    row: Dict[str, Any] = {
        "created": event.created,
        "kind": event.kind,
        "feature": event.feature or _DEFAULT_FEATURE.get(event.kind, event.kind),
        "provider": event.provider or "unknown",
        "model": event.model or "",
        "input_tokens": int(input_tokens or 0),
        "output_tokens": int(output_tokens or 0),
        "tokens_estimated": estimated,
        "latency_ms": round(float(event.latency_ms or 0.0), 1),
        "success": bool(event.success),
        "blocked": bool(event.blocked),
        "dest_host": host,
        "dest_is_local": bool(is_local),
        # In-process models send nothing anywhere.
        "egress": host != IN_PROCESS_HOST and not event.blocked,
        "chars_sent": chars_sent,
        "bytes_sent": bytes_sent,
    }
    # Optional fields are left out rather than stored as null.
    optional = {
        "error_class": event.error_class,
        "content_hash": content_hash,
        "notebook_id": event.notebook_id,
        "source_id": event.source_id,
        "note_id": event.note_id,
        "user_id": event.user_id,
    }
    row.update({k: str(v) for k, v in optional.items() if v})
    return row


class _Writer:
    """Background thread that persists events."""

    def __init__(self) -> None:
        self._queue: "queue.Queue[PendingEvent]" = queue.Queue(maxsize=_QUEUE_MAX)
        self._thread: Optional[threading.Thread] = None
        self._lock = threading.Lock()
        self._idle = threading.Condition()
        self._outstanding = 0
        self._settings: tuple[bool, int] = (True, DEFAULT_RETENTION_DAYS)
        self._settings_read_at = 0.0
        self._pruned_at = 0.0

    def submit(self, event: PendingEvent) -> None:
        self._ensure_thread()
        with self._idle:
            self._outstanding += 1
        try:
            self._queue.put_nowait(event)
        except queue.Full:
            self._done(1)
            logger.debug("Usage event queue is full; dropping an event")

    def flush(self, timeout: float = 5.0) -> bool:
        """Wait until everything submitted so far is written (or dropped)."""
        deadline = time.monotonic() + timeout
        with self._idle:
            while self._outstanding > 0:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return False
                self._idle.wait(remaining)
        return True

    def _done(self, count: int) -> None:
        with self._idle:
            self._outstanding = max(0, self._outstanding - count)
            self._idle.notify_all()

    def _ensure_thread(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._thread = threading.Thread(
                target=self._run, name="usage-event-writer", daemon=True
            )
            self._thread.start()

    def _run(self) -> None:
        loop = asyncio.new_event_loop()
        try:
            while True:
                batch = [self._queue.get()]
                while len(batch) < _BATCH_MAX:
                    try:
                        batch.append(self._queue.get_nowait())
                    except queue.Empty:
                        break
                try:
                    loop.run_until_complete(self._write(batch))
                except Exception as e:
                    logger.debug(f"Could not record {len(batch)} usage event(s): {e}")
                finally:
                    self._done(len(batch))
        finally:  # pragma: no cover - daemon thread, ends with the process
            loop.close()

    async def _load_settings(self, connection: Any) -> tuple[bool, int]:
        now = time.monotonic()
        if now - self._settings_read_at < _SETTINGS_TTL_SECONDS:
            return self._settings
        from open_notebook.database.repository import ensure_record_id

        try:
            result = await connection.query(
                "SELECT * FROM ONLY $record_id",
                {"record_id": ensure_record_id(SETTINGS_RECORD_ID)},
            )
            row = result[0] if isinstance(result, list) and result else result
            row = row if isinstance(row, dict) else {}
            enabled = row.get("usage_tracking_enabled")
            self._settings = (
                True if enabled is None else bool(enabled),
                clamp_retention_days(row.get("usage_retention_days")),
            )
            self._settings_read_at = now
        except Exception as e:
            logger.debug(f"Could not read usage settings, keeping the last ones: {e}")
        return self._settings

    async def _write(self, batch: List[PendingEvent]) -> None:
        # The connection is used directly (not repo_insert / repo_query): those
        # log failures at error level, and a failed usage write must stay quiet.
        from open_notebook.database.repository import db_connection

        async with db_connection() as connection:
            enabled, retention_days = await self._load_settings(connection)
            if not enabled:
                return
            rows = []
            for event in batch:
                try:
                    rows.append(build_row(event))
                except Exception as e:
                    logger.debug(f"Could not build a usage event row: {e}")
            if rows:
                result = await connection.insert(USAGE_TABLE, rows)
                if isinstance(result, str):
                    raise RuntimeError(result)

            now = time.monotonic()
            if now - self._pruned_at >= _PRUNE_INTERVAL_SECONDS:
                self._pruned_at = now
                cutoff = datetime.now(timezone.utc) - timedelta(days=retention_days)
                await connection.query(
                    f"DELETE {USAGE_TABLE} WHERE created < $cutoff",
                    {"cutoff": cutoff},
                )

    def invalidate_settings(self) -> None:
        self._settings_read_at = 0.0


def clamp_retention_days(value: Any) -> int:
    try:
        days = int(value)
    except (TypeError, ValueError):
        return DEFAULT_RETENTION_DAYS
    return max(MIN_RETENTION_DAYS, min(MAX_RETENTION_DAYS, days))


_writer = _Writer()
# When set (tests), events are built and handed to this callable instead of
# being queued for the database.
_sink: Optional[Callable[[Dict[str, Any]], None]] = None


def set_sink(sink: Optional[Callable[[Dict[str, Any]], None]]) -> None:
    global _sink
    _sink = sink


def record_event(event: PendingEvent, context: Optional[UsageContext] = None) -> None:
    """Record ``event``. Never raises and never blocks on I/O."""
    try:
        event.apply_context(context or current_usage_context())
        if not event.user_id:
            from open_notebook.access import acting_user_id

            event.user_id = acting_user_id()
        _count_for_metrics(event)
        if tracking_disabled_by_env():
            return
        if _sink is not None:
            _sink(build_row(event))
            return
        _writer.submit(event)
    except Exception as e:
        logger.debug(f"Could not record a usage event: {e}")


def _count_for_metrics(event: PendingEvent) -> None:
    try:
        from .metrics import observe_model_call

        observe_model_call(event)
    except Exception as e:  # pragma: no cover - metrics must never matter
        logger.debug(f"Could not count a usage event: {e}")


def flush(timeout: float = 5.0) -> bool:
    """Wait for queued events to be written. For tests and shutdown."""
    return _writer.flush(timeout)


def invalidate_settings_cache() -> None:
    """Make the writer re-read the recording settings on its next batch."""
    _writer.invalidate_settings()


atexit.register(lambda: _writer.flush(2.0))
