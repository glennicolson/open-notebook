"""Scheduled research: a saved query that runs on a schedule.

A ``research_schedule`` row plus a row in the shared ``schedule`` table
(kind ``research``, ADR-023), whose spec is an interval, a daily or weekly
time, or a cron expression. When it is due the worker runs
``run_scheduled_research``:

- mode ``deep``: a full deep-research run, saved as a note;
- mode ``search``: one web search; the results not already in the notebook
  are written up as a note (and, with ``add_sources``, the first few are
  added as sources, public addresses only).

Then the result is delivered as chosen: always into the notebook, and
optionally as a podcast episode (the briefing code's episode submission),
by email (SMTP) to the listed addresses, and as a ``research.finished``
webhook event (sent to every webhook subscribed to it).
"""

from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Dict, List, Optional

from loguru import logger

from open_notebook.database.repository import ensure_record_id, repo_query
from open_notebook.exceptions import InvalidInputError, NotFoundError
from open_notebook.scheduler import store as schedule_store
from open_notebook.scheduler.spec import validate_spec

DELIVER_DEFAULTS: Dict[str, Any] = {
    "podcast": False,
    "episode_profile": None,
    "email_to": [],
    "add_sources": 0,
}
MAX_SCHEDULES = 50


def _now() -> datetime:
    return datetime.now(timezone.utc)


def clean_deliver(deliver: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    from open_notebook.integrations.email import check_recipients

    merged = {
        **DELIVER_DEFAULTS,
        **{k: v for k, v in (deliver or {}).items() if k in DELIVER_DEFAULTS},
    }
    merged["podcast"] = bool(merged["podcast"])
    merged["episode_profile"] = str(merged["episode_profile"] or "").strip() or None
    to = [str(a) for a in merged.get("email_to") or [] if str(a).strip()]
    merged["email_to"] = check_recipients(to) if to else []
    try:
        merged["add_sources"] = max(0, min(10, int(merged["add_sources"] or 0)))
    except (TypeError, ValueError) as e:
        raise InvalidInputError("add_sources must be a number") from e
    return merged


async def list_schedules(notebook_id: Optional[str] = None) -> List[Dict[str, Any]]:
    if notebook_id:
        return await repo_query(
            "SELECT * FROM research_schedule WHERE notebook = $notebook ORDER BY created ASC",
            {"notebook": ensure_record_id(notebook_id)},
        )
    return await repo_query("SELECT * FROM research_schedule ORDER BY created ASC")


async def get_schedule(schedule_id: str) -> Dict[str, Any]:
    if not str(schedule_id).startswith("research_schedule:"):
        raise NotFoundError("Research schedule not found")
    rows = await repo_query("SELECT * FROM $id", {"id": ensure_record_id(schedule_id)})
    if not rows:
        raise NotFoundError("Research schedule not found")
    return rows[0]


async def next_run_at(schedule_id: str) -> Optional[Any]:
    row = await schedule_store.get_schedule_for(schedule_id)
    return row.get("next_run_at") if row else None


async def save_schedule(
    data: Dict[str, Any],
    schedule_id: Optional[str] = None,
    created_by: Optional[str] = None,
) -> Dict[str, Any]:
    from open_notebook.domain.notebook import Notebook
    from open_notebook.research.service import clean_config

    current = await get_schedule(schedule_id) if schedule_id else {}
    merged = {**current, **{k: v for k, v in data.items() if v is not None}}
    name = str(merged.get("name") or "").strip()[:100]
    query = str(merged.get("query") or "").strip()[:2000]
    if not name or not query:
        raise InvalidInputError("A schedule needs a name and a query")
    notebook_id = str(merged.get("notebook_id") or merged.get("notebook") or "")
    await Notebook.get(notebook_id)
    mode = merged.get("mode") or "deep"
    if mode not in ("deep", "search"):
        raise InvalidInputError("Mode must be 'deep' or 'search'")
    tz_name = str(merged.get("timezone") or "UTC")
    try:
        spec = validate_spec(dict(merged.get("spec") or {}), tz_name)
    except ValueError as e:
        raise InvalidInputError(str(e)) from e
    values = {
        "name": name,
        "notebook": ensure_record_id(notebook_id),
        "query": query,
        "mode": mode,
        "config": clean_config(merged.get("config")),
        "spec": spec,
        "timezone": tz_name,
        "enabled": bool(merged.get("enabled", True)),
        "deliver": clean_deliver(merged.get("deliver")),
        "updated": _now(),
    }
    if schedule_id:
        rows = await repo_query(
            "UPDATE $id MERGE $values RETURN AFTER",
            {"id": ensure_record_id(schedule_id), "values": values},
        )
    else:
        if len(await list_schedules()) >= MAX_SCHEDULES:
            raise InvalidInputError(f"At most {MAX_SCHEDULES} research schedules")
        rows = await repo_query(
            "CREATE research_schedule CONTENT $values",
            {"values": {**values, "created_by": created_by}},
        )
    row = rows[0]
    await schedule_store.upsert_schedule(
        "research",
        str(row["id"]),
        spec,
        tz_name=tz_name,
        enabled=bool(values["enabled"]),
    )
    return row


async def delete_schedule(schedule_id: str) -> None:
    await get_schedule(schedule_id)
    await schedule_store.delete_schedule_for(schedule_id)
    await repo_query("DELETE $id", {"id": ensure_record_id(schedule_id)})


# --- running ---------------------------------------------------------------------------


async def _search_digest(
    schedule: Dict[str, Any],
    search: Optional[Callable[..., Awaitable[List[Any]]]] = None,
) -> tuple[Optional[str], List[Any]]:
    """Mode 'search': a note listing the new results. None when nothing new."""
    from open_notebook.discovery.config import web_search
    from open_notebook.utils.source_dedup import (
        normalize_title,
        normalize_url,
        notebook_source_keys,
    )

    search = search or web_search
    config = schedule.get("config") or {}
    results = await search(schedule["query"], 10, config.get("providers"))
    known_urls, known_titles = await notebook_source_keys(str(schedule["notebook"]))
    fresh = [
        r
        for r in results
        if normalize_url(r.url) not in known_urls
        and normalize_title(r.title) not in known_titles
    ]
    if not fresh:
        return None, []
    lines = [f"New web results for **{schedule['query']}**:", ""]
    for result in fresh:
        snippet = f" — {result.snippet}" if result.snippet else ""
        lines.append(f"- [{result.title}]({result.url}){snippet}")
    return "\n".join(lines), fresh


async def _deliver(
    schedule: Dict[str, Any],
    title: str,
    body: str,
    note_id: str,
    submit_podcast: Optional[Callable[..., Awaitable[Optional[str]]]] = None,
    send_email: Optional[Callable[..., Awaitable[Any]]] = None,
) -> List[str]:
    """Podcast and email. Returns the problems (empty when all went well)."""
    problems: List[str] = []
    deliver = clean_deliver(schedule.get("deliver"))
    notebook_id = str(schedule["notebook"])
    if deliver["podcast"]:
        from open_notebook.briefings.service import (
            DEFAULT_EPISODE_PROFILE,
            _default_submit_podcast,
        )

        try:
            await (submit_podcast or _default_submit_podcast)(
                notebook_id,
                deliver["episode_profile"] or DEFAULT_EPISODE_PROFILE,
                title,
                body,
            )
        except Exception as e:
            problems.append(f"No podcast episode was started: {e}")
    if deliver["email_to"]:
        from open_notebook.integrations.email import send_email as smtp_send

        try:
            await (send_email or smtp_send)(
                deliver["email_to"],
                title,
                f"{body}\n\n--\nSaved in Open Notebook as note {note_id}.",
            )
        except Exception as e:
            problems.append(f"The email was not sent: {e}")
    return problems


async def run_scheduled(
    schedule_id: str,
    *,
    force: bool = False,
    deep_research: Optional[Callable[..., Awaitable[Dict[str, Any]]]] = None,
    search: Optional[Callable[..., Awaitable[List[Any]]]] = None,
    submit_podcast: Optional[Callable[..., Awaitable[Optional[str]]]] = None,
    send_email: Optional[Callable[..., Awaitable[Any]]] = None,
) -> Dict[str, Any]:
    from open_notebook.domain.notebook import Note
    from open_notebook.integrations.webhooks import emit_event
    from open_notebook.research import service

    schedule = await get_schedule(schedule_id)
    if not schedule.get("enabled") and not force:
        return {"status": "disabled"}
    notebook_id = str(schedule["notebook"])
    now = _now()
    status, error, note_id, run_id = "ok", None, None, None
    try:
        title = f"{schedule['name']} - {now.strftime('%Y-%m-%d')}"
        body: Optional[str] = None
        if schedule.get("mode") == "search":
            body, fresh = await _search_digest(schedule, search)
            if body is None:
                status = "skipped"
            else:
                note = Note(title=title, content=body, note_type="ai")
                await note.save()
                await note.add_to_notebook(notebook_id)
                note_id = str(note.id)
                count = clean_deliver(schedule.get("deliver"))["add_sources"]
                if count:
                    from open_notebook.ingest import ingest_source, require_public_link

                    for result in fresh[:count]:
                        try:
                            await require_public_link(result.url)
                            await ingest_source(
                                notebook_id,
                                url=result.url,
                                title=result.title,
                                public_only=True,
                            )
                        except Exception as e:
                            logger.warning(
                                f"Scheduled research: not added {result.url}: {e}"
                            )
                await emit_event(
                    "research.finished",
                    {
                        "schedule_id": schedule_id,
                        "notebook_id": notebook_id,
                        "query": schedule["query"][:500],
                        "note_id": note_id,
                        "results": len(fresh),
                    },
                )
        else:
            run = await service.create_run(
                notebook_id,
                schedule["query"],
                schedule.get("config"),
                schedule_id=schedule_id,
                created_by=schedule.get("created_by"),
            )
            run_id = str(run["id"])
            outcome = await (deep_research or service.run_deep_research)(run_id)
            if outcome.get("status") != "completed":
                raise RuntimeError(
                    outcome.get("error") or f"Research {outcome.get('status')}"
                )
            note_id = outcome.get("note_id")
            body = (await service.get_run(run_id)).get("report") or ""
        if note_id and body:
            problems = await _deliver(
                schedule, title, body, note_id, submit_podcast, send_email
            )
            if problems:
                status, error = "partial", " ".join(problems)
    except Exception as e:
        logger.warning(f"Scheduled research {schedule_id} failed: {e}")
        status, error = "error", str(e)[:500]
    values: Dict[str, Any] = {
        "id": ensure_record_id(schedule_id),
        "now": now,
        "status": status,
        "error": error,
    }
    query = "UPDATE $id SET last_run_at = $now, last_status = $status, last_error = $error, updated = $now"
    if note_id:
        query += ", last_note = $note"
        values["note"] = ensure_record_id(note_id)
    if run_id:
        query += ", last_run = $run"
        values["run"] = ensure_record_id(run_id)
    await repo_query(query, values)
    return {"status": status, "error": error, "note_id": note_id, "run_id": run_id}
