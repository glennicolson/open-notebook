"""How shared things are used (migration 60).

Two tables, both written by the API and read by notebook owners and admins:

- ``share_view_day``: one row per shared thing (a share link, a chat widget,
  a gallery entry) per day, holding only a count. Nothing about the visitor
  is kept: no address, no browser, no cookie, no time of day.
- ``notebook_visit``: one row per (notebook, signed-in user) who opened a
  notebook they do not own: their user id and name, first and last time and
  how many times. Opens closer together than ``VISIT_GAP`` count once.

Comment activity is read straight from the ``comment`` table.

Counting must never break what is being counted: the ``record_*`` functions
log and swallow every error.
"""

from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional, Set

from loguru import logger

from open_notebook.database.repository import ensure_record_id, repo_query

VIEW_KINDS = ("share_link", "widget", "gallery")
VISIT_GAP = timedelta(minutes=30)
MAX_DAYS = 365
DEFAULT_DAYS = 30


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def day_of(moment: Optional[datetime] = None) -> str:
    """The UTC calendar day of ``moment`` (now) as YYYY-MM-DD."""
    return (moment or utcnow()).astimezone(timezone.utc).strftime("%Y-%m-%d")


def clamp_days(days: Optional[int]) -> int:
    if not days or days < 1:
        return DEFAULT_DAYS
    return min(int(days), MAX_DAYS)


def day_range(days: int, today: Optional[date] = None) -> List[str]:
    """The last ``days`` days, oldest first, ending today (UTC)."""
    end = today or utcnow().date()
    return [(end - timedelta(days=n)).isoformat() for n in range(days - 1, -1, -1)]


def _as_datetime(value: Any) -> Optional[datetime]:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if isinstance(value, str) and value:
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    return None


def _day_key(value: Any) -> Optional[str]:
    moment = _as_datetime(value)
    return day_of(moment) if moment else None


def _iso(value: Any) -> Optional[str]:
    moment = _as_datetime(value)
    return moment.isoformat() if moment else None


def _notebook_value(notebook: Optional[str]) -> Any:
    if not notebook:
        return None
    try:
        return ensure_record_id(str(notebook))
    except Exception:
        return None


# --- counting ---------------------------------------------------------------------


async def record_view(
    kind: str,
    target: str,
    notebook: Optional[str] = None,
    now: Optional[datetime] = None,
) -> None:
    """
    Count one view of a share link, chat widget or gallery entry for today.

    ``target`` is the record id of the thing viewed. Never raises.
    """
    if kind not in VIEW_KINDS or not target:
        return
    params = {
        "kind": kind,
        "target": str(target),
        "day": day_of(now),
        "notebook": _notebook_value(notebook),
    }
    try:
        for _ in range(3):
            rows = await repo_query(
                "UPDATE share_view_day SET views += 1 WHERE kind = $kind "
                "AND target = $target AND day = $day RETURN VALUE id",
                params,
            )
            if rows:
                return
            try:
                await repo_query(
                    "CREATE share_view_day SET kind = $kind, target = $target, "
                    "day = $day, notebook = $notebook, views = 1 RETURN NONE",
                    params,
                )
                return
            except Exception as e:
                # Two views at once: the unique index lets one create the row,
                # the other goes round again and adds to it.
                if "already contains" not in str(e).lower():
                    raise
    except Exception as e:
        logger.debug(f"Could not count a view of {kind} {target}: {e}")


async def record_share_link_view(
    link_id: str, notebook: Optional[str] = None, now: Optional[datetime] = None
) -> None:
    """
    Count one opening of a share link, and of the gallery entry it belongs
    to when the link is a published notebook's gallery link. Never raises.
    """
    await record_view("share_link", link_id, notebook, now)
    if not link_id:
        return
    try:
        rows = await repo_query(
            "SELECT VALUE id FROM gallery_entry WHERE share_link = $link LIMIT 1",
            {"link": ensure_record_id(str(link_id))},
        )
    except Exception as e:
        logger.debug(f"Could not look up the gallery entry of {link_id}: {e}")
        return
    if rows:
        await record_view("gallery", str(rows[0]), notebook, now)


async def record_visit(
    notebook_id: str,
    user_id: str,
    user_name: str,
    now: Optional[datetime] = None,
) -> None:
    """Note that a signed-in user opened a notebook. Never raises."""
    if not notebook_id or not user_id:
        return
    now = now or utcnow()
    params: Dict[str, Any] = {
        "notebook": _notebook_value(notebook_id),
        "user": str(user_id),
        "name": (user_name or "")[:120],
        "now": now,
    }
    if params["notebook"] is None:
        return
    try:
        rows = await repo_query(
            "SELECT id, last_at FROM notebook_visit "
            "WHERE notebook = $notebook AND user = $user LIMIT 1",
            params,
        )
        if rows:
            last = _as_datetime(rows[0].get("last_at"))
            counts = last is None or now - last >= VISIT_GAP
            await repo_query(
                "UPDATE $id SET last_at = $now, user_name = $name"
                + (", visits += 1" if counts else "")
                + " RETURN NONE",
                {**params, "id": ensure_record_id(str(rows[0]["id"]))},
            )
            return
        await repo_query(
            "CREATE notebook_visit SET notebook = $notebook, user = $user, "
            "user_name = $name, visits = 1, first_at = $now, last_at = $now "
            "RETURN NONE",
            params,
        )
    except Exception as e:
        logger.debug(f"Could not record a visit to {notebook_id}: {e}")


# --- reading: one notebook -----------------------------------------------------------


async def _views(
    since_day: str, notebook: Optional[str] = None
) -> List[Dict[str, Any]]:
    query = "SELECT kind, target, day, views, notebook FROM share_view_day WHERE day >= $since"
    params: Dict[str, Any] = {"since": since_day}
    if notebook:
        query += " AND notebook = $notebook"
        params["notebook"] = _notebook_value(notebook)
    return [r for r in await repo_query(query, params) if isinstance(r, dict)]


async def _comment_rows(
    since: datetime, notebook: Optional[str] = None
) -> List[Dict[str, Any]]:
    query = "SELECT created, notebook, created_by, parent FROM comment WHERE created >= $since"
    params: Dict[str, Any] = {"since": since}
    if notebook:
        query += " AND notebook = $notebook"
        params["notebook"] = _notebook_value(notebook)
    try:
        return [r for r in await repo_query(query, params) if isinstance(r, dict)]
    except Exception as e:
        logger.debug(f"Could not read comment activity: {e}")
        return []


async def _labels(notebook_id: str) -> Dict[str, Dict[str, str]]:
    """Names of a notebook's share links, widgets and gallery entry."""
    nb = _notebook_value(notebook_id)
    labels: Dict[str, Dict[str, str]] = {}
    for row in await repo_query(
        "SELECT id, label, kind, hint FROM share_link WHERE notebook = $nb", {"nb": nb}
    ):
        labels[str(row["id"])] = {
            "label": str(row.get("label") or ""),
            "detail": f"{row.get('kind') or 'notebook'} · …{row.get('hint') or ''}",
        }
    for row in await repo_query(
        "SELECT id, name FROM client_widget WHERE notebook = $nb", {"nb": nb}
    ):
        labels[str(row["id"])] = {"label": str(row.get("name") or ""), "detail": ""}
    for row in await repo_query(
        "SELECT id, title FROM gallery_entry WHERE notebook = $nb", {"nb": nb}
    ):
        labels[str(row["id"])] = {"label": str(row.get("title") or ""), "detail": ""}
    return labels


async def notebook_usage(
    notebook_id: str, days: Optional[int] = None
) -> Dict[str, Any]:
    """Views of the notebook's shared items, who opened it, and comments."""
    days = clamp_days(days)
    span = day_range(days)
    since_day = span[0]
    since = datetime.fromisoformat(since_day).replace(tzinfo=timezone.utc)

    labels = await _labels(notebook_id)
    per_item: Dict[str, Dict[str, Any]] = {}
    for row in await _views(since_day, notebook_id):
        key = str(row["target"])
        item = per_item.setdefault(
            key,
            {
                "kind": row["kind"],
                "target": key,
                "label": labels.get(key, {}).get("label", ""),
                "detail": labels.get(key, {}).get("detail", ""),
                "total": 0,
                "by_day": Counter(),
            },
        )
        item["total"] += int(row.get("views") or 0)
        item["by_day"][row["day"]] += int(row.get("views") or 0)
    items = []
    views_by_day: Counter = Counter()
    for item in sorted(per_item.values(), key=lambda i: -i["total"]):
        views_by_day.update(item["by_day"])
        items.append(
            {
                **{k: v for k, v in item.items() if k != "by_day"},
                "by_day": [{"day": d, "count": item["by_day"].get(d, 0)} for d in span],
            }
        )

    visitors = [
        {
            "user_id": str(r.get("user")),
            "user_name": str(r.get("user_name") or ""),
            "visits": int(r.get("visits") or 0),
            "first_at": _iso(r.get("first_at")),
            "last_at": _iso(r.get("last_at")),
        }
        for r in await repo_query(
            "SELECT user, user_name, visits, first_at, last_at FROM notebook_visit "
            "WHERE notebook = $nb ORDER BY last_at DESC LIMIT 200",
            {"nb": _notebook_value(notebook_id)},
        )
    ]

    comments = await _comment_rows(since, notebook_id)
    comment_days: Counter = Counter(
        d for d in (_day_key(c.get("created")) for c in comments) if d
    )
    commenters = {str(c["created_by"]) for c in comments if c.get("created_by")}
    return {
        "days": days,
        "items": items,
        "views_by_day": [{"day": d, "count": views_by_day.get(d, 0)} for d in span],
        "total_views": sum(views_by_day.values()),
        "visitors": visitors,
        "comments_by_day": [{"day": d, "count": comment_days.get(d, 0)} for d in span],
        "total_comments": len(comments),
        "threads": sum(1 for c in comments if not c.get("parent")),
        "commenters": len(commenters),
    }


# --- reading: the whole instance (admins) ------------------------------------------------


async def _active_users_by_day(since: datetime) -> Dict[str, Set[str]]:
    active: Dict[str, Set[str]] = defaultdict(set)
    for row in await repo_query(
        "SELECT at, actor FROM audit_event WHERE at >= $since AND actor != NONE",
        {"since": since},
    ):
        day = _day_key(row.get("at"))
        if day and row.get("actor"):
            active[day].add(str(row["actor"]))
    for row in await repo_query(
        "SELECT created, user_id FROM usage_event WHERE created >= $since "
        "AND user_id != NONE",
        {"since": since},
    ):
        day = _day_key(row.get("created"))
        if day and row.get("user_id"):
            active[day].add(str(row["user_id"]))
    for row in await repo_query(
        "SELECT last_at, user FROM notebook_visit WHERE last_at >= $since",
        {"since": since},
    ):
        day = _day_key(row.get("last_at"))
        if day and row.get("user"):
            active[day].add(str(row["user"]))
    return active


async def _notebook_names(ids: Iterable[str]) -> Dict[str, str]:
    wanted = [i for i in dict.fromkeys(ids) if i]
    if not wanted:
        return {}
    rows = await repo_query(
        "SELECT id, name FROM notebook WHERE id IN $ids",
        {"ids": [ensure_record_id(i) for i in wanted]},
    )
    return {str(r["id"]): str(r.get("name") or "") for r in rows}


async def instance_activity(days: Optional[int] = None) -> Dict[str, Any]:
    """Instance-wide activity for admins: counts by day and the busiest notebooks."""
    days = clamp_days(days)
    span = day_range(days)
    since = datetime.fromisoformat(span[0]).replace(tzinfo=timezone.utc)

    views = await _views(span[0])
    views_by_day: Counter = Counter()
    views_by_kind: Counter = Counter()
    per_notebook: Dict[str, Counter] = defaultdict(Counter)
    for row in views:
        count = int(row.get("views") or 0)
        views_by_day[row["day"]] += count
        views_by_kind[row["kind"]] += count
        if row.get("notebook"):
            per_notebook[str(row["notebook"])]["views"] += count

    comments = await _comment_rows(since)
    comments_by_day: Counter = Counter(
        d for d in (_day_key(c.get("created")) for c in comments) if d
    )
    for c in comments:
        if c.get("notebook"):
            per_notebook[str(c["notebook"])]["comments"] += 1

    visits = await repo_query(
        "SELECT notebook, visits, last_at FROM notebook_visit WHERE last_at >= $since",
        {"since": since},
    )
    for v in visits:
        if v.get("notebook"):
            per_notebook[str(v["notebook"])]["visitors"] += 1

    created = await repo_query(
        "SELECT created FROM notebook WHERE created >= $since", {"since": since}
    )
    new_by_day: Counter = Counter(
        d for d in (_day_key(r.get("created")) for r in created) if d
    )

    active = await _active_users_by_day(since)
    everyone: Set[str] = set().union(*active.values()) if active else set()

    ranked = sorted(
        per_notebook.items(),
        key=lambda kv: -(kv[1]["views"] + kv[1]["comments"] + kv[1]["visitors"]),
    )[:10]
    names = await _notebook_names([nb for nb, _ in ranked])

    def series(counter: Counter) -> List[Dict[str, Any]]:
        return [{"day": d, "count": counter.get(d, 0)} for d in span]

    return {
        "days": days,
        "views_by_day": series(views_by_day),
        "comments_by_day": series(comments_by_day),
        "new_notebooks_by_day": series(new_by_day),
        "active_users_by_day": [
            {"day": d, "count": len(active.get(d, set()))} for d in span
        ],
        "totals": {
            "views": sum(views_by_day.values()),
            "share_link_views": views_by_kind.get("share_link", 0),
            "widget_views": views_by_kind.get("widget", 0),
            "gallery_views": views_by_kind.get("gallery", 0),
            "comments": len(comments),
            "new_notebooks": sum(new_by_day.values()),
            "active_users": len(everyone),
            "visitors": len(visits),
        },
        "top_notebooks": [
            {
                "notebook_id": nb,
                "name": names.get(nb, ""),
                "views": counts["views"],
                "comments": counts["comments"],
                "visitors": counts["visitors"],
            }
            for nb, counts in ranked
        ],
    }
