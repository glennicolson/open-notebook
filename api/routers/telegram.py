"""Settings of the optional Telegram bot (ADR-041). The token is never returned."""

from typing import List, Literal, Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from api import telegram_bot
from api.permissions import require_admin

# The Telegram bot is the instance's: admins only.
router = APIRouter(dependencies=[Depends(require_admin)])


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


def _response(settings: telegram_bot.TelegramSettings) -> TelegramSettingsResponse:
    return TelegramSettingsResponse(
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
    return _response(await telegram_bot.load_settings())


@router.put("/telegram/settings", response_model=TelegramSettingsResponse)
async def update_telegram_settings(body: TelegramSettingsUpdate):
    fields = body.model_dump(exclude_unset=True)
    notebook = fields.get("default_notebook_id")
    return _response(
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
    return _response(await telegram_bot.set_token(body.token))


@router.delete("/telegram/token", response_model=TelegramSettingsResponse)
async def clear_telegram_token():
    """Forget the token and turn the bot off."""
    return _response(await telegram_bot.clear_token())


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
