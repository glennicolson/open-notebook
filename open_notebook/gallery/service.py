"""Featured notebooks and the gallery (ADR-044).

Two ways to show a notebook to more people than its shares:

- **Featured** (``notebook.featured``): everyone signed in on this instance may
  open it read-only (api/permissions.py gives them the viewer role). Featured
  notebooks are reached from the Gallery page; they do not join anyone's own
  notebook list or default search scope.
- **Published** (a ``gallery_entry``): listed on the public gallery page, which
  needs no login and is off until an admin turns it on
  (``gallery_settings:main``). Each entry opens through a read-only share link
  of its own (api/share_links.py), whose token is kept on the entry so the
  page can link to it; revoking that link takes the entry off the page.

Admins curate entries: pin, hide, reorder, remove.
"""

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from open_notebook.database.repository import ensure_record_id, repo_query
from open_notebook.exceptions import InvalidInputError, NotFoundError

SETTINGS_ID = "gallery_settings:main"
MAX_TITLE_LENGTH = 120
MAX_SUMMARY_LENGTH = 1000
MAX_GALLERY_TITLE = 80
MAX_FEATURED = 500
MAX_ENTRIES = 500


def _iso(value: Any) -> Optional[str]:
    if isinstance(value, datetime):
        stamp = value if value.tzinfo else value.replace(tzinfo=timezone.utc)
        return stamp.isoformat()
    return str(value) if value else None


def _text(value: Optional[str], limit: int, what: str) -> str:
    cleaned = " ".join((value or "").split()) if what == "title" else (value or "")
    cleaned = cleaned.strip()
    if len(cleaned) > limit:
        raise InvalidInputError(f"The {what} can be at most {limit} characters.")
    return cleaned


# --- featured -------------------------------------------------------------------


async def set_featured(notebook_id: str, featured: bool, by: Optional[str]) -> None:
    rows = await repo_query(
        "UPDATE $id SET featured = $featured, "
        "featured_at = IF $featured THEN time::now() ELSE NONE END, "
        "featured_by = IF $featured THEN $by ELSE NONE END RETURN id",
        {"id": ensure_record_id(notebook_id), "featured": featured, "by": by},
    )
    if not rows:
        raise NotFoundError("Notebook not found")


async def is_featured(notebook_id: str) -> bool:
    rows = await repo_query(
        "SELECT VALUE featured FROM $id", {"id": ensure_record_id(notebook_id)}
    )
    return bool(rows and rows[0])


async def featured_notebook_ids() -> List[str]:
    rows = await repo_query("SELECT VALUE id FROM notebook WHERE featured = true")
    return [str(r) for r in rows or []]


async def _owner_names(owner_ids: List[str]) -> Dict[str, str]:
    ids = [ensure_record_id(o) for o in dict.fromkeys(owner_ids) if o]
    if not ids:
        return {}
    rows = await repo_query(
        "SELECT id, username, display_name FROM user WHERE id INSIDE $ids",
        {"ids": ids},
    )
    return {
        str(r["id"]): str(r.get("display_name") or r.get("username") or "")
        for r in rows or []
        if isinstance(r, dict)
    }


async def list_featured() -> List[Dict[str, Any]]:
    rows = await repo_query(
        "SELECT id, name, description, owner, featured_at, copied_from, "
        "count(<-reference.in) AS source_count, count(<-artifact.in) AS note_count "
        f"FROM notebook WHERE featured = true ORDER BY featured_at DESC "
        f"LIMIT {MAX_FEATURED}"
    )
    rows = [r for r in rows or [] if isinstance(r, dict)]
    names = await _owner_names([str(r["owner"]) for r in rows if r.get("owner")])
    return [
        {
            "notebook_id": str(r["id"]),
            "name": str(r.get("name") or ""),
            "description": str(r.get("description") or ""),
            "owner_name": names.get(str(r.get("owner") or ""), ""),
            "featured_at": _iso(r.get("featured_at")),
            "source_count": int(r.get("source_count") or 0),
            "note_count": int(r.get("note_count") or 0),
        }
        for r in rows
    ]


# --- gallery entries ---------------------------------------------------------------


def _entry(row: Dict[str, Any], names: Dict[str, str]) -> Dict[str, Any]:
    raw_id = str(row.get("id") or "")
    return {
        "id": raw_id,
        "notebook_id": str(row.get("notebook") or ""),
        "notebook_name": str(row.get("notebook_name") or ""),
        "title": str(row.get("title") or "") or str(row.get("notebook_name") or ""),
        "summary": str(row.get("summary") or ""),
        "pinned": bool(row.get("pinned")),
        "hidden": bool(row.get("hidden")),
        "position": int(row.get("position") or 0),
        "published_by": names.get(str(row.get("created_by") or ""), ""),
        "published_at": _iso(row.get("created")),
        "link_alive": bool(row.get("link_alive")),
        "token": row.get("token"),
    }


_ENTRY_SELECT = (
    "SELECT *, notebook.name AS notebook_name, "
    "(share_link != NONE AND share_link.id != NONE AND "
    "(share_link.expires_at = NONE OR share_link.expires_at > time::now())) "
    "AS link_alive FROM gallery_entry"
)
_ENTRY_ORDER = " ORDER BY pinned DESC, position ASC, created DESC"


async def list_entries(include_hidden: bool) -> List[Dict[str, Any]]:
    where = "" if include_hidden else " WHERE hidden = false"
    rows = await repo_query(f"{_ENTRY_SELECT}{where}{_ENTRY_ORDER} LIMIT {MAX_ENTRIES}")
    rows = [r for r in rows or [] if isinstance(r, dict)]
    names = await _owner_names(
        [str(r["created_by"]) for r in rows if r.get("created_by")]
    )
    return [_entry(r, names) for r in rows]


async def get_entry_for(notebook_id: str) -> Optional[Dict[str, Any]]:
    rows = await repo_query(
        f"{_ENTRY_SELECT} WHERE notebook = $nb LIMIT 1",
        {"nb": ensure_record_id(notebook_id)},
    )
    if not rows or not isinstance(rows[0], dict):
        return None
    names = await _owner_names([str(rows[0].get("created_by") or "")])
    return _entry(rows[0], names)


async def get_entry(entry_id: str) -> Dict[str, Any]:
    eid = _entry_record(entry_id)
    rows = await repo_query(f"{_ENTRY_SELECT} WHERE id = $id", {"id": eid})
    if not rows or not isinstance(rows[0], dict):
        raise NotFoundError("Gallery entry not found")
    return _entry(rows[0], {})


def _entry_record(entry_id: str) -> Any:
    raw = (entry_id or "").strip()
    if not raw.startswith("gallery_entry:"):
        raw = f"gallery_entry:{raw}"
    try:
        return ensure_record_id(raw)
    except Exception as e:
        raise NotFoundError("Gallery entry not found") from e


async def publish(
    notebook_id: str,
    title: Optional[str],
    summary: Optional[str],
    link_id: str,
    token: str,
    by: Optional[str],
) -> Dict[str, Any]:
    """Create the notebook's entry (the caller made its share link)."""
    await repo_query(
        "CREATE gallery_entry SET notebook = $nb, share_link = $link, token = $link_token, "
        "title = $title, summary = $summary, created_by = $by",
        {
            "nb": ensure_record_id(notebook_id),
            "link": ensure_record_id(f"share_link:{link_id}"),
            "link_token": token,
            "title": _text(title, MAX_TITLE_LENGTH, "title"),
            "summary": _text(summary, MAX_SUMMARY_LENGTH, "summary"),
            "by": by,
        },
    )
    entry = await get_entry_for(notebook_id)
    assert entry is not None
    return entry


async def update_entry_text(
    notebook_id: str, title: Optional[str], summary: Optional[str]
) -> Optional[Dict[str, Any]]:
    params: Dict[str, Any] = {"nb": ensure_record_id(notebook_id)}
    sets = ["updated = time::now()"]
    if title is not None:
        params["title"] = _text(title, MAX_TITLE_LENGTH, "title")
        sets.append("title = $title")
    if summary is not None:
        params["summary"] = _text(summary, MAX_SUMMARY_LENGTH, "summary")
        sets.append("summary = $summary")
    await repo_query(
        f"UPDATE gallery_entry SET {', '.join(sets)} WHERE notebook = $nb", params
    )
    return await get_entry_for(notebook_id)


async def curate(
    entry_id: str,
    pinned: Optional[bool] = None,
    hidden: Optional[bool] = None,
    position: Optional[int] = None,
) -> Dict[str, Any]:
    eid = _entry_record(entry_id)
    await get_entry(entry_id)
    params: Dict[str, Any] = {"id": eid}
    sets = ["updated = time::now()"]
    for name, value in (("pinned", pinned), ("hidden", hidden), ("position", position)):
        if value is not None:
            params[name] = value
            sets.append(f"{name} = ${name}")
    await repo_query(f"UPDATE $id SET {', '.join(sets)}", params)
    return await get_entry(entry_id)


async def remove_entry(entry_id: str) -> Optional[str]:
    """Delete an entry; returns its share link id (to revoke) if any."""
    eid = _entry_record(entry_id)
    rows = await repo_query("SELECT share_link FROM $id", {"id": eid})
    if not rows:
        raise NotFoundError("Gallery entry not found")
    link = rows[0].get("share_link") if isinstance(rows[0], dict) else None
    await repo_query("DELETE $id", {"id": eid})
    return str(link).split(":", 1)[1] if link else None


async def remove_entry_for(notebook_id: str) -> Optional[str]:
    entry = await get_entry_for(notebook_id)
    if entry is None:
        return None
    return await remove_entry(entry["id"])


# --- settings ----------------------------------------------------------------------


async def get_settings() -> Dict[str, Any]:
    rows = await repo_query("SELECT * FROM $id", {"id": ensure_record_id(SETTINGS_ID)})
    row = rows[0] if rows and isinstance(rows[0], dict) else {}
    return {
        "public_enabled": bool(row.get("public_enabled")),
        "title": str(row.get("title") or ""),
    }


async def update_settings(
    public_enabled: Optional[bool], title: Optional[str]
) -> Dict[str, Any]:
    current = await get_settings()
    values = {
        "public_enabled": current["public_enabled"]
        if public_enabled is None
        else public_enabled,
        "title": current["title"]
        if title is None
        else _text(title, MAX_GALLERY_TITLE, "title"),
    }
    await repo_query(
        "UPSERT $id SET public_enabled = $public_enabled, title = $title, "
        "updated = time::now()",
        {"id": ensure_record_id(SETTINGS_ID), **values},
    )
    return await get_settings()


async def public_gallery() -> Optional[Dict[str, Any]]:
    """What the public page shows, or None while it is off."""
    settings = await get_settings()
    if not settings["public_enabled"]:
        return None
    entries = [e for e in await list_entries(False) if e["link_alive"] and e["token"]]
    return {"title": settings["title"], "entries": entries}
