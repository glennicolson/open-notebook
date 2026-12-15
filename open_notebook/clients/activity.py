"""Jobs that finished since a moment: what the desktop app notifies about.

Three kinds of background work end in something the user waits for: a source
being processed, a podcast episode, a Studio artifact. Each table links its
job (``command``) or carries its own status, so the feed is read from those
tables rather than from the job queue, whose records hold no titles.
"""

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from loguru import logger

from open_notebook.clients.answering import web_path_for
from open_notebook.database.repository import repo_query

FINISHED = ["completed", "failed"]
MAX_EVENTS = 50
# A client that has been asleep for a week does not need every old job.
MAX_LOOKBACK = timedelta(days=2)


def parse_since(value: Optional[str], now: datetime) -> datetime:
    """The start of the window: the client's last `now`, never too old."""
    floor = now - MAX_LOOKBACK
    if not value:
        return now - timedelta(minutes=5)
    try:
        since = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return now - timedelta(minutes=5)
    if since.tzinfo is None:
        since = since.replace(tzinfo=timezone.utc)
    return max(since, floor)


def _iso(value: Any) -> str:
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    return str(value or "")


def _status(value: Any) -> str:
    text = str(value or "").lower()
    return text.rsplit(".", 1)[-1]


async def _rows(query: str, params: Dict[str, Any]) -> List[Dict[str, Any]]:
    try:
        return list(await repo_query(query, params) or [])
    except Exception as e:  # one broken table must not hide the others
        logger.warning(f"Activity feed query failed: {e}")
        return []


async def finished_since(since: datetime) -> List[Dict[str, Any]]:
    """What finished since ``since``, in the notebooks the caller can read."""
    from open_notebook.access import readable_notebook_ids

    readable = await readable_notebook_ids()

    def visible(*notebooks: Any) -> bool:
        if readable is None:
            return True
        return any(str(n) in readable for n in notebooks if n)

    params = {"since": since, "finished": FINISHED, "limit": MAX_EVENTS}
    events: List[Dict[str, Any]] = []
    for row in await _rows(
        "SELECT id, title, command.status AS status, command.updated AS finished, "
        "->reference.out AS notebooks FROM source WHERE command != NONE AND command.updated > $since "
        "AND command.status INSIDE $finished LIMIT $limit",
        params,
    ):
        if not visible(*(row.get("notebooks") or [])):
            continue
        events.append(
            {
                "kind": "source",
                "id": str(row["id"]),
                "title": str(row.get("title") or "Untitled source"),
                "status": _status(row.get("status")),
                "finished_at": _iso(row.get("finished")),
                "web_path": web_path_for(str(row["id"])),
            }
        )
    for row in await _rows(
        "SELECT id, name, notebook, command.status AS status, "
        "command.updated AS finished FROM episode WHERE command != NONE "
        "AND command.updated > $since AND command.status INSIDE $finished "
        "LIMIT $limit",
        params,
    ):
        if not visible(row.get("notebook")):
            continue
        events.append(
            {
                "kind": "podcast",
                "id": str(row["id"]),
                "title": str(row.get("name") or "Podcast episode"),
                "status": _status(row.get("status")),
                "finished_at": _iso(row.get("finished")),
                "web_path": "/podcasts",
            }
        )
    for row in await _rows(
        "SELECT id, title, notebook, status, updated FROM generated_artifact "
        "WHERE updated > $since AND status INSIDE $finished LIMIT $limit",
        params,
    ):
        notebook = str(row.get("notebook") or "")
        if not visible(notebook):
            continue
        events.append(
            {
                "kind": "artifact",
                "id": str(row["id"]),
                "title": str(row.get("title") or "Studio artifact"),
                "status": _status(row.get("status")),
                "finished_at": _iso(row.get("updated")),
                "web_path": web_path_for(notebook) if notebook else "/",
            }
        )
    events.sort(key=lambda e: e["finished_at"])
    return events[-MAX_EVENTS:]
