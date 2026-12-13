"""Archive plumbing for backups: checksums, containment, safe extraction.

A backup archive is untrusted input by the time it is restored: it may have
been edited, or not be ours at all. Nothing in it is written to disk before
`inspect_archive` has accepted every member (regular files and directories
only, relative paths, no `..`, no links or devices) and extraction re-checks
that each target resolves inside the destination.
"""

import hashlib
import io
import json
import os
import tarfile
from typing import Any, Dict, Iterator, List, Optional, Tuple

from open_notebook.exceptions import InvalidInputError

MANIFEST_NAME = "manifest.json"
MANIFEST_MAX_BYTES = 16 * 1024 * 1024
_CHUNK = 1024 * 1024


def sha256_file(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(_CHUNK), b""):
            digest.update(block)
    return digest.hexdigest()


def is_contained(root: str, path: str) -> bool:
    """True when `path` resolves to `root` itself or to something inside it."""
    safe_root = os.path.realpath(root)
    resolved = os.path.realpath(path)
    return resolved == safe_root or resolved.startswith(safe_root + os.sep)


def check_member_name(name: str) -> str:
    """Validate an archive member path; return it normalized (posix, relative)."""
    if not name or "\x00" in name:
        raise InvalidInputError("Archive contains an entry with an invalid name")
    normalized = name.replace("\\", "/")
    if normalized.startswith("/") or (len(normalized) > 1 and normalized[1] == ":"):
        raise InvalidInputError(f"Archive entry has an absolute path: {name!r}")
    parts = [p for p in normalized.split("/") if p not in ("", ".")]
    if not parts or any(p == ".." for p in parts):
        raise InvalidInputError(f"Archive entry escapes the archive root: {name!r}")
    return "/".join(parts)


def _check_member(member: tarfile.TarInfo) -> str:
    name = check_member_name(member.name)
    if member.issym() or member.islnk():
        raise InvalidInputError(f"Archive contains a link, which is refused: {name!r}")
    if not (member.isfile() or member.isdir()):
        raise InvalidInputError(
            f"Archive contains a special file, which is refused: {name!r}"
        )
    return name


def write_archive(
    target: str, manifest: Dict[str, Any], files: List[Tuple[str, str]]
) -> None:
    """Write a `.tar.gz` with the manifest first, then `(arcname, path)` files.

    The manifest leads so that listing backups only has to read the start of
    each archive. Links are never followed or stored.
    """
    payload = json.dumps(manifest, indent=2, ensure_ascii=False).encode("utf-8")
    with tarfile.open(target, "w:gz") as tar:
        info = tarfile.TarInfo(MANIFEST_NAME)
        info.size = len(payload)
        info.mode = 0o644
        tar.addfile(info, io.BytesIO(payload))
        for arcname, path in files:
            name = check_member_name(arcname)
            if os.path.islink(path) or not os.path.isfile(path):
                continue
            member = tar.gettarinfo(path, arcname=name)
            if member is None or not member.isfile():
                continue
            # Ownership of the machine that made the backup means nothing on
            # the one that restores it.
            member.uid = member.gid = 0
            member.uname = member.gname = ""
            member.mode = 0o644
            with open(path, "rb") as f:
                tar.addfile(member, f)


def read_manifest(archive_path: str) -> Dict[str, Any]:
    """Read `manifest.json` (expected first) without extracting anything."""
    try:
        with tarfile.open(archive_path, "r:gz") as tar:
            for member in tar:
                if check_member_name(member.name) != MANIFEST_NAME:
                    continue
                if not member.isfile() or member.size > MANIFEST_MAX_BYTES:
                    break
                handle = tar.extractfile(member)
                if handle is None:
                    break
                manifest = json.loads(handle.read().decode("utf-8"))
                if not isinstance(manifest, dict):
                    break
                return manifest
    except (tarfile.TarError, OSError, EOFError, ValueError) as e:
        raise InvalidInputError(f"Not a readable backup archive: {e}") from e
    raise InvalidInputError("Backup archive has no manifest.json")


def iter_members(archive_path: str) -> Iterator[Tuple[str, int, str]]:
    """Yield `(name, size, sha256)` for every regular file, validating all."""
    try:
        with tarfile.open(archive_path, "r:gz") as tar:
            for member in tar:
                name = _check_member(member)
                if member.isdir():
                    continue
                handle = tar.extractfile(member)
                if handle is None:
                    raise InvalidInputError(f"Unreadable archive entry: {name!r}")
                digest = hashlib.sha256()
                for block in iter(lambda: handle.read(_CHUNK), b""):
                    digest.update(block)
                yield name, member.size, digest.hexdigest()
    except (tarfile.TarError, OSError, EOFError) as e:
        raise InvalidInputError(f"Not a readable backup archive: {e}") from e


def extract_archive(archive_path: str, destination: str) -> List[str]:
    """Extract a validated archive into `destination`; return the file names.

    Every member is checked again here and written by hand: only bytes of
    regular files, to paths that resolve inside `destination`.
    """
    os.makedirs(destination, exist_ok=True)
    written: List[str] = []
    try:
        with tarfile.open(archive_path, "r:gz") as tar:
            for member in tar:
                name = _check_member(member)
                target = os.path.join(destination, *name.split("/"))
                if not is_contained(destination, target):
                    raise InvalidInputError(
                        f"Archive entry escapes the restore folder: {name!r}"
                    )
                if member.isdir():
                    os.makedirs(target, exist_ok=True)
                    continue
                os.makedirs(os.path.dirname(target), exist_ok=True)
                # A link planted at the target (or above it) would redirect the
                # write; the containment check above resolves links, and the
                # file itself must not be one.
                if os.path.islink(target):
                    raise InvalidInputError(
                        f"Refusing to write through a link: {name!r}"
                    )
                handle = tar.extractfile(member)
                if handle is None:
                    raise InvalidInputError(f"Unreadable archive entry: {name!r}")
                with open(target, "wb") as out:
                    for block in iter(lambda: handle.read(_CHUNK), b""):
                        out.write(block)
                written.append(name)
    except (tarfile.TarError, OSError, EOFError) as e:
        raise InvalidInputError(f"Could not extract backup archive: {e}") from e
    return written


def verify_against_manifest(
    archive_path: str, manifest: Dict[str, Any]
) -> Optional[str]:
    """Check every file's size and checksum; return a problem, or None if sound."""
    expected: Dict[str, Tuple[int, str]] = {}
    database = manifest.get("database") or {}
    if database.get("export_path"):
        expected[database["export_path"]] = (
            int(database.get("size", -1)),
            str(database.get("sha256", "")),
        )
    for entry in manifest.get("files") or []:
        expected[entry["path"]] = (int(entry.get("size", -1)), str(entry["sha256"]))

    seen = set()
    for name, size, digest in iter_members(archive_path):
        if name == MANIFEST_NAME:
            continue
        if name not in expected:
            return f"file not listed in the manifest: {name}"
        want_size, want_digest = expected[name]
        if size != want_size or digest != want_digest:
            return f"checksum mismatch: {name}"
        seen.add(name)
    missing = sorted(set(expected) - seen)
    if missing:
        return f"file missing from the archive: {missing[0]}"
    return None
