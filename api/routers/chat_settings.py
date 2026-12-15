"""Chat answer settings: global default, per-notebook options, presets (ADR-031)."""

from typing import List, Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from api.permissions import (
    NB_EDITOR,
    NB_VIEWER,
    Principal,
    acting_user_id,
    caller,
    get_principal,
    notebook_access,
    require_admin,
)
from open_notebook.chat import settings as chat_settings
from open_notebook.chat.settings import (
    MAX_INSTRUCTIONS_CHARS,
    MAX_TOP_K,
    EffectiveChatSettings,
    NotebookChatOptions,
    PresetInput,
    RerankMode,
    RetrievalMode,
    Threshold,
)
from open_notebook.exceptions import InvalidInputError

router = APIRouter()


class ChatSettingsBody(BaseModel):
    retrieval_mode: RetrievalMode = "auto"
    top_k: int = Field(chat_settings.DEFAULT_TOP_K, ge=1, le=MAX_TOP_K)
    threshold: Threshold = "off"
    rerank: RerankMode = "off"
    documents_only: bool = False
    instructions: str = Field("", max_length=MAX_INSTRUCTIONS_CHARS)
    preset_id: Optional[str] = None
    auto_token_budget: int = Field(
        chat_settings.DEFAULT_AUTO_TOKEN_BUDGET, ge=1000, le=1_000_000
    )
    background_completion: bool = True


class NotebookChatSettingsResponse(BaseModel):
    notebook_id: str
    options: NotebookChatOptions = Field(
        ..., description="What the notebook sets; null fields use the default"
    )
    effective: EffectiveChatSettings = Field(
        ..., description="What a chat turn in this notebook uses"
    )


class ChatPreset(BaseModel):
    id: str
    name: str
    instructions: str
    created: str = ""
    updated: str = ""


def _sees_preset(principal: Principal, preset: dict) -> bool:
    """Presets are personal: the author's, plus the shared ones made without
    an account (the configured login, or before accounts). Admins see all."""
    principal = caller(principal)
    owner = preset.get("created_by")
    return owner is None or owner == principal.user_id or principal.is_admin


async def _own_preset(principal: Principal, preset_id: str) -> dict:
    from open_notebook.exceptions import NotFoundError, PermissionDeniedError

    preset = await chat_settings.get_preset(preset_id)
    if not _sees_preset(principal, preset):
        raise NotFoundError("Preset not found")
    principal = caller(principal)
    if not principal.is_admin and preset.get("created_by") != principal.user_id:
        raise PermissionDeniedError("Only the author of this preset can change it.")
    return preset


def _body(settings: chat_settings.ChatSettings) -> ChatSettingsBody:
    defaults = ChatSettingsBody()
    values = {
        name: getattr(settings, name, None)
        for name in ChatSettingsBody.model_fields
        if getattr(settings, name, None) is not None
    }
    return defaults.model_copy(update=values)


@router.get("/chat/settings", response_model=ChatSettingsBody)
async def get_chat_settings():
    """Default answer settings for every notebook (and Library Chat)."""
    return _body(await chat_settings.get_global_settings())


@router.put(
    "/chat/settings",
    response_model=ChatSettingsBody,
    dependencies=[Depends(require_admin)],
)
async def update_chat_settings(body: ChatSettingsBody):
    if body.preset_id:
        await chat_settings.get_preset(body.preset_id)
    settings = await chat_settings.get_global_settings()
    for name, value in body.model_dump().items():
        setattr(settings, name, value)
    await settings.update()
    return _body(settings)


@router.get(
    "/notebooks/{notebook_id}/chat-settings",
    response_model=NotebookChatSettingsResponse,
)
async def get_notebook_chat_settings(
    notebook_id: str, principal: Principal = notebook_access(NB_VIEWER)
):
    options = await chat_settings.get_notebook_options(notebook_id)
    effective = await chat_settings.effective_settings(notebook_id)
    return NotebookChatSettingsResponse(
        notebook_id=notebook_id, options=options, effective=effective
    )


@router.put(
    "/notebooks/{notebook_id}/chat-settings",
    response_model=NotebookChatSettingsResponse,
)
async def update_notebook_chat_settings(
    notebook_id: str,
    body: NotebookChatOptions,
    principal: Principal = notebook_access(NB_EDITOR),
):
    """Replace the notebook's options; a null field falls back to the default."""
    await chat_settings.save_notebook_options(notebook_id, body)
    return await get_notebook_chat_settings(notebook_id, principal)


@router.get("/chat/presets", response_model=List[ChatPreset])
async def list_chat_presets(principal: Principal = Depends(get_principal)):
    return [
        ChatPreset(**p)
        for p in await chat_settings.list_presets()
        if _sees_preset(principal, p)
    ]


@router.post("/chat/presets", response_model=ChatPreset, status_code=201)
async def create_chat_preset(
    body: PresetInput, principal: Principal = Depends(get_principal)
):
    if not body.name.strip() or not body.instructions.strip():
        raise InvalidInputError("A preset needs a name and instructions.")
    return ChatPreset(
        **await chat_settings.create_preset(body, created_by=acting_user_id(principal))
    )


@router.put("/chat/presets/{preset_id}", response_model=ChatPreset)
async def update_chat_preset(
    preset_id: str, body: PresetInput, principal: Principal = Depends(get_principal)
):
    await _own_preset(principal, preset_id)
    return ChatPreset(**await chat_settings.update_preset(preset_id, body))


@router.delete("/chat/presets/{preset_id}", status_code=204)
async def delete_chat_preset(
    preset_id: str, principal: Principal = Depends(get_principal)
):
    await _own_preset(principal, preset_id)
    await chat_settings.delete_preset(preset_id)
