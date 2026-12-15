"""Export one notebook as a portable bundle; import bundles and file archives."""

import os
import re
from typing import List, Literal, Optional

from fastapi import APIRouter, Depends, File, Form, UploadFile
from fastapi.responses import FileResponse
from loguru import logger
from pydantic import BaseModel, Field
from starlette.background import BackgroundTask

from api.permissions import (
    NB_VIEWER,
    Principal,
    caller,
    get_principal,
    owner_value,
    require_can_create,
    require_notebook_role,
)
from open_notebook.database.repository import ensure_record_id, repo_query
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


async def _own_imported(notebook_id: str, principal: Principal) -> None:
    """The importer owns the new notebook and what came in with it (ADR-029)."""
    if not principal.user_id or not notebook_id:
        return
    params = {"nb": ensure_record_id(notebook_id), "owner": owner_value(principal)}
    await repo_query("UPDATE $nb SET owner = $owner RETURN NONE", params)
    await repo_query(
        "UPDATE source SET owner = $owner WHERE owner = NONE AND id IN "
        "(SELECT VALUE in FROM reference WHERE out = $nb) RETURN NONE",
        params,
    )
    await repo_query(
        "UPDATE note SET owner = $owner WHERE owner = NONE AND id IN "
        "(SELECT VALUE in FROM artifact WHERE out = $nb) RETURN NONE",
        params,
    )


def _remove(path: str) -> None:
    try:
        os.remove(path)
    except OSError as e:
        logger.debug(f"Could not remove temporary file {path}: {e}")


@router.get("/notebooks/{notebook_id}/export")
async def export_notebook_bundle(
    notebook_id: str, principal: Principal = Depends(get_principal)
):
    """Download one notebook as a zip bundle (JSON + original files + Markdown).

    Anyone who can read the notebook can export it.
    """
    await require_notebook_role(principal, notebook_id, NB_VIEWER)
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
    principal: Principal = Depends(get_principal),
):
    """Create a notebook from a bundle, or from a zip of source files and notes.

    A zip with this app's `notebook.json` is imported as a bundle (new ids,
    citations remapped). Any other zip is treated as a folder of source files,
    with Markdown/text files under `notes/` imported as notes.
    """
    principal = caller(principal)
    await require_can_create(principal)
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
        response = NotebookImportResponse(**result.to_dict())
        await _own_imported(response.notebook_id, principal)
        return response
    finally:
        _remove(path)
