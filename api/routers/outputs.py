"""Studio outputs beyond text (ADR-033) and output versions (ADR-034).

Versions, revise and restore; the files an output produced; generation from
an uploaded file (data analysis, file edits); the Studio output settings and
the code-run sandbox's status and image build.
"""

import os
from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field

from api.command_service import CommandService
from api.permissions import (
    NB_EDITOR,
    NB_VIEWER,
    Principal,
    acting_user_id,
    get_principal,
    require_admin,
    require_artifact_role,
    require_notebook_role,
)
from api.routers.artifacts import (
    ArtifactFile,
    ArtifactResponse,
    _artifact_response,
    _check_model,
    _submit,
    _usable_type,
    check_prerequisites,
)
from open_notebook.artifacts import files as artifact_files
from open_notebook.artifacts.producers import FILE_RENDERERS
from open_notebook.artifacts.settings import OutputSettings, load_output_settings
from open_notebook.database.repository import ensure_record_id, repo_query
from open_notebook.domain.artifact import ArtifactVersion, GeneratedArtifact
from open_notebook.domain.notebook import Notebook
from open_notebook.exceptions import InvalidInputError, NotFoundError

router = APIRouter()

MAX_INPUT_FILE_BYTES = 50 * 1024 * 1024
_INPUT_EXTENSIONS = {
    "analysis": (".csv", ".tsv", ".txt", ".xlsx"),
    "file_edit": (".docx", ".xlsx", ".pdf"),
}


# --- versions -----------------------------------------------------------------


class ArtifactVersionResponse(BaseModel):
    number: int
    title: str
    current: bool
    instructions: Optional[str] = None
    revision_instruction: Optional[str] = None
    restored_from: Optional[int] = None
    model_id: Optional[str] = None
    content: Optional[str] = None
    files: List[ArtifactFile] = []
    meta: Dict[str, Any] = {}
    created: str


class ReviseRequest(BaseModel):
    instruction: str = Field(..., min_length=1, max_length=4000)


def _version_response(
    version: ArtifactVersion, current: int, include_content: bool
) -> ArtifactVersionResponse:
    return ArtifactVersionResponse(
        number=version.number,
        title=version.title,
        current=version.number == current,
        instructions=version.instructions,
        revision_instruction=version.revision_instruction,
        restored_from=version.restored_from,
        model_id=version.model_id,
        content=version.content if include_content else None,
        files=[
            ArtifactFile(
                name=str(f.get("name")),
                media_type=str(f.get("media_type")),
                size=int(f.get("size") or 0),
                role=str(f.get("role")),
            )
            for f in version.files or []
        ],
        meta=version.meta or {},
        created=str(version.created),
    )


@router.get(
    "/artifacts/{artifact_id}/versions",
    response_model=List[ArtifactVersionResponse],
)
async def list_artifact_versions(
    artifact_id: str,
    include_content: bool = Query(False),
    principal: Principal = Depends(get_principal),
):
    """Every completed generation of the artifact, newest first."""
    await require_artifact_role(principal, artifact_id, NB_VIEWER)
    artifact = await GeneratedArtifact.get(artifact_id)
    return [
        _version_response(v, artifact.version, include_content)
        for v in await ArtifactVersion.for_artifact(str(artifact.id))
    ]


@router.get(
    "/artifacts/{artifact_id}/versions/{number}",
    response_model=ArtifactVersionResponse,
)
async def get_artifact_version(
    artifact_id: str, number: int, principal: Principal = Depends(get_principal)
):
    await require_artifact_role(principal, artifact_id, NB_VIEWER)
    artifact = await GeneratedArtifact.get(artifact_id)
    version = await ArtifactVersion.get_number(str(artifact.id), number)
    if version is None:
        raise NotFoundError(f"Version {number} not found")
    return _version_response(version, artifact.version, True)


@router.post(
    "/artifacts/{artifact_id}/revise", response_model=ArtifactResponse, status_code=202
)
async def revise_artifact(
    artifact_id: str, body: ReviseRequest, principal: Principal = Depends(get_principal)
):
    """Make a new version from the current one, changed as the instruction says."""
    await require_artifact_role(principal, artifact_id, NB_EDITOR)
    artifact = await GeneratedArtifact.get(artifact_id)
    if artifact.status in ("queued", "running"):
        raise InvalidInputError("This artifact is already being generated")
    if not artifact.version:
        raise InvalidInputError("Only a generated artifact can be revised")
    await check_prerequisites(artifact.renderer, artifact.options or {})
    artifact.revision_instruction = body.instruction.strip()
    return _artifact_response(await _submit(artifact))


@router.post(
    "/artifacts/{artifact_id}/versions/{number}/restore",
    response_model=ArtifactResponse,
)
async def restore_artifact_version(
    artifact_id: str, number: int, principal: Principal = Depends(get_principal)
):
    """Make an older version current again, as a new version on top."""
    await require_artifact_role(principal, artifact_id, NB_EDITOR)
    from commands.artifact_commands import next_version_number, prune_old_versions

    artifact = await GeneratedArtifact.get(artifact_id)
    if artifact.status in ("queued", "running"):
        raise InvalidInputError("Wait until the artifact has finished generating")
    old = await ArtifactVersion.get_number(str(artifact.id), number)
    if old is None:
        raise NotFoundError(f"Version {number} not found")
    new_number = await next_version_number(str(artifact.id))
    # Files are shared with the old version, not copied: each version's
    # folder is kept until the artifact is deleted.
    await ArtifactVersion(
        artifact=str(artifact.id),
        number=new_number,
        title=old.title,
        content=old.content,
        files=old.files,
        meta=old.meta,
        options=old.options,
        instructions=old.instructions,
        restored_from=old.number,
        model_id=old.model_id,
        created_by=acting_user_id(principal),
    ).save()
    await prune_old_versions(str(artifact.id))
    artifact.content = old.content
    artifact.files = old.files
    artifact.meta = old.meta
    artifact.version = new_number
    artifact.status = "completed"
    artifact.error_message = None
    await artifact.save()
    return _artifact_response(artifact)


# --- files ----------------------------------------------------------------------


@router.get("/artifacts/{artifact_id}/files/{name}")
async def get_artifact_file(
    artifact_id: str,
    name: str,
    version: Optional[int] = Query(None, description="Defaults to the current one"),
    download: bool = Query(False),
    principal: Principal = Depends(get_principal),
):
    """A file an output produced (image, page, video, edited document)."""
    await require_artifact_role(principal, artifact_id, NB_VIEWER)
    artifact = await GeneratedArtifact.get(artifact_id)
    files = artifact.files
    if version is not None and version != artifact.version:
        found = await ArtifactVersion.get_number(str(artifact.id), version)
        if found is None:
            raise NotFoundError(f"Version {version} not found")
        files = found.files
    record = artifact_files.find_file(files, name)
    path = artifact_files.resolve_file(record)
    if path is None:
        raise NotFoundError(f"File '{name}' is missing")
    media_type = str(record.get("media_type") or "application/octet-stream")
    headers = {
        "X-Content-Type-Options": "nosniff",
        # An SVG opened directly must not run anything.
        "Content-Security-Policy": "default-src 'none'; img-src data:; style-src 'unsafe-inline'; sandbox",
        "Cache-Control": "private, max-age=3600",
    }
    if download or media_type not in (
        "image/png",
        "image/jpeg",
        "image/webp",
        "image/svg+xml",
        "video/mp4",
    ):
        from api.routers.artifacts import content_disposition

        headers["Content-Disposition"] = content_disposition(path.name)
    return Response(content=path.read_bytes(), media_type=media_type, headers=headers)


# --- generation from an uploaded file ----------------------------------------------


@router.post("/artifacts/upload", response_model=ArtifactResponse, status_code=202)
async def generate_from_upload(
    notebook_id: str = Form(...),
    type_id: str = Form(...),
    instructions: str = Form(..., min_length=1, max_length=4000),
    file: UploadFile = File(...),
    title: Optional[str] = Form(None, max_length=200),
    model_id: Optional[str] = Form(None),
    principal: Principal = Depends(get_principal),
):
    """Data analysis or a file edit on a file the user uploads now.

    The upload is kept with the artifact; the edited copy is a new file, and
    the upload itself is never changed.
    """
    await require_notebook_role(principal, notebook_id, NB_EDITOR)
    notebook = await Notebook.get(notebook_id)
    artifact_type = await _usable_type(principal, type_id)
    if artifact_type.renderer not in FILE_RENDERERS:
        raise InvalidInputError("This type works from the notebook's sources")
    await _check_model(model_id)
    await check_prerequisites(artifact_type.renderer, {})
    original_name = os.path.basename((file.filename or "").replace("\\", "/"))
    extension = os.path.splitext(original_name)[1].lower()
    allowed = _INPUT_EXTENSIONS[artifact_type.renderer]
    if extension not in allowed:
        raise InvalidInputError(f"Upload one of: {', '.join(allowed)}")
    data = await file.read(MAX_INPUT_FILE_BYTES + 1)
    if len(data) > MAX_INPUT_FILE_BYTES:
        raise InvalidInputError("The file is larger than 50 MB")
    if not data:
        raise InvalidInputError("The file is empty")

    artifact = GeneratedArtifact(
        notebook=str(notebook.id),
        type_id=artifact_type.id,
        type_name=artifact_type.name,
        type_title=artifact_type.title,
        title=(title or "").strip() or f"{artifact_type.title}: {original_name}"[:200],
        output_format=artifact_type.output_format,
        renderer=artifact_type.renderer,
        source_ids=[],
        instructions=instructions.strip(),
        model_id=model_id or None,
        created_by=acting_user_id(principal),
    )
    await artifact.save()
    record = artifact_files.write_file(
        str(artifact.id), 0, artifact_files.safe_name(original_name), data, "input"
    )
    record["original_name"] = original_name[:200]
    artifact.options = {"input_file": record}
    return _artifact_response(await _submit(artifact))


# --- settings, capabilities, sandbox -------------------------------------------------


class OutputSettingsResponse(BaseModel):
    sandbox_enabled: bool
    image_size: str
    image_quality: str


class OutputSettingsUpdate(BaseModel):
    sandbox_enabled: Optional[bool] = None
    image_size: Optional[Literal["1024x1024", "1536x1024", "1024x1536"]] = None
    image_quality: Optional[Literal["auto", "low", "medium", "high"]] = None


def _settings_response(settings: OutputSettings) -> OutputSettingsResponse:
    return OutputSettingsResponse(
        sandbox_enabled=bool(settings.sandbox_enabled),
        image_size=settings.image_size or "1024x1024",
        image_quality=settings.image_quality or "auto",
    )


@router.get("/outputs/settings", response_model=OutputSettingsResponse)
async def get_output_settings():
    return _settings_response(await load_output_settings())


@router.put(
    "/outputs/settings",
    response_model=OutputSettingsResponse,
    dependencies=[Depends(require_admin)],
)
async def update_output_settings(body: OutputSettingsUpdate):
    settings = await load_output_settings()
    for key, value in body.model_dump(exclude_unset=True).items():
        if value is not None:
            setattr(settings, key, value)
    await settings.update()
    return _settings_response(settings)


class OutputCapabilities(BaseModel):
    image_model: bool
    tts_model: bool
    sandbox_enabled: bool
    video_renderer: bool


@router.get("/outputs/capabilities", response_model=OutputCapabilities)
async def get_output_capabilities():
    """What the optional outputs need, so the UI can say so before generating."""
    from open_notebook.ai.models import DefaultModels
    from open_notebook.artifacts.render.video import ffmpeg_path

    defaults = await DefaultModels.get_instance()
    settings = await load_output_settings()
    return OutputCapabilities(
        image_model=bool(getattr(defaults, "default_image_model", None)),
        tts_model=bool(defaults.default_text_to_speech_model),
        sandbox_enabled=bool(settings.sandbox_enabled),
        video_renderer=ffmpeg_path() is not None,
    )


class SandboxStatusResponse(BaseModel):
    enabled: bool
    docker_available: bool
    image: str
    image_ready: bool
    build_status: Optional[str] = None
    build_message: Optional[str] = None


_BUILD_RECORD = "open_notebook:sandbox_build"


async def _build_state() -> Dict[str, Any]:
    rows = await repo_query(
        "SELECT * FROM ONLY $id", {"id": ensure_record_id(_BUILD_RECORD)}
    )
    if isinstance(rows, list):
        return rows[0] if rows else {}
    return rows if isinstance(rows, dict) else {}


@router.get("/outputs/sandbox", response_model=SandboxStatusResponse)
async def get_sandbox_status():
    from open_notebook.sandbox import sandbox_status

    settings = await load_output_settings()
    status = await sandbox_status()
    build = await _build_state()
    return SandboxStatusResponse(
        enabled=bool(settings.sandbox_enabled),
        docker_available=bool(status.get("docker_available")),
        image=str(status.get("image")),
        image_ready=bool(status.get("image_ready")),
        build_status=build.get("status"),
        build_message=build.get("message"),
    )


@router.post(
    "/outputs/sandbox/build",
    response_model=SandboxStatusResponse,
    dependencies=[Depends(require_admin)],
)
async def build_sandbox():
    """Build the sandbox image in the background (python:3.12-slim + pip wheels)."""
    from open_notebook.sandbox import DockerClient

    if not await DockerClient().available():
        raise InvalidInputError(
            "Docker is not reachable from the app. Install Docker, or set DOCKER_HOST."
        )
    await repo_query(
        "UPSERT $id CONTENT $data",
        {
            "id": ensure_record_id(_BUILD_RECORD),
            "data": {"status": "queued", "message": None},
        },
    )
    await CommandService.submit_command_job(
        "open_notebook", "build_sandbox_image", {"requested": True}
    )
    return await get_sandbox_status()
