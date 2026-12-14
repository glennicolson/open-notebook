"""Export one notebook as a portable bundle; import bundles and file archives."""

import os
import re
from typing import List, Literal, Optional

from fastapi import APIRouter, File, Form, UploadFile
from fastapi.responses import FileResponse
from loguru import logger
from pydantic import BaseModel, Field
from starlette.background import BackgroundTask

from open_notebook.portability.bundle import (
    export_notebook,
    import_archive,
    new_temp_path,
)

router = APIRouter()

_UPLOAD_CHUNK = 1024 * 1024
_FILENAME_RE = re.compile(r"[^A-Za-z0-9._\- ]+")


class NotebookImportResponse(BaseModel):
    notebook_id: str
    notebook_name: str
    kind: Literal["bundle", "files"] = Field(
        ..., description="What was imported: an exported bundle, or loose files"
    )
    sources: int = 0
    notes: int = 0
    insights: int = 0
    chat_sessions: int = 0
    artifacts: int = 0
    flashcards: int = 0
    files: int = 0
    queued_for_embedding: int = 0
    queued_for_processing: int = 0
    skipped: List[str] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)


def _remove(path: str) -> None:
    try:
        os.remove(path)
    except OSError as e:
        logger.debug(f"Could not remove temporary file {path}: {e}")


@router.get("/notebooks/{notebook_id}/export")
async def export_notebook_bundle(notebook_id: str):
    """Download one notebook as a zip bundle (JSON + original files + Markdown)."""
    path = new_temp_path(".zip")
    try:
        data = await export_notebook(notebook_id, path)
    except Exception:
        _remove(path)
        raise
    cleaned = _FILENAME_RE.sub("", data["notebook"]["name"] or "")
    name = " ".join(cleaned.split()) or "notebook"
    return FileResponse(
        path,
        media_type="application/zip",
        filename=f"{name[:80]}.zip",
        background=BackgroundTask(_remove, path),
    )


@router.post("/notebooks/import", response_model=NotebookImportResponse)
async def import_notebook(
    file: UploadFile = File(..., description="A notebook bundle or a zip of files"),
    name: Optional[str] = Form(None, description="Name for the new notebook"),
):
    """Create a notebook from a bundle, or from a zip of source files and notes.

    A zip with this app's `notebook.json` is imported as a bundle (new ids,
    citations remapped). Any other zip is treated as a folder of source files,
    with Markdown/text files under `notes/` imported as notes.
    """
    path = new_temp_path(".zip")
    try:
        with open(path, "wb") as out:
            while True:
                block = await file.read(_UPLOAD_CHUNK)
                if not block:
                    break
                out.write(block)
        result = await import_archive(
            path,
            name=(name or "").strip() or None,
            original_filename=file.filename or "",
        )
        return NotebookImportResponse(**result.to_dict())
    finally:
        _remove(path)
