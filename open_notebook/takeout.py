"""Import a Google Takeout export of NotebookLM / Gemini Notebook.

Google does not publish the layout of this export, and it has changed over
time, so the parser is tolerant rather than exact. What it expects, from
Google's admin documentation and exports seen in the wild:

    Takeout/
      NotebookLM/                  (or "Gemini Notebook(s)", "Notebooks")
        <notebook title>/
          <notebook title>.json    metadata (title, source links), optional
          Sources/                 one file per source: HTML (parsed text),
                                   text/Markdown, PDF, Office files, JSON
          Notes/                   notes, mostly HTML
          Chat history/ ...        chat or saved responses (JSON/HTML/text)
          Audio Overviews/         generated audio (not imported)

Every notebook becomes a notebook here; sources become sources (processed
like an upload), notes and saved responses become human notes, a chat
becomes one note. Anything not understood is listed as skipped, never an
error. Links listed in metadata are someone else's choice from our point of
view, so they are added with ``public_only=True``.
"""

import json
import posixpath
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any, Awaitable, Callable, Dict, List, Optional, Tuple

from loguru import logger

from open_notebook.config import UPLOADS_FOLDER
from open_notebook.connectors.base import safe_file_name
from open_notebook.exceptions import InvalidInputError, OpenNotebookError
from open_notebook.extraction.rich_text import html_to_markdown

MAX_ENTRIES = 20_000
MAX_TOTAL_BYTES = 2 * 1024 * 1024 * 1024
MAX_FILE_BYTES = 100 * 1024 * 1024
MAX_NOTEBOOKS = 200
_ROOT_MARKERS = {
    "notebooklm",
    "notebook lm",
    "gemini notebook",
    "gemini notebooks",
    "notebooks",
}
_TEXT_SUFFIXES = {".txt", ".md", ".markdown"}
_HTML_SUFFIXES = {".html", ".htm"}
_FILE_SUFFIXES = {
    ".pdf", ".docx", ".doc", ".pptx", ".ppt", ".xlsx", ".xls", ".epub",
    ".csv", ".odt", ".rtf", ".png", ".jpg", ".jpeg", ".webp", ".mp3",
    ".m4a", ".wav",
}  # fmt: skip
_AUDIO_SUFFIXES = {".mp3", ".m4a", ".wav", ".ogg", ".aac"}


@dataclass
class TakeoutEntry:
    path: str  # inside the zip
    name: str
    role: str  # source | note | chat | metadata | audio | unknown


@dataclass
class TakeoutNotebook:
    name: str
    entries: List[TakeoutEntry] = field(default_factory=list)


@dataclass
class TakeoutPlan:
    notebooks: List[TakeoutNotebook] = field(default_factory=list)
    skipped: List[str] = field(default_factory=list)


def _safe_parts(name: str) -> Optional[List[str]]:
    if "\x00" in name or name.startswith("/") or "\\" in name:
        return None
    parts = [part for part in name.split("/") if part]
    if any(part in (".", "..") for part in parts):
        return None
    return parts


def _role(folder_parts: List[str], file_name: str) -> str:
    suffix = PurePosixPath(file_name).suffix.lower()
    folders = " / ".join(folder_parts).lower()
    if suffix in _AUDIO_SUFFIXES and ("audio" in folders or "overview" in folders):
        return "audio"
    if "audio" in folders and "overview" in folders:
        return "audio"
    if "source" in folders:
        return "source"
    if "note" in folders:
        return "note"
    if any(word in folders for word in ("chat", "conversation", "saved", "response")):
        return "chat"
    if not folder_parts and suffix == ".json":
        return "metadata"
    if not folder_parts and suffix in _TEXT_SUFFIXES | _HTML_SUFFIXES:
        # Loose files in a notebook folder: most often notes.
        return "note"
    if suffix in _FILE_SUFFIXES:
        return "source"
    return "unknown"


def plan_takeout(archive: zipfile.ZipFile) -> TakeoutPlan:
    """Group the archive's files by notebook, without extracting anything."""
    infos = archive.infolist()
    if len(infos) > MAX_ENTRIES:
        raise InvalidInputError(f"The archive has more than {MAX_ENTRIES} files")
    if sum(info.file_size for info in infos) > MAX_TOTAL_BYTES:
        raise InvalidInputError("The archive is too large once unpacked")
    plan = TakeoutPlan()
    by_name: Dict[str, TakeoutNotebook] = {}
    for info in infos:
        if info.is_dir():
            continue
        parts = _safe_parts(info.filename)
        if parts is None:
            plan.skipped.append(f"{info.filename}: unsafe path")
            continue
        file_name = parts[-1]
        if file_name.startswith(".") or file_name.lower() in ("archive_browser.html",):
            continue
        folders = parts[:-1]
        if folders and folders[0].lower() == "takeout":
            folders = folders[1:]
        marker = next(
            (i for i, part in enumerate(folders) if part.lower() in _ROOT_MARKERS),
            None,
        )
        if marker is not None:
            folders = folders[marker + 1 :]
        if not folders:
            notebook_name, inner = "Imported from Google Takeout", []
        else:
            notebook_name, inner = folders[0], folders[1:]
        if info.file_size > MAX_FILE_BYTES:
            plan.skipped.append(f"{info.filename}: larger than the import limit")
            continue
        notebook = by_name.get(notebook_name)
        if notebook is None:
            if len(by_name) >= MAX_NOTEBOOKS:
                plan.skipped.append(f"{info.filename}: too many notebooks")
                continue
            notebook = by_name[notebook_name] = TakeoutNotebook(name=notebook_name)
        notebook.entries.append(
            TakeoutEntry(
                path=info.filename, name=file_name, role=_role(inner, file_name)
            )
        )
    plan.notebooks = list(by_name.values())
    return plan


def _title_of(name: str) -> str:
    return PurePosixPath(name).stem.replace("_", " ").strip()[:200] or "Untitled"


def _decode(data: bytes) -> str:
    return data.decode("utf-8", "replace").lstrip("﻿")


def text_of(name: str, data: bytes) -> Optional[Tuple[str, str]]:
    """(title, markdown) for a text-like file, or None."""
    suffix = PurePosixPath(name).suffix.lower()
    title = _title_of(name)
    if suffix in _TEXT_SUFFIXES:
        return title, _decode(data)
    if suffix in _HTML_SUFFIXES:
        html = _decode(data)
        match = re.search(r"<title[^>]*>(.*?)</title>", html, re.I | re.S)
        if match and match.group(1).strip():
            title = re.sub(r"\s+", " ", match.group(1)).strip()[:200]
        return title, html_to_markdown(html)
    if suffix == ".json":
        try:
            value = json.loads(_decode(data))
        except ValueError:
            return None
        if isinstance(value, dict):
            body = next(
                (
                    value[key]
                    for key in ("content", "text", "body", "markdown")
                    if isinstance(value.get(key), str)
                ),
                None,
            )
            if body is not None:
                return str(value.get("title") or title)[:200], body
    return None


def chat_to_markdown(value: Any) -> Optional[str]:
    """A chat export (a list of messages, or {messages: [...]}) as Markdown."""
    messages = value.get("messages") if isinstance(value, dict) else value
    if not isinstance(messages, list):
        return None
    lines: List[str] = []
    for message in messages:
        if not isinstance(message, dict):
            continue
        role = str(
            message.get("role") or message.get("author") or message.get("sender") or ""
        ).lower()
        text = message.get("text") or message.get("content") or message.get("message")
        if isinstance(text, list):
            text = "\n".join(
                str(part.get("text", part)) if isinstance(part, dict) else str(part)
                for part in text
            )
        if not text:
            continue
        speaker = "You" if role in ("user", "human", "you") else "NotebookLM"
        lines.append(f"**{speaker}:** {text}")
    return "\n\n".join(lines) or None


def metadata_links(value: Any) -> Tuple[Optional[str], List[str]]:
    """Notebook title and the source links listed in a metadata file."""
    if not isinstance(value, dict):
        return None, []
    title = value.get("title") or value.get("name")
    links: List[str] = []
    for source in value.get("sources") or []:
        if isinstance(source, dict):
            url = source.get("url") or source.get("uri") or source.get("link")
            if isinstance(url, str) and url.startswith(("http://", "https://")):
                links.append(url)
    return (str(title)[:200] if title else None), links[:500]


Ingest = Callable[..., Awaitable[str]]
CreateNotebook = Callable[[str, str], Awaitable[str]]
CreateNote = Callable[[str, str, str], Awaitable[str]]


async def _create_notebook(name: str, description: str) -> str:
    from open_notebook.domain.notebook import Notebook

    notebook = Notebook(name=name, description=description)
    await notebook.save()
    return str(notebook.id)


async def _create_note(notebook_id: str, title: str, content: str) -> str:
    from open_notebook.domain.notebook import Note

    note = Note(title=title, content=content, note_type="human")
    await note.save()
    await note.add_to_notebook(notebook_id)
    return str(note.id)


def _extract_to_uploads(archive: zipfile.ZipFile, entry: TakeoutEntry) -> str:
    import uuid

    destination = Path(UPLOADS_FOLDER) / (
        f"takeout-{uuid.uuid4().hex[:12]}-{safe_file_name(entry.name)}"
    )
    destination.parent.mkdir(parents=True, exist_ok=True)
    with archive.open(entry.path) as src, open(destination, "wb") as dst:
        remaining = MAX_FILE_BYTES
        while chunk := src.read(1024 * 1024):
            remaining -= len(chunk)
            if remaining < 0:
                dst.close()
                destination.unlink(missing_ok=True)
                raise InvalidInputError(f"{entry.path}: larger than the import limit")
            dst.write(chunk)
    return str(destination)


async def import_takeout(
    zip_path: str,
    *,
    ingest: Optional[Ingest] = None,
    create_notebook: CreateNotebook = _create_notebook,
    create_note: CreateNote = _create_note,
) -> Dict[str, Any]:
    """Create notebooks, sources and notes from a Takeout zip. Returns counts,
    the new notebook ids and what was skipped (with a reason)."""
    if ingest is None:
        from open_notebook.ingest import ingest_source

        ingest = ingest_source
    try:
        archive = zipfile.ZipFile(zip_path)
    except (zipfile.BadZipFile, OSError) as e:
        raise InvalidInputError("This is not a zip file") from e
    summary: Dict[str, Any] = {
        "notebooks": [],
        "sources": 0,
        "notes": 0,
        "skipped": [],
    }
    with archive:
        plan = plan_takeout(archive)
        summary["skipped"].extend(plan.skipped)
        if not plan.notebooks:
            raise InvalidInputError(
                "No NotebookLM or Gemini Notebook data was found in this archive"
            )
        for book in plan.notebooks:
            name = book.name
            links: List[str] = []
            for entry in book.entries:
                if entry.role == "metadata":
                    try:
                        title, found = metadata_links(
                            json.loads(_decode(archive.read(entry.path)))
                        )
                    except ValueError:
                        summary["skipped"].append(f"{entry.path}: unreadable JSON")
                        continue
                    name = title or name
                    links.extend(found)
            notebook_id = await create_notebook(
                name[:200], "Imported from Google Takeout"
            )
            summary["notebooks"].append({"id": notebook_id, "name": name})
            for entry in book.entries:
                try:
                    kind = await _import_entry(
                        archive, entry, notebook_id, ingest, create_note
                    )
                except (
                    OpenNotebookError,
                    ValueError,
                    OSError,
                    zipfile.BadZipFile,
                ) as e:
                    summary["skipped"].append(f"{entry.path}: {e}"[:300])
                    continue
                if kind == "source":
                    summary["sources"] += 1
                elif kind == "note":
                    summary["notes"] += 1
                elif kind is not None:
                    summary["skipped"].append(f"{entry.path}: {kind}")
            for url in dict.fromkeys(links):
                try:
                    await ingest(
                        notebook_id,
                        url=url,
                        public_only=True,
                        origin={"kind": "url", "url": url},
                    )
                    summary["sources"] += 1
                except (OpenNotebookError, ValueError) as e:
                    summary["skipped"].append(f"{url}: {e}"[:300])
    summary["skipped"] = summary["skipped"][:200]
    logger.info(
        f"Takeout import: {len(summary['notebooks'])} notebook(s), "
        f"{summary['sources']} source(s), {summary['notes']} note(s)"
    )
    return summary


async def _import_entry(
    archive: zipfile.ZipFile,
    entry: TakeoutEntry,
    notebook_id: str,
    ingest: Ingest,
    create_note: CreateNote,
) -> Optional[str]:
    """Import one file. Returns "source", "note", None (metadata, handled
    elsewhere) or the reason it was skipped."""
    suffix = posixpath.splitext(entry.name)[1].lower()
    if entry.role == "metadata":
        return None
    if entry.role == "audio":
        return "audio overview (not imported)"
    if entry.role == "unknown":
        return "unknown file type"
    if entry.role == "source":
        if suffix in _FILE_SUFFIXES and suffix not in (".csv",):
            path = _extract_to_uploads(archive, entry)
            await ingest(notebook_id, file_path=path, title=_title_of(entry.name))
            return "source"
        parsed = text_of(entry.name, archive.read(entry.path))
        if parsed is None or not parsed[1].strip():
            return "no readable text"
        await ingest(notebook_id, content=parsed[1], title=parsed[0])
        return "source"
    data = archive.read(entry.path)
    if entry.role == "chat" and suffix == ".json":
        try:
            markdown = chat_to_markdown(json.loads(_decode(data)))
        except ValueError:
            markdown = None
        if markdown:
            await create_note(notebook_id, _title_of(entry.name), markdown)
            return "note"
    parsed = text_of(entry.name, data)
    if parsed is None or not parsed[1].strip():
        return "no readable text"
    await create_note(notebook_id, parsed[0], parsed[1])
    return "note"
