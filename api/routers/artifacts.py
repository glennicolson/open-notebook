"""Artifact types (user-editable definitions) and generated artifacts."""

import asyncio
import json
from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field

from api.command_service import CommandService
from api.library_access import (
    LibrarySharing,
    creator,
    mark_created,
    one_sharing,
    require_can_create,
    require_delete,
    require_edit,
    require_read,
    visible_with_sharing,
)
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
from open_notebook.ai.models import Model
from open_notebook.artifacts import files as artifact_files
from open_notebook.artifacts.export import (
    ALL_EXPORT_FORMATS,
    export_artifact,
    export_formats,
)
from open_notebook.artifacts.producers import FILE_RENDERERS
from open_notebook.artifacts.validation import (
    OUTPUT_FORMATS,
    RENDERERS_BY_FORMAT,
    check_type_definition,
)
from open_notebook.domain.artifact import (
    ArtifactType,
    GeneratedArtifact,
    ensure_builtin_types,
)
from open_notebook.domain.notebook import Notebook
from open_notebook.exceptions import (
    ConfigurationError,
    DatabaseOperationError,
    InvalidInputError,
    NotFoundError,
    OpenNotebookError,
)

router = APIRouter()


def content_disposition(filename: str) -> str:
    """An attachment header that survives non-ASCII names."""
    from urllib.parse import quote

    ascii_name = filename.encode("ascii", "replace").decode().replace('"', "_")
    return f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(filename)}"


NAME_PATTERN = r"^[a-z][a-z0-9_]{1,39}$"


class ArtifactTypeBody(BaseModel):
    name: str = Field(
        ..., pattern=NAME_PATTERN, description="Stable identifier, snake_case"
    )
    title: str = Field(..., min_length=1, max_length=80)
    description: str = Field("", max_length=400)
    prompt: str = Field(..., min_length=1, max_length=20_000)
    output_format: Literal["markdown", "mermaid", "json", "html"]
    renderer: str = Field(..., min_length=1, max_length=40)
    json_schema: Optional[Dict[str, Any]] = None
    model_id: Optional[str] = None
    visibility: Optional[Literal["private", "instance"]] = None


class ArtifactTypeUpdate(BaseModel):
    title: Optional[str] = Field(None, min_length=1, max_length=80)
    description: Optional[str] = Field(None, max_length=400)
    prompt: Optional[str] = Field(None, min_length=1, max_length=20_000)
    output_format: Optional[Literal["markdown", "mermaid", "json", "html"]] = None
    renderer: Optional[str] = Field(None, min_length=1, max_length=40)
    json_schema: Optional[Dict[str, Any]] = None
    model_id: Optional[str] = None


class ArtifactTypeResponse(BaseModel):
    id: str
    name: str
    title: str
    description: str
    prompt: str
    output_format: str
    renderer: str
    json_schema: Optional[Dict[str, Any]] = None
    builtin: bool
    model_id: Optional[str] = None
    created: str
    updated: str
    sharing: Optional[LibrarySharing] = None


class ArtifactFormatsResponse(BaseModel):
    output_formats: List[str]
    renderers: Dict[str, List[str]]


class ArtifactGenerateRequest(BaseModel):
    notebook_id: str
    type_id: str = Field(..., description="Artifact type id or name")
    source_ids: Optional[List[str]] = Field(
        None,
        description="Sources to work from; all of the notebook's sources when omitted",
    )
    title: Optional[str] = Field(None, max_length=200)
    instructions: Optional[str] = Field(None, max_length=4000)
    model_id: Optional[str] = None
    options: Optional["ArtifactOptions"] = None


class ArtifactOptions(BaseModel):
    """Choices for the outputs that produce files (ADR-033)."""

    image_model_id: Optional[str] = None
    image_size: Optional[Literal["1024x1024", "1536x1024", "1024x1536"]] = None
    image_quality: Optional[Literal["auto", "low", "medium", "high"]] = None
    illustrate: Optional[bool] = Field(
        None, description="Infographics: add a generated illustration"
    )
    format: Optional[Literal["explainer", "short"]] = Field(
        None, description="Video overviews: explainer (3-6 min) or short (vertical)"
    )
    tts_model_id: Optional[str] = None
    voice: Optional[str] = Field(None, max_length=100)
    input_source_id: Optional[str] = Field(
        None, description="Data analysis and file edits: the source whose file to use"
    )


class ArtifactFile(BaseModel):
    name: str
    media_type: str
    size: int
    role: str


class ArtifactResponse(BaseModel):
    id: str
    notebook_id: str
    type_id: Optional[str] = None
    type_name: str
    type_title: str
    title: str
    status: str
    output_format: str
    renderer: str
    content: Optional[str] = None
    data: Optional[Dict[str, Any]] = None
    source_ids: List[str] = []
    instructions: Optional[str] = None
    model_id: Optional[str] = None
    error_message: Optional[str] = None
    command_id: Optional[str] = None
    export_formats: List[str] = []
    options: Dict[str, Any] = {}
    files: List[ArtifactFile] = []
    meta: Dict[str, Any] = {}
    progress: Optional[Dict[str, Any]] = None
    version: int = 0
    created: str
    updated: str


def _type_response(
    artifact_type: ArtifactType, sharing: Optional[LibrarySharing] = None
) -> ArtifactTypeResponse:
    return ArtifactTypeResponse(
        id=artifact_type.id or "",
        name=artifact_type.name,
        title=artifact_type.title,
        description=artifact_type.description,
        prompt=artifact_type.prompt,
        output_format=artifact_type.output_format,
        renderer=artifact_type.renderer,
        json_schema=artifact_type.schema_dict(),
        builtin=artifact_type.builtin,
        model_id=artifact_type.model_id,
        created=str(artifact_type.created),
        updated=str(artifact_type.updated),
        sharing=sharing,
    )


async def _types_for(principal: Principal) -> List[ArtifactTypeResponse]:
    """The caller's own artifact types and those shared with the instance."""
    types = await ArtifactType.get_all(order_by="title asc")
    sharing = await visible_with_sharing(
        principal, "artifact_type", [str(t.id) for t in types]
    )
    return [
        _type_response(t, sharing[str(t.id)]) for t in types if str(t.id) in sharing
    ]


def _artifact_response(
    artifact: GeneratedArtifact, include_content: bool = True
) -> ArtifactResponse:
    completed = artifact.status == "completed"
    return ArtifactResponse(
        id=artifact.id or "",
        notebook_id=str(artifact.notebook),
        type_id=artifact.type_id,
        type_name=artifact.type_name,
        type_title=artifact.type_title,
        title=artifact.title,
        status=artifact.status,
        output_format=artifact.output_format,
        renderer=artifact.renderer,
        content=artifact.content if include_content else None,
        data=artifact.data() if include_content else None,
        source_ids=artifact.source_ids,
        instructions=artifact.instructions,
        model_id=artifact.model_id,
        error_message=artifact.error_message,
        command_id=artifact.command,
        export_formats=export_formats(artifact) if completed else [],
        options=public_options(artifact.options),
        files=[
            ArtifactFile(
                name=str(f.get("name")),
                media_type=str(f.get("media_type")),
                size=int(f.get("size") or 0),
                role=str(f.get("role")),
            )
            for f in artifact.files or []
        ],
        meta=artifact.meta or {},
        progress=artifact.progress,
        version=artifact.version,
        created=str(artifact.created),
        updated=str(artifact.updated),
    )


def public_options(options: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Options without the stored path of an uploaded input file."""
    shown = dict(options or {})
    upload = shown.get("input_file")
    if isinstance(upload, dict):
        shown["input_file"] = {
            "name": upload.get("original_name") or upload.get("name")
        }
    return shown


async def check_prerequisites(renderer: str, options: Dict[str, Any]) -> None:
    """Refuse up front, with a clear message, what the worker would refuse."""
    if renderer == "comic":
        from open_notebook.ai.image_generation import require_image_model

        await require_image_model(options.get("image_model_id"))
    elif renderer == "video":
        from open_notebook.ai.models import DefaultModels

        if not options.get("tts_model_id"):
            defaults = await DefaultModels.get_instance()
            if not defaults.default_text_to_speech_model:
                raise ConfigurationError(
                    "A video overview needs a text-to-speech model for the narration. "
                    "Set a default text-to-speech model under Settings → Models."
                )
    elif renderer == "analysis":
        from open_notebook.artifacts.settings import load_output_settings

        if not (await load_output_settings()).sandbox_enabled:
            raise ConfigurationError(
                "Data analysis runs AI-written code in a sandbox, which is off. Turn it "
                "on under Settings → Studio outputs (Docker is required)."
            )
    for key in ("image_model_id", "tts_model_id"):
        await _check_model(options.get(key))


async def _check_model(model_id: Optional[str]) -> None:
    if model_id and await Model.get(model_id) is None:
        raise InvalidInputError(f"Model {model_id} not found")


async def _resolve_type(type_ref: str) -> ArtifactType:
    await ensure_builtin_types()
    if type_ref.startswith("artifact_type:"):
        return await ArtifactType.get(type_ref)
    found = await ArtifactType.get_by_name(type_ref)
    if found is None:
        raise NotFoundError(f"Artifact type '{type_ref}' not found")
    return found


async def _submit(artifact: GeneratedArtifact) -> GeneratedArtifact:
    artifact.status = "queued"
    artifact.error_message = None
    await artifact.save()
    try:
        artifact.command = await CommandService.submit_command_job(
            "open_notebook", "generate_artifact", {"artifact_id": artifact.id}
        )
    except Exception as e:
        message = "The background job could not be started. Is the worker running?"
        artifact.status = "failed"
        artifact.error_message = message
        await artifact.save()
        if isinstance(e, OpenNotebookError):
            raise
        raise DatabaseOperationError(message) from e
    await artifact.save()
    return artifact


# --- Types -----------------------------------------------------------------


@router.get("/artifact-types/formats", response_model=ArtifactFormatsResponse)
async def get_artifact_formats():
    """Output formats and the renderer ids that can draw each."""
    return ArtifactFormatsResponse(
        output_formats=list(OUTPUT_FORMATS),
        renderers={key: list(value) for key, value in RENDERERS_BY_FORMAT.items()},
    )


@router.get("/artifact-types", response_model=List[ArtifactTypeResponse])
async def list_artifact_types(principal: Principal = Depends(get_principal)):
    await ensure_builtin_types()
    return await _types_for(principal)


# Built-in and older types belong to the instance: everyone uses them, admins
# change them. Editors make their own, private until published (ADR-044).
@router.post(
    "/artifact-types/restore-defaults",
    response_model=List[ArtifactTypeResponse],
    dependencies=[Depends(require_admin)],
)
async def restore_default_artifact_types(
    principal: Principal = Depends(get_principal),
):
    """Bring back built-in types that were deleted. Existing types are untouched."""
    await ensure_builtin_types(force=True)
    return await _types_for(principal)


@router.post(
    "/artifact-types",
    response_model=ArtifactTypeResponse,
    status_code=201,
)
async def create_artifact_type(
    body: ArtifactTypeBody, principal: Principal = Depends(creator)
):
    require_can_create(principal)
    await ensure_builtin_types()
    check_type_definition(body.output_format, body.renderer, body.json_schema)
    await _check_model(body.model_id)
    if await ArtifactType.get_by_name(body.name):
        raise InvalidInputError(f"An artifact type named '{body.name}' already exists")
    artifact_type = ArtifactType(
        **body.model_dump(exclude={"json_schema", "visibility"}),
        json_schema=json.dumps(body.json_schema) if body.json_schema else None,
    )
    await artifact_type.save()
    await mark_created(str(artifact_type.id), principal, body.visibility)
    return _type_response(
        artifact_type,
        await one_sharing(principal, "artifact_type", str(artifact_type.id)),
    )


async def _usable_type(principal: Principal, type_ref: str) -> ArtifactType:
    """The type, if the caller may use it (someone else's private one: 404)."""
    artifact_type = await _resolve_type(type_ref)
    await require_read(principal, "artifact_type", str(artifact_type.id))
    return artifact_type


@router.get("/artifact-types/{type_id}", response_model=ArtifactTypeResponse)
async def get_artifact_type(
    type_id: str, principal: Principal = Depends(get_principal)
):
    artifact_type = await _usable_type(principal, type_id)
    return _type_response(
        artifact_type,
        await one_sharing(principal, "artifact_type", str(artifact_type.id)),
    )


@router.put(
    "/artifact-types/{type_id}",
    response_model=ArtifactTypeResponse,
)
async def update_artifact_type(
    type_id: str,
    body: ArtifactTypeUpdate,
    principal: Principal = Depends(get_principal),
):
    artifact_type = await _resolve_type(type_id)
    await require_edit(principal, "artifact_type", str(artifact_type.id))
    changes = body.model_dump(exclude_unset=True)
    output_format = changes.get("output_format", artifact_type.output_format)
    renderer = changes.get("renderer", artifact_type.renderer)
    schema = (
        changes["json_schema"]
        if "json_schema" in changes
        else artifact_type.schema_dict()
    )
    if output_format != "json":
        schema = None
    check_type_definition(output_format, renderer, schema)
    if "model_id" in changes:
        await _check_model(changes["model_id"])
    for key, value in changes.items():
        if key != "json_schema":
            setattr(artifact_type, key, value)
    artifact_type.json_schema = json.dumps(schema) if schema else None
    await artifact_type.save()
    return _type_response(
        artifact_type,
        await one_sharing(principal, "artifact_type", str(artifact_type.id)),
    )


@router.delete("/artifact-types/{type_id}")
async def delete_artifact_type(
    type_id: str, principal: Principal = Depends(get_principal)
):
    """Delete a type. Artifacts already generated from it are kept."""
    artifact_type = await _resolve_type(type_id)
    await require_delete(principal, "artifact_type", str(artifact_type.id))
    await artifact_type.delete()
    return {"message": "Artifact type deleted"}


# --- Artifacts -------------------------------------------------------------


@router.get("/artifacts", response_model=List[ArtifactResponse])
async def list_artifacts(
    notebook_id: str = Query(...), principal: Principal = Depends(get_principal)
):
    """A notebook's artifacts, newest first, without their content."""
    await require_notebook_role(principal, notebook_id, NB_VIEWER)
    return [
        _artifact_response(artifact, include_content=False)
        for artifact in await GeneratedArtifact.for_notebook(notebook_id)
    ]


@router.post("/artifacts", response_model=ArtifactResponse, status_code=202)
async def generate_artifact(
    body: ArtifactGenerateRequest, principal: Principal = Depends(get_principal)
):
    """Queue an artifact for generation in the background (editors of the notebook)."""
    await require_notebook_role(principal, body.notebook_id, NB_EDITOR)
    notebook = await Notebook.get(body.notebook_id)
    artifact_type = await _usable_type(principal, body.type_id)
    await _check_model(body.model_id)
    options = body.options.model_dump(exclude_none=True) if body.options else {}
    await check_prerequisites(artifact_type.renderer, options)

    in_notebook = [str(source.id) for source in await notebook.get_sources()]
    if artifact_type.renderer in FILE_RENDERERS:
        source_id = options.get("input_source_id")
        if not source_id:
            raise InvalidInputError(
                "Choose the source whose file to use, or upload a file"
            )
        if source_id not in in_notebook:
            raise InvalidInputError(f"Not a source of this notebook: {source_id}")
        if not (body.instructions or "").strip():
            raise InvalidInputError("Say what you want to know or change")
        source_ids = [source_id]
    elif body.source_ids is None:
        source_ids = in_notebook
    else:
        unknown = [
            source_id for source_id in body.source_ids if source_id not in in_notebook
        ]
        if unknown:
            raise InvalidInputError(
                f"Not a source of this notebook: {', '.join(unknown[:5])}"
            )
        source_ids = list(dict.fromkeys(body.source_ids))
    if not source_ids:
        raise InvalidInputError(
            "Add at least one source to the notebook before generating an artifact"
        )

    artifact = GeneratedArtifact(
        notebook=str(notebook.id),
        type_id=artifact_type.id,
        type_name=artifact_type.name,
        type_title=artifact_type.title,
        title=(body.title or "").strip()
        or f"{artifact_type.title}: {notebook.name}"[:200],
        output_format=artifact_type.output_format,
        renderer=artifact_type.renderer,
        source_ids=source_ids,
        instructions=(body.instructions or "").strip() or None,
        model_id=body.model_id,
        options=options,
        created_by=acting_user_id(principal),
    )
    return _artifact_response(await _submit(artifact))


@router.get("/artifacts/{artifact_id}", response_model=ArtifactResponse)
async def get_artifact(artifact_id: str, principal: Principal = Depends(get_principal)):
    await require_artifact_role(principal, artifact_id, NB_VIEWER)
    return _artifact_response(await GeneratedArtifact.get(artifact_id))


@router.post(
    "/artifacts/{artifact_id}/regenerate",
    response_model=ArtifactResponse,
    status_code=202,
)
async def regenerate_artifact(
    artifact_id: str, principal: Principal = Depends(get_principal)
):
    """Generate the artifact again from the same sources and request."""
    await require_artifact_role(principal, artifact_id, NB_EDITOR)
    artifact = await GeneratedArtifact.get(artifact_id)
    if artifact.status in ("queued", "running"):
        raise InvalidInputError("This artifact is already being generated")
    return _artifact_response(await _submit(artifact))


@router.delete("/artifacts/{artifact_id}")
async def delete_artifact(
    artifact_id: str, principal: Principal = Depends(get_principal)
):
    await require_artifact_role(principal, artifact_id, NB_EDITOR)
    artifact = await GeneratedArtifact.get(artifact_id)
    await artifact.delete()
    artifact_files.remove_artifact_files(str(artifact.id))
    return {"message": "Artifact deleted"}


@router.get("/artifacts/{artifact_id}/export")
async def export_artifact_file(
    artifact_id: str,
    format: str = Query("markdown", description=", ".join(ALL_EXPORT_FORMATS)),
    principal: Principal = Depends(get_principal),
):
    await require_artifact_role(principal, artifact_id, NB_VIEWER)
    if format not in ALL_EXPORT_FORMATS:
        raise InvalidInputError(
            f"format must be one of: {', '.join(ALL_EXPORT_FORMATS)}"
        )
    artifact = await GeneratedArtifact.get(artifact_id)
    # Word, PDF and file reads are blocking work: keep them off the loop.
    body, media_type, filename = await asyncio.to_thread(
        export_artifact, artifact, format
    )
    return Response(
        content=body,
        media_type=media_type,
        headers={
            "Content-Disposition": content_disposition(filename),
            "X-Content-Type-Options": "nosniff",
        },
    )


ArtifactGenerateRequest.model_rebuild()
