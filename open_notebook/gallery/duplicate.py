"""Copying a notebook (ADR-044).

``duplicate_notebook`` makes a new notebook, owned by the person copying, with
copies of everything in the original:

- its sources, as NEW source records (with their insights, their embedded
  chunks and their tags). An uploaded file is copied to a new name in the
  uploads folder: the copy never points at the original's file, so deleting
  either notebook leaves the other whole;
- its notes (with their embeddings and tags);
- its finished Studio artifacts with every kept version, their files copied
  into the copy's own artifact folder, and the flashcards made from them;
- its settings: description, re-sync policy, chat settings, tags;
- optionally the chats the copier can see, with their message history.

Ids inside notes and artifacts (citations such as ``[source:abc]``) are
rewritten to the copies. What is not copied: shares, share links, the gallery
entry, featured state, feeds, briefings, schedules, widgets, podcast episodes,
the knowledge graph (rebuild it from the copy), review history.

Nothing here reads the request: the caller (api/routers/gallery.py) checks
permissions and passes the new owner, so the work is the same from a route, a
job or a test. If anything fails, everything created so far is removed again,
files included.
"""

import asyncio
import os
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Set

from loguru import logger
from surrealdb import RecordID

from open_notebook.config import UPLOADS_FOLDER
from open_notebook.database.repository import ensure_record_id, repo_query
from open_notebook.exceptions import InvalidInputError, NotFoundError

MAX_NAME_LENGTH = 200
# Fields that belong to the original record, never to a copy.
_DROP = {"id", "command", "owner", "created_by", "last_viewed_at", "in", "out"}


@dataclass
class DuplicateResult:
    notebook_id: str
    name: str
    sources: int = 0
    notes: int = 0
    artifacts: int = 0
    chat_sessions: int = 0
    files: int = 0


@dataclass
class _Journal:
    """What a copy created so far, to undo it on failure."""

    records: List[str] = field(default_factory=list)
    files: List[str] = field(default_factory=list)
    artifact_ids: List[str] = field(default_factory=list)

    async def undo(self) -> None:
        from open_notebook.artifacts import files as artifact_files

        for rid in reversed(self.records):
            try:
                await repo_query("DELETE $id", {"id": ensure_record_id(rid)})
            except Exception as e:  # pragma: no cover - best effort
                logger.warning(f"Could not remove {rid} after a failed copy: {e}")
        for path in self.files:
            try:
                os.unlink(path)
            except OSError:
                pass
        for artifact_id in self.artifact_ids:
            artifact_files.remove_artifact_files(artifact_id)


def _clean(row: Dict[str, Any], drop: Set[str] = _DROP) -> Dict[str, Any]:
    return {k: v for k, v in row.items() if k not in drop and v is not None}


def _remap(text: Any, mapping: Dict[str, str]) -> Any:
    """Rewrite record ids inside text (citations) to their copies."""
    if not isinstance(text, str) or not mapping:
        return text
    from open_notebook.portability.bundle import remap_ids

    return remap_ids(text, mapping)


def _remap_deep(value: Any, mapping: Dict[str, str]) -> Any:
    if isinstance(value, str):
        return mapping.get(value) or _remap(value, mapping)
    if isinstance(value, list):
        return [_remap_deep(v, mapping) for v in value]
    if isinstance(value, dict):
        return {k: _remap_deep(v, mapping) for k, v in value.items()}
    return value


async def _create(
    table: str, data: Dict[str, Any], journal: _Journal, key: Optional[str] = None
) -> str:
    if key is None:
        rows = await repo_query(
            "CREATE type::table($table) CONTENT $data RETURN id",
            {"table": table, "data": data},
        )
    else:
        rows = await repo_query(
            "CREATE type::thing($table, $key) CONTENT $data RETURN id",
            {"table": table, "key": key, "data": data},
        )
    rid = str(rows[0]["id"])
    journal.records.append(rid)
    return rid


async def _relate(source: str, edge: str, target: str, journal: _Journal) -> None:
    rows = await repo_query(
        f"RELATE $source->{edge}->$target RETURN id",
        {"source": ensure_record_id(source), "target": ensure_record_id(target)},
    )
    if rows and isinstance(rows[0], dict) and rows[0].get("id"):
        journal.records.append(str(rows[0]["id"]))


def _claim_upload_copy(original: str) -> str:
    """A fresh, exclusively created file name in the uploads folder."""
    base = os.path.basename(original.replace("\\", "/")).replace("\x00", "")
    stem, extension = os.path.splitext(base)
    stem = (stem.strip(" .") or "file")[:120]
    os.makedirs(UPLOADS_FOLDER, exist_ok=True)
    counter = 1
    while True:
        candidate = f"{stem} (copy{'' if counter == 1 else f' {counter}'}){extension}"
        target = os.path.join(UPLOADS_FOLDER, candidate)
        try:
            os.close(os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644))
            return target
        except FileExistsError:
            counter += 1


async def _copy_upload(path: Optional[str], journal: _Journal) -> Optional[str]:
    """Copy an uploaded file; None when the original is gone."""
    if not path or not os.path.isfile(path):
        return None
    target = _claim_upload_copy(path)
    journal.files.append(target)
    await asyncio.to_thread(shutil.copyfile, path, target)
    return target


def _copy_artifact_files(
    files: List[Dict[str, Any]],
    new_artifact_id: str,
    copied: Dict[str, Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """Copy Studio files into the new artifact's folder, keeping the v<n> layout.

    ``copied`` maps an original relative path to its new record, so versions
    that share a file (a restore) share the copy too.
    """
    from open_notebook.artifacts import files as artifact_files

    result = []
    for record in files or []:
        if not isinstance(record, dict):
            continue
        stored = str(record.get("path") or "")
        if stored in copied:
            result.append(copied[stored])
            continue
        source = artifact_files.resolve_file(record)
        if source is None:
            continue
        parts = Path(stored).parts
        version = parts[1] if len(parts) >= 3 and parts[1].startswith("v") else "v1"
        number = int(version[1:]) if version[1:].isdigit() else 1
        target = artifact_files.version_dir(new_artifact_id, number) / source.name
        shutil.copyfile(source, target)
        new_record = artifact_files.file_record(target, str(record.get("role") or ""))
        copied[stored] = new_record
        result.append(new_record)
    return result


def copy_name(name: str) -> str:
    base = (name or "").strip() or "Notebook"
    return f"{base} (copy)"[:MAX_NAME_LENGTH]


async def duplicate_notebook(
    notebook_id: str,
    owner_user_id: Optional[str],
    *,
    name: Optional[str] = None,
    include_chats: bool = True,
    chat_visible: Optional[Callable[[Optional[str]], bool]] = None,
) -> DuplicateResult:
    """Copy a notebook for ``owner_user_id`` (None: no accounts, or the
    configured admin). ``chat_visible(owner)`` says which chats the copier
    may take along (chats are personal); without it, none are copied."""
    source_nb = ensure_record_id(notebook_id)
    rows = await repo_query("SELECT * FROM $id", {"id": source_nb})
    if not rows or not isinstance(rows[0], dict):
        raise NotFoundError("Notebook not found")
    original = rows[0]
    new_name = " ".join((name or "").split())[:MAX_NAME_LENGTH] or copy_name(
        str(original.get("name") or "")
    )
    owner: Optional[RecordID] = (
        ensure_record_id(owner_user_id) if owner_user_id else None
    )
    journal = _Journal()
    try:
        result = await _duplicate(
            original,
            new_name,
            owner,
            owner_user_id,
            include_chats,
            chat_visible,
            journal,
        )
    except Exception:
        await journal.undo()
        raise
    return result


async def _duplicate(
    original: Dict[str, Any],
    new_name: str,
    owner: Optional[RecordID],
    owner_user_id: Optional[str],
    include_chats: bool,
    chat_visible: Optional[Callable[[Optional[str]], bool]],
    journal: _Journal,
) -> DuplicateResult:
    source_nb = ensure_record_id(str(original["id"]))
    nb_data = _clean(
        original,
        _DROP
        | {
            "featured",
            "featured_at",
            "featured_by",
            "copied_from",
            "created",
            "updated",
        },
    )
    nb_data.update(
        {
            "name": new_name,
            "archived": False,
            "copied_from": str(original["id"]),
            "featured": False,
        }
    )
    if owner is not None:
        nb_data["owner"] = owner
    new_nb = await _create("notebook", nb_data, journal)
    new_nb_id = ensure_record_id(new_nb)
    result = DuplicateResult(notebook_id=new_nb, name=new_name)
    mapping: Dict[str, str] = {str(original["id"]): new_nb}

    # Chat settings (one row per notebook).
    for row in await repo_query(
        "SELECT * FROM notebook_chat_settings WHERE notebook = $nb", {"nb": source_nb}
    ):
        data = _clean(row, _DROP | {"created", "updated"})
        data["notebook"] = new_nb_id
        await _create("notebook_chat_settings", data, journal)

    # Sources, with their files, insights and chunks.
    source_rows = await repo_query(
        "SELECT * FROM source WHERE id INSIDE "
        "(SELECT VALUE in FROM reference WHERE out = $nb)",
        {"nb": source_nb},
    )
    for row in source_rows:
        old_id = str(row["id"])
        data = _clean(row)
        asset = dict(row.get("asset") or {})
        if asset.get("file_path"):
            copied = await _copy_upload(str(asset["file_path"]), journal)
            if copied is not None:
                result.files += 1
            asset["file_path"] = copied
            data["asset"] = {k: v for k, v in asset.items() if v is not None}
        if owner is not None:
            data["owner"] = owner
        if owner_user_id:
            data["created_by"] = owner_user_id
        new_id = await _create("source", data, journal)
        mapping[old_id] = new_id
        await _relate(new_id, "reference", new_nb, journal)
        result.sources += 1
        new_rid = ensure_record_id(new_id)
        for table in ("source_insight", "source_embedding"):
            for child in await repo_query(
                f"SELECT * FROM {table} WHERE source = $id",
                {"id": ensure_record_id(old_id)},
            ):
                child_data = _clean(child)
                child_data["source"] = new_rid
                await _create(table, child_data, journal)

    # Notes.
    note_rows = await repo_query(
        "SELECT * FROM note WHERE id INSIDE "
        "(SELECT VALUE in FROM artifact WHERE out = $nb)",
        {"nb": source_nb},
    )
    for row in note_rows:
        data = _clean(row)
        data["content"] = _remap(row.get("content"), mapping)
        if owner is not None:
            data["owner"] = owner
        new_id = await _create("note", data, journal)
        mapping[str(row["id"])] = new_id
        await _relate(new_id, "artifact", new_nb, journal)
        result.notes += 1

    # Studio artifacts that finished (or failed: their history is useful),
    # their versions and files, and the flashcards made from them.
    artifact_rows = await repo_query(
        "SELECT * FROM generated_artifact WHERE notebook = $nb "
        "AND status INSIDE ['completed', 'failed']",
        {"nb": source_nb},
    )
    for row in artifact_rows:
        old_id = str(row["id"])
        data = _remap_deep(_clean(row), mapping)
        data["notebook"] = new_nb_id
        data["source_ids"] = [
            mapping.get(str(s), str(s)) for s in row.get("source_ids") or []
        ]
        data.pop("files", None)
        if owner_user_id:
            data["created_by"] = owner_user_id
        new_id = await _create("generated_artifact", data, journal)
        journal.artifact_ids.append(new_id)
        mapping[old_id] = new_id
        copied_files: Dict[str, Dict[str, Any]] = {}
        files = await asyncio.to_thread(
            _copy_artifact_files, list(row.get("files") or []), new_id, copied_files
        )
        for version in await repo_query(
            "SELECT * FROM artifact_version WHERE artifact = $id",
            {"id": ensure_record_id(old_id)},
        ):
            vdata = _remap_deep(_clean(version), mapping)
            vdata["artifact"] = ensure_record_id(new_id)
            vdata["files"] = await asyncio.to_thread(
                _copy_artifact_files,
                list(version.get("files") or []),
                new_id,
                copied_files,
            )
            await _create("artifact_version", vdata, journal)
        result.files += len(copied_files)
        await repo_query(
            "UPDATE $id SET files = $files RETURN NONE",
            {"id": ensure_record_id(new_id), "files": files},
        )
        result.artifacts += 1

    for card in await repo_query(
        "SELECT * FROM flashcard WHERE notebook = $nb", {"nb": source_nb}
    ):
        data = _remap_deep(_clean(card), mapping)
        data["notebook"] = new_nb_id
        if card.get("artifact"):
            artifact = mapping.get(str(card["artifact"]))
            if artifact is None:
                continue
            data["artifact"] = ensure_record_id(artifact)
        await _create("flashcard", data, journal)

    # Tags of the notebook, its sources and its notes.
    for old, new in list(mapping.items()):
        if old.split(":", 1)[0] not in ("notebook", "source", "note"):
            continue
        for tag in await repo_query(
            "SELECT VALUE out FROM tagged WHERE in = $id", {"id": ensure_record_id(old)}
        ):
            await _relate(new, "tagged", str(tag), journal)

    if include_chats and chat_visible is not None:
        result.chat_sessions = await _copy_chats(
            source_nb, new_nb, owner, chat_visible, mapping, journal
        )
    return result


async def _copy_chats(
    source_nb: RecordID,
    new_nb: str,
    owner: Optional[RecordID],
    chat_visible: Callable[[Optional[str]], bool],
    mapping: Dict[str, str],
    journal: _Journal,
) -> int:
    from open_notebook.utils.checkpointing import (
        CHECKPOINT_TABLE,
        WRITE_TABLE,
        checkpoint_key,
        write_key,
    )

    sessions = await repo_query(
        "SELECT * FROM chat_session WHERE id INSIDE "
        "(SELECT VALUE in FROM refers_to WHERE out = $nb)",
        {"nb": source_nb},
    )
    copied = 0
    for session in sessions:
        session_owner = str(session["owner"]) if session.get("owner") else None
        if not chat_visible(session_owner):
            continue
        old_id = str(session["id"])
        data = _clean(session)
        if owner is not None:
            data["owner"] = owner
        new_id = await _create("chat_session", data, journal)
        mapping[old_id] = new_id
        await _relate(new_id, "refers_to", new_nb, journal)
        for row in await repo_query(
            f"SELECT * FROM {CHECKPOINT_TABLE} WHERE thread_id = $thread",
            {"thread": old_id},
        ):
            cdata = _clean(row)
            cdata["thread_id"] = new_id
            key = checkpoint_key(
                new_id, str(row.get("checkpoint_ns") or ""), str(row["checkpoint_id"])
            )
            await _create(CHECKPOINT_TABLE, cdata, journal, key=key)
        for row in await repo_query(
            f"SELECT * FROM {WRITE_TABLE} WHERE thread_id = $thread",
            {"thread": old_id},
        ):
            wdata = _clean(row)
            wdata["thread_id"] = new_id
            key = write_key(
                new_id,
                str(row.get("checkpoint_ns") or ""),
                str(row["checkpoint_id"]),
                str(row["task_id"]),
                int(row.get("idx") or 0),
            )
            await _create(WRITE_TABLE, wdata, journal, key=key)
        copied += 1
    return copied


def validate_copy_name(name: Optional[str]) -> Optional[str]:
    if name is None:
        return None
    cleaned = " ".join(name.split())
    if len(cleaned) > MAX_NAME_LENGTH:
        raise InvalidInputError(
            f"A notebook name can be at most {MAX_NAME_LENGTH} characters."
        )
    return cleaned or None
