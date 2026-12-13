"""Watched local folders.

A folder watcher may only read below a base directory the operator listed in
``OPEN_NOTEBOOK_WATCH_DIRS``. Without that variable the feature is off: the
API is not allowed to read arbitrary paths of the machine it runs on.

Containment is checked on real paths (symlinks and ``..`` resolved), both for
the folder when the watcher is saved and for every file on every run.
Symlinked files and directories inside the folder are skipped, so a link
planted in a watched folder cannot pull in a file from outside it.
"""

import asyncio
import os
import re
import shutil
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

from open_notebook.config import UPLOADS_FOLDER
from open_notebook.exceptions import ConfigurationError, InvalidInputError
from open_notebook.watchers.types import Collected, SeenChecker, WatchItem

WATCH_DIRS_ENV = "OPEN_NOTEBOOK_WATCH_DIRS"
# Text documents only: audio and video would be sent to a speech-to-text
# model on every sync, which is not something a folder should do unasked.
SUPPORTED_EXTENSIONS = {
    ".pdf",
    ".txt",
    ".md",
    ".markdown",
    ".html",
    ".htm",
    ".docx",
    ".pptx",
    ".xlsx",
    ".epub",
}
MAX_SCAN_FILES = 5000


def allowed_watch_dirs() -> List[Path]:
    """Real paths of the configured base directories that exist."""
    raw = os.getenv(WATCH_DIRS_ENV) or ""
    parts = [
        part.strip() for chunk in raw.split(os.pathsep) for part in chunk.split(",")
    ]
    bases: List[Path] = []
    for part in parts:
        if not part:
            continue
        real = Path(os.path.realpath(part))
        if real.is_dir() and real not in bases:
            bases.append(real)
    return bases


def _max_file_bytes() -> int:
    try:
        megabytes = float(os.getenv("OPEN_NOTEBOOK_MAX_UPLOAD_SIZE_MB") or 100)
    except ValueError:
        megabytes = 100
    return int(megabytes * 1024 * 1024)


def resolve_watch_folder(path: str) -> Path:
    """Resolve a user-supplied folder to a real path inside an allowed base.

    A relative path is taken relative to each base in turn. Raises
    ConfigurationError when no base is configured and InvalidInputError when
    the folder is missing or outside every base.
    """
    bases = allowed_watch_dirs()
    if not bases:
        raise ConfigurationError(
            f"Folder watching is not enabled. Set {WATCH_DIRS_ENV} to the "
            "directories that may be watched."
        )
    text = (path or "").strip()
    if not text or "\x00" in text:
        raise InvalidInputError("A folder path is required")

    candidates = (
        [Path(text)] if os.path.isabs(text) else [base / text for base in bases]
    )
    for candidate in candidates:
        real = Path(os.path.realpath(candidate))
        if not real.is_dir():
            continue
        if any(real == base or real.is_relative_to(base) for base in bases):
            return real
    raise InvalidInputError(
        "The folder does not exist or is outside the directories allowed by "
        f"{WATCH_DIRS_ENV}"
    )


def scan_folder(root: Path) -> tuple[List[WatchItem], List[str]]:
    """List the supported files below ``root`` (sorted, oldest first).

    Returns the items and notes about what was skipped. ``external_id`` is the
    path relative to the watched folder.
    """
    root_real = Path(os.path.realpath(root))
    found: List[tuple[float, WatchItem]] = []
    notes: List[str] = []
    skipped_links = 0
    skipped_large = 0
    limit = _max_file_bytes()

    for current, dirnames, filenames in os.walk(root_real, followlinks=False):
        # Never descend into hidden directories or directory symlinks.
        dirnames[:] = sorted(
            name
            for name in dirnames
            if not name.startswith(".")
            and not os.path.islink(os.path.join(current, name))
        )
        for name in sorted(filenames):
            if name.startswith("."):
                continue
            if Path(name).suffix.lower() not in SUPPORTED_EXTENSIONS:
                continue
            full = Path(current) / name
            if full.is_symlink():
                skipped_links += 1
                continue
            real = Path(os.path.realpath(full))
            if not real.is_relative_to(root_real) or not real.is_file():
                skipped_links += 1
                continue
            stat = real.stat()
            if stat.st_size == 0:
                continue
            if stat.st_size > limit:
                skipped_large += 1
                continue
            relative = real.relative_to(root_real).as_posix()
            found.append(
                (
                    stat.st_mtime,
                    WatchItem(
                        external_id=relative,
                        title=Path(name).stem,
                        local_path=str(real),
                    ),
                )
            )
            if len(found) >= MAX_SCAN_FILES:
                notes.append(f"Only the first {MAX_SCAN_FILES} files were scanned")
                break
        if len(found) >= MAX_SCAN_FILES:
            break

    if skipped_links:
        notes.append(f"Skipped {skipped_links} symbolic link(s)")
    if skipped_large:
        notes.append(f"Skipped {skipped_large} file(s) over the upload size limit")
    found.sort(key=lambda pair: (pair[0], pair[1].external_id))
    return [item for _, item in found], notes


_UNSAFE_NAME_RE = re.compile(r"[^A-Za-z0-9._-]+")


def copy_into_uploads(source_path: str, root: Path) -> str:
    """Copy a watched file into the uploads folder and return the copy's path.

    The source pipeline only reads files below the uploads folder, and may
    delete them after processing: it must never be handed the user's
    original. The file is re-checked for containment and opened without
    following a final symlink, so a file swapped for a link between the scan
    and the copy is refused.
    """
    root_real = Path(os.path.realpath(root))
    real = Path(os.path.realpath(source_path))
    if not real.is_relative_to(root_real):
        raise InvalidInputError("File is outside the watched folder")

    safe_name = _UNSAFE_NAME_RE.sub("_", real.name).strip("._") or "file"
    destination = (
        Path(UPLOADS_FOLDER) / f"watch-{uuid.uuid4().hex[:12]}-{safe_name[-120:]}"
    )
    destination.parent.mkdir(parents=True, exist_ok=True)

    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(str(real), flags)
    try:
        with os.fdopen(descriptor, "rb") as reader, open(destination, "wb") as writer:
            shutil.copyfileobj(reader, writer)
    except Exception:
        destination.unlink(missing_ok=True)
        raise
    return str(destination)


async def collect_folder(
    config: Dict[str, Any],
    state: Dict[str, Any],
    max_items: int,
    seen: SeenChecker,
    client: Optional[Any] = None,
) -> Collected:
    """Return up to ``max_items`` files that have not been added yet."""
    root = resolve_watch_folder(str(config.get("path") or ""))
    items, notes = await asyncio.to_thread(scan_folder, root)
    already = await seen([item.external_id for item in items])
    fresh = [item for item in items if item.external_id not in already]

    def _fetcher(item: WatchItem):
        async def fetch() -> Optional[str]:
            return await asyncio.to_thread(
                copy_into_uploads, str(item.local_path), root
            )

        return fetch

    selected = fresh[:max_items]
    for item in selected:
        item.fetch = _fetcher(item)
    return Collected(items=selected, state=dict(state), notes=notes)
