"""Backup and restore endpoints.

`POST /api/backup` runs as a background job (the worker writes the archive);
restore runs in the request, because it replaces the database the job queue
itself lives in.

Admins only, signed in to the app: a backup holds every notebook of every
user, and an access key never reaches /api/backup or /api/restore
(api/auth.py, ADR-028).
"""

import os
import uuid
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from fastapi.responses import FileResponse
from loguru import logger
from pydantic import BaseModel, Field

from api import audit
from api.auth_login import hold_login
from api.command_service import CommandService
from api.principal import require_interactive_admin
from api.routers.auth import confirm_current_password
from open_notebook.backup.archive import is_contained
from open_notebook.backup.service import (
    backups_folder,
    delete_backup,
    list_backups,
    resolve_backup_path,
    restore_backup,
)
from open_notebook.exceptions import InvalidInputError

router = APIRouter(dependencies=[Depends(require_interactive_admin)])

_UPLOAD_CHUNK = 1024 * 1024


class CreateBackupRequest(BaseModel):
    label: Optional[str] = Field(
        None, max_length=32, description="Optional short label added to the file name"
    )


class BackupJobResponse(BaseModel):
    job_id: str = Field(..., description="Background job id; poll /api/commands/jobs")
    status: str = "submitted"


class BackupResponse(BaseModel):
    name: str
    size: int
    created_at: Optional[str] = None
    app_version: Optional[str] = None
    schema_version: Optional[int] = None
    counts: Dict[str, int] = Field(default_factory=dict)
    file_count: int = 0
    label: Optional[str] = None
    valid: bool = True
    error: Optional[str] = None


class RestoreResponse(BaseModel):
    backup_name: str
    schema_version_before: int
    schema_version_after: int
    tables_restored: int
    records_restored: int
    files_restored: int
    safety_backup: Optional[str] = None
    credential_count: int = 0
    credentials_readable: Optional[bool] = None
    interrupted_jobs: int = 0
    warnings: List[str] = Field(default_factory=list)


class DeleteBackupResponse(BaseModel):
    success: bool = True
    name: str


@router.post("/backup", response_model=BackupJobResponse)
async def start_backup(
    http_request: Request, request: Optional[CreateBackupRequest] = None
):
    """Start a backup as a background job and return its job id."""
    # The API process must know the command before it can submit it.
    import commands.backup_commands  # noqa: F401

    args: Dict[str, Any] = {"label": request.label if request else None}
    job_id = await CommandService.submit_command_job(
        "open_notebook", "create_backup", args
    )
    await audit.record(
        "backup.created",
        request=http_request,
        detail={"label": args["label"], "job": str(job_id)},
    )
    return BackupJobResponse(job_id=job_id)


@router.get("/backup", response_model=List[BackupResponse])
async def get_backups():
    """List the backups in the data folder, newest first."""
    return [BackupResponse(**info.to_dict()) for info in list_backups()]


@router.get("/backup/{name}/download")
async def download_backup(name: str):
    """Download one backup archive."""
    path = resolve_backup_path(name)
    return FileResponse(path, media_type="application/gzip", filename=name)


@router.delete("/backup/{name}", response_model=DeleteBackupResponse)
async def remove_backup(name: str, request: Request):
    """Delete one backup archive from the data folder."""
    delete_backup(name)
    await audit.record("backup.deleted", request=request, target=name)
    return DeleteBackupResponse(name=name)


async def _audit_restore(request: Request, name: str, force: bool) -> None:
    await audit.record(
        "backup.restored",
        request=request,
        target=name,
        detail={"force": force},
    )


@router.post("/restore", response_model=RestoreResponse)
async def restore(
    request: Request,
    file: Optional[UploadFile] = File(None, description="A backup archive to restore"),
    backup_name: Optional[str] = Form(
        None, description="Name of a backup already in the data folder"
    ),
    force: bool = Form(False, description="Replace a database that already holds data"),
    current_password: Optional[str] = Form(
        None, description="The login's current password (required when a login is set)"
    ),
):
    """Restore from an uploaded archive or from a backup already on the server.

    Refuses to replace a non-empty database unless `force` is true; with it, a
    safety backup of the current state is written first. When a login is set,
    its current password must be sent too: a restore replaces every record.
    """
    if (file is None) == (not backup_name):
        raise InvalidInputError(
            "Provide either an uploaded backup file or the name of an existing backup"
        )
    await confirm_current_password(request, current_password)

    if backup_name:
        # hold_login: the login stays enforced while the database is replaced.
        async with hold_login():
            result = await restore_backup(resolve_backup_path(backup_name), force=force)
        await _audit_restore(request, result.backup_name or backup_name, force)
        return RestoreResponse(**result.to_dict())

    assert file is not None
    folder = backups_folder()
    # Server-chosen name: nothing from the upload reaches the file system path.
    staged = os.path.join(folder, f".upload-{uuid.uuid4().hex}.tar.gz")
    if not is_contained(folder, staged):
        raise InvalidInputError("Invalid upload target")
    try:
        with open(staged, "wb") as out:
            while True:
                block = await file.read(_UPLOAD_CHUNK)
                if not block:
                    break
                out.write(block)
        async with hold_login():
            result = await restore_backup(staged, force=force)
        result.backup_name = os.path.basename(file.filename or "uploaded backup")
        await _audit_restore(request, result.backup_name, force)
        return RestoreResponse(**result.to_dict())
    finally:
        try:
            os.remove(staged)
        except OSError as e:
            logger.debug(f"Could not remove staged upload {staged}: {e}")
