"""Tags, collections and notebook merging: working across notebooks.

Tags are shared by notebooks, sources and notes (`tagged` edges). Collections
are named groups of notebooks (`in_collection` edges); they are the folders of
the sidebar and nest through `parent` (migration 59, ADR-044). Both live in
their own tables (migration 39) and never change the records they point at.
"""

import re
from typing import Any, Dict, List, Optional, Set

from loguru import logger
from surrealdb import RecordID

from open_notebook.database.batch import repo_query_all
from open_notebook.database.repository import ensure_record_id, repo_query
from open_notebook.exceptions import (
    ConflictError,
    DatabaseOperationError,
    InvalidInputError,
    NotFoundError,
)

TAGGABLE_TABLES = ("notebook", "source", "note")
MAX_TAG_LENGTH = 48
MAX_TAGS_PER_ITEM = 24
_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
_SPACE_RE = re.compile(r"\s+")


def normalize_tag_name(name: str) -> str:
    """Tags are case-insensitive and whitespace-normalized: ' Deep  Work ' = 'deep work'."""
    cleaned = _SPACE_RE.sub(" ", (name or "").strip()).lower().lstrip("#")
    if not cleaned:
        raise InvalidInputError("Tag name cannot be empty")
    if len(cleaned) > MAX_TAG_LENGTH:
        raise InvalidInputError(f"Tag name is longer than {MAX_TAG_LENGTH} characters")
    return cleaned


def _record(table: str, value: str) -> RecordID:
    """Parse `value` as an id of `table`; reject ids of any other table."""
    text = str(value or "")
    if not text.startswith(f"{table}:") or not text[len(table) + 1 :]:
        raise InvalidInputError(f"Invalid {table} id: {value!r}")
    try:
        return ensure_record_id(text)
    except Exception as e:
        raise InvalidInputError(f"Invalid {table} id: {value!r}") from e


def _target(target_id: str) -> RecordID:
    table = str(target_id or "").split(":", 1)[0]
    if table not in TAGGABLE_TABLES:
        raise InvalidInputError(
            f"Tags can be set on notebooks, sources and notes; got {target_id!r}"
        )
    return _record(table, target_id)


async def _require(record: RecordID, what: str) -> None:
    rows = await repo_query("SELECT VALUE id FROM $id", {"id": record})
    if not rows:
        raise NotFoundError(f"{what} not found")


def _is_duplicate(error: Exception) -> bool:
    text = str(error).lower()
    return "already contains" in text or "already exists" in text


# --- tags ---------------------------------------------------------------------


async def list_tags(readable: Optional[Set[str]] = None) -> List[Dict[str, Any]]:
    """Every tag with how many notebooks, sources and notes carry it.

    With ``readable`` (item ids), only those items are counted, so the counts
    say nothing about notebooks the caller cannot open.
    """
    tags = await repo_query("SELECT id, name, color, created FROM tag ORDER BY name")
    edges = await repo_query("SELECT in, out, meta::tb(in) AS kind FROM tagged")
    counts: Dict[str, Dict[str, int]] = {}
    for edge in edges:
        if readable is not None and str(edge.get("in")) not in readable:
            continue
        per_tag = counts.setdefault(str(edge["out"]), {})
        per_tag[edge["kind"]] = per_tag.get(edge["kind"], 0) + 1
    return [
        {
            "id": str(tag["id"]),
            "name": tag["name"],
            "color": tag.get("color"),
            "notebook_count": counts.get(str(tag["id"]), {}).get("notebook", 0),
            "source_count": counts.get(str(tag["id"]), {}).get("source", 0),
            "note_count": counts.get(str(tag["id"]), {}).get("note", 0),
        }
        for tag in tags
    ]


async def get_or_create_tag(name: str, color: Optional[str] = None) -> Dict[str, Any]:
    normalized = normalize_tag_name(name)
    if color is not None and not _COLOR_RE.match(color):
        raise InvalidInputError("Tag color must look like #1a2b3c")
    existing = await repo_query(
        "SELECT id, name, color FROM tag WHERE name = $name", {"name": normalized}
    )
    if existing:
        return _tag_row(existing[0])
    try:
        created = await repo_query(
            "CREATE tag SET name = $name, color = $color",
            {"name": normalized, "color": color},
        )
    except Exception as e:
        # Two requests creating the same tag: the unique index lets one win.
        if not _is_duplicate(e):
            raise
        created = await repo_query(
            "SELECT id, name, color FROM tag WHERE name = $name", {"name": normalized}
        )
    return _tag_row(created[0])


def _tag_row(row: Dict[str, Any]) -> Dict[str, Any]:
    return {"id": str(row["id"]), "name": row["name"], "color": row.get("color")}


async def update_tag(
    tag_id: str, name: Optional[str] = None, color: Optional[str] = None
) -> Dict[str, Any]:
    record = _record("tag", tag_id)
    await _require(record, "Tag")
    if color is not None and color != "" and not _COLOR_RE.match(color):
        raise InvalidInputError("Tag color must look like #1a2b3c")
    try:
        if name is not None:
            await repo_query(
                "UPDATE $id SET name = $name, updated = time::now()",
                {"id": record, "name": normalize_tag_name(name)},
            )
        if color is not None:
            await repo_query(
                "UPDATE $id SET color = $color, updated = time::now()",
                {"id": record, "color": color or None},
            )
    except Exception as e:
        if _is_duplicate(e):
            raise ConflictError("A tag with this name already exists") from e
        raise
    rows = await repo_query("SELECT id, name, color FROM $id", {"id": record})
    return _tag_row(rows[0])


async def delete_tag(tag_id: str) -> None:
    record = _record("tag", tag_id)
    await _require(record, "Tag")
    await repo_query_all(
        "BEGIN; DELETE tagged WHERE out = $id; DELETE $id; COMMIT;", {"id": record}
    )


async def get_tags(target_id: str) -> List[Dict[str, Any]]:
    record = _target(target_id)
    rows = await repo_query(
        "SELECT out.id AS id, out.name AS name, out.color AS color FROM tagged "
        "WHERE in = $id ORDER BY name",
        {"id": record},
    )
    return [_tag_row(row) for row in rows]


async def set_tags(target_id: str, names: List[str]) -> List[Dict[str, Any]]:
    """Replace the tags of one notebook, source or note. Unknown tags are created."""
    record = _target(target_id)
    await _require(record, "Item")
    wanted: List[str] = []
    for name in names:
        normalized = normalize_tag_name(name)
        if normalized not in wanted:
            wanted.append(normalized)
    if len(wanted) > MAX_TAGS_PER_ITEM:
        raise InvalidInputError(f"At most {MAX_TAGS_PER_ITEM} tags per item")

    tags = [await get_or_create_tag(name) for name in wanted]
    tag_ids = [ensure_record_id(tag["id"]) for tag in tags]
    await repo_query_all(
        """
        BEGIN;
        DELETE tagged WHERE in = $target AND out NOTINSIDE $tags;
        LET $have = (SELECT VALUE out FROM tagged WHERE in = $target);
        FOR $tag IN array::complement($tags, $have) {
            RELATE $target->tagged->$tag;
        };
        COMMIT;
        """,
        {"target": record, "tags": tag_ids},
    )
    return await get_tags(target_id)


async def tag_assignments(kind: Optional[str] = None) -> Dict[str, List[str]]:
    """Map of item id -> tag names, for one kind of item or all of them."""
    if kind is not None and kind not in TAGGABLE_TABLES:
        raise InvalidInputError(f"Unknown item type: {kind!r}")
    rows = await repo_query(
        "SELECT in, out.name AS name, meta::tb(in) AS kind FROM tagged ORDER BY name"
    )
    result: Dict[str, List[str]] = {}
    for row in rows:
        if kind is None or row["kind"] == kind:
            result.setdefault(str(row["in"]), []).append(row["name"])
    return result


async def ids_with_tag(name: str, kind: str) -> List[str]:
    """Ids of the notebooks, sources or notes that carry a tag."""
    if kind not in TAGGABLE_TABLES:
        raise InvalidInputError(f"Unknown item type: {kind!r}")
    rows = await repo_query(
        "SELECT VALUE in FROM tagged WHERE out.name = $name AND meta::tb(in) = $kind",
        {"name": normalize_tag_name(name), "kind": kind},
    )
    return [str(row) for row in rows]


# --- collections --------------------------------------------------------------


async def list_collections() -> List[Dict[str, Any]]:
    collections = await repo_query(
        "SELECT id, name, description, parent, position, created, updated "
        "FROM collection ORDER BY position, name"
    )
    edges = await repo_query("SELECT in, out FROM in_collection")
    members: Dict[str, List[str]] = {}
    for edge in edges:
        members.setdefault(str(edge["out"]), []).append(str(edge["in"]))
    return [
        {
            "id": str(c["id"]),
            "name": c["name"],
            "description": c.get("description"),
            "parent_id": str(c["parent"]) if c.get("parent") else None,
            "position": int(c.get("position") or 0),
            "notebook_ids": sorted(members.get(str(c["id"]), [])),
        }
        for c in collections
    ]


async def get_collection(collection_id: str) -> Dict[str, Any]:
    record = _record("collection", collection_id)
    for collection in await list_collections():
        if collection["id"] == str(record):
            return collection
    raise NotFoundError("Collection not found")


# Folders nest (migration 59): ``parent`` points at the folder above. A move
# that would put a folder inside itself or one of its own subfolders is
# refused, and the depth is capped so a tree stays walkable.
MAX_FOLDER_DEPTH = 12


async def _parents() -> Dict[str, Optional[str]]:
    rows = await repo_query("SELECT id, parent FROM collection")
    return {str(r["id"]): (str(r["parent"]) if r.get("parent") else None) for r in rows}


def _ancestors(folder: Optional[str], parents: Dict[str, Optional[str]]) -> List[str]:
    """``folder`` and every folder above it, nearest first."""
    chain: List[str] = []
    while folder and folder not in chain and len(chain) <= MAX_FOLDER_DEPTH + 1:
        chain.append(folder)
        folder = parents.get(folder)
    return chain


def _depth_below(folder: str, parents: Dict[str, Optional[str]]) -> int:
    """How many levels of subfolders ``folder`` has under it (0: none)."""
    children: Dict[str, List[str]] = {}
    for child, parent in parents.items():
        if parent:
            children.setdefault(parent, []).append(child)
    deepest, stack = 0, [(folder, 0)]
    seen: Set[str] = set()
    while stack:
        current, level = stack.pop()
        if current in seen:
            continue
        seen.add(current)
        deepest = max(deepest, level)
        stack.extend((c, level + 1) for c in children.get(current, []))
    return deepest


async def _check_parent(
    collection: Optional[str], parent_id: Optional[str]
) -> Optional[RecordID]:
    """Validate a new parent for ``collection`` (None: a new folder)."""
    if not parent_id:
        return None
    parent = _record("collection", parent_id)
    await _require(parent, "Parent folder")
    parents = await _parents()
    chain = _ancestors(str(parent), parents)
    if collection is not None and collection in chain:
        raise InvalidInputError("A folder cannot go inside itself or its own subfolder")
    below = _depth_below(collection, parents) if collection else 0
    if len(chain) + below >= MAX_FOLDER_DEPTH:
        raise InvalidInputError(f"Folders can nest at most {MAX_FOLDER_DEPTH} deep")
    return parent


async def collection_path(collection_id: str) -> List[Dict[str, Any]]:
    """The breadcrumb of a folder: from the top folder down to it."""
    record = _record("collection", collection_id)
    await _require(record, "Collection")
    parents = await _parents()
    chain = list(reversed(_ancestors(str(record), parents)))
    rows = await repo_query(
        "SELECT id, name FROM collection WHERE id INSIDE $ids",
        {"ids": [ensure_record_id(c) for c in chain]},
    )
    names = {str(r["id"]): r["name"] for r in rows}
    return [{"id": c, "name": names.get(c, "")} for c in chain]


async def _set_collection_notebooks(record: RecordID, notebook_ids: List[str]) -> None:
    notebooks = [_record("notebook", nb) for nb in dict.fromkeys(notebook_ids)]
    if notebooks:
        found = await repo_query(
            "SELECT VALUE id FROM notebook WHERE id INSIDE $ids", {"ids": notebooks}
        )
        missing = {str(n) for n in notebooks} - {str(f) for f in found}
        if missing:
            raise NotFoundError(f"Notebook not found: {', '.join(sorted(missing))}")
    await repo_query_all(
        """
        BEGIN;
        DELETE in_collection WHERE out = $collection AND in NOTINSIDE $notebooks;
        LET $have = (SELECT VALUE in FROM in_collection WHERE out = $collection);
        FOR $notebook IN array::complement($notebooks, $have) {
            RELATE $notebook->in_collection->$collection;
        };
        COMMIT;
        """,
        {"collection": record, "notebooks": notebooks},
    )


async def create_collection(
    name: str,
    description: Optional[str] = None,
    notebook_ids: Optional[List[str]] = None,
    parent_id: Optional[str] = None,
    created_by: Optional[str] = None,
) -> Dict[str, Any]:
    cleaned = _SPACE_RE.sub(" ", (name or "").strip())
    if not cleaned:
        raise InvalidInputError("Collection name cannot be empty")
    parent = await _check_parent(None, parent_id)
    try:
        created = await repo_query(
            "CREATE collection SET name = $name, description = $description, "
            "parent = $parent, created_by = $by",
            {
                "name": cleaned,
                "description": description or None,
                "parent": parent,
                "by": created_by,
            },
        )
    except Exception as e:
        if _is_duplicate(e):
            raise ConflictError("A folder with this name already exists here") from e
        raise
    record = ensure_record_id(str(created[0]["id"]))
    if notebook_ids:
        await _set_collection_notebooks(record, notebook_ids)
    return await get_collection(str(record))


async def update_collection(
    collection_id: str,
    name: Optional[str] = None,
    description: Optional[str] = None,
    notebook_ids: Optional[List[str]] = None,
    parent_id: Optional[str] = None,
    move: bool = False,
    position: Optional[int] = None,
) -> Dict[str, Any]:
    """Change a folder. ``move`` sets its parent to ``parent_id`` (None: top level)."""
    record = _record("collection", collection_id)
    await _require(record, "Collection")
    try:
        if move:
            parent = await _check_parent(str(record), parent_id)
            await repo_query(
                "UPDATE $id SET parent = $parent, updated = time::now()",
                {"id": record, "parent": parent},
            )
        if position is not None:
            await repo_query(
                "UPDATE $id SET position = $position, updated = time::now()",
                {"id": record, "position": int(position)},
            )
        if name is not None:
            cleaned = _SPACE_RE.sub(" ", name.strip())
            if not cleaned:
                raise InvalidInputError("Collection name cannot be empty")
            await repo_query(
                "UPDATE $id SET name = $name, updated = time::now()",
                {"id": record, "name": cleaned},
            )
        if description is not None:
            await repo_query(
                "UPDATE $id SET description = $description, updated = time::now()",
                {"id": record, "description": description or None},
            )
    except InvalidInputError:
        raise
    except Exception as e:
        if _is_duplicate(e):
            raise ConflictError("A folder with this name already exists here") from e
        raise
    if notebook_ids is not None:
        await _set_collection_notebooks(record, notebook_ids)
    return await get_collection(str(record))


async def delete_collection(collection_id: str) -> None:
    """Delete a folder. Its subfolders move up to its own parent."""
    record = _record("collection", collection_id)
    await _require(record, "Collection")
    await repo_query_all(
        "BEGIN; LET $up = (SELECT VALUE parent FROM ONLY $id); "
        "UPDATE collection SET parent = $up WHERE parent = $id; "
        "DELETE in_collection WHERE out = $id; DELETE $id; COMMIT;",
        {"id": record},
    )


async def move_notebook(
    notebook_id: str, to_collection: Optional[str], from_collection: Optional[str]
) -> None:
    """Put a notebook in a folder, taking it out of ``from_collection``.

    ``to_collection`` None only takes it out (back to "no folder").
    """
    notebook = _record("notebook", notebook_id)
    await _require(notebook, "Notebook")
    target = _record("collection", to_collection) if to_collection else None
    origin = _record("collection", from_collection) if from_collection else None
    if target is not None:
        await _require(target, "Collection")
    if origin is not None and origin != target:
        await repo_query(
            "DELETE in_collection WHERE in = $nb AND out = $origin",
            {"nb": notebook, "origin": origin},
        )
    if target is not None:
        have = await repo_query(
            "SELECT VALUE id FROM in_collection WHERE in = $nb AND out = $target",
            {"nb": notebook, "target": target},
        )
        if not have:
            await repo_query(
                "RELATE $nb->in_collection->$target", {"nb": notebook, "target": target}
            )


async def notebooks_in_collection(collection_id: str) -> List[str]:
    record = _record("collection", collection_id)
    await _require(record, "Collection")
    rows = await repo_query(
        "SELECT VALUE in FROM in_collection WHERE out = $id", {"id": record}
    )
    return [str(row) for row in rows]


# --- merging notebooks --------------------------------------------------------

# Everything happens in one transaction: either every link has moved from the
# merged notebook to the target, or nothing changed. Sources and notes are not
# copied, only relinked; a source that was in both notebooks ends up with one
# link to the target.
#
# What hangs off the notebook by a `notebook` field moves too: Studio
# artifacts, flashcards with their review history, quiz attempts, feeds
# (watchers), discovery runs and podcast episodes. Leaving them behind would
# lose them, because deleting the merged notebook cascades to them. A notebook
# has at most one briefing and one podcast feed, so those move only when the
# target has none of its own.
_MERGE_QUERY = """
BEGIN;
LET $sources = (SELECT VALUE in FROM reference WHERE out = $from);
LET $have_sources = (SELECT VALUE in FROM reference WHERE out = $into);
FOR $item IN array::complement(array::distinct($sources), $have_sources) {
    RELATE $item->reference->$into;
};
DELETE reference WHERE out = $from;

LET $notes = (SELECT VALUE in FROM artifact WHERE out = $from);
LET $have_notes = (SELECT VALUE in FROM artifact WHERE out = $into);
FOR $item IN array::complement(array::distinct($notes), $have_notes) {
    RELATE $item->artifact->$into;
};
DELETE artifact WHERE out = $from;

LET $chats = (SELECT VALUE in FROM refers_to WHERE out = $from);
LET $have_chats = (SELECT VALUE in FROM refers_to WHERE out = $into);
FOR $item IN array::complement(array::distinct($chats), $have_chats) {
    RELATE $item->refers_to->$into;
};
DELETE refers_to WHERE out = $from;

LET $tags = (SELECT VALUE out FROM tagged WHERE in = $from);
LET $have_tags = (SELECT VALUE out FROM tagged WHERE in = $into);
FOR $item IN array::complement(array::distinct($tags), $have_tags) {
    RELATE $into->tagged->$item;
};

LET $collections = (SELECT VALUE out FROM in_collection WHERE in = $from);
LET $have_collections = (SELECT VALUE out FROM in_collection WHERE in = $into);
FOR $item IN array::complement(array::distinct($collections), $have_collections) {
    RELATE $into->in_collection->$item;
};

UPDATE generated_artifact SET notebook = $into WHERE notebook = $from;
UPDATE flashcard SET notebook = $into WHERE notebook = $from;
UPDATE flashcard_review SET notebook = $into WHERE notebook = $from;
UPDATE quiz_attempt SET notebook = $into WHERE notebook = $from;
UPDATE watcher SET notebook = $into WHERE notebook = $from;
UPDATE discovery_run SET notebook = $into WHERE notebook = $from;
UPDATE episode SET notebook = $into WHERE notebook = $from;
IF count(SELECT VALUE id FROM briefing WHERE notebook = $into) = 0 {
    UPDATE briefing SET notebook = $into WHERE notebook = $from;
};
IF count(SELECT VALUE id FROM podcast_feed WHERE notebook = $into) = 0 {
    UPDATE podcast_feed SET notebook = $into, scope = <string> $into
        WHERE notebook = $from;
};

IF $delete_from {
    DELETE tagged WHERE in = $from;
    DELETE in_collection WHERE in = $from;
    DELETE $from;
};
UPDATE $into SET updated = time::now();
COMMIT;
"""


async def merge_notebooks(
    into_id: str, from_id: str, delete_merged: bool = False
) -> Dict[str, Any]:
    """Move everything in notebook `from_id` into notebook `into_id`.

    Sources, notes and chat sessions are relinked (not copied); links that both
    notebooks already share are kept once. Tags and collections of the merged
    notebook are added to the target. Studio artifacts, flashcards, quiz
    attempts, feeds, discovery runs and podcast episodes move with their
    notebook; its briefing and podcast feed move when the target has none. With
    `delete_merged` the emptied notebook is removed in the same transaction;
    otherwise it stays, empty.
    """
    into = _record("notebook", into_id)
    source = _record("notebook", from_id)
    if str(into) == str(source):
        raise InvalidInputError("A notebook cannot be merged into itself")
    await _require(into, "Target notebook")
    await _require(source, "Notebook to merge")

    async def count(edge: str, notebook: RecordID) -> List[str]:
        rows = await repo_query(
            f"SELECT VALUE in FROM {edge} WHERE out = $id", {"id": notebook}
        )
        return [str(row) for row in rows]

    before = {
        edge: (set(await count(edge, source)), set(await count(edge, into)))
        for edge in ("reference", "artifact", "refers_to")
    }
    try:
        await repo_query_all(
            _MERGE_QUERY,
            {"into": into, "from": source, "delete_from": bool(delete_merged)},
        )
    except DatabaseOperationError:
        raise
    except Exception as e:
        logger.error(f"Merging {from_id} into {into_id} failed: {e}")
        raise DatabaseOperationError(f"Could not merge the notebooks: {e}") from e

    moved = {edge: len(a - b) for edge, (a, b) in before.items()}
    shared = {edge: len(a & b) for edge, (a, b) in before.items()}
    return {
        "notebook_id": str(into),
        "merged_notebook_id": str(source),
        "sources_moved": moved["reference"],
        "sources_already_present": shared["reference"],
        "notes_moved": moved["artifact"],
        "chat_sessions_moved": moved["refers_to"],
        "merged_notebook_deleted": bool(delete_merged),
    }
