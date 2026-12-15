"""Files produced by Studio outputs: images, comic pages, videos, edited documents.

They live under ``data/artifacts/<artifact key>/v<version>/<name>`` and the
artifact stores each one as ``{name, media_type, size, path, role}`` with
``path`` RELATIVE to the artifacts folder, like podcast audio
(``open_notebook/podcasts/audio_paths.py``): the database never holds an
absolute or escaping path, and every read resolves and checks containment.
The folder is part of backups and of notebook bundles.
"""

from __future__ import annotations

import mimetypes
import os
import re
import shutil
from pathlib import Path
from typing import Any, Dict, List, Optional

from open_notebook.config import DATA_FOLDER
from open_notebook.exceptions import NotFoundError

ARTIFACTS_FOLDER = f"{DATA_FOLDER}/artifacts"
os.makedirs(ARTIFACTS_FOLDER, exist_ok=True)

_SAFE_NAME = re.compile(r"[^A-Za-z0-9._-]+")


def artifacts_root() -> Path:
    """Real path of the artifacts folder (computed per call for tests)."""
    root = Path(os.path.realpath(ARTIFACTS_FOLDER))
    root.mkdir(parents=True, exist_ok=True)
    return root


def artifact_key(artifact_id: str) -> str:
    """Folder name for an artifact: its record key, made file-system safe."""
    key = str(artifact_id).split(":", 1)[-1]
    return _SAFE_NAME.sub("_", key).strip("._") or "artifact"


def safe_name(name: str, fallback: str = "file") -> str:
    base = os.path.basename(str(name).replace("\\", "/"))
    cleaned = _SAFE_NAME.sub("_", base).strip("._")[:120]
    return cleaned or fallback


def version_dir(artifact_id: str, version: int) -> Path:
    folder = artifacts_root() / artifact_key(artifact_id) / f"v{int(version)}"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def media_type_for(name: str) -> str:
    extra = {
        ".excalidraw": "application/json",
        ".svg": "image/svg+xml",
        ".mp4": "video/mp4",
        ".webp": "image/webp",
        ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    }
    extension = os.path.splitext(name)[1].lower()
    return (
        extra.get(extension)
        or mimetypes.guess_type(name)[0]
        or "application/octet-stream"
    )


def write_file(
    artifact_id: str, version: int, name: str, data: bytes, role: str
) -> Dict[str, Any]:
    """Store ``data`` for one version and return its file record."""
    name = safe_name(name)
    target = version_dir(artifact_id, version) / name
    target.write_bytes(data)
    return file_record(target, role)


def file_record(path: Path, role: str) -> Dict[str, Any]:
    resolved = Path(os.path.realpath(path))
    root = artifacts_root()
    if not resolved.is_relative_to(root) or resolved == root:
        raise ValueError(f"Artifact file is outside the artifacts folder: {path}")
    return {
        "name": resolved.name,
        "media_type": media_type_for(resolved.name),
        "size": resolved.stat().st_size,
        "path": resolved.relative_to(root).as_posix(),
        "role": role,
    }


def resolve_file(record: Dict[str, Any]) -> Optional[Path]:
    """The real path of a stored file record, or None if missing or escaping."""
    stored = str(record.get("path") or "")
    if not stored or "://" in stored or os.path.isabs(stored):
        return None
    root = artifacts_root()
    resolved = Path(os.path.realpath(root / stored))
    if resolved == root or not resolved.is_relative_to(root):
        return None
    return resolved if resolved.is_file() else None


def find_file(files: List[Dict[str, Any]], name: str) -> Dict[str, Any]:
    for record in files or []:
        if record.get("name") == name:
            return record
    raise NotFoundError(f"File '{name}' not found")


def file_by_role(files: List[Dict[str, Any]], role: str) -> Optional[Dict[str, Any]]:
    return next((f for f in files or [] if f.get("role") == role), None)


def read_file(record: Dict[str, Any]) -> bytes:
    path = resolve_file(record)
    if path is None:
        raise NotFoundError(f"File '{record.get('name')}' is missing")
    return path.read_bytes()


def remove_artifact_files(artifact_id: str) -> None:
    folder = artifacts_root() / artifact_key(artifact_id)
    if folder.is_dir() and folder.resolve().is_relative_to(artifacts_root()):
        shutil.rmtree(folder, ignore_errors=True)
