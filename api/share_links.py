"""
Read-only share links (ADR-029).

A share link opens a read-only page without signing in: a notebook (its
notes, its source list and its finished Studio artifacts), one Studio
artifact, or a snapshot of one chat taken when the link was made. The same
pattern as private podcast feeds (open_notebook/podcasts/feeds.py):

- the token is 256 random bits (``onl_`` + 43 URL-safe characters), shown
  once; the ``share_link`` row (migration 44) is stored under its SHA-256;
- a presented token is looked up by its hash; a revoked, expired or
  malformed one answers 404, the same as one that never existed;
- the page carries ``noindex`` headers and is rate-limited per address
  (api/api_rate_limit.py);
- it shows the one notebook, artifact or chat and nothing else: no source
  text or files, no server paths, no credentials, no other notebook.
"""

import hashlib
import re
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
from urllib.parse import urlsplit

from loguru import logger

from api.models_accounts import (
    SharedArtifact,
    SharedChatMessage,
    SharedNote,
    SharedSource,
    SharedView,
    ShareLinkInfo,
)
from open_notebook.database.repository import ensure_record_id, repo_query
from open_notebook.exceptions import InvalidInputError, NotFoundError

SHARE_TOKEN_PREFIX = "onl_"
_TOKEN_RE = re.compile(r"^onl_[A-Za-z0-9_-]{43}$")
MAX_LINKS_PER_NOTEBOOK = 50
MAX_LABEL_LENGTH = 80
MAX_NOTES = 500
MAX_SOURCES = 1000
MAX_ARTIFACTS = 200
MAX_CHAT_MESSAGES = 500


def is_well_formed_token(token: str) -> bool:
    return bool(_TOKEN_RE.fullmatch(token or ""))


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _as_utc(value: Any) -> Optional[datetime]:
    if not isinstance(value, datetime):
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _short(value: Any) -> str:
    raw = str(value or "")
    return raw.split(":", 1)[1] if raw.startswith("share_link:") else raw


def link_from_row(row: Dict[str, Any]) -> ShareLinkInfo:
    expires = _as_utc(row.get("expires_at"))
    return ShareLinkInfo(
        id=_short(row.get("id")),
        notebook_id=str(row.get("notebook") or ""),
        kind=row.get("kind") or "notebook",
        target_id=row.get("target"),
        label=str(row.get("label") or ""),
        hint=str(row.get("hint") or ""),
        created=_as_utc(row.get("created")),
        created_by=str(row["created_by"]) if row.get("created_by") else None,
        expires_at=expires,
        last_used=_as_utc(row.get("last_used")),
        views=int(row.get("views") or 0),
        expired=expires is not None and expires <= datetime.now(timezone.utc),
    )


async def list_links(notebook_id: str) -> List[ShareLinkInfo]:
    rows = await repo_query(
        "SELECT * FROM share_link WHERE notebook = $nb ORDER BY created DESC",
        {"nb": ensure_record_id(notebook_id)},
    )
    return [link_from_row(r) for r in rows if isinstance(r, dict)]


async def get_link(link_id: str) -> Optional[ShareLinkInfo]:
    rows = await repo_query(
        "SELECT * FROM type::thing('share_link', $id)", {"id": _short(link_id)}
    )
    return link_from_row(rows[0]) if rows and isinstance(rows[0], dict) else None


async def create_link(
    notebook_id: str,
    kind: str,
    target_id: Optional[str],
    label: Optional[str],
    expires_in_days: Optional[int],
    created_by: Optional[str],
    snapshot: Optional[Dict[str, Any]] = None,
) -> tuple[ShareLinkInfo, str]:
    """Create a link; returns it and its token (shown once)."""
    if len(await list_links(notebook_id)) >= MAX_LINKS_PER_NOTEBOOK:
        raise InvalidInputError(
            f"A notebook can have at most {MAX_LINKS_PER_NOTEBOOK} share links."
        )
    text = " ".join((label or "").split())[:MAX_LABEL_LENGTH]
    token = SHARE_TOKEN_PREFIX + secrets.token_urlsafe(32)
    expires = (
        datetime.now(timezone.utc) + timedelta(days=expires_in_days)
        if expires_in_days
        else None
    )
    rows = await repo_query(
        "CREATE type::thing('share_link', $id) SET notebook = $nb, kind = $kind, "
        "target = $target, label = $label, hint = $hint, snapshot = $snapshot, "
        "created_by = $by, expires_at = $expires RETURN AFTER",
        {
            "id": hash_token(token),
            "nb": ensure_record_id(notebook_id),
            "kind": kind,
            "target": target_id,
            "label": text,
            "hint": token[-4:],
            "snapshot": snapshot,
            "by": ensure_record_id(created_by) if created_by else None,
            "expires": expires,
        },
    )
    return link_from_row(rows[0]), token


async def revoke_link(link_id: str) -> None:
    await repo_query(
        "DELETE type::thing('share_link', $id) RETURN NONE", {"id": _short(link_id)}
    )


async def resolve_token(token: str) -> Optional[Dict[str, Any]]:
    """The live link row behind a presented token, or None."""
    if not is_well_formed_token(token):
        return None
    rows = await repo_query(
        "SELECT * FROM type::thing('share_link', $id) "
        "WHERE expires_at = NONE OR expires_at > time::now()",
        {"id": hash_token(token)},
    )
    row = rows[0] if rows and isinstance(rows[0], dict) else None
    if row is None:
        return None
    try:
        await repo_query(
            "UPDATE $id SET views += 1, last_used = time::now() RETURN NONE",
            {"id": ensure_record_id(str(row["id"]))},
        )
    except Exception as e:
        logger.warning(f"Could not count a share link view: {e}")
    return row


# --- what a link shows ----------------------------------------------------------


def _public_url(value: Any) -> Optional[str]:
    """Only a web address someone could open; never a server path."""
    if not isinstance(value, str):
        return None
    parts = urlsplit(value)
    return value if parts.scheme in ("http", "https") and parts.netloc else None


def _artifact(row: Dict[str, Any]) -> SharedArtifact:
    return SharedArtifact(
        id=str(row.get("id")),
        title=row.get("title"),
        type_name=row.get("type_title") or row.get("type_name"),
        format=row.get("output_format"),
        renderer=row.get("renderer"),
        content=row.get("content"),
        created=_as_utc(row.get("created")),
    )


async def _notebook_row(notebook_id: str) -> Dict[str, Any]:
    rows = await repo_query(
        "SELECT name, description FROM $id", {"id": ensure_record_id(notebook_id)}
    )
    if not rows or not isinstance(rows[0], dict):
        raise NotFoundError("Not found")
    return rows[0]


async def build_view(row: Dict[str, Any]) -> SharedView:
    notebook_id = str(row.get("notebook"))
    nb = await _notebook_row(notebook_id)
    kind = row.get("kind") or "notebook"
    view = SharedView(
        kind=kind,
        notebook_name=str(nb.get("name") or ""),
        notebook_description=nb.get("description") or None,
        label=str(row.get("label") or ""),
        expires_at=_as_utc(row.get("expires_at")),
    )
    nb_id = ensure_record_id(notebook_id)
    if kind == "notebook":
        notes = await repo_query(
            "SELECT id, title, content, updated FROM note WHERE id IN "
            "(SELECT VALUE in FROM artifact WHERE out = $nb) "
            f"ORDER BY updated DESC LIMIT {MAX_NOTES}",
            {"nb": nb_id},
        )
        view.notes = [
            SharedNote(
                id=str(n.get("id")),
                title=n.get("title"),
                content=n.get("content"),
                updated=_as_utc(n.get("updated")),
            )
            for n in notes
            if isinstance(n, dict)
        ]
        sources = await repo_query(
            "SELECT id, title, created, asset.url AS url, "
            "(IF asset.url != NONE THEN 'link' ELSE IF asset.file_path != NONE "
            "THEN 'file' ELSE 'text' END) AS kind FROM source WHERE id IN "
            "(SELECT VALUE in FROM reference WHERE out = $nb) "
            f"ORDER BY created DESC LIMIT {MAX_SOURCES}",
            {"nb": nb_id},
        )
        view.sources = [
            SharedSource(
                id=str(s.get("id")),
                title=s.get("title"),
                url=_public_url(s.get("url")),
                kind=s.get("kind"),
            )
            for s in sources
            if isinstance(s, dict)
        ]
        artifacts = await repo_query(
            "SELECT * FROM generated_artifact WHERE notebook = $nb AND "
            f"status = 'completed' ORDER BY created DESC LIMIT {MAX_ARTIFACTS}",
            {"nb": nb_id},
        )
        view.artifacts = [_artifact(a) for a in artifacts if isinstance(a, dict)]
    elif kind == "artifact":
        rows = await repo_query(
            "SELECT * FROM $id WHERE notebook = $nb",
            {"id": ensure_record_id(str(row.get("target"))), "nb": nb_id},
        )
        if not rows or not isinstance(rows[0], dict):
            raise NotFoundError("Not found")
        view.artifacts = [_artifact(rows[0])]
    elif kind == "chat":
        raw_snapshot = row.get("snapshot")
        snapshot: Dict[str, Any] = (
            raw_snapshot if isinstance(raw_snapshot, dict) else {}
        )
        view.chat_title = snapshot.get("title")
        view.messages = [
            SharedChatMessage(role=m["role"], content=str(m.get("content") or ""))
            for m in (snapshot.get("messages") or [])[:MAX_CHAT_MESSAGES]
            if isinstance(m, dict) and m.get("role") in ("human", "ai")
        ]
    return view
