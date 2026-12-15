"""
Featured notebooks, the gallery and notebook copies (ADR-044).

Signed in:
- GET    /gallery                          featured notebooks and published entries
- GET    /notebooks/{id}/gallery           is it featured / published (viewer)
- PUT    /notebooks/{id}/featured          feature it for the instance (owner)
- POST   /notebooks/{id}/gallery           publish it to the public gallery (owner)
- DELETE /notebooks/{id}/gallery           take it off again (owner)
- POST   /notebooks/{id}/duplicate         copy it into your own space (viewer,
                                           and the right to create notebooks)
Admins:
- GET    /admin/gallery                    every entry (hidden too) and the settings
- PUT    /admin/gallery/settings           public page on/off, its title
- PATCH  /admin/gallery/entries/{id}       pin, hide, reorder
- DELETE /admin/gallery/entries/{id}       remove (its share link is revoked)
No login:
- GET    /gallery/public                   the public page, while an admin has it on

Featuring and publishing change who can read a notebook, like sharing, so
access keys reach neither (api/auth.py) and both are audited.
"""

from typing import List, Optional

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from api import audit, share_links
from api.api_rate_limit import share_link_rate_limiter
from api.login_rate_limit import client_key
from api.permissions import (
    NB_OWNER,
    NB_VIEWER,
    Principal,
    caller,
    can_see_chat_session,
    get_principal,
    record_id,
    require_admin,
    require_can_create,
    require_interactive,
    require_notebook_role,
)
from api.routers.shared import PRIVATE_HEADERS
from open_notebook.exceptions import NotFoundError
from open_notebook.gallery import service
from open_notebook.gallery.duplicate import duplicate_notebook, validate_copy_name

router = APIRouter(tags=["gallery"])
public_router = APIRouter(tags=["gallery"])

PUBLIC_GALLERY_PATH = "/api/gallery/public"
GALLERY_LINK_LABEL = "Gallery"


# --- models ----------------------------------------------------------------------


class FeaturedNotebook(BaseModel):
    notebook_id: str
    name: str
    description: str = ""
    owner_name: str = ""
    featured_at: Optional[str] = None
    source_count: int = 0
    note_count: int = 0


class GalleryEntry(BaseModel):
    id: str
    notebook_id: str
    notebook_name: str = ""
    title: str
    summary: str = ""
    pinned: bool = False
    hidden: bool = False
    position: int = 0
    published_by: str = ""
    published_at: Optional[str] = None
    link_alive: bool = True
    url_path: Optional[str] = Field(
        None, description="The share link page of the entry (/shared/<token>)"
    )


class GalleryResponse(BaseModel):
    featured: List[FeaturedNotebook] = Field(default_factory=list)
    entries: List[GalleryEntry] = Field(default_factory=list)
    public_enabled: bool = False
    public_title: str = ""
    can_copy: bool = False
    is_admin: bool = False


class NotebookGalleryStatus(BaseModel):
    notebook_id: str
    featured: bool = False
    entry: Optional[GalleryEntry] = None
    can_manage: bool = False
    can_copy: bool = False
    public_enabled: bool = False


class FeatureRequest(BaseModel):
    featured: bool


class PublishRequest(BaseModel):
    title: Optional[str] = Field(None, max_length=service.MAX_TITLE_LENGTH)
    summary: Optional[str] = Field(None, max_length=service.MAX_SUMMARY_LENGTH)


class DuplicateRequest(BaseModel):
    name: Optional[str] = Field(None, max_length=200)
    include_chats: bool = Field(
        True, description="Copy the chats you can see, with their messages"
    )


class DuplicateResponse(BaseModel):
    notebook_id: str
    name: str
    sources: int = 0
    notes: int = 0
    artifacts: int = 0
    chat_sessions: int = 0
    files: int = 0


class GallerySettings(BaseModel):
    public_enabled: bool = False
    title: str = ""


class GallerySettingsUpdate(BaseModel):
    public_enabled: Optional[bool] = None
    title: Optional[str] = Field(None, max_length=service.MAX_GALLERY_TITLE)


class CurateRequest(BaseModel):
    pinned: Optional[bool] = None
    hidden: Optional[bool] = None
    position: Optional[int] = Field(None, ge=0, le=100000)


class AdminGalleryResponse(BaseModel):
    settings: GallerySettings
    entries: List[GalleryEntry] = Field(default_factory=list)
    featured: List[FeaturedNotebook] = Field(default_factory=list)


class PublicGalleryEntry(BaseModel):
    title: str
    summary: str = ""
    notebook_name: str = ""
    pinned: bool = False
    url_path: str


class PublicGalleryResponse(BaseModel):
    title: str = ""
    entries: List[PublicGalleryEntry] = Field(default_factory=list)


# --- helpers -----------------------------------------------------------------------


def _entry(raw: dict, with_link: bool = True) -> GalleryEntry:
    token = raw.get("token")
    return GalleryEntry(
        **{k: v for k, v in raw.items() if k in GalleryEntry.model_fields},
        url_path=f"/shared/{token}"
        if with_link and token and raw["link_alive"]
        else None,
    )


def _featured_for(principal: Principal, rows: List[dict]) -> List[FeaturedNotebook]:
    """A key limited to some notebooks sees only those."""
    if principal.notebook_ids is not None:
        rows = [r for r in rows if r["notebook_id"] in principal.notebook_ids]
    return [FeaturedNotebook(**r) for r in rows]


# --- signed in -----------------------------------------------------------------------


@router.get("/gallery", response_model=GalleryResponse)
async def get_gallery(principal: Principal = Depends(get_principal)):
    """Featured notebooks (read-only to all) and published gallery entries."""
    principal = caller(principal)
    settings = await service.get_settings()
    entries = await service.list_entries(include_hidden=principal.is_admin)
    if principal.notebook_ids is not None:
        entries = [e for e in entries if e["notebook_id"] in principal.notebook_ids]
    return GalleryResponse(
        featured=_featured_for(principal, await service.list_featured()),
        entries=[_entry(e) for e in entries],
        public_enabled=settings["public_enabled"],
        public_title=settings["title"],
        can_copy=principal.can_create_notebooks,
        is_admin=principal.is_admin,
    )


@router.get("/notebooks/{notebook_id}/gallery", response_model=NotebookGalleryStatus)
async def get_notebook_gallery(
    notebook_id: str, principal: Principal = Depends(get_principal)
):
    nb = record_id(notebook_id, "notebook")
    role = await require_notebook_role(principal, nb, NB_VIEWER)
    principal = caller(principal)
    owner = role == NB_OWNER
    entry = await service.get_entry_for(nb)
    settings = await service.get_settings()
    return NotebookGalleryStatus(
        notebook_id=nb,
        featured=await service.is_featured(nb),
        entry=_entry(entry, with_link=True) if entry else None,
        can_manage=owner and principal.interactive,
        can_copy=principal.can_create_notebooks,
        public_enabled=settings["public_enabled"],
    )


@router.put("/notebooks/{notebook_id}/featured", response_model=NotebookGalleryStatus)
async def feature_notebook(
    notebook_id: str,
    payload: FeatureRequest,
    request: Request,
    principal: Principal = Depends(require_interactive),
):
    """Show the notebook to everyone on this instance (read-only), or stop."""
    nb = record_id(notebook_id, "notebook")
    await require_notebook_role(principal, nb, NB_OWNER)
    await service.set_featured(nb, payload.featured, principal.user_id)
    await audit.record(
        "notebook.featured" if payload.featured else "notebook.unfeatured",
        request=request,
        principal=principal,
        target=nb,
    )
    return await get_notebook_gallery(nb, principal)


@router.post("/notebooks/{notebook_id}/gallery", response_model=NotebookGalleryStatus)
async def publish_to_gallery(
    notebook_id: str,
    payload: PublishRequest,
    request: Request,
    principal: Principal = Depends(require_interactive),
):
    """
    List the notebook on the public gallery page, opened through a read-only
    share link of its own. Publishing again changes the title and summary.
    """
    nb = record_id(notebook_id, "notebook")
    await require_notebook_role(principal, nb, NB_OWNER)
    existing = await service.get_entry_for(nb)
    if existing is not None and existing["link_alive"]:
        await service.update_entry_text(nb, payload.title, payload.summary)
        return await get_notebook_gallery(nb, principal)
    if existing is not None:
        # Its link was revoked or expired: publish afresh with a new one.
        await service.remove_entry(existing["id"])
    link, token = await share_links.create_link(
        nb, "notebook", None, GALLERY_LINK_LABEL, None, principal.user_id
    )
    await service.publish(
        nb, payload.title, payload.summary, link.id, token, principal.user_id
    )
    await audit.record(
        "gallery.published",
        request=request,
        principal=principal,
        target=nb,
        detail={"link": link.id[:12]},
    )
    return await get_notebook_gallery(nb, principal)


@router.delete("/notebooks/{notebook_id}/gallery", response_model=NotebookGalleryStatus)
async def unpublish_from_gallery(
    notebook_id: str,
    request: Request,
    principal: Principal = Depends(require_interactive),
):
    """Take the notebook off the gallery and revoke its gallery link."""
    nb = record_id(notebook_id, "notebook")
    await require_notebook_role(principal, nb, NB_OWNER)
    link_id = await service.remove_entry_for(nb)
    if link_id:
        await share_links.revoke_link(link_id)
    await audit.record(
        "gallery.unpublished", request=request, principal=principal, target=nb
    )
    return await get_notebook_gallery(nb, principal)


@router.post("/notebooks/{notebook_id}/duplicate", response_model=DuplicateResponse)
async def duplicate(
    notebook_id: str,
    payload: DuplicateRequest,
    request: Request,
    principal: Principal = Depends(get_principal),
):
    """
    Copy the notebook into your own space: sources (their files copied),
    notes, Studio artifacts, settings and, unless turned off, the chats you
    can see. You own the copy. Works for any notebook you can read, featured
    notebooks included.
    """
    nb = record_id(notebook_id, "notebook")
    await require_notebook_role(principal, nb, NB_VIEWER)
    principal = caller(principal)
    await require_can_create(principal)
    result = await duplicate_notebook(
        nb,
        principal.user_id,
        name=validate_copy_name(payload.name),
        include_chats=payload.include_chats,
        chat_visible=lambda owner: can_see_chat_session(principal, owner),
    )
    await audit.record(
        "notebook.duplicated",
        request=request,
        principal=principal,
        target=result.notebook_id,
        detail={"from": nb, "chats": payload.include_chats},
    )
    return DuplicateResponse(**result.__dict__)


# --- admins ----------------------------------------------------------------------------


@router.get("/admin/gallery", response_model=AdminGalleryResponse)
async def admin_gallery(principal: Principal = Depends(require_admin)):
    return AdminGalleryResponse(
        settings=GallerySettings(**await service.get_settings()),
        entries=[_entry(e) for e in await service.list_entries(include_hidden=True)],
        featured=[FeaturedNotebook(**r) for r in await service.list_featured()],
    )


@router.put("/admin/gallery/settings", response_model=GallerySettings)
async def update_gallery_settings(
    payload: GallerySettingsUpdate,
    request: Request,
    principal: Principal = Depends(require_admin),
):
    settings = await service.update_settings(payload.public_enabled, payload.title)
    await audit.record(
        "gallery.settings",
        request=request,
        principal=principal,
        detail={"public_enabled": settings["public_enabled"]},
    )
    return GallerySettings(**settings)


@router.patch("/admin/gallery/entries/{entry_id}", response_model=GalleryEntry)
async def curate_entry(
    entry_id: str,
    payload: CurateRequest,
    request: Request,
    principal: Principal = Depends(require_admin),
):
    entry = await service.curate(
        entry_id,
        pinned=payload.pinned,
        hidden=payload.hidden,
        position=payload.position,
    )
    await audit.record(
        "gallery.curated",
        request=request,
        principal=principal,
        target=entry["notebook_id"],
        detail=payload.model_dump(exclude_none=True),
    )
    return _entry(entry)


@router.delete("/admin/gallery/entries/{entry_id}", response_model=AdminGalleryResponse)
async def remove_entry(
    entry_id: str, request: Request, principal: Principal = Depends(require_admin)
):
    entry = await service.get_entry(entry_id)
    link_id = await service.remove_entry(entry_id)
    if link_id:
        await share_links.revoke_link(link_id)
    await audit.record(
        "gallery.removed",
        request=request,
        principal=principal,
        target=entry["notebook_id"],
    )
    return await admin_gallery(principal)


# --- the public page -------------------------------------------------------------------


@public_router.get("/gallery/public", response_model=PublicGalleryResponse)
async def public_gallery(request: Request):
    """The public gallery: off (404) until an admin turns it on."""
    retry_after = share_link_rate_limiter.take(f"gallery:{client_key(request)}")
    if retry_after:
        return JSONResponse(
            status_code=429,
            content={"detail": "Too many requests. Try again shortly."},
            headers={**PRIVATE_HEADERS, "Retry-After": str(retry_after)},
        )
    try:
        gallery = await service.public_gallery()
        if gallery is None:
            raise NotFoundError("There is no public gallery on this instance.")
    except NotFoundError as e:
        return JSONResponse(
            status_code=404, content={"detail": str(e)}, headers=PRIVATE_HEADERS
        )
    body = PublicGalleryResponse(
        title=gallery["title"],
        entries=[
            PublicGalleryEntry(
                title=e["title"],
                summary=e["summary"],
                notebook_name=e["notebook_name"],
                pinned=e["pinned"],
                url_path=f"/shared/{e['token']}",
            )
            for e in gallery["entries"]
        ],
    )
    return JSONResponse(content=body.model_dump(), headers=PRIVATE_HEADERS)
