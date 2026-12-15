"""Per-notebook briefings: settings, the digest, and the optional episode."""

import asyncio
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Dict, List, Optional

from ai_prompter import Prompter
from loguru import logger

from open_notebook.access import acting_user_id
from open_notebook.database.repository import ensure_record_id, repo_query
from open_notebook.domain.notebook import Note, Notebook
from open_notebook.exceptions import InvalidInputError, NotFoundError
from open_notebook.observability.context import usage_scope
from open_notebook.scheduler import store as schedule_store
from open_notebook.scheduler.spec import validate_spec
from open_notebook.utils.llm_text import generate_text

DEFAULT_EPISODE_PROFILE = "daily_briefing"
MAX_DIGEST_ITEMS = 25
# How much of each new source the digest reads. Few items get more of each
# (a short source is then read whole); many items share DIGEST_CHAR_BUDGET.
EXCERPT_CHARS = 6000
MIN_EXCERPT_CHARS = 1500
DIGEST_CHAR_BUDGET = 60_000

DEFAULTS: Dict[str, Any] = {
    "enabled": False,
    "frequency": "daily",
    "time": "07:00",
    "weekday": 0,
    "timezone": "UTC",
    "skip_when_empty": True,
    "make_podcast": False,
    "episode_profile": None,
    "last_briefing_at": None,
    "last_run_at": None,
    "last_status": "never",
    "last_error": None,
    "last_note": None,
}

Generate = Callable[[str, str], Awaitable[str]]
SubmitPodcast = Callable[..., Awaitable[Optional[str]]]


def _now() -> datetime:
    return datetime.now(timezone.utc)


def briefing_spec(settings: Dict[str, Any]) -> Dict[str, Any]:
    if settings.get("frequency") == "weekly":
        return {
            "kind": "weekly",
            "weekday": int(settings.get("weekday") or 0),
            "time": settings.get("time") or "07:00",
        }
    return {"kind": "daily", "time": settings.get("time") or "07:00"}


async def get_briefing(notebook_id: str) -> Optional[Dict[str, Any]]:
    rows = await repo_query(
        "SELECT * FROM briefing WHERE notebook = $notebook LIMIT 1",
        {"notebook": ensure_record_id(notebook_id)},
    )
    return rows[0] if rows else None


async def get_briefing_by_id(briefing_id: str) -> Dict[str, Any]:
    if not str(briefing_id).startswith("briefing:"):
        raise NotFoundError("Briefing not found")
    rows = await repo_query(
        "SELECT * FROM $id", {"id": ensure_record_id(str(briefing_id))}
    )
    if not rows:
        raise NotFoundError("Briefing not found")
    return rows[0]


async def save_briefing(notebook_id: str, changes: Dict[str, Any]) -> Dict[str, Any]:
    """Create or update a notebook's briefing settings and its schedule."""
    existing = await get_briefing(notebook_id)
    settings = {**DEFAULTS, **(existing or {})}
    for key in (
        "enabled",
        "frequency",
        "time",
        "weekday",
        "timezone",
        "skip_when_empty",
        "make_podcast",
        "episode_profile",
    ):
        if key in changes and changes[key] is not None:
            settings[key] = changes[key]
    if "episode_profile" in changes and not changes["episode_profile"]:
        settings["episode_profile"] = None
    if settings["frequency"] not in ("daily", "weekly"):
        raise InvalidInputError("Frequency must be 'daily' or 'weekly'")
    try:
        spec = validate_spec(briefing_spec(settings), settings["timezone"])
    except ValueError as e:
        raise InvalidInputError(str(e)) from e
    settings["time"] = spec["time"]

    now = _now()
    values = {
        "notebook": ensure_record_id(notebook_id),
        "enabled": bool(settings["enabled"]),
        "frequency": settings["frequency"],
        "time": settings["time"],
        "weekday": int(settings["weekday"] or 0),
        "timezone": settings["timezone"],
        "skip_when_empty": bool(settings["skip_when_empty"]),
        "make_podcast": bool(settings["make_podcast"]),
        "episode_profile": settings["episode_profile"],
        "now": now,
        # Scheduled runs act as the person who made the briefing (ADR-045);
        # one from before accounts is adopted by the next person to change it.
        "created_by": acting_user_id(),
    }
    assignments = (
        "enabled = $enabled, frequency = $frequency, time = $time, "
        "weekday = $weekday, timezone = $timezone, "
        "skip_when_empty = $skip_when_empty, make_podcast = $make_podcast, "
        "episode_profile = $episode_profile, updated = $now, "
        "created_by = created_by OR $created_by"
    )
    if existing:
        rows = await repo_query(
            f"UPDATE $id SET {assignments} RETURN AFTER",
            {**values, "id": ensure_record_id(str(existing["id"]))},
        )
    else:
        # The first briefing covers what is added from now on, not the
        # notebook's whole history.
        rows = await repo_query(
            f"CREATE briefing SET notebook = $notebook, {assignments}, "
            "last_briefing_at = $now, last_status = 'never', created = $now",
            values,
        )
    briefing = rows[0]
    await schedule_store.upsert_schedule(
        "briefing",
        str(briefing["id"]),
        spec,
        tz_name=settings["timezone"],
        enabled=bool(settings["enabled"]),
    )
    return briefing


async def delete_notebook_briefing(notebook_id: str) -> None:
    briefing = await get_briefing(notebook_id)
    if not briefing:
        return
    await schedule_store.delete_schedule_for(str(briefing["id"]))
    await repo_query("DELETE $id", {"id": ensure_record_id(str(briefing["id"]))})


async def new_sources_since(notebook_id: str, since: Optional[datetime]) -> List[dict]:
    """Sources added to the notebook after ``since`` that have text."""
    rows = await repo_query(
        "SELECT in.id AS id, in.title AS title, in.asset.url AS url, "
        "in.created AS created, string::slice(in.full_text ?? '', 0, $chars) AS excerpt "
        "FROM reference WHERE out = $notebook AND in.created > $since "
        "ORDER BY created ASC LIMIT $limit",
        {
            "notebook": ensure_record_id(notebook_id),
            "since": since or datetime(1970, 1, 1, tzinfo=timezone.utc),
            "chars": EXCERPT_CHARS,
            "limit": MAX_DIGEST_ITEMS,
        },
    )
    return [row for row in rows if row.get("id")]


def digest_user_text(items: List[dict]) -> str:
    blocks = []
    # One less than the query reads, so a source cut by the query is marked too.
    share = min(
        EXCERPT_CHARS - 1,
        max(MIN_EXCERPT_CHARS, DIGEST_CHAR_BUDGET // max(1, len(items))),
    )
    for index, item in enumerate(items, start=1):
        excerpt = str(item.get("excerpt") or "").strip() or "(no text extracted yet)"
        if len(excerpt) > share:
            excerpt = excerpt[:share].rstrip() + " […]"
        lines = [f"ITEM {index}", f"Title: {item.get('title') or 'Untitled'}"]
        if item.get("url"):
            lines.append(f"Link: {item['url']}")
        lines.append(f"Excerpt:\n{excerpt}")
        blocks.append("\n".join(lines))
    return "\n\n---\n\n".join(blocks)


async def _default_generate(system_prompt: str, user_text: str) -> str:
    return await generate_text(system_prompt, user_text, "transformation")


async def _default_submit_podcast(
    notebook_id: str, episode_profile: str, episode_name: str, content: str
) -> Optional[str]:
    from open_notebook.podcasts.models import EpisodeProfile

    if not await EpisodeProfile.get_by_name(episode_profile):
        raise InvalidInputError(f"Episode profile '{episode_profile}' not found")

    from surreal_commands import submit_command

    import commands.podcast_commands  # noqa: F401  (registers generate_podcast)

    command_id = await asyncio.to_thread(
        submit_command,
        "open_notebook",
        "generate_podcast",
        {
            "episode_profile": episode_profile,
            "episode_name": episode_name,
            "content": content,
            "notebook_id": notebook_id,
        },
    )
    return str(command_id) if command_id else None


async def run_briefing(
    briefing_id: str,
    *,
    force: bool = False,
    now: Optional[datetime] = None,
    generate: Generate = _default_generate,
    submit_podcast: SubmitPodcast = _default_submit_podcast,
) -> Dict[str, Any]:
    """Write one briefing. ``force`` is "Run now": it ignores ``enabled``.

    With nothing new since the last briefing and ``skip_when_empty`` set (the
    default), no note is written and the period stays open, so the next
    briefing still covers everything since the last one that was written.

    A period starts when the briefing is set up, so that a schedule does not
    begin with the notebook's whole history. "Run now" before any briefing has
    been written is different: the person asked for a briefing of a notebook
    that has sources in it, and "nothing new since a moment ago" is no answer.
    That first one covers what the notebook already holds.
    """
    briefing = await get_briefing_by_id(briefing_id)
    briefing_id = str(briefing["id"])
    notebook_id = str(briefing["notebook"])
    now = now or _now()
    if not briefing.get("enabled") and not force:
        return {"status": "disabled"}

    result: Dict[str, Any] = {"status": "ok", "note_id": None, "items": 0}
    error: Optional[str] = None
    last_briefing_at = briefing.get("last_briefing_at")
    try:
        try:
            notebook = await Notebook.get(notebook_id)
        except NotFoundError:
            # The notebook was deleted: its briefing goes with it.
            await schedule_store.delete_schedule_for(briefing_id)
            await repo_query("DELETE $id", {"id": ensure_record_id(briefing_id)})
            return {"status": "deleted"}
        period_start = last_briefing_at
        if force and not briefing.get("last_note"):
            period_start = None
        items = await new_sources_since(notebook_id, period_start)
        result["items"] = len(items)
        if not items and briefing.get("skip_when_empty", True):
            result["status"] = "skipped"
        else:
            title = f"Briefing - {now.astimezone(_zone(briefing)).strftime('%Y-%m-%d')}"
            if items:
                system_prompt = Prompter(prompt_template="briefing/digest").render(
                    data={
                        "notebook_name": notebook.name,
                        "notebook_description": notebook.description or "",
                        "period_start": _format(period_start, briefing),
                        "period_end": _format(now, briefing),
                        "language": None,
                    }
                )
                with usage_scope(feature="briefing", notebook_id=notebook_id):
                    body = await generate(system_prompt, digest_user_text(items))
            else:
                body = "Nothing new was added to this notebook since the last briefing."
            note = Note(title=title, content=body, note_type="ai")
            await note.save()
            await note.add_to_notebook(notebook_id)
            result["note_id"] = str(note.id)
            last_briefing_at = now

            if briefing.get("make_podcast") and items:
                try:
                    result["podcast_command_id"] = await submit_podcast(
                        notebook_id,
                        briefing.get("episode_profile") or DEFAULT_EPISODE_PROFILE,
                        title,
                        body,
                    )
                except Exception as e:
                    # The note exists; report the episode problem without
                    # losing the briefing.
                    logger.warning(f"Briefing {briefing_id}: no episode: {e}")
                    error = f"The briefing was written, but no episode was started: {e}"
                    result["status"] = "partial"
    except Exception as e:
        logger.warning(f"Briefing {briefing_id} failed: {e}")
        result["status"] = "error"
        error = str(e)
        await _record(briefing_id, now, "error", error, last_briefing_at, None)
        raise

    await _record(
        briefing_id, now, result["status"], error, last_briefing_at, result["note_id"]
    )
    if result["note_id"]:
        from open_notebook.integrations.webhooks import emit_event

        await emit_event(
            "briefing.ready",
            {
                "briefing_id": briefing_id,
                "notebook_id": notebook_id,
                "note_id": result["note_id"],
                "items": result.get("items", 0),
            },
        )
    result["error"] = error
    return result


def _zone(briefing: Dict[str, Any]):
    from open_notebook.scheduler.spec import resolve_timezone

    try:
        return resolve_timezone(briefing.get("timezone") or "UTC")
    except ValueError:
        return timezone.utc


def _format(moment: Any, briefing: Dict[str, Any]) -> str:
    if not isinstance(moment, datetime):
        return "the beginning"
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(_zone(briefing)).strftime("%Y-%m-%d %H:%M")


async def _record(
    briefing_id: str,
    now: datetime,
    status: str,
    error: Optional[str],
    last_briefing_at: Any,
    note_id: Optional[str],
) -> None:
    query = (
        "UPDATE $id SET last_run_at = $now, last_status = $status, "
        "last_error = $error, last_briefing_at = $last_briefing_at, updated = $now"
    )
    values: Dict[str, Any] = {
        "id": ensure_record_id(briefing_id),
        "now": now,
        "status": status,
        "error": error[:500] if error else None,
        "last_briefing_at": last_briefing_at,
    }
    if note_id:
        query += ", last_note = $note"
        values["note"] = ensure_record_id(note_id)
    await repo_query(query, values)
