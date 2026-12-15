"""Outgoing webhooks (ADR-039): signed JSON events with retries and a log.

An event (``source.processed``, ``note.created``, ...) is turned into one
``webhook_delivery`` row per subscribed webhook and a ``deliver_webhook``
background job. The job POSTs the JSON body, signed with HMAC-SHA256, and
retries with backoff; every attempt is kept on the row for the log in
Settings.

Signature: ``X-OpenNotebook-Signature: sha256=<hex>`` where the HMAC key is
the webhook's secret and the message is ``<timestamp>.<raw body>``, with the
timestamp in ``X-OpenNotebook-Timestamp`` (Unix seconds). Receivers should
reject a timestamp more than five minutes old (``verify_signature``).

Safety: the address must be on the public internet unless the operator sets
``OPEN_NOTEBOOK_WEBHOOKS_ALLOW_PRIVATE=true``; it is checked when saved and
again before every attempt (DNS can change). Local-only mode refuses any
non-local address. Payloads carry ids, titles and links, never document
text. Redirects are not followed.
"""

import asyncio
import hashlib
import hmac
import json
import os
import secrets
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Dict, List, Optional

import httpx
from loguru import logger

from open_notebook.database.repository import ensure_record_id, repo_query
from open_notebook.domain import service_secret
from open_notebook.exceptions import InvalidInputError, NotFoundError
from open_notebook.observability.destinations import destination_for_url
from open_notebook.observability.local_only import enforce_destination
from open_notebook.observability.recorder import PendingEvent, record_event
from open_notebook.utils.url_validation import (
    NonPublicAddressError,
    validate_public_url,
)

EVENTS: Dict[str, str] = {
    "source.added": "A source was added to a notebook",
    "source.processed": "A source finished processing",
    "note.created": "A note was created",
    "artifact.ready": "A Studio artifact finished generating",
    "podcast.ready": "A podcast episode is ready",
    "briefing.ready": "A briefing was written",
    "research.finished": "A deep research or scheduled research run finished",
}
TEST_EVENT = "webhook.test"
SECRET_SCOPE = "webhook"
ALLOW_PRIVATE_ENV = "OPEN_NOTEBOOK_WEBHOOKS_ALLOW_PRIVATE"
SIGNATURE_HEADER = "X-OpenNotebook-Signature"
TIMESTAMP_HEADER = "X-OpenNotebook-Timestamp"
# Seconds to wait before attempt 1, 2, 3, 4.
BACKOFF_SECONDS = (0, 10, 60, 300)
ATTEMPT_TIMEOUT_SECONDS = 10.0
MAX_RESPONSE_BYTES = 64 * 1024
MAX_WEBHOOKS = 50
LOG_KEEP = 200

Sleep = Callable[[float], Awaitable[None]]


def _now() -> datetime:
    return datetime.now(timezone.utc)


def allow_private() -> bool:
    return (os.getenv(ALLOW_PRIVATE_ENV) or "").strip().lower() in (
        "1",
        "true",
        "yes",
        "on",
    )


async def check_url(url: str) -> str:
    """Validate a webhook address. Returns it stripped, or raises."""
    from open_notebook.utils.url_validation import validate_url

    url = (url or "").strip()
    if not url.lower().startswith(("https://", "http://")):
        raise InvalidInputError("A webhook address must start with https:// or http://")
    try:
        if allow_private():
            await validate_url(url, "webhook")
        else:
            await validate_public_url(url)
    except NonPublicAddressError as e:
        raise InvalidInputError(
            f"{e} Webhooks may only call public addresses unless the operator "
            f"sets {ALLOW_PRIVATE_ENV}=true."
        ) from e
    except ValueError as e:
        raise InvalidInputError(str(e)) from e
    return url


def check_events(events: List[str]) -> List[str]:
    unknown = [event for event in events if event not in EVENTS]
    if unknown:
        raise InvalidInputError(f"Unknown webhook event: {', '.join(unknown)}")
    if not events:
        raise InvalidInputError("Choose at least one event")
    return list(dict.fromkeys(events))


# --- signing ----------------------------------------------------------------


def sign(secret: str, timestamp: str, body: bytes) -> str:
    digest = hmac.new(
        secret.encode(), timestamp.encode() + b"." + body, hashlib.sha256
    ).hexdigest()
    return f"sha256={digest}"


def verify_signature(
    secret: str,
    timestamp: str,
    body: bytes,
    signature: str,
    tolerance_seconds: int = 300,
    now: Optional[float] = None,
) -> bool:
    """What a receiver does: recompute, compare in constant time, check age."""
    try:
        age = abs((now if now is not None else time.time()) - int(timestamp))
    except (TypeError, ValueError):
        return False
    if age > tolerance_seconds:
        return False
    return hmac.compare_digest(sign(secret, timestamp, body), signature or "")


# --- storage ----------------------------------------------------------------


async def list_webhooks() -> List[Dict[str, Any]]:
    return await repo_query("SELECT * FROM webhook ORDER BY created ASC")


async def get_webhook(webhook_id: str) -> Dict[str, Any]:
    if not str(webhook_id).startswith("webhook:"):
        raise NotFoundError("Webhook not found")
    rows = await repo_query("SELECT * FROM $id", {"id": ensure_record_id(webhook_id)})
    if not rows:
        raise NotFoundError("Webhook not found")
    return rows[0]


async def create_webhook(
    name: str, url: str, events: List[str], created_by: Optional[str] = None
) -> tuple[Dict[str, Any], str]:
    """Create a webhook. Returns the row and its signing secret (shown once)."""
    if len(await list_webhooks()) >= MAX_WEBHOOKS:
        raise InvalidInputError(f"At most {MAX_WEBHOOKS} webhooks can be set up")
    url = await check_url(url)
    events = check_events(events)
    rows = await repo_query(
        "CREATE webhook SET name = $name, url = $url, events = $events, "
        "enabled = true, created_by = $created_by",
        {
            "name": (name or "").strip()[:100] or "Webhook",
            "url": url,
            "events": events,
            "created_by": created_by,
        },
    )
    row = rows[0]
    secret = await rotate_secret(str(row["id"]))
    return row, secret


async def rotate_secret(webhook_id: str) -> str:
    secret = "whsec_" + secrets.token_urlsafe(32)
    await service_secret.set_secret(SECRET_SCOPE, str(webhook_id), secret)
    return secret


async def update_webhook(webhook_id: str, changes: Dict[str, Any]) -> Dict[str, Any]:
    row = await get_webhook(webhook_id)
    values: Dict[str, Any] = {}
    if changes.get("name") is not None:
        values["name"] = str(changes["name"]).strip()[:100] or row["name"]
    if changes.get("url") is not None:
        values["url"] = await check_url(changes["url"])
    if changes.get("events") is not None:
        values["events"] = check_events(list(changes["events"]))
    if changes.get("enabled") is not None:
        values["enabled"] = bool(changes["enabled"])
    if not values:
        return row
    assignments = ", ".join(f"{key} = ${key}" for key in values)
    rows = await repo_query(
        f"UPDATE $id SET {assignments}, updated = time::now() RETURN AFTER",
        {**values, "id": ensure_record_id(webhook_id)},
    )
    if "url" in values and values["url"] != row["url"]:
        # A secret must not follow a new address unless issued again
        # (ADR-027): the receiver at the old address knew it.
        await rotate_secret(webhook_id)
    return rows[0]


async def delete_webhook(webhook_id: str) -> None:
    await get_webhook(webhook_id)
    await repo_query("DELETE $id", {"id": ensure_record_id(webhook_id)})
    await service_secret.set_secret(SECRET_SCOPE, str(webhook_id), None)


async def list_deliveries(webhook_id: str, limit: int = 50) -> List[Dict[str, Any]]:
    await get_webhook(webhook_id)
    return await repo_query(
        "SELECT * FROM webhook_delivery WHERE webhook = $webhook "
        "ORDER BY created DESC LIMIT $limit",
        {"webhook": ensure_record_id(webhook_id), "limit": min(max(limit, 1), 200)},
    )


async def _prune(webhook_id: str) -> None:
    try:
        await repo_query(
            "DELETE (SELECT VALUE id FROM webhook_delivery WHERE webhook = $webhook "
            "ORDER BY created DESC START $keep)",
            {"webhook": ensure_record_id(webhook_id), "keep": LOG_KEEP},
        )
    except Exception as e:  # pragma: no cover - best effort
        logger.debug(f"Could not prune webhook log: {e}")


# --- emitting ---------------------------------------------------------------


async def _default_submit(delivery_id: str) -> None:
    from surreal_commands import submit_command

    await asyncio.to_thread(
        submit_command,
        "open_notebook",
        "deliver_webhook",
        {"delivery_id": delivery_id},
    )


async def emit_event(
    event: str,
    data: Dict[str, Any],
    submit: Callable[[str], Awaitable[None]] = _default_submit,
) -> List[str]:
    """Queue ``event`` for every enabled webhook subscribed to it.

    Never raises: an event is a side effect of something that already
    happened, and a webhook problem must not undo or fail it. Returns the ids
    of the queued deliveries.
    """
    queued: List[str] = []
    try:
        hooks = await repo_query(
            "SELECT id, created_by FROM webhook WHERE enabled = true "
            "AND events CONTAINS $event",
            {"event": event},
        )
        for hook in hooks:
            if not await _may_receive(hook.get("created_by"), data):
                # Its creator cannot read what this event is about (ADR-045).
                continue
            rows = await repo_query(
                "CREATE webhook_delivery SET webhook = $webhook, event = $event, "
                "delivery_id = $delivery_id, payload = $payload, status = 'pending'",
                {
                    "webhook": ensure_record_id(str(hook["id"])),
                    "event": event,
                    "delivery_id": str(uuid.uuid4()),
                    "payload": data,
                },
            )
            delivery_id = str(rows[0]["id"])
            try:
                await submit(delivery_id)
                queued.append(delivery_id)
            except Exception as e:
                logger.warning(f"Webhook delivery {delivery_id} not queued: {e}")
                await _finish(delivery_id, "failed", [{"error": f"Not queued: {e}"}])
    except Exception as e:
        logger.warning(f"Webhook event {event} not emitted: {e}")
    return queued


async def _may_receive(created_by: Optional[str], data: Dict[str, Any]) -> bool:
    """Whether the webhook's creator may hear about the event (ADR-045)."""
    try:
        from api.run_as import webhook_may_receive
    except ImportError:  # pragma: no cover - the API package is always present
        return True
    return await webhook_may_receive(created_by, data)


def emit_event_soon(event: str, data: Dict[str, Any]) -> None:
    """Fire-and-forget ``emit_event`` from code that cannot await it."""
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return
    task = loop.create_task(emit_event(event, data))
    _background.add(task)
    task.add_done_callback(_background.discard)


_background: set = set()


# --- delivering -------------------------------------------------------------


def _body(delivery: Dict[str, Any]) -> bytes:
    created = delivery.get("created")
    return json.dumps(
        {
            "id": delivery.get("delivery_id"),
            "event": delivery.get("event"),
            "created": created.isoformat()
            if isinstance(created, datetime)
            else str(created or _now().isoformat()),
            "data": delivery.get("payload") or {},
        },
        separators=(",", ":"),
        default=str,
    ).encode()


async def attempt(
    url: str,
    secret: str,
    event: str,
    delivery_id: str,
    body: bytes,
    client: Optional[httpx.AsyncClient] = None,
) -> Dict[str, Any]:
    """One POST. Returns the attempt record: status code or error, timing.

    ``retry`` in the record says whether another attempt could help.
    """
    from open_notebook.utils.safe_http import safe_post

    started = time.perf_counter()
    record: Dict[str, Any] = {"at": _now().isoformat()}
    destination = destination_for_url(url)
    error: Optional[BaseException] = None
    try:
        await enforce_destination(
            destination, kind="fetch", provider="webhook", what="the webhook"
        )
        await check_url(url)
        timestamp = str(int(time.time()))
        response = await safe_post(
            url,
            "Webhook",
            client=client,
            content=body,
            headers={
                "Content-Type": "application/json",
                "X-OpenNotebook-Event": event,
                "X-OpenNotebook-Delivery": delivery_id,
                TIMESTAMP_HEADER: timestamp,
                SIGNATURE_HEADER: sign(secret, timestamp, body),
            },
            max_bytes=MAX_RESPONSE_BYTES,
            allow_statuses=tuple(range(400, 600)),
            timeout=ATTEMPT_TIMEOUT_SECONDS,
        )
        record["status_code"] = response.status_code
        record["ok"] = 200 <= response.status_code < 300
        record["retry"] = not record["ok"] and (
            response.status_code >= 500 or response.status_code in (408, 429)
        )
    except InvalidInputError as e:
        error = e
        record.update(ok=False, retry=False, error=str(e)[:300])
    except Exception as e:
        from open_notebook.observability.local_only import LocalOnlyError

        error = e
        record.update(
            ok=False, retry=not isinstance(e, LocalOnlyError), error=str(e)[:300]
        )
    record["duration_ms"] = round((time.perf_counter() - started) * 1000.0, 1)
    record_event(
        PendingEvent(
            kind="fetch",
            provider="webhook",
            feature="webhook",
            dest_host=destination.host,
            dest_is_local=destination.is_local,
            success=bool(record.get("ok")),
            error_class=type(error).__name__ if error else None,
            latency_ms=record["duration_ms"],
            input_payload=body.decode(errors="replace"),
        )
    )
    return record


async def _finish(
    delivery_id: str, status: str, attempts: List[Dict[str, Any]]
) -> None:
    await repo_query(
        "UPDATE $id SET status = $status, attempts = $attempts, updated = time::now()",
        {"id": ensure_record_id(delivery_id), "status": status, "attempts": attempts},
    )


async def deliver(
    delivery_id: str,
    *,
    client: Optional[httpx.AsyncClient] = None,
    sleep: Sleep = asyncio.sleep,
    backoff: tuple = BACKOFF_SECONDS,
) -> Dict[str, Any]:
    """Deliver one queued event, retrying with backoff. Returns the row."""
    rows = await repo_query("SELECT * FROM $id", {"id": ensure_record_id(delivery_id)})
    if not rows:
        raise NotFoundError("Delivery not found")
    delivery = rows[0]
    webhook_id = str(delivery["webhook"])
    try:
        hook = await get_webhook(webhook_id)
    except NotFoundError:
        await _finish(delivery_id, "failed", [{"error": "The webhook was deleted"}])
        return {**delivery, "status": "failed"}
    secret = await service_secret.get_secret(SECRET_SCOPE, webhook_id)
    attempts: List[Dict[str, Any]] = list(delivery.get("attempts") or [])
    status = "failed"
    if not secret:
        attempts.append({"at": _now().isoformat(), "ok": False, "error": "No secret"})
    elif not hook.get("enabled", True):
        attempts.append({"at": _now().isoformat(), "ok": False, "error": "Disabled"})
    else:
        body = _body(delivery)
        for index, wait in enumerate(backoff):
            if wait:
                await sleep(wait)
            result = await attempt(
                hook["url"],
                secret,
                str(delivery["event"]),
                str(delivery["delivery_id"]),
                body,
                client=client,
            )
            result["attempt"] = index + 1
            attempts.append(result)
            await _finish(delivery_id, "pending", attempts)
            if result.get("ok"):
                status = "delivered"
                break
            if not result.get("retry"):
                break
    await _finish(delivery_id, status, attempts)
    await repo_query(
        "UPDATE $id SET last_status = $status, last_delivery_at = time::now()",
        {"id": ensure_record_id(webhook_id), "status": status},
    )
    await _prune(webhook_id)
    return {**delivery, "status": status, "attempts": attempts}


async def send_test(
    webhook_id: str, client: Optional[httpx.AsyncClient] = None
) -> Dict[str, Any]:
    """Send one ``webhook.test`` event now (one attempt) and log it."""
    hook = await get_webhook(webhook_id)
    secret = await service_secret.get_secret(SECRET_SCOPE, webhook_id)
    if not secret:
        secret = await rotate_secret(webhook_id)
    delivery_key = str(uuid.uuid4())
    payload = {"message": "Test event from Open Notebook", "webhook": hook["name"]}
    rows = await repo_query(
        "CREATE webhook_delivery SET webhook = $webhook, event = $event, "
        "delivery_id = $delivery_id, payload = $payload, status = 'pending'",
        {
            "webhook": ensure_record_id(webhook_id),
            "event": TEST_EVENT,
            "delivery_id": delivery_key,
            "payload": payload,
        },
    )
    delivery = rows[0]
    result = await attempt(
        hook["url"], secret, TEST_EVENT, delivery_key, _body(delivery), client=client
    )
    result["attempt"] = 1
    status = "delivered" if result.get("ok") else "failed"
    await _finish(str(delivery["id"]), status, [result])
    return {"status": status, **result}
