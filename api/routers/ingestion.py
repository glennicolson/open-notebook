"""More ways to add sources: website crawl, rich paste, Google Takeout import,
image reading settings, and re-sync of changed sources (ADR-035)."""

import asyncio
import os
import tempfile
from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, File, UploadFile
from pydantic import BaseModel, Field

from api.permissions import (
    NB_EDITOR,
    NB_VIEWER,
    Principal,
    acting_user_id,
    get_principal,
    notebook_access,
    require_admin,
    require_can_create,
    require_source_role,
    set_owner,
)
from open_notebook import resync
from open_notebook.crawler import MAX_DEPTH_LIMIT, MAX_PAGES_LIMIT, CrawlOptions
from open_notebook.domain.content_settings import ContentSettings
from open_notebook.domain.notebook import Notebook
from open_notebook.exceptions import InvalidInputError
from open_notebook.extraction.images import local_ocr_available
from open_notebook.extraction.rich_text import pasted_content_to_markdown
from open_notebook.ingest import ingest_source
from open_notebook.takeout import import_takeout
from open_notebook.utils.url_validation import validate_url

router = APIRouter()
_UPLOAD_CHUNK = 1024 * 1024


async def _submit(command_name: str, args: Dict[str, Any]) -> Optional[str]:
    from surreal_commands import submit_command

    import commands.ingestion_commands  # noqa: F401  (registers the commands)

    command_id = await asyncio.to_thread(
        submit_command, "open_notebook", command_name, args
    )
    return str(command_id) if command_id else None


# --- website crawl ------------------------------------------------------------


class CrawlRequest(BaseModel):
    url: str = Field(..., max_length=2000)
    max_depth: int = Field(1, ge=0, le=MAX_DEPTH_LIMIT)
    max_pages: int = Field(20, ge=1, le=MAX_PAGES_LIMIT)
    same_section: bool = True
    delay_seconds: float = Field(1.0, ge=0.5, le=60)
    mode: Literal["pages", "combined"] = "pages"


class CommandResponse(BaseModel):
    command_id: Optional[str] = None


@router.post("/notebooks/{notebook_id}/crawl", response_model=CommandResponse)
async def crawl_website(
    notebook_id: str,
    body: CrawlRequest,
    principal: Principal = notebook_access(NB_EDITOR),
):
    """Crawl a site or section in the background and add what it finds."""
    await Notebook.get(notebook_id)
    options = CrawlOptions(
        start_url=body.url.strip(),
        max_depth=body.max_depth,
        max_pages=body.max_pages,
        same_section=body.same_section,
        delay_seconds=body.delay_seconds,
    )
    options.validate()
    try:
        await validate_url(options.start_url, "Website crawl")
    except ValueError as e:
        raise InvalidInputError(str(e)) from e
    command_id = await _submit(
        "crawl_site",
        {
            "notebook_id": notebook_id,
            "start_url": options.start_url,
            "max_depth": options.max_depth,
            "max_pages": options.max_pages,
            "same_section": options.same_section,
            "delay_seconds": options.delay_seconds,
            "combined": body.mode == "combined",
        },
    )
    return CommandResponse(command_id=command_id)


# --- rich paste ---------------------------------------------------------------


class PasteRequest(BaseModel):
    html: Optional[str] = None
    markdown: Optional[str] = None
    title: Optional[str] = Field(None, max_length=300)
    embed: Optional[bool] = None


class PasteResponse(BaseModel):
    source_id: str
    title: Optional[str] = None


@router.post("/notebooks/{notebook_id}/paste", response_model=PasteResponse)
async def paste_rich_content(
    notebook_id: str,
    body: PasteRequest,
    principal: Principal = notebook_access(NB_EDITOR),
):
    """Add pasted HTML or Markdown as a text source, keeping headings and links."""
    await Notebook.get(notebook_id)
    markdown, heading = pasted_content_to_markdown(
        html=body.html, markdown=body.markdown
    )
    title = (body.title or "").strip() or heading
    source_id = await ingest_source(
        notebook_id,
        content=markdown,
        title=title,
        origin={"kind": "paste"},
        embed=body.embed,
    )
    await set_owner(source_id, principal)
    return PasteResponse(source_id=source_id, title=title)


# --- Google Takeout -------------------------------------------------------------


class TakeoutNotebook(BaseModel):
    id: str
    name: str


class TakeoutResponse(BaseModel):
    notebooks: List[TakeoutNotebook]
    sources: int
    notes: int
    skipped: List[str]


@router.post("/import/takeout", response_model=TakeoutResponse)
async def import_google_takeout(
    file: UploadFile = File(..., description="A Google Takeout zip of NotebookLM"),
    principal: Principal = Depends(get_principal),
):
    """Create notebooks, sources and notes from a NotebookLM / Gemini Notebook
    Takeout export. Sources are processed in the background as usual. The
    new notebooks belong to the caller."""
    await require_can_create(principal)
    handle, path = tempfile.mkstemp(suffix=".zip")
    try:
        with os.fdopen(handle, "wb") as out:
            while True:
                block = await file.read(_UPLOAD_CHUNK)
                if not block:
                    break
                out.write(block)
        summary = await import_takeout(path)
        for notebook in summary.get("notebooks") or []:
            await set_owner(str(notebook["id"]), principal)
        return TakeoutResponse(**summary)
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass


# --- image reading settings ---------------------------------------------------


class ImageSettingsResponse(BaseModel):
    image_description_model: Optional[str] = None
    image_local_ocr: bool = True
    local_ocr_available: bool


class ImageSettingsUpdate(BaseModel):
    image_description_model: Optional[str] = Field(
        None, max_length=200, description="A chat model with vision; '' to unset"
    )
    image_local_ocr: Optional[bool] = None


async def _image_settings() -> ImageSettingsResponse:
    settings: ContentSettings = await ContentSettings.get_instance()  # type: ignore[assignment]
    return ImageSettingsResponse(
        image_description_model=settings.image_description_model,
        image_local_ocr=settings.image_local_ocr is not False,
        local_ocr_available=local_ocr_available(),
    )


@router.get("/ingestion/image-settings", response_model=ImageSettingsResponse)
async def get_image_settings():
    return await _image_settings()


@router.put(
    "/ingestion/image-settings",
    response_model=ImageSettingsResponse,
    dependencies=[Depends(require_admin)],
)
async def update_image_settings(body: ImageSettingsUpdate):
    settings: ContentSettings = await ContentSettings.get_instance()  # type: ignore[assignment]
    if body.image_description_model is not None:
        model_id = body.image_description_model.strip()
        if model_id:
            from open_notebook.ai.models import Model

            model = await Model.get(model_id)
            if model.type != "language":
                raise InvalidInputError("Pick a chat (language) model")
        settings.image_description_model = model_id or None
    if body.image_local_ocr is not None:
        settings.image_local_ocr = body.image_local_ocr
    await settings.update()
    return await _image_settings()


# --- re-sync of changed sources -------------------------------------------------


class SourceSyncResponse(BaseModel):
    source_id: str
    origin_kind: Optional[str] = None
    can_check: bool
    last_checked_at: Optional[str] = None
    check_status: Optional[str] = None
    content_changed_at: Optional[str] = None
    changes: List[Dict[str, Any]] = []


class ResyncPolicyResponse(BaseModel):
    policy: Literal["off", "daily", "weekly"]
    next_run_at: Optional[str] = None
    last_run_at: Optional[str] = None


class ResyncPolicyUpdate(BaseModel):
    policy: Literal["off", "daily", "weekly"]


def _iso(value: Any) -> Optional[str]:
    if value is None:
        return None
    return value.isoformat() if hasattr(value, "isoformat") else str(value)


@router.get("/sources/{source_id}/sync", response_model=SourceSyncResponse)
async def get_source_sync(
    source_id: str, principal: Principal = Depends(get_principal)
):
    """Where a source came from and when it was last checked for changes."""
    await require_source_role(principal, source_id, NB_VIEWER)
    source = await resync._load_source(source_id)
    origin = resync.origin_of(source)
    changes = await resync.list_changes(str(source["id"]), limit=10)
    return SourceSyncResponse(
        source_id=str(source["id"]),
        origin_kind=(origin or {}).get("kind"),
        can_check=origin is not None,
        last_checked_at=_iso(source.get("last_checked_at")),
        check_status=source.get("check_status"),
        content_changed_at=_iso(source.get("content_changed_at")),
        changes=[
            {
                "created": _iso(change.get("created")),
                "changed_ranges": len(change.get("changed_ranges") or []),
                "old_length": change.get("old_length"),
                "new_length": change.get("new_length"),
            }
            for change in changes
        ],
    )


@router.post("/sources/{source_id}/check-updates", response_model=CommandResponse)
async def check_source_updates(
    source_id: str, principal: Principal = Depends(get_principal)
):
    """Re-fetch the source from where it came from; update it in place if it
    changed (same id, notes and citations kept)."""
    await require_source_role(principal, source_id, NB_EDITOR)
    source = await resync._load_source(source_id)
    if resync.origin_of(source) is None:
        raise InvalidInputError(
            "This source was uploaded or typed in: there is nothing to check"
        )
    return CommandResponse(
        command_id=await _submit("resync_source", {"source_id": str(source["id"])})
    )


@router.post("/notebooks/{notebook_id}/check-updates", response_model=CommandResponse)
async def check_notebook_updates(
    notebook_id: str, principal: Principal = notebook_access(NB_EDITOR)
):
    await Notebook.get(notebook_id)
    return CommandResponse(
        command_id=await _submit(
            "resync_notebook",
            {
                "notebook_id": notebook_id,
                "trigger": "manual",
                # A re-sync asked for by hand runs as the person asking (ADR-045).
                "run_as": acting_user_id(principal),
            },
        )
    )


@router.get(
    "/notebooks/{notebook_id}/resync-policy", response_model=ResyncPolicyResponse
)
async def get_resync_policy(
    notebook_id: str, principal: Principal = notebook_access(NB_VIEWER)
):
    policy = await resync.get_policy(notebook_id)
    return ResyncPolicyResponse(
        policy=policy["policy"],
        next_run_at=_iso(policy.get("next_run_at")),
        last_run_at=_iso(policy.get("last_run_at")),
    )


@router.put(
    "/notebooks/{notebook_id}/resync-policy", response_model=ResyncPolicyResponse
)
async def set_resync_policy(
    notebook_id: str,
    body: ResyncPolicyUpdate,
    principal: Principal = notebook_access(NB_EDITOR),
):
    await Notebook.get(notebook_id)
    policy = await resync.set_policy(notebook_id, body.policy)
    return ResyncPolicyResponse(
        policy=policy["policy"],
        next_run_at=_iso(policy.get("next_run_at")),
        last_run_at=_iso(policy.get("last_run_at")),
    )
