"""Comments and their notifications (migration 58).

A comment is about one thing in one notebook: a note, a source (optionally a
quoted passage of it), a Studio artifact or a chat answer. A root comment
opens a thread; replies point at the root (``parent``). Mentions are user
record ids. Notifications tell people they were mentioned, or that someone
replied in a thread they took part in.

This module only reads and writes rows. Who may do what is decided by the
API (api/routers/comments.py) with api/permissions.py.
"""

from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional, Sequence

from open_notebook.database.repository import ensure_record_id, repo_query
from open_notebook.exceptions import InvalidInputError, NotFoundError

TARGET_KINDS = ("note", "source", "artifact", "chat_message")
MAX_BODY = 10_000
MAX_MENTIONS = 20
EXCERPT_LENGTH = 160


def _now() -> datetime:
    return datetime.now(timezone.utc)


def comment_record(comment_id: str) -> Any:
    """``comment_id`` as a record id of the comment table, else 404."""
    raw = str(comment_id or "").strip()
    if not raw:
        raise NotFoundError("Comment not found")
    if ":" not in raw:
        raw = f"comment:{raw}"
    if not raw.startswith("comment:") or len(raw) <= len("comment:"):
        raise NotFoundError("Comment not found")
    try:
        return ensure_record_id(raw)
    except Exception as e:
        raise NotFoundError("Comment not found") from e


def clean_body(body: str) -> str:
    text = (body or "").strip()
    if not text:
        raise InvalidInputError("A comment cannot be empty.")
    if len(text) > MAX_BODY:
        raise InvalidInputError(f"A comment can be at most {MAX_BODY} characters.")
    return text


def excerpt(body: str) -> str:
    text = " ".join((body or "").split())
    if len(text) <= EXCERPT_LENGTH:
        return text
    return text[: EXCERPT_LENGTH - 1].rstrip() + "…"


def split_chat_target(target_id: str) -> tuple[str, str]:
    """``chat_session:x#message`` → (session id, message id)."""
    session, sep, message = str(target_id or "").partition("#")
    if not sep or not session.strip() or not message.strip():
        raise InvalidInputError(
            "A chat answer is named as '<chat session id>#<message id>'."
        )
    return session.strip(), message.strip()


def _iso(value: Any) -> Optional[str]:
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.isoformat()
    return str(value) if value else None


def to_dict(row: Dict[str, Any]) -> Dict[str, Any]:
    """A comment row as plain values (ids as text, times as ISO strings)."""
    anchor = row.get("anchor")
    return {
        "id": str(row.get("id")),
        "notebook_id": str(row.get("notebook")),
        "target_kind": str(row.get("target_kind")),
        "target_id": str(row.get("target_id")),
        "anchor": anchor if isinstance(anchor, dict) else None,
        "parent_id": str(row["parent"]) if row.get("parent") else None,
        "body": str(row.get("body") or ""),
        "mentions": [str(m) for m in row.get("mentions") or []],
        "created_by": str(row["created_by"]) if row.get("created_by") else None,
        "author_name": str(row.get("author_name") or ""),
        "resolved": bool(row.get("resolved")),
        "resolved_by": str(row["resolved_by"]) if row.get("resolved_by") else None,
        "resolved_at": _iso(row.get("resolved_at")),
        "edited_at": _iso(row.get("edited_at")),
        "created": _iso(row.get("created")),
        "updated": _iso(row.get("updated")),
    }


# --- comments ---------------------------------------------------------------------


async def create_comment(
    *,
    notebook_id: str,
    target_kind: str,
    target_id: str,
    body: str,
    created_by: Optional[str],
    author_name: str,
    anchor: Optional[Dict[str, Any]] = None,
    parent_id: Optional[str] = None,
    mentions: Sequence[str] = (),
) -> Dict[str, Any]:
    if target_kind not in TARGET_KINDS:
        raise InvalidInputError(f"Comments cannot be made on '{target_kind}'.")
    now = _now()
    rows = await repo_query(
        "CREATE comment SET notebook = $notebook, target_kind = $kind, "
        "target_id = $target, anchor = $anchor, parent = $parent, body = $body, "
        "mentions = $mentions, created_by = $created_by, author_name = $author, "
        "resolved = false, created = $now, updated = $now",
        {
            "notebook": ensure_record_id(notebook_id),
            "kind": target_kind,
            "target": str(target_id),
            "anchor": anchor or None,
            "parent": comment_record(parent_id) if parent_id else None,
            "body": clean_body(body),
            "mentions": list(dict.fromkeys(str(m) for m in mentions)),
            "created_by": created_by,
            "author": author_name or "",
            "now": now,
        },
    )
    return to_dict(rows[0])


async def get_comment(comment_id: str) -> Dict[str, Any]:
    rows = await repo_query("SELECT * FROM $id", {"id": comment_record(comment_id)})
    if not rows or not isinstance(rows[0], dict):
        raise NotFoundError("Comment not found")
    return to_dict(rows[0])


async def list_comments(
    notebook_id: str,
    target_kind: Optional[str] = None,
    target_id: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Every comment (roots and replies) of a notebook, oldest first."""
    where = "notebook = $notebook"
    params: Dict[str, Any] = {"notebook": ensure_record_id(notebook_id)}
    if target_kind:
        where += " AND target_kind = $kind"
        params["kind"] = target_kind
    if target_id:
        where += " AND target_id = $target"
        params["target"] = str(target_id)
    rows = await repo_query(
        f"SELECT * FROM comment WHERE {where} ORDER BY created ASC", params
    )
    return [to_dict(r) for r in rows or [] if isinstance(r, dict)]


def group_threads(comments: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Roots with their replies (``replies``), newest thread first."""
    roots: Dict[str, Dict[str, Any]] = {}
    replies: List[Dict[str, Any]] = []
    for c in comments:
        if c["parent_id"]:
            replies.append(c)
        else:
            roots[c["id"]] = {**c, "replies": []}
    for reply in replies:
        root = roots.get(reply["parent_id"])
        if root is not None:
            root["replies"].append(reply)
    return sorted(roots.values(), key=lambda r: r.get("created") or "", reverse=True)


async def update_comment(
    comment_id: str, body: str, mentions: Optional[Sequence[str]] = None
) -> Dict[str, Any]:
    now = _now()
    sets = "body = $body, edited_at = $now, updated = $now"
    params: Dict[str, Any] = {
        "id": comment_record(comment_id),
        "body": clean_body(body),
        "now": now,
    }
    if mentions is not None:
        sets += ", mentions = $mentions"
        params["mentions"] = list(dict.fromkeys(str(m) for m in mentions))
    rows = await repo_query(f"UPDATE $id SET {sets} RETURN AFTER", params)
    if not rows:
        raise NotFoundError("Comment not found")
    return to_dict(rows[0])


async def set_resolved(
    comment_id: str, resolved: bool, by: Optional[str]
) -> Dict[str, Any]:
    now = _now()
    rows = await repo_query(
        "UPDATE $id SET resolved = $resolved, resolved_by = $by, "
        "resolved_at = $at, updated = $now RETURN AFTER",
        {
            "id": comment_record(comment_id),
            "resolved": resolved,
            "by": by if resolved else None,
            "at": now if resolved else None,
            "now": now,
        },
    )
    if not rows:
        raise NotFoundError("Comment not found")
    return to_dict(rows[0])


async def delete_comment(comment_id: str) -> None:
    """Delete a comment; a thread's root takes its replies with it."""
    record = comment_record(comment_id)
    await repo_query(
        "LET $ids = array::concat([$id], (SELECT VALUE id FROM comment WHERE parent = $id));"
        "DELETE notification WHERE comment IN $ids;"
        "DELETE comment WHERE id IN $ids;",
        {"id": record},
    )


async def thread_participants(root_id: str) -> List[str]:
    """Who wrote in a thread (root and replies), as user record ids."""
    record = comment_record(root_id)
    rows = await repo_query(
        "SELECT VALUE created_by FROM comment WHERE id = $id OR parent = $id",
        {"id": record},
    )
    return list(dict.fromkeys(str(r) for r in rows or [] if r))


async def counts_by_target(notebook_id: str) -> List[Dict[str, Any]]:
    """Open and total threads per commented item of a notebook."""
    rows = await repo_query(
        "SELECT target_kind, target_id, count() AS total, "
        "math::sum(IF resolved THEN 0 ELSE 1 END) AS open FROM comment "
        "WHERE notebook = $notebook AND parent = NONE "
        "GROUP BY target_kind, target_id",
        {"notebook": ensure_record_id(notebook_id)},
    )
    return [
        {
            "target_kind": str(r.get("target_kind")),
            "target_id": str(r.get("target_id")),
            "total": int(r.get("total") or 0),
            "open": int(r.get("open") or 0),
        }
        for r in rows or []
        if isinstance(r, dict)
    ]


# --- notifications ------------------------------------------------------------------


async def notify(
    recipients: Dict[str, str],
    comment: Dict[str, Any],
    actor: Optional[str],
    actor_name: str,
) -> int:
    """
    Tell each recipient (user id → ``mention`` or ``reply``) about a comment.
    The author is never told about their own comment.
    """
    rows = [
        {
            "user": user,
            "kind": kind,
            "comment": ensure_record_id(comment["id"]),
            "notebook": ensure_record_id(comment["notebook_id"]),
            "target_kind": comment["target_kind"],
            "target_id": comment["target_id"],
            "actor": actor,
            "actor_name": actor_name or "",
            "excerpt": excerpt(comment["body"]),
            "read": False,
            "created": _now(),
        }
        for user, kind in recipients.items()
        if user and user != actor
    ]
    if rows:
        await repo_query("INSERT INTO notification $rows", {"rows": rows})
    return len(rows)


def _notification(row: Dict[str, Any]) -> Dict[str, Any]:
    comment_id = str(row["comment"]) if row.get("comment") else None
    thread = row.get("thread")
    return {
        "id": str(row.get("id")),
        "kind": str(row.get("kind")),
        "comment_id": comment_id,
        "thread_id": str(thread) if thread else comment_id,
        "notebook_id": str(row["notebook"]) if row.get("notebook") else None,
        "notebook_name": str(row.get("notebook_name") or ""),
        "target_kind": row.get("target_kind"),
        "target_id": row.get("target_id"),
        "actor_name": str(row.get("actor_name") or ""),
        "excerpt": str(row.get("excerpt") or ""),
        "read": bool(row.get("read")),
        "created": _iso(row.get("created")),
    }


async def list_notifications(
    user_id: str, limit: int = 50, unread_only: bool = False
) -> List[Dict[str, Any]]:
    where = "user = $user" + (" AND read = false" if unread_only else "")
    rows = await repo_query(
        "SELECT *, notebook.name AS notebook_name, comment.parent AS thread "
        f"FROM notification WHERE {where} ORDER BY created DESC LIMIT $limit",
        {"user": user_id, "limit": max(1, min(int(limit), 200))},
    )
    return [_notification(r) for r in rows or [] if isinstance(r, dict)]


async def unread_notebooks(user_id: str) -> List[Dict[str, Any]]:
    """Each unread notification's id and notebook (to count what is visible)."""
    rows = await repo_query(
        "SELECT id, notebook FROM notification WHERE user = $user AND read = false",
        {"user": user_id},
    )
    return [r for r in rows or [] if isinstance(r, dict)]


def _notification_record(notification_id: str) -> Any:
    raw = str(notification_id or "").strip()
    if ":" not in raw:
        raw = f"notification:{raw}"
    if not raw.startswith("notification:"):
        raise NotFoundError("Notification not found")
    try:
        return ensure_record_id(raw)
    except Exception as e:
        raise NotFoundError("Notification not found") from e


async def notification_notebook(user_id: str, notification_id: str) -> Optional[str]:
    """The notebook a person's notification is about (404 if not theirs)."""
    rows = await repo_query(
        "SELECT VALUE notebook FROM $id WHERE user = $user",
        {"id": _notification_record(notification_id), "user": user_id},
    )
    if not rows:
        raise NotFoundError("Notification not found")
    return str(rows[0]) if rows[0] else None


async def mark_read(user_id: str, notification_id: str) -> bool:
    record = _notification_record(notification_id)
    rows = await repo_query(
        "UPDATE $id SET read = true WHERE user = $user RETURN AFTER",
        {"id": record, "user": user_id},
    )
    if not rows:
        raise NotFoundError("Notification not found")
    return True


async def mark_all_read(user_id: str) -> None:
    await repo_query(
        "UPDATE notification SET read = true WHERE user = $user AND read = false",
        {"user": user_id},
    )
