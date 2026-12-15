"""Notebook bundles.

A bundle is a zip that is both a machine-readable export and a folder a person
can open (for example as an Obsidian vault):

    notebook.json        everything, versioned: notebook, sources (metadata,
                         full text, insights), notes, chat sessions, tags,
                         Studio artifacts and flashcards (with their schedule)
    files/...            the original uploaded files that still exist
    README.md            index with wiki links
    sources/*.md         one page per source: YAML front matter + text
    notes/*.md           one page per note; citations become wiki links
    chats/*.md           chat transcripts
    studio/*.md          Studio artifacts written as text (guides, mind maps)
    studio-files/...     files Studio outputs produced (images, video, pages)

Embeddings are not exported: they depend on the embedding model of the
installation. Import re-queues every source, note and insight for embedding.

Import never trusts the archive: entries are validated (no absolute paths, no
`..`, no links), sizes are capped, and files are written under server-chosen
names inside the uploads folder.
"""

import contextvars
import json
import os
import re
import shutil
import stat
import tempfile
import zipfile
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from loguru import logger

from open_notebook.backup.archive import check_member_name, is_contained
from open_notebook.config import UPLOADS_FOLDER
from open_notebook.database.repository import ensure_record_id, repo_query
from open_notebook.exceptions import InvalidInputError, NotFoundError

BUNDLE_FORMAT = "open-notebook-bundle"
BUNDLE_FORMAT_VERSION = 1
MANIFEST = "notebook.json"

MAX_ENTRIES = 5000
MAX_ENTRY_BYTES = 512 * 1024 * 1024
MAX_TOTAL_BYTES = 2 * 1024 * 1024 * 1024
MAX_JSON_BYTES = 512 * 1024 * 1024

# Files whose text can become a source directly, without the extraction pipeline.
TEXT_EXTENSIONS = {".md", ".markdown", ".txt", ".text"}
# Folders whose Markdown/text files are imported as notes rather than sources.
NOTE_FOLDERS = {"notes", "note", "saved notes", "my notes"}
_SKIP_NAMES = {".ds_store", "thumbs.db", "desktop.ini"}

# Flashcard fields that travel in a bundle as they are.
_CARD_TEXT_FIELDS = (
    "front",
    "back",
    "tags",
    "source_id",
    "quote",
    "char_start",
    "char_end",
    "suspended",
)
_CARD_SCHEDULE_FIELDS = ("state", "step", "stability", "difficulty", "reps", "lapses")
_CARD_STATES = {"new", "learning", "review", "relearning"}

_ID_RE = re.compile(r"\b(source_insight|source|note|insight):([A-Za-z0-9_]+)\b")
_SLUG_RE = re.compile(r"[^\w\- ]+", re.UNICODE)
_FRONT_MATTER_RE = re.compile(r"\A---\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n)*", re.DOTALL)


@dataclass
class ImportResult:
    notebook_id: str
    notebook_name: str
    kind: str  # "bundle" or "files"
    sources: int = 0
    notes: int = 0
    insights: int = 0
    chat_sessions: int = 0
    artifacts: int = 0
    flashcards: int = 0
    files: int = 0
    queued_for_embedding: int = 0
    queued_for_processing: int = 0
    skipped: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


# --- small helpers ------------------------------------------------------------


def _app_version() -> str:
    from open_notebook.backup.service import get_app_version

    return get_app_version()


def _iso(value: Any) -> Optional[str]:
    if isinstance(value, datetime):
        return value.isoformat()
    return str(value) if value else None


def slugify(title: str, fallback: str) -> str:
    slug = _SLUG_RE.sub("", (title or "").strip()).strip(" .")[:80].strip()
    return slug or fallback


def _unique(name: str, taken: set) -> str:
    candidate, counter = name, 2
    while candidate.lower() in taken:
        candidate = f"{name} {counter}"
        counter += 1
    taken.add(candidate.lower())
    return candidate


def _yaml_scalar(value: Any) -> str:
    """A YAML value that needs no parser to be safe: JSON strings are valid YAML."""
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    return json.dumps(str(value), ensure_ascii=False)


def front_matter(fields: Dict[str, Any]) -> str:
    lines = ["---"]
    for key, value in fields.items():
        if value is None or value == [] or value == "":
            continue
        if isinstance(value, list):
            lines.append(f"{key}:")
            lines.extend(f"  - {_yaml_scalar(item)}" for item in value)
        else:
            lines.append(f"{key}: {_yaml_scalar(value)}")
    lines.append("---")
    return "\n".join(lines) + "\n\n"


def parse_front_matter(text: str) -> Tuple[Dict[str, Any], str]:
    """Read the simple `key: value` / list front matter this module writes.

    Not a YAML parser: unknown constructs are ignored, never evaluated.
    """
    match = _FRONT_MATTER_RE.match(text)
    if not match:
        return {}, text
    fields: Dict[str, Any] = {}
    current: Optional[str] = None
    for line in match.group(1).splitlines():
        if line.startswith("  - ") and current:
            fields.setdefault(current, [])
            if isinstance(fields[current], list):
                fields[current].append(_parse_scalar(line[4:]))
        elif ":" in line and not line.startswith(" "):
            key, _, raw = line.partition(":")
            current = key.strip()
            raw = raw.strip()
            fields[current] = _parse_scalar(raw) if raw else []
    return fields, text[match.end() :]


def _parse_scalar(raw: str) -> Any:
    raw = raw.strip()
    if raw.startswith('"'):
        try:
            return json.loads(raw)
        except ValueError:
            return raw.strip('"')
    return raw.strip("'")


def remap_ids(text: str, mapping: Dict[str, str]) -> str:
    """Rewrite record ids in citations (`[source:abc]`) to their new ids."""
    if not text or not mapping:
        return text

    def replace(match: "re.Match[str]") -> str:
        return mapping.get(match.group(0), match.group(0))

    return _ID_RE.sub(replace, text)


def _wiki_links(text: str, pages: Dict[str, Tuple[str, str]]) -> str:
    """Turn `[source:abc]` into `[[sources/Page|Title]]` where the page exists."""
    if not text:
        return text or ""

    def replace(match: "re.Match[str]") -> str:
        target = pages.get(match.group(1))
        return f"[[{target[0]}|{target[1]}]]" if target else match.group(0)

    return re.sub(
        r"\[((?:source_insight|source|note|insight):[A-Za-z0-9_]+)\]", replace, text
    )


# --- export -------------------------------------------------------------------


async def _collect(notebook_id: str) -> Dict[str, Any]:
    from open_notebook.domain import organization
    from open_notebook.domain.notebook import Notebook
    from open_notebook.graphs.chat import graph as chat_graph

    notebook = await Notebook.get(notebook_id)
    if not notebook:
        raise NotFoundError("Notebook not found")
    record = ensure_record_id(str(notebook.id))
    assignments = await organization.tag_assignments()

    source_rows = await repo_query(
        "SELECT * OMIT command FROM source WHERE id INSIDE "
        "(SELECT VALUE in FROM reference WHERE out = $id)",
        {"id": record},
    )
    source_rows.sort(key=lambda r: (str(r.get("created") or ""), str(r["id"])))
    insight_rows = (
        await repo_query(
            "SELECT id, source, insight_type, content, created FROM source_insight "
            "WHERE source INSIDE $ids",
            {"ids": [ensure_record_id(str(r["id"])) for r in source_rows]},
        )
        if source_rows
        else []
    )
    insights: Dict[str, List[Dict[str, Any]]] = {}
    for row in insight_rows:
        insights.setdefault(str(row["source"]), []).append(
            {
                "id": str(row["id"]),
                "insight_type": row.get("insight_type"),
                "content": row.get("content"),
                "created": _iso(row.get("created")),
            }
        )

    sources = []
    for row in source_rows:
        asset = row.get("asset") or {}
        sources.append(
            {
                "id": str(row["id"]),
                "title": row.get("title"),
                "topics": row.get("topics") or [],
                "full_text": row.get("full_text"),
                "url": asset.get("url"),
                "original_file_path": asset.get("file_path"),
                "file": None,
                "created": _iso(row.get("created")),
                "updated": _iso(row.get("updated")),
                "tags": assignments.get(str(row["id"]), []),
                "insights": insights.get(str(row["id"]), []),
            }
        )

    note_rows = await repo_query(
        "SELECT id, title, note_type, content, created, updated FROM note WHERE id "
        "INSIDE (SELECT VALUE in FROM artifact WHERE out = $id)",
        {"id": record},
    )
    note_rows.sort(key=lambda r: (str(r.get("created") or ""), str(r["id"])))
    notes = [
        {
            "id": str(row["id"]),
            "title": row.get("title"),
            "note_type": row.get("note_type"),
            "content": row.get("content"),
            "created": _iso(row.get("created")),
            "updated": _iso(row.get("updated")),
            "tags": assignments.get(str(row["id"]), []),
        }
        for row in note_rows
    ]

    chats = []
    for session in await notebook.get_chat_sessions():
        state = await chat_graph.aget_state(
            config={"configurable": {"thread_id": str(session.id)}}
        )
        messages = []
        for message in (state.values or {}).get("messages", []) if state else []:
            content = message.content
            if not isinstance(content, str):
                content = json.dumps(content, ensure_ascii=False)
            messages.append({"type": message.type, "content": content})
        chats.append(
            {
                "id": str(session.id),
                "title": session.title,
                "model_override": session.model_override,
                "created": _iso(session.created),
                "updated": _iso(session.updated),
                "messages": messages,
            }
        )

    # Studio artifacts that finished, and the flashcards made from them. Cards
    # carry their schedule so a moved notebook keeps its study progress; the
    # review log (daily stats, streak) stays with the installation.
    artifact_rows = await repo_query(
        "SELECT * OMIT command FROM generated_artifact WHERE notebook = $id "
        "AND status = 'completed'",
        {"id": record},
    )
    artifact_rows.sort(key=lambda r: (str(r.get("created") or ""), str(r["id"])))
    artifacts = [
        {
            "id": str(row["id"]),
            "type_name": row.get("type_name"),
            "type_title": row.get("type_title"),
            "title": row.get("title"),
            "output_format": row.get("output_format"),
            "renderer": row.get("renderer"),
            "content": row.get("content"),
            "source_ids": [str(s) for s in row.get("source_ids") or []],
            "instructions": row.get("instructions"),
            "created": _iso(row.get("created")),
            "meta": row.get("meta") or {},
            # Paths stay on this server; the bundle carries the bytes.
            "local_files": [
                f for f in row.get("files") or [] if f.get("role") != "input"
            ],
        }
        for row in artifact_rows
    ]
    card_rows = await repo_query(
        "SELECT * FROM flashcard WHERE notebook = $id", {"id": record}
    )
    card_rows.sort(key=lambda r: (str(r.get("created") or ""), str(r["id"])))
    flashcards = [
        {
            "id": str(row["id"]),
            "artifact": str(row["artifact"]) if row.get("artifact") else None,
            **{key: row.get(key) for key in _CARD_TEXT_FIELDS},
            **{key: row.get(key) for key in _CARD_SCHEDULE_FIELDS},
            "due": _iso(row.get("due")),
            "last_review": _iso(row.get("last_review")),
        }
        for row in card_rows
    ]

    collections = [
        c["name"]
        for c in await organization.list_collections()
        if str(record) in c["notebook_ids"]
    ]
    return {
        "format": BUNDLE_FORMAT,
        "format_version": BUNDLE_FORMAT_VERSION,
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "app_version": _app_version(),
        "embeddings_included": False,
        "notebook": {
            "id": str(notebook.id),
            "name": notebook.name,
            "description": notebook.description,
            "archived": bool(notebook.archived),
            "created": _iso(notebook.created),
            "updated": _iso(notebook.updated),
            "tags": assignments.get(str(record), []),
            "collections": collections,
        },
        "sources": sources,
        "notes": notes,
        "chat_sessions": chats,
        "artifacts": artifacts,
        "flashcards": flashcards,
    }


def _source_page(source: Dict[str, Any], pages: Dict[str, Tuple[str, str]]) -> str:
    body = front_matter(
        {
            "title": source["title"],
            "id": source["id"],
            "type": "source",
            "url": source["url"],
            "file": source["file"],
            "topics": source["topics"],
            "tags": source["tags"],
            "created": source["created"],
        }
    )
    body += f"# {source['title'] or 'Untitled source'}\n\n"
    if source["url"]:
        body += f"Source: <{source['url']}>\n\n"
    if source["file"]:
        body += f"Original file: [[{source['file']}]]\n\n"
    for insight in source["insights"]:
        body += f"## {insight.get('insight_type') or 'Insight'}\n\n"
        body += _wiki_links(insight.get("content") or "", pages) + "\n\n"
    if source["full_text"]:
        body += "## Content\n\n" + source["full_text"] + "\n"
    return body


async def export_notebook(notebook_id: str, target_path: str) -> Dict[str, Any]:
    """Write the bundle of one notebook to `target_path`; return its manifest."""
    data = await _collect(notebook_id)

    # Page names, so citations can become wiki links.
    pages: Dict[str, Tuple[str, str]] = {}
    taken: Dict[str, set] = {
        "sources": set(),
        "notes": set(),
        "chats": set(),
        "studio": set(),
    }
    for index, source in enumerate(data["sources"], 1):
        name = _unique(slugify(source["title"], f"Source {index}"), taken["sources"])
        source["page"] = f"sources/{name}.md"
        pages[source["id"]] = (f"sources/{name}", source["title"] or name)
        for insight in source["insights"]:
            pages[insight["id"]] = pages[source["id"]]
            pages["insight:" + insight["id"].split(":", 1)[1]] = pages[source["id"]]
    for index, note in enumerate(data["notes"], 1):
        name = _unique(slugify(note["title"], f"Note {index}"), taken["notes"])
        note["page"] = f"notes/{name}.md"
        pages[note["id"]] = (f"notes/{name}", note["title"] or name)
    for index, chat in enumerate(data["chat_sessions"], 1):
        name = _unique(slugify(chat["title"], f"Chat {index}"), taken["chats"])
        chat["page"] = f"chats/{name}.md"
    # Only artifacts that are text get a page; structured ones (flashcards,
    # quizzes, tables) are data and live in notebook.json.
    for index, artifact in enumerate(data.get("artifacts") or [], 1):
        if artifact.get("output_format") not in ("markdown", "mermaid"):
            continue
        name = _unique(slugify(artifact["title"], f"Artifact {index}"), taken["studio"])
        artifact["page"] = f"studio/{name}.md"

    file_names: set = set()
    with zipfile.ZipFile(target_path, "w", zipfile.ZIP_DEFLATED) as bundle:
        for source in data["sources"]:
            path = source.pop("original_file_path", None)
            if not path:
                continue
            # Only files inside the uploads folder are ours to export.
            if (
                os.path.islink(path)
                or not os.path.isfile(path)
                or not is_contained(UPLOADS_FOLDER, path)
            ):
                continue
            stem, extension = os.path.splitext(os.path.basename(path))
            name = _unique(stem, file_names) + extension
            source["file"] = f"files/{name}"
            bundle.write(path, source["file"])

        _bundle_artifact_files(bundle, data.get("artifacts") or [])

        notebook = data["notebook"]
        readme = front_matter(
            {
                "title": notebook["name"],
                "type": "notebook",
                "tags": notebook["tags"],
                "exported": data["exported_at"],
            }
        )
        readme += f"# {notebook['name']}\n\n{notebook['description'] or ''}\n\n"
        for heading, key in (
            ("Sources", "sources"),
            ("Notes", "notes"),
            ("Chats", "chat_sessions"),
            ("Studio", "artifacts"),
        ):
            items = [item for item in data.get(key) or [] if item.get("page")]
            if items:
                readme += f"## {heading}\n\n"
                for item in items:
                    page = item["page"][:-3]
                    readme += f"- [[{page}|{item['title'] or page}]]\n"
                readme += "\n"
        bundle.writestr("README.md", readme)

        for source in data["sources"]:
            bundle.writestr(source["page"], _source_page(source, pages))
        for note in data["notes"]:
            page = front_matter(
                {
                    "title": note["title"],
                    "id": note["id"],
                    "type": "note",
                    "note_type": note["note_type"],
                    "tags": note["tags"],
                    "created": note["created"],
                    "updated": note["updated"],
                }
            )
            bundle.writestr(
                note["page"], page + _wiki_links(note["content"] or "", pages) + "\n"
            )
        for chat in data["chat_sessions"]:
            page = front_matter(
                {"title": chat["title"], "type": "chat", "created": chat["created"]}
            )
            page += f"# {chat['title'] or 'Chat'}\n\n"
            for message in chat["messages"]:
                speaker = "You" if message["type"] == "human" else "Assistant"
                page += (
                    f"**{speaker}:**\n\n{_wiki_links(message['content'], pages)}\n\n"
                )
            bundle.writestr(chat["page"], page)
        for artifact in data.get("artifacts") or []:
            if not artifact.get("page"):
                continue
            page = front_matter(
                {
                    "title": artifact["title"],
                    "id": artifact["id"],
                    "type": "artifact",
                    "artifact_type": artifact["type_name"],
                    "created": artifact["created"],
                }
            )
            content = artifact["content"] or ""
            if artifact["output_format"] == "mermaid":
                page += f"# {artifact['title']}\n\n```mermaid\n{content}\n```\n"
            else:
                page += _wiki_links(content, pages) + "\n"
            bundle.writestr(artifact["page"], page)

        bundle.writestr(MANIFEST, json.dumps(data, indent=2, ensure_ascii=False))
    return data


def _bundle_artifact_files(
    bundle: zipfile.ZipFile, artifacts: List[Dict[str, Any]]
) -> None:
    """Studio output files go under studio-files/<n>/, listed on the artifact."""
    from open_notebook.artifacts import files as artifact_files

    for index, artifact in enumerate(artifacts, 1):
        listed = []
        for record in artifact.pop("local_files", None) or []:
            path = artifact_files.resolve_file(record)
            if path is None:
                continue
            entry = f"studio-files/{index}/{artifact_files.safe_name(str(record.get('name')))}"
            bundle.write(path, entry)
            listed.append(
                {
                    "name": record.get("name"),
                    "role": record.get("role"),
                    "media_type": record.get("media_type"),
                    "file": entry,
                }
            )
        artifact["files"] = listed


# --- reading an untrusted zip -------------------------------------------------


def _checked_entries(archive: zipfile.ZipFile) -> List[Tuple[zipfile.ZipInfo, str]]:
    """Validate every entry; return the regular files with normalized names."""
    infos = archive.infolist()
    if len(infos) > MAX_ENTRIES:
        raise InvalidInputError(f"Archive has more than {MAX_ENTRIES} entries")
    entries: List[Tuple[zipfile.ZipInfo, str]] = []
    total = 0
    for info in infos:
        name = check_member_name(info.filename)
        # Unix file type bits, when the archiver recorded them (0 = not recorded).
        file_type = stat.S_IFMT(info.external_attr >> 16)
        if file_type == stat.S_IFLNK:
            raise InvalidInputError(
                f"Archive contains a link, which is refused: {name!r}"
            )
        if info.is_dir():
            continue
        if file_type not in (0, stat.S_IFREG):
            raise InvalidInputError(
                f"Archive contains a special file, which is refused: {name!r}"
            )
        if info.file_size > MAX_ENTRY_BYTES:
            raise InvalidInputError(f"Archive entry is too large: {name!r}")
        total += info.file_size
        if total > MAX_TOTAL_BYTES:
            raise InvalidInputError("Archive is too large when unpacked")
        entries.append((info, name))
    return entries


def _read_text(archive: zipfile.ZipFile, info: zipfile.ZipInfo, limit: int) -> str:
    with archive.open(info) as handle:
        raw = handle.read(limit + 1)
    if len(raw) > limit:
        raise InvalidInputError(f"Archive entry is too large: {info.filename!r}")
    return raw.decode("utf-8", errors="replace")


def _claim_upload_path(filename: str) -> str:
    """Reserve a fresh file name in the uploads folder (created empty, exclusively)."""
    base = os.path.basename(filename.replace("\\", "/")).replace("\x00", "")
    stem, extension = os.path.splitext(base)
    stem = stem.strip(" .") or "file"
    os.makedirs(UPLOADS_FOLDER, exist_ok=True)
    counter = 0
    while True:
        candidate = f"{stem}{'' if counter == 0 else f' ({counter})'}{extension}"
        target = os.path.join(UPLOADS_FOLDER, candidate)
        if not is_contained(UPLOADS_FOLDER, target):
            raise InvalidInputError(f"Invalid file name in archive: {filename!r}")
        try:
            os.close(os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644))
            return target
        except FileExistsError:
            counter += 1


def _save_upload(archive: zipfile.ZipFile, info: zipfile.ZipInfo, name: str) -> str:
    """Copy one archive entry into the uploads folder under a fresh name."""
    target = _claim_upload_path(name)
    journal = _JOURNAL.get()
    if journal is not None:
        journal.files.append(target)
    with archive.open(info) as source, open(target, "wb") as out:
        shutil.copyfileobj(source, out, 1024 * 1024)
    return target


# --- import -------------------------------------------------------------------


class _Journal:
    """What one import has written so far, so a failed import can be undone."""

    def __init__(self) -> None:
        self.records: List[str] = []
        self.files: List[str] = []

    async def undo(self) -> None:
        """Best-effort removal of a half-finished import; never raises."""
        for path in self.files:
            try:
                os.remove(path)
            except OSError as e:
                logger.warning(f"Could not remove {path} after a failed import: {e}")
        if not self.records:
            return
        ids = [ensure_record_id(record) for record in self.records]
        try:
            for edge in ("reference", "artifact", "refers_to", "tagged"):
                await repo_query(
                    f"DELETE {edge} WHERE in INSIDE $ids OR out INSIDE $ids",
                    {"ids": ids},
                )
            for record in reversed(ids):
                await repo_query("DELETE $id", {"id": record})
            from open_notebook.utils.checkpointing import delete_chat_thread

            for record_id in self.records:
                if record_id.startswith("chat_session:"):
                    await delete_chat_thread(record_id)
        except Exception as e:
            logger.error(f"Could not fully undo a failed import: {e}")


_JOURNAL: "contextvars.ContextVar[Optional[_Journal]]" = contextvars.ContextVar(
    "open_notebook_import_journal", default=None
)


async def _queue(command: str, args: Dict[str, Any]) -> bool:
    """Submit a background job; a failure is logged, never fatal to the import."""
    try:
        # The command must be registered in this process before it can be submitted.
        from surreal_commands import submit_command

        import commands  # noqa: F401

        submit_command("open_notebook", command, args)
        return True
    except Exception as e:
        logger.warning(f"Could not queue {command} {args}: {e}")
        return False


async def _create(table: str, data: Dict[str, Any]) -> str:
    rows = await repo_query(
        f"CREATE {table} CONTENT $data",
        {"data": {k: v for k, v in data.items() if v is not None}},
    )
    record_id = str(rows[0]["id"])
    journal = _JOURNAL.get()
    if journal is not None:
        journal.records.append(record_id)
    return record_id


async def _relate(source: str, edge: str, target: str) -> None:
    await repo_query(
        f"RELATE $in->{edge}->$out",
        {"in": ensure_record_id(source), "out": ensure_record_id(target)},
    )


async def _import_bundle(
    archive: zipfile.ZipFile,
    entries: List[Tuple[zipfile.ZipInfo, str]],
    data: Dict[str, Any],
    name: Optional[str],
) -> ImportResult:
    from open_notebook.domain import organization
    from open_notebook.graphs.chat import NODE_NAME
    from open_notebook.graphs.chat import graph as chat_graph

    if data.get("format") != BUNDLE_FORMAT:
        raise InvalidInputError("This file is not an Open Notebook notebook bundle")
    version = data.get("format_version")
    if not isinstance(version, int) or version > BUNDLE_FORMAT_VERSION:
        raise InvalidInputError(
            f"Bundle format {version!r} is newer than this version of Open "
            "Notebook understands. Upgrade Open Notebook, then import."
        )
    notebook = data.get("notebook") or {}
    by_name = {entry_name: info for info, entry_name in entries}

    notebook_id = await _create(
        "notebook",
        {
            "name": (name or notebook.get("name") or "Imported notebook")[:200],
            "description": notebook.get("description") or "",
            "archived": False,
        },
    )
    result = ImportResult(
        notebook_id=notebook_id,
        notebook_name=name or notebook.get("name") or "Imported notebook",
        kind="bundle",
    )
    mapping: Dict[str, str] = {}

    # Pass 1: create records and learn the new ids. Text that can cite other
    # records (notes, insights, chats) is written in pass 2.
    pending_insights: List[Tuple[str, Dict[str, Any]]] = []
    for source in data.get("sources") or []:
        asset: Dict[str, Any] = {}
        if source.get("url"):
            asset["url"] = source["url"]
        file_entry = source.get("file")
        if file_entry and check_member_name(str(file_entry)) in by_name:
            entry_name = check_member_name(str(file_entry))
            asset["file_path"] = _save_upload(archive, by_name[entry_name], entry_name)
            result.files += 1
        new_id = await _create(
            "source",
            {
                "title": source.get("title"),
                "topics": source.get("topics") or [],
                "full_text": source.get("full_text"),
                "asset": asset or None,
            },
        )
        mapping[str(source.get("id"))] = new_id
        await _relate(new_id, "reference", notebook_id)
        result.sources += 1
        if source.get("tags"):
            await organization.set_tags(new_id, list(source["tags"]))
        for insight in source.get("insights") or []:
            pending_insights.append((new_id, insight))
        if (source.get("full_text") or "").strip() and await _queue(
            "embed_source", {"source_id": new_id}
        ):
            result.queued_for_embedding += 1

    pending_notes: List[Tuple[str, Dict[str, Any]]] = []
    for note in data.get("notes") or []:
        content = note.get("content") or ""
        if not content.strip():
            result.skipped.append(f"note without content: {note.get('title')!r}")
            continue
        new_id = await _create(
            "note",
            {
                "title": note.get("title"),
                "note_type": note.get("note_type")
                if note.get("note_type") in ("human", "ai")
                else "human",
                "content": content,
            },
        )
        mapping[str(note.get("id"))] = new_id
        await _relate(new_id, "artifact", notebook_id)
        pending_notes.append((new_id, note))
        result.notes += 1

    for source_id, insight in pending_insights:
        if not (insight.get("content") or "").strip():
            continue
        new_id = await _create(
            "source_insight",
            {
                "source": ensure_record_id(source_id),
                "insight_type": insight.get("insight_type") or "insight",
                "content": insight["content"],
            },
        )
        old = str(insight.get("id") or "")
        mapping[old] = new_id
        if ":" in old:
            # Answers cite insights both as `source_insight:x` and `insight:x`.
            mapping["insight:" + old.split(":", 1)[1]] = (
                "insight:" + new_id.split(":", 1)[1]
            )
        result.insights += 1

    # Pass 2: rewrite citations now that every new id is known.
    for new_id, note in pending_notes:
        remapped = remap_ids(note.get("content") or "", mapping)
        if remapped != note.get("content"):
            await repo_query(
                "UPDATE $id SET content = $content",
                {"id": ensure_record_id(new_id), "content": remapped},
            )
        if note.get("tags"):
            await organization.set_tags(new_id, list(note["tags"]))
        if await _queue("embed_note", {"note_id": new_id}):
            result.queued_for_embedding += 1
    for old, new_id in list(mapping.items()):
        if not new_id.startswith("source_insight:"):
            continue
        rows = await repo_query(
            "SELECT VALUE content FROM $id", {"id": ensure_record_id(new_id)}
        )
        original = str(rows[0]) if rows else ""
        remapped = remap_ids(original, mapping)
        if rows and remapped != original:
            await repo_query(
                "UPDATE $id SET content = $content",
                {"id": ensure_record_id(new_id), "content": remapped},
            )
        if await _queue("embed_insight", {"insight_id": new_id}):
            result.queued_for_embedding += 1

    from langchain_core.messages import AIMessage, HumanMessage

    for chat in data.get("chat_sessions") or []:
        session_id = await _create(
            "chat_session",
            {"title": chat.get("title") or "Imported chat"},
        )
        await _relate(session_id, "refers_to", notebook_id)
        messages: List[Any] = []
        for message in chat.get("messages") or []:
            text = remap_ids(str(message.get("content") or ""), mapping)
            if message.get("type") == "human":
                messages.append(HumanMessage(content=text))
            elif message.get("type") == "ai":
                messages.append(AIMessage(content=text))
        if messages:
            await chat_graph.aupdate_state(
                {"configurable": {"thread_id": session_id}},
                {"messages": messages},
                as_node=NODE_NAME,
            )
        result.chat_sessions += 1

    await _import_studio(data, notebook_id, mapping, result, archive, by_name)

    if notebook.get("tags"):
        await organization.set_tags(notebook_id, list(notebook["tags"]))
    return result


def _parse_time(value: Any) -> Optional[datetime]:
    try:
        parsed = datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _restore_artifact_files(
    artifact_id: str,
    artifact: Dict[str, Any],
    archive: Optional[zipfile.ZipFile],
    by_name: Dict[str, zipfile.ZipInfo],
) -> List[Dict[str, Any]]:
    """Copy an artifact's files out of the bundle into its own folder."""
    from open_notebook.artifacts import files as artifact_files

    if archive is None:
        return []
    restored = []
    for record in (artifact.get("files") or [])[:100]:
        if not isinstance(record, dict):
            continue
        try:
            entry = check_member_name(str(record.get("file") or ""))
        except InvalidInputError:
            continue
        info = by_name.get(entry)
        if info is None or not entry.startswith("studio-files/"):
            continue
        with archive.open(info) as handle:
            data = handle.read(MAX_ENTRY_BYTES + 1)
        if len(data) > MAX_ENTRY_BYTES:
            continue
        role = str(record.get("role") or "file")[:40]
        written = artifact_files.write_file(
            artifact_id,
            1,
            artifact_files.safe_name(str(record.get("name") or "file")),
            data,
            role,
        )
        journal = _JOURNAL.get()
        if journal is not None:
            path = artifact_files.resolve_file(written)
            if path is not None:
                journal.files.append(str(path))
        restored.append(written)
    return restored


async def _import_studio(
    data: Dict[str, Any],
    notebook_id: str,
    mapping: Dict[str, str],
    result: ImportResult,
    archive: Optional[zipfile.ZipFile] = None,
    by_name: Optional[Dict[str, zipfile.ZipInfo]] = None,
) -> None:
    """Recreate Studio artifacts and flashcards, pointing at the new sources."""
    notebook = ensure_record_id(notebook_id)
    # Neither table has schema defaults for its timestamps (the domain models
    # set them on save), and the Studio list and the study queue order by
    # `created`. Keep the original order: one tick per record.
    now = datetime.now(timezone.utc)
    ticks = iter(range(1_000_000))

    def stamps() -> Dict[str, Any]:
        moment = now + timedelta(microseconds=next(ticks))
        return {"created": moment, "updated": moment}

    type_ids = {
        str(row["name"]): str(row["id"])
        for row in await repo_query("SELECT id, name FROM artifact_type")
    }
    for artifact in data.get("artifacts") or []:
        content = artifact.get("content")
        output_format = artifact.get("output_format")
        if not isinstance(content, str) or not content.strip():
            continue
        if output_format not in (
            "markdown",
            "mermaid",
            "json",
            "html",
        ) or not artifact.get("renderer"):
            result.skipped.append(
                f"artifact of unknown kind: {artifact.get('title')!r}"
            )
            continue
        type_name = str(artifact.get("type_name") or "artifact")
        new_id = await _create(
            "generated_artifact",
            {
                "notebook": notebook,
                # The type of the same name here, if there is one.
                "type_id": type_ids.get(type_name),
                "type_name": type_name,
                "type_title": artifact.get("type_title") or type_name,
                "title": artifact.get("title")
                or artifact.get("type_title")
                or type_name,
                "status": "completed",
                "output_format": output_format,
                "renderer": str(artifact["renderer"]),
                # Citations inside the content point at the imported sources.
                "content": remap_ids(content, mapping),
                "source_ids": [
                    mapping[str(old)]
                    for old in artifact.get("source_ids") or []
                    if str(old) in mapping
                ],
                "instructions": artifact.get("instructions"),
                "meta": artifact.get("meta")
                if isinstance(artifact.get("meta"), dict)
                else {},
                **stamps(),
            },
        )
        files = _restore_artifact_files(new_id, artifact, archive, by_name or {})
        if files:
            await repo_query(
                "UPDATE $id SET files = $files, version = 1",
                {"id": ensure_record_id(new_id), "files": files},
            )
        mapping[str(artifact.get("id"))] = new_id
        result.artifacts += 1

    for card in data.get("flashcards") or []:
        front, back = str(card.get("front") or ""), str(card.get("back") or "")
        if not front.strip() or not back.strip():
            continue
        artifact_id = mapping.get(str(card.get("artifact")))
        state = card.get("state") if card.get("state") in _CARD_STATES else "new"
        fields: Dict[str, Any] = {
            "notebook": notebook,
            "artifact": artifact_id,
            "front": front,
            "back": back,
            "tags": [str(tag) for tag in card.get("tags") or []][:10],
            "source_id": mapping.get(str(card.get("source_id"))),
            "suspended": bool(card.get("suspended")),
            "state": state,
            "reps": 0,
            "lapses": 0,
            **stamps(),
        }
        if fields["source_id"]:
            # The passage offsets only mean something with their source.
            for key in ("quote", "char_start", "char_end"):
                fields[key] = card.get(key)
        due = _parse_time(card.get("due"))
        if state != "new" and due:
            fields.update(
                step=card.get("step") if isinstance(card.get("step"), int) else None,
                stability=_number(card.get("stability")),
                difficulty=_number(card.get("difficulty")),
                due=due,
                last_review=_parse_time(card.get("last_review")),
                reps=_count(card.get("reps")),
                lapses=_count(card.get("lapses")),
            )
        else:
            fields["state"] = "new"
        await _create("flashcard", fields)
        result.flashcards += 1


def _number(value: Any) -> Optional[float]:
    return float(value) if isinstance(value, (int, float)) else None


def _count(value: Any) -> int:
    return value if isinstance(value, int) and value >= 0 else 0


def _is_note_path(name: str) -> bool:
    parts = [p.lower() for p in name.split("/")[:-1]]
    return any(part in NOTE_FOLDERS for part in parts)


async def _import_files(
    archive: zipfile.ZipFile,
    entries: List[Tuple[zipfile.ZipInfo, str]],
    name: Optional[str],
    fallback_name: str,
) -> ImportResult:
    """A zip of source files, with optional notes as Markdown/text.

    Markdown and text files in a `notes/` folder become notes. Every other
    Markdown or text file becomes a text source. Any other file is stored as an
    upload and handed to the normal source pipeline (extraction + embedding).
    """
    usable = [
        (info, entry)
        for info, entry in entries
        if os.path.basename(entry).lower() not in _SKIP_NAMES
        and not os.path.basename(entry).startswith("._")
        and "__MACOSX" not in entry.split("/")
    ]
    if not usable:
        raise InvalidInputError("The archive contains no files to import")

    notebook_name = (name or fallback_name or "Imported notebook")[:200]
    notebook_id = await _create(
        "notebook", {"name": notebook_name, "description": "", "archived": False}
    )
    result = ImportResult(
        notebook_id=notebook_id, notebook_name=notebook_name, kind="files"
    )

    for info, entry in usable:
        base = os.path.basename(entry)
        stem, extension = os.path.splitext(base)
        extension = extension.lower()
        if extension in TEXT_EXTENSIONS:
            fields, body = parse_front_matter(_read_text(archive, info, MAX_JSON_BYTES))
            title = str(fields.get("title") or stem)
            if not body.strip():
                result.skipped.append(f"{entry} (empty)")
                continue
            if _is_note_path(entry):
                note_id = await _create(
                    "note", {"title": title, "note_type": "human", "content": body}
                )
                await _relate(note_id, "artifact", notebook_id)
                result.notes += 1
                if await _queue("embed_note", {"note_id": note_id}):
                    result.queued_for_embedding += 1
            else:
                url = fields.get("url") or fields.get("source")
                asset = (
                    {"url": url}
                    if isinstance(url, str) and url.startswith(("http://", "https://"))
                    else None
                )
                source_id = await _create(
                    "source",
                    {"title": title, "topics": [], "full_text": body, "asset": asset},
                )
                await _relate(source_id, "reference", notebook_id)
                result.sources += 1
                if await _queue("embed_source", {"source_id": source_id}):
                    result.queued_for_embedding += 1
            continue

        if _is_note_path(entry):
            result.skipped.append(f"{entry} (notes must be Markdown or text)")
            continue
        path = _save_upload(archive, info, base)
        result.files += 1
        source_id = await _create(
            "source", {"title": stem, "topics": [], "asset": {"file_path": path}}
        )
        await _relate(source_id, "reference", notebook_id)
        result.sources += 1
        if await _queue(
            "process_source",
            {
                "source_id": source_id,
                "content_state": {"file_path": path, "delete_source": False},
                "notebook_ids": [notebook_id],
                "transformations": [],
                "embed": True,
            },
        ):
            result.queued_for_processing += 1
        else:
            result.warnings.append(f"{entry} was stored but could not be queued")
    return result


async def import_archive(
    archive_path: str, name: Optional[str] = None, original_filename: str = ""
) -> ImportResult:
    """Import a zip: a notebook bundle if it has our `notebook.json`, else files."""
    try:
        archive = zipfile.ZipFile(archive_path)
    except (zipfile.BadZipFile, OSError) as e:
        raise InvalidInputError(f"Not a readable zip archive: {e}") from e
    with archive:
        entries = _checked_entries(archive)
        manifest = next((info for info, entry in entries if entry == MANIFEST), None)
        data: Any = None
        if manifest is not None:
            try:
                data = json.loads(_read_text(archive, manifest, MAX_JSON_BYTES))
            except ValueError as e:
                raise InvalidInputError(f"notebook.json is not valid JSON: {e}") from e
        # A failure part-way must not leave half a notebook behind.
        journal = _Journal()
        token = _JOURNAL.set(journal)
        try:
            if isinstance(data, dict) and data.get("format") == BUNDLE_FORMAT:
                return await _import_bundle(archive, entries, data, name)
            fallback = os.path.splitext(os.path.basename(original_filename or ""))[0]
            return await _import_files(archive, entries, name, fallback)
        except Exception:
            await journal.undo()
            raise
        finally:
            _JOURNAL.reset(token)


def new_temp_path(suffix: str) -> str:
    handle, path = tempfile.mkstemp(prefix="open-notebook-", suffix=suffix)
    os.close(handle)
    return path
