"""Calendar events: an ICS file to download, or a CalDAV calendar.

``build_ics`` writes one RFC 5545 VEVENT. ``caldav_create_event`` PUTs it
into the calendar collection set in Settings, Integrations (Nextcloud,
Fastmail, iCloud with an app password, Radicale, ...), with the password
from the credential system (scope ``caldav``). Google Calendar and Outlook
are reached by importing the ICS file; their APIs are not used.
"""

import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

import httpx

from open_notebook.domain import service_secret
from open_notebook.exceptions import (
    ConfigurationError,
    ExternalServiceError,
    InvalidInputError,
    NetworkError,
)
from open_notebook.integrations.settings import IntegrationSettings
from open_notebook.observability.destinations import destination_for_url
from open_notebook.observability.local_only import enforce_destination
from open_notebook.observability.recorder import PendingEvent, record_event

SECRET_SCOPE = "caldav"
MAX_EVENT_DAYS = 31


def _escape(text: str) -> str:
    return (
        str(text or "")
        .replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace("\r\n", "\\n")
        .replace("\n", "\\n")
        .replace("\r", "")
    )


def _fold(line: str) -> str:
    """Fold a content line at 75 octets (RFC 5545 3.1)."""
    raw = line.encode()
    if len(raw) <= 75:
        return line
    parts: list[str] = []
    current = b""
    for char in line:
        encoded = char.encode()
        if len(current) + len(encoded) > (75 if not parts else 74):
            parts.append(current.decode())
            current = b""
        current += encoded
    parts.append(current.decode())
    return "\r\n ".join(parts)


def _stamp(moment: datetime) -> str:
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def parse_time(value: Any, field: str) -> datetime:
    if isinstance(value, datetime):
        moment = value
    else:
        try:
            moment = datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
        except ValueError as e:
            raise InvalidInputError(
                f"{field} must be an ISO date and time, e.g. 2026-05-01T14:00:00+02:00"
            ) from e
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment


def build_ics(
    title: str,
    start: Any,
    end: Any = None,
    description: str = "",
    location: str = "",
    uid: Optional[str] = None,
) -> Dict[str, str]:
    """Return ``{"uid", "filename", "ics"}`` for one event."""
    title = " ".join((title or "").split())[:200]
    if not title:
        raise InvalidInputError("An event needs a title")
    begins = parse_time(start, "start")
    ends = parse_time(end, "end") if end else begins + timedelta(hours=1)
    if ends <= begins:
        raise InvalidInputError("The event must end after it starts")
    if ends - begins > timedelta(days=MAX_EVENT_DAYS):
        raise InvalidInputError(f"An event can last at most {MAX_EVENT_DAYS} days")
    uid = uid or f"{uuid.uuid4()}@open-notebook"
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//Open Notebook//Agents//EN",
        "CALSCALE:GREGORIAN",
        "BEGIN:VEVENT",
        f"UID:{uid}",
        f"DTSTAMP:{_stamp(datetime.now(timezone.utc))}",
        f"DTSTART:{_stamp(begins)}",
        f"DTEND:{_stamp(ends)}",
        f"SUMMARY:{_escape(title)}",
    ]
    if description:
        lines.append(f"DESCRIPTION:{_escape(description[:5000])}")
    if location:
        lines.append(f"LOCATION:{_escape(location[:300])}")
    lines += ["END:VEVENT", "END:VCALENDAR"]
    safe_name = "".join(c if c.isalnum() else "-" for c in title.lower()).strip("-")
    return {
        "uid": uid,
        "filename": f"{safe_name[:60] or 'event'}.ics",
        "ics": "\r\n".join(_fold(line) for line in lines) + "\r\n",
    }


async def caldav_config() -> Dict[str, str]:
    settings: Any = await IntegrationSettings.get_instance()
    if not settings.caldav_url:
        raise ConfigurationError(
            "No CalDAV calendar is set up. Add its address in Settings, "
            "Integrations, or download the event as an ICS file instead."
        )
    return {
        "url": settings.caldav_url,
        "username": settings.caldav_username or "",
        "password": await service_secret.get_secret(SECRET_SCOPE, "password") or "",
    }


async def caldav_create_event(
    event: Dict[str, str],
    *,
    config: Optional[Dict[str, str]] = None,
    client: Optional[httpx.AsyncClient] = None,
) -> Dict[str, Any]:
    """PUT one event into the CalDAV collection. Returns its URL."""
    from open_notebook.utils.url_validation import validate_url

    config = config or await caldav_config()
    base = config["url"].rstrip("/")
    target = f"{base}/{uuid.uuid5(uuid.NAMESPACE_URL, event['uid'])}.ics"
    try:
        await validate_url(target, "CalDAV")
    except ValueError as e:
        raise InvalidInputError(str(e)) from e
    destination = destination_for_url(target)
    await enforce_destination(
        destination, kind="fetch", provider="caldav", what="the CalDAV calendar"
    )
    auth = (
        httpx.BasicAuth(config["username"], config["password"])
        if config["username"]
        else None
    )
    started = time.perf_counter()
    error: Optional[BaseException] = None
    owned = client is None
    session = client or httpx.AsyncClient(timeout=20.0, follow_redirects=False)
    try:
        response = await session.put(
            target,
            content=event["ics"].encode(),
            headers={
                "Content-Type": "text/calendar; charset=utf-8",
                "If-None-Match": "*",
            },
            auth=auth if auth is not None else httpx.USE_CLIENT_DEFAULT,
        )
        if response.status_code in (401, 403):
            raise ExternalServiceError("The CalDAV server refused the login")
        if response.status_code not in (200, 201, 204):
            raise ExternalServiceError(
                f"The CalDAV server answered {response.status_code}"
            )
    except httpx.HTTPError as e:
        error = e
        raise NetworkError(f"Could not reach the CalDAV server: {e}") from e
    except Exception as e:
        error = e
        raise
    finally:
        if owned:
            await session.aclose()
        record_event(
            PendingEvent(
                kind="fetch",
                provider="caldav",
                feature="calendar",
                dest_host=destination.host,
                dest_is_local=destination.is_local,
                success=error is None,
                error_class=type(error).__name__ if error else None,
                latency_ms=(time.perf_counter() - started) * 1000.0,
                input_payload=event["ics"],
            )
        )
    return {"url": target, "uid": event["uid"]}
