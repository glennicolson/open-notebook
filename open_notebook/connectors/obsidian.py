"""An Obsidian vault in a folder on the server.

The vault must be inside a directory the operator listed in
``OPEN_NOTEBOOK_WATCH_DIRS`` (the allow-list of folder watching): the same
containment rules apply (real paths, no symlinks, no hidden folders such as
``.obsidian`` or ``.trash``). Notes are imported as they are written,
front matter and ``[[wikilinks]]`` included, so the notebook keeps the
vault's structure; the title is the front matter ``title`` or the file name.
Attachments (PDF, Office files, images) are optional and go through the
normal file pipeline.
"""

import asyncio
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from open_notebook.connectors.base import (
    MAX_ITEMS_PER_LISTING,
    Connector,
    FetchedContent,
    FieldSpec,
    RemoteEntry,
    RemoteItem,
    truncate_text,
)
from open_notebook.exceptions import InvalidInputError
from open_notebook.watchers.folder import (
    _max_file_bytes,
    copy_into_uploads,
    resolve_watch_folder,
)

NOTE_EXTENSIONS = {".md", ".markdown"}
ATTACHMENT_EXTENSIONS = {
    ".pdf", ".docx", ".pptx", ".xlsx", ".epub", ".png", ".jpg", ".jpeg",
    ".webp", ".gif", ".heic", ".txt", ".html", ".htm",
}  # fmt: skip
_FRONT_MATTER_RE = re.compile(r"\A---\s*\n(.*?)\n---\s*\n", re.DOTALL)
_TITLE_RE = re.compile(r"^title:\s*(.+?)\s*$", re.MULTILINE | re.IGNORECASE)


def note_title(text: str, fallback: str) -> str:
    match = _FRONT_MATTER_RE.match(text)
    if match:
        title = _TITLE_RE.search(match.group(1))
        if title:
            return title.group(1).strip().strip("\"'")[:200] or fallback
    return fallback


def _relative_ok(relative: str) -> str:
    rel = (relative or "").strip().strip("/")
    if "\x00" in rel or any(part in ("..", "") for part in rel.split("/") if rel):
        raise InvalidInputError("Invalid path inside the vault")
    if any(part.startswith(".") for part in rel.split("/") if part):
        raise InvalidInputError("Hidden folders are not imported")
    return rel


class ObsidianConnector(Connector):
    type = "obsidian"
    label = "Obsidian vault"
    auth = "folder"
    docs_anchor = "obsidian-vault"
    config_fields = [
        FieldSpec(
            "path", "Vault folder", required=True,
            help="A folder inside OPEN_NOTEBOOK_WATCH_DIRS on the server",
        )
    ]  # fmt: skip
    selection_fields = [
        FieldSpec("folders", "Folders", kind="list", help="Empty: the whole vault"),
        FieldSpec("include_attachments", "Add attachments", kind="bool", default=False),
    ]

    @classmethod
    async def validate_config(cls, config: Dict[str, Any]) -> Dict[str, Any]:
        clean = await super().validate_config(config)
        clean["path"] = str(resolve_watch_folder(str(clean.get("path") or "")))
        return clean

    @classmethod
    def validate_selection(cls, selection: Dict[str, Any]) -> Dict[str, Any]:
        clean = super().validate_selection(selection)
        clean["folders"] = [_relative_ok(folder) for folder in clean["folders"]]
        return clean

    @property
    def root(self) -> Path:
        # Re-resolved on every use: the allow-list may have changed.
        return resolve_watch_folder(str(self.config.get("path") or ""))

    def _inside(self, relative: str) -> Path:
        root = self.root
        target = Path(os.path.realpath(root / _relative_ok(relative)))
        if not (target == root or target.is_relative_to(root)):
            raise InvalidInputError("The path is outside the vault")
        return target

    def _scan(
        self, folders: List[str], attachments: bool
    ) -> List[Tuple[str, Path, os.stat_result]]:
        root = self.root
        starts = [self._inside(folder) for folder in folders] or [root]
        found: List[Tuple[str, Path, os.stat_result]] = []
        limit = _max_file_bytes()
        allowed = NOTE_EXTENSIONS | (ATTACHMENT_EXTENSIONS if attachments else set())
        for start in starts:
            for current, dirnames, filenames in os.walk(start, followlinks=False):
                dirnames[:] = sorted(
                    d
                    for d in dirnames
                    if not d.startswith(".")
                    and not os.path.islink(os.path.join(current, d))
                )
                for name in sorted(filenames):
                    if name.startswith(".") or Path(name).suffix.lower() not in allowed:
                        continue
                    full = Path(current) / name
                    if full.is_symlink():
                        continue
                    real = Path(os.path.realpath(full))
                    if not real.is_relative_to(root) or not real.is_file():
                        continue
                    stat = real.stat()
                    if stat.st_size == 0 or stat.st_size > limit:
                        continue
                    found.append((real.relative_to(root).as_posix(), real, stat))
                    if len(found) >= MAX_ITEMS_PER_LISTING:
                        return found
        return found

    async def test(self) -> str:
        files = await asyncio.to_thread(self._scan, [], False)
        return f"{len(files)} notes"

    async def browse(
        self, parent: Optional[str] = None, query: Optional[str] = None
    ) -> List[RemoteEntry]:
        folder = self._inside(parent or "")
        root = self.root

        def listing() -> List[RemoteEntry]:
            entries: List[RemoteEntry] = []
            for child in sorted(folder.iterdir()):
                if child.name.startswith(".") or child.is_symlink():
                    continue
                relative = child.relative_to(root).as_posix()
                if child.is_dir():
                    entries.append(
                        RemoteEntry(
                            id=relative,
                            title=child.name,
                            kind="folder",
                            has_children=True,
                            selectable_as="folders",
                        )
                    )
                elif child.suffix.lower() in NOTE_EXTENSIONS:
                    entries.append(
                        RemoteEntry(id=relative, title=child.stem, kind="file")
                    )
            return entries

        return await asyncio.to_thread(listing)

    async def list_items(self, selection: Dict[str, Any]) -> List[RemoteItem]:
        files = await asyncio.to_thread(
            self._scan,
            list(selection.get("folders") or []),
            bool(selection.get("include_attachments")),
        )
        return [
            RemoteItem(
                external_id=relative,
                title=Path(relative).stem,
                version=f"{stat.st_mtime_ns}:{stat.st_size}",
            )
            for relative, _, stat in files
        ]

    async def fetch(self, item: RemoteItem) -> FetchedContent:
        path = self._inside(item.external_id)
        if not path.is_file() or path.is_symlink():
            raise InvalidInputError(f"'{item.external_id}' is no longer in the vault")
        stat = path.stat()
        version = f"{stat.st_mtime_ns}:{stat.st_size}"
        if path.suffix.lower() in NOTE_EXTENSIONS:
            text = await asyncio.to_thread(path.read_text, "utf-8", "replace")
            title = note_title(text, path.stem)
            return FetchedContent(
                title=title, text=truncate_text(text), version=version
            )
        copied = await asyncio.to_thread(copy_into_uploads, str(path), self.root)
        return FetchedContent(title=path.stem, file_path=copied, version=version)

    async def item_version(self, external_id: str) -> Optional[str]:
        path = self._inside(external_id)
        if not path.is_file():
            return None
        stat = path.stat()
        return f"{stat.st_mtime_ns}:{stat.st_size}"
