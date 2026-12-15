"""Long-term chat memory: settings and the stored facts (Settings → Memory)."""

from typing import List, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from api.permissions import Principal, acting_user_id, get_principal, require_admin
from open_notebook.chat import memory as memory_service
from open_notebook.exceptions import InvalidInputError

router = APIRouter()


class MemorySettingsResponse(BaseModel):
    enabled: bool
    auto_capture: bool
    max_in_prompt: int


class MemorySettingsUpdate(BaseModel):
    enabled: Optional[bool] = None
    auto_capture: Optional[bool] = None
    max_in_prompt: Optional[int] = Field(
        None, ge=1, le=memory_service.MAX_IN_PROMPT_LIMIT
    )


class MemoryResponse(BaseModel):
    id: str
    content: str
    enabled: bool
    origin: Optional[str] = None
    created_by: Optional[str] = None
    created: Optional[str] = None
    updated: Optional[str] = None
    has_embedding: bool = False


class MemoryCreateResponse(MemoryResponse):
    duplicate: bool = Field(
        False, description="True when an equivalent memory already existed"
    )


class MemoryCreate(BaseModel):
    content: str = Field(
        ...,
        min_length=memory_service.MIN_MEMORY_CHARS,
        max_length=memory_service.MAX_MEMORY_CHARS,
    )


class MemoryUpdate(BaseModel):
    content: Optional[str] = Field(
        None,
        min_length=memory_service.MIN_MEMORY_CHARS,
        max_length=memory_service.MAX_MEMORY_CHARS,
    )
    enabled: Optional[bool] = None


class MemoryDeleteAllResponse(BaseModel):
    deleted: int


def _current_user(principal: Principal) -> Optional[str]:
    """The account making the request (None: the configured admin login or no
    login, which see every memory). Memories are filtered by ``created_by``."""
    return acting_user_id(principal)


def _settings_response(
    settings: memory_service.MemorySettings,
) -> MemorySettingsResponse:
    return MemorySettingsResponse(
        enabled=bool(settings.enabled),
        auto_capture=bool(settings.auto_capture),
        max_in_prompt=int(settings.max_in_prompt),
    )


@router.get("/memory/settings", response_model=MemorySettingsResponse)
async def get_memory_settings():
    return _settings_response(await memory_service.load_settings())


@router.put(
    "/memory/settings",
    response_model=MemorySettingsResponse,
    dependencies=[Depends(require_admin)],
)
async def update_memory_settings(update: MemorySettingsUpdate):
    settings = await memory_service.load_settings()
    if update.enabled is not None:
        settings.enabled = update.enabled
    if update.auto_capture is not None:
        settings.auto_capture = update.auto_capture
    if update.max_in_prompt is not None:
        settings.max_in_prompt = update.max_in_prompt
    await settings.update()
    return _settings_response(settings)


@router.get("/memory", response_model=List[MemoryResponse])
async def list_memories(
    q: Optional[str] = Query(None, max_length=200, description="Text to look for"),
    limit: int = Query(500, ge=1, le=memory_service.MAX_MEMORIES_SCANNED),
    principal: Principal = Depends(get_principal),
):
    rows = await memory_service.list_memories(
        user=_current_user(principal), q=q, limit=limit
    )
    return [MemoryResponse(**row) for row in rows]


@router.post("/memory", response_model=MemoryCreateResponse)
async def create_memory(
    body: MemoryCreate, principal: Principal = Depends(get_principal)
):
    row = await memory_service.add_memory(
        body.content, origin="manual", user=_current_user(principal)
    )
    return MemoryCreateResponse(**row)


@router.put("/memory/{memory_id}", response_model=MemoryResponse)
async def update_memory(
    memory_id: str, body: MemoryUpdate, principal: Principal = Depends(get_principal)
):
    if body.content is None and body.enabled is None:
        raise InvalidInputError("Nothing to change.")
    row = await memory_service.update_memory(
        memory_id,
        content=body.content,
        enabled=body.enabled,
        user=_current_user(principal),
    )
    return MemoryResponse(**row)


@router.delete("/memory/{memory_id}")
async def delete_memory(memory_id: str, principal: Principal = Depends(get_principal)):
    await memory_service.delete_memory(memory_id, user=_current_user(principal))
    return {"deleted": True}


@router.delete("/memory", response_model=MemoryDeleteAllResponse)
async def delete_all_memories(
    confirm: bool = Query(False, description="Must be true to delete every memory"),
    principal: Principal = Depends(get_principal),
):
    if not confirm:
        raise InvalidInputError("Add ?confirm=true to delete every memory.")
    deleted = await memory_service.delete_all_memories(user=_current_user(principal))
    return MemoryDeleteAllResponse(deleted=deleted)
