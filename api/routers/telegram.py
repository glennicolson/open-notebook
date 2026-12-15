"""Settings of the optional Telegram bot (ADR-041). The token is never returned."""

from typing import List, Literal, Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from api import audit, telegram_bot, users
from api.permissions import Principal, acting_user_id, require_admin

# The Telegram bot is the instance's: admins only.
router = APIRouter(dependencies=[Depends(require_admin)])


class TelegramUserLink(BaseModel):
    telegram_id: int
    user_id: str
    username: Optional[str] = None
    display_name: Optional[str] = None
    disabled: bool = False


class TelegramSettingsResponse(BaseModel):
    enabled: bool
    has_token: bool
    token_hint: Optional[str] = None
    bot_username: Optional[str] = None
    allowed_user_ids: List[int]
    default_notebook_id: Optional[str] = None
    answer_scope: Literal["library", "notebook"]
    last_poll: Optional[str] = None
    last_error: Optional[str] = None
    # Which account each allowed Telegram user acts as (ADR-045).
    user_links: List[TelegramUserLink] = []


class TelegramLinkRequest(BaseModel):
    user_id: str = Field(..., min_length=1, max_length=200)


class TelegramSettingsUpdate(BaseModel):
    enabled: Optional[bool] = None
    allowed_user_ids: Optional[List[int]] = Field(
        None, max_length=telegram_bot.MAX_ALLOWED_USERS
    )
    default_notebook_id: Optional[str] = Field(
        None, description='A notebook id, or "" to clear'
    )
    answer_scope: Optional[Literal["library", "notebook"]] = None


class TelegramTokenRequest(BaseModel):
    token: str = Field(..., min_length=10, max_length=100)


class TelegramTestResponse(BaseModel):
    ok: bool
    bot_username: Optional[str] = None


async def _response(
    settings: telegram_bot.TelegramSettings,
) -> TelegramSettingsResponse:
    links: List[TelegramUserLink] = []
    for telegram_id, user_id in sorted(settings.user_links.items()):
        user = await users.get_user(user_id)
        links.append(
            TelegramUserLink(
                telegram_id=telegram_id,
                user_id=user_id,
                username=user.username if user else None,
                display_name=user.name if user else None,
                disabled=user is None or user.disabled,
            )
        )
    return TelegramSettingsResponse(
        user_links=links,
        enabled=settings.enabled,
        has_token=settings.has_token,
        token_hint=settings.token_hint,
        bot_username=settings.bot_username,
        allowed_user_ids=settings.allowed_user_ids,
        default_notebook_id=settings.default_notebook,
        answer_scope="notebook" if settings.answer_scope == "notebook" else "library",
        last_poll=str(settings.last_poll) if settings.last_poll else None,
        last_error=settings.last_error,
    )


@router.get("/telegram/settings", response_model=TelegramSettingsResponse)
async def get_telegram_settings():
    return await _response(await telegram_bot.load_settings())


@router.put("/telegram/settings", response_model=TelegramSettingsResponse)
async def update_telegram_settings(body: TelegramSettingsUpdate):
    fields = body.model_dump(exclude_unset=True)
    notebook = fields.get("default_notebook_id")
    return await _response(
        await telegram_bot.update_settings(
            enabled=body.enabled,
            allowed_user_ids=body.allowed_user_ids,
            default_notebook=notebook or None,
            clear_default_notebook="default_notebook_id" in fields and not notebook,
            answer_scope=body.answer_scope,
        )
    )


@router.put("/telegram/token", response_model=TelegramSettingsResponse)
async def set_telegram_token(body: TelegramTokenRequest):
    """Store the bot token (encrypted). It cannot be read back."""
    return await _response(await telegram_bot.set_token(body.token))


@router.delete("/telegram/token", response_model=TelegramSettingsResponse)
async def clear_telegram_token():
    """Forget the token and turn the bot off."""
    return await _response(await telegram_bot.clear_token())


@router.post("/telegram/test", response_model=TelegramTestResponse)
async def test_telegram_token():
    """Ask Telegram who the bot is, with the stored token."""
    settings = await telegram_bot.load_settings()
    api = telegram_bot.TelegramAPI(settings.token())
    try:
        me = await api.get_me()
    finally:
        await api.aclose()
    username = str(me.get("username") or "") or None
    await telegram_bot.record_username(username)
    return TelegramTestResponse(ok=True, bot_username=username)


@router.put("/telegram/links/{telegram_id}", response_model=TelegramSettingsResponse)
async def link_telegram_user(
    telegram_id: int,
    body: TelegramLinkRequest,
    principal: Principal = Depends(require_admin),
):
    """Let an allow-listed Telegram user act as an account (ADR-045)."""
    settings = await telegram_bot.link_user(
        telegram_id, body.user_id, created_by=acting_user_id(principal)
    )
    await audit.record(
        "telegram.link",
        principal=principal,
        target=body.user_id,
        detail={"telegram_id": telegram_id},
    )
    return await _response(settings)


@router.delete("/telegram/links/{telegram_id}", response_model=TelegramSettingsResponse)
async def unlink_telegram_user(
    telegram_id: int, principal: Principal = Depends(require_admin)
):
    """The Telegram user can no longer use the bot until linked again."""
    settings = await telegram_bot.unlink_user(telegram_id)
    await audit.record(
        "telegram.unlink", principal=principal, detail={"telegram_id": telegram_id}
    )
    return await _response(settings)
