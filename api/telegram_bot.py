"""Optional Telegram bot (ADR-041). Off by default.

Run it with ``uv run python -m api.telegram_bot`` (or
``make telegram-bot``): a long-polling loop that asks Telegram for new
messages, so the instance needs no public address and no webhook.

Who may use it: only the Telegram user ids on the allow-list. Anyone else is
told their id (so the owner can add it) and nothing more; the library is
private. While accounts exist, each allowed id must also be linked to an
Open Notebook account (``telegram_user_link``, ADR-045): every message is
handled as that account, with its notebooks, roles and searches, and an
allowed id without a link (or whose account is disabled) is refused. With no
login configured the bot acts as the instance, as before. Allowed users can:

- ask a question (plain text or ``/ask``): answered from the library, or the
  chosen notebook, with numbered citations naming the sources;
- send a link, a file, an audio file or a voice note: added to the chosen
  notebook (``/use`` picks one, else the default notebook) as a new source;
- ``/notebooks`` lists notebooks, ``/use <number or name>`` picks one.

The bot token is stored encrypted with the credential encryption key and is
never returned by the API. While local-only mode is on the bot does not poll:
everything it sends goes through Telegram's servers.
"""

import asyncio
import os
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Protocol

import httpx
from loguru import logger

from api.middleware import get_max_upload_size_bytes
from api.permissions import (
    NB_EDITOR,
    NB_VIEWER,
    accessible_notebook_ids,
    caller,
    require_notebook_role,
    set_owner,
)
from api.principal import KIND_OPEN, Principal, use_principal
from api.routers.sources.files import generate_unique_filename
from api.run_as import JobRefusedError, job_principal, principal_for_user
from open_notebook.clients.answering import answer_question, numbered_answer
from open_notebook.clients.capture import capture
from open_notebook.database.repository import ensure_record_id, repo_query
from open_notebook.exceptions import (
    ConfigurationError,
    ExternalServiceError,
    InvalidInputError,
    NotFoundError,
    OpenNotebookError,
    PermissionDeniedError,
)
from open_notebook.utils.encryption import (
    decrypt_value,
    encrypt_value,
    require_private_encryption_key,
)

SETTINGS_ID = "telegram_settings:bot"
API_BASE = "https://api.telegram.org"
TOKEN_RE = re.compile(r"^\d{5,15}:[A-Za-z0-9_-]{30,64}$")
URL_RE = re.compile(r"^https?://\S+$")
MESSAGE_LIMIT = 4000  # Telegram allows 4096 characters per message
MAX_FILE_BYTES = 20 * 1024 * 1024  # the Bot API serves files up to 20 MB
POLL_TIMEOUT = 25
IDLE_SLEEP = 30
MAX_ALLOWED_USERS = 50
ANSWER_SCOPES = ("library", "notebook")

HELP_TEXT = (
    "Ask me anything about your Open Notebook library, or send a link, a file "
    "or a voice note to add it as a source.\n\n"
    "/ask <question> - answer from the library (or the chosen notebook)\n"
    "/notebooks - list notebooks\n"
    "/use <number or name> - choose the notebook for new sources and answers\n"
    "/add <link or text> - add a source to the chosen notebook\n"
    "/help - this message"
)


# --- settings ---------------------------------------------------------------


@dataclass
class TelegramSettings:
    enabled: bool = False
    token_encrypted: Optional[str] = None
    token_hint: Optional[str] = None
    bot_username: Optional[str] = None
    allowed_user_ids: List[int] = field(default_factory=list)
    default_notebook: Optional[str] = None
    answer_scope: str = "library"
    last_update_id: int = 0
    last_poll: Optional[datetime] = None
    last_error: Optional[str] = None
    # Telegram user id -> the user record id it acts as (ADR-045).
    user_links: Dict[int, str] = field(default_factory=dict)

    @property
    def has_token(self) -> bool:
        return bool(self.token_encrypted)

    def token(self) -> str:
        if not self.token_encrypted:
            raise ConfigurationError("Set the Telegram bot token first")
        return decrypt_value(self.token_encrypted)


async def load_user_links() -> Dict[int, str]:
    """Which account each Telegram user id acts as."""
    rows = await repo_query("SELECT telegram_id, user FROM telegram_user_link")
    return {
        int(r["telegram_id"]): str(r["user"])
        for r in rows or []
        if isinstance(r, dict) and r.get("user")
    }


async def load_settings() -> TelegramSettings:
    rows = await repo_query("SELECT * FROM $id", {"id": ensure_record_id(SETTINGS_ID)})
    links = await load_user_links()
    if not rows:
        return TelegramSettings(user_links=links)
    row = rows[0]
    return TelegramSettings(
        user_links=links,
        enabled=bool(row.get("enabled")),
        token_encrypted=row.get("token_encrypted"),
        token_hint=row.get("token_hint"),
        bot_username=row.get("bot_username"),
        allowed_user_ids=[int(i) for i in row.get("allowed_user_ids") or []],
        default_notebook=str(row["default_notebook"])
        if row.get("default_notebook")
        else None,
        answer_scope=str(row.get("answer_scope") or "library"),
        last_update_id=int(row.get("last_update_id") or 0),
        last_poll=row.get("last_poll"),
        last_error=row.get("last_error"),
    )


async def _merge(data: Dict[str, Any]) -> None:
    await repo_query(
        "UPSERT $id MERGE $data",
        {
            "id": ensure_record_id(SETTINGS_ID),
            "data": {**data, "updated": datetime.now(timezone.utc)},
        },
    )


async def update_settings(
    *,
    enabled: Optional[bool] = None,
    allowed_user_ids: Optional[List[int]] = None,
    default_notebook: Optional[str] = None,
    clear_default_notebook: bool = False,
    answer_scope: Optional[str] = None,
) -> TelegramSettings:
    data: Dict[str, Any] = {}
    if allowed_user_ids is not None:
        ids = list(dict.fromkeys(int(i) for i in allowed_user_ids))
        if len(ids) > MAX_ALLOWED_USERS or any(i <= 0 for i in ids):
            raise InvalidInputError(
                f"List up to {MAX_ALLOWED_USERS} positive Telegram user ids"
            )
        data["allowed_user_ids"] = ids
        # A link stops with the id's place on the allow-list.
        await repo_query(
            "DELETE telegram_user_link WHERE telegram_id NOTINSIDE $ids", {"ids": ids}
        )
    if answer_scope is not None:
        if answer_scope not in ANSWER_SCOPES:
            raise InvalidInputError('answer_scope must be "library" or "notebook"')
        data["answer_scope"] = answer_scope
    if clear_default_notebook:
        data["default_notebook"] = None
    elif default_notebook:
        from open_notebook.clients.capture import require_notebook

        notebook = await require_notebook(default_notebook)
        data["default_notebook"] = ensure_record_id(str(notebook.id))
    if enabled is not None:
        current = await load_settings()
        if enabled and not current.has_token:
            raise InvalidInputError("Set the bot token before turning the bot on")
        data["enabled"] = enabled
    if data:
        await _merge(data)
    return await load_settings()


async def set_token(token: str) -> TelegramSettings:
    token = (token or "").strip()
    if not TOKEN_RE.fullmatch(token):
        raise InvalidInputError(
            "That does not look like a bot token from @BotFather (123456:ABC...)"
        )
    require_private_encryption_key()
    await _merge(
        {
            "token_encrypted": encrypt_value(token),
            "token_hint": token[-4:],
            "bot_username": None,
            "last_update_id": 0,
            "last_error": None,
        }
    )
    return await load_settings()


async def record_username(username: Optional[str]) -> None:
    await _merge({"bot_username": username, "last_error": None})


async def clear_token() -> TelegramSettings:
    await _merge(
        {
            "token_encrypted": None,
            "token_hint": None,
            "bot_username": None,
            "enabled": False,
        }
    )
    return await load_settings()


async def link_user(
    telegram_id: int, user_id: str, created_by: Optional[str] = None
) -> TelegramSettings:
    """Let an allow-listed Telegram user act as an Open Notebook account."""
    from api import users

    settings = await load_settings()
    if int(telegram_id) not in settings.allowed_user_ids:
        raise InvalidInputError("Add this Telegram user id to the allow-list first")
    user = await users.get_user(str(user_id))
    if user is None:
        raise NotFoundError("User not found")
    if user.disabled:
        raise InvalidInputError("That account is disabled")
    await repo_query(
        "DELETE telegram_user_link WHERE telegram_id = $tid; "
        "CREATE telegram_user_link SET telegram_id = $tid, user = $user, "
        "created_by = $created_by",
        {
            "tid": int(telegram_id),
            "user": ensure_record_id(user.id),
            "created_by": created_by,
        },
    )
    return await load_settings()


async def unlink_user(telegram_id: int) -> TelegramSettings:
    await repo_query(
        "DELETE telegram_user_link WHERE telegram_id = $tid", {"tid": int(telegram_id)}
    )
    return await load_settings()


# --- Telegram Bot API -------------------------------------------------------


class BotAPI(Protocol):
    async def get_me(self) -> Dict[str, Any]: ...

    async def get_updates(self, offset: int, timeout: int) -> List[Dict[str, Any]]: ...

    async def send_message(self, chat_id: int, text: str) -> None: ...

    async def send_chat_action(self, chat_id: int, action: str) -> None: ...

    async def download_file(self, file_id: str, max_bytes: int) -> bytes: ...


class TelegramAPIError(ExternalServiceError):
    pass


class TelegramAPI:
    """The few Bot API methods the bot uses, over httpx."""

    def __init__(self, token: str, client: Optional[httpx.AsyncClient] = None) -> None:
        self._token = token
        self._client = client or httpx.AsyncClient(
            timeout=httpx.Timeout(POLL_TIMEOUT + 10, connect=10)
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    async def _call(self, method: str, payload: Optional[Dict[str, Any]] = None) -> Any:
        try:
            response = await self._client.post(
                f"{API_BASE}/bot{self._token}/{method}", json=payload or {}
            )
            data = response.json()
        except (httpx.HTTPError, ValueError) as e:
            # Never include the URL: it carries the token.
            raise TelegramAPIError(
                f"Telegram {method} failed: {type(e).__name__}"
            ) from None
        if not data.get("ok"):
            raise TelegramAPIError(
                f"Telegram {method} failed: {str(data.get('description') or '')[:200]}"
            )
        return data.get("result")

    async def get_me(self) -> Dict[str, Any]:
        return await self._call("getMe")

    async def get_updates(self, offset: int, timeout: int) -> List[Dict[str, Any]]:
        return await self._call(
            "getUpdates",
            {"offset": offset, "timeout": timeout, "allowed_updates": ["message"]},
        )

    async def send_message(self, chat_id: int, text: str) -> None:
        await self._call(
            "sendMessage",
            {"chat_id": chat_id, "text": text, "disable_web_page_preview": True},
        )

    async def send_chat_action(self, chat_id: int, action: str) -> None:
        await self._call("sendChatAction", {"chat_id": chat_id, "action": action})

    async def download_file(self, file_id: str, max_bytes: int) -> bytes:
        info = await self._call("getFile", {"file_id": file_id})
        size = int(info.get("file_size") or 0)
        if size > max_bytes:
            raise InvalidInputError("The file is too large")
        path = str(info.get("file_path") or "")
        if not path or ".." in path:
            raise TelegramAPIError("Telegram returned no file path")
        try:
            async with self._client.stream(
                "GET", f"{API_BASE}/file/bot{self._token}/{path}"
            ) as response:
                response.raise_for_status()
                chunks: List[bytes] = []
                total = 0
                async for chunk in response.aiter_bytes():
                    total += len(chunk)
                    if total > max_bytes:
                        raise InvalidInputError("The file is too large")
                    chunks.append(chunk)
        except httpx.HTTPError as e:
            raise TelegramAPIError(
                f"Telegram file download failed: {type(e).__name__}"
            ) from None
        return b"".join(chunks)


# --- message handling -------------------------------------------------------


def split_message(text: str, limit: int = MESSAGE_LIMIT) -> List[str]:
    """Cut a long reply into Telegram-sized pieces, at line breaks when possible."""
    text = text.strip() or "…"
    parts: List[str] = []
    while len(text) > limit:
        cut = text.rfind("\n", 0, limit)
        if cut < limit // 2:
            cut = text.rfind(" ", 0, limit)
        if cut < limit // 2:
            cut = limit
        parts.append(text[:cut].rstrip())
        text = text[cut:].lstrip()
    parts.append(text)
    return parts


def format_answer(answer: str, citations: List[Dict[str, Any]]) -> str:
    """Plain-text reply: markers become [1], [2]; a numbered source list follows."""
    body = numbered_answer(answer, [str(c["ref"]) for c in citations])
    if not citations:
        return body
    lines = [f"{i + 1}. {c['title']}" for i, c in enumerate(citations)]
    return body + "\n\nSources:\n" + "\n".join(lines)


def _safe_filename(name: str, fallback: str) -> str:
    base = os.path.basename(name or "").strip()
    base = re.sub(r"[^\w.\- ]+", "_", base)[:120].strip(" .")
    return base or fallback


@dataclass
class BotState:
    """Per-process choices: which notebook each user is working in."""

    chosen: Dict[int, str] = field(default_factory=dict)
    listed: Dict[int, List[Dict[str, str]]] = field(default_factory=dict)


class TelegramBot:
    def __init__(
        self, api: BotAPI, settings: TelegramSettings, state: Optional[BotState] = None
    ):
        self.api = api
        self.settings = settings
        self.state = state or BotState()

    async def reply(self, chat_id: int, text: str) -> None:
        for part in split_message(text):
            await self.api.send_message(chat_id, part)

    def notebook_for(self, user_id: int) -> Optional[str]:
        return self.state.chosen.get(user_id) or self.settings.default_notebook

    async def handle_update(self, update: Dict[str, Any]) -> None:
        message = update.get("message") or {}
        chat_id = (message.get("chat") or {}).get("id")
        user_id = (message.get("from") or {}).get("id")
        if not chat_id or not user_id:
            return
        if int(user_id) not in self.settings.allowed_user_ids:
            await self.reply(
                chat_id,
                "This bot is private. Your Telegram user id is "
                f"{int(user_id)}; the owner can add it in Open Notebook under "
                "Settings > Clients > Telegram.",
            )
            return
        principal = await self.principal_for(int(chat_id), int(user_id))
        if principal is None:
            return
        try:
            # Everything below is checked as that account (ADR-045).
            with use_principal(principal):
                await self._dispatch(int(chat_id), int(user_id), message)
        except OpenNotebookError as e:
            await self.reply(chat_id, f"Sorry: {e}")
        except Exception as e:  # never let one message stop the bot
            logger.exception(f"Telegram bot: message failed: {e}")
            await self.reply(chat_id, "Sorry, something went wrong with that message.")

    async def principal_for(self, chat_id: int, user_id: int) -> Optional[Principal]:
        """
        The account this Telegram user acts as, or None (after telling them
        why) when there is none they may use. Without a login configured the
        bot acts as the instance (``job_principal`` answers the open caller).
        """
        linked = self.settings.user_links.get(user_id)
        try:
            principal = await job_principal(None)
            if principal.kind == KIND_OPEN:
                return principal
            if not linked:
                await self.reply(
                    chat_id,
                    "Your Telegram account is not linked to an Open Notebook "
                    f"account yet. Your Telegram user id is {user_id}; an admin "
                    "can link it under Settings > Clients > Telegram.",
                )
                return None
            return await principal_for_user(linked)
        except JobRefusedError:
            await self.reply(
                chat_id,
                "The Open Notebook account linked to your Telegram account is "
                "disabled or was removed. Ask an admin to link it again.",
            )
            return None

    async def _dispatch(
        self, chat_id: int, user_id: int, message: Dict[str, Any]
    ) -> None:
        text = str(message.get("text") or message.get("caption") or "").strip()
        attachment = (
            message.get("voice") or message.get("audio") or message.get("document")
        )
        if attachment:
            await self._add_file(chat_id, user_id, message, attachment, text)
            return
        if not text:
            await self.reply(chat_id, HELP_TEXT)
            return
        command, _, rest = text.partition(" ")
        command = command.split("@", 1)[0].lower()
        rest = rest.strip()
        if command in ("/start", "/help"):
            await self.reply(chat_id, HELP_TEXT)
        elif command == "/notebooks":
            await self._list_notebooks(chat_id, user_id)
        elif command == "/use":
            await self._use(chat_id, user_id, rest)
        elif command == "/add":
            await self._add(chat_id, user_id, rest)
        elif command == "/ask":
            await self._ask(chat_id, user_id, rest)
        elif command.startswith("/"):
            await self.reply(chat_id, HELP_TEXT)
        elif URL_RE.fullmatch(text):
            await self._add(chat_id, user_id, text)
        else:
            await self._ask(chat_id, user_id, text)

    async def _notebooks(self) -> List[Dict[str, str]]:
        """The notebooks the account behind this message can read."""
        allowed = await accessible_notebook_ids(caller(None))
        if allowed is None:
            rows = await repo_query(
                "SELECT id, name, updated FROM notebook WHERE archived != true "
                "ORDER BY updated DESC LIMIT 30"
            )
        elif not allowed:
            rows = []
        else:
            rows = await repo_query(
                "SELECT id, name, updated FROM notebook WHERE archived != true "
                "AND id IN $ids ORDER BY updated DESC LIMIT 30",
                {"ids": [ensure_record_id(n) for n in allowed]},
            )
        return [{"id": str(r["id"]), "name": str(r.get("name") or "")} for r in rows]

    async def _list_notebooks(self, chat_id: int, user_id: int) -> None:
        notebooks = await self._notebooks()
        self.state.listed[user_id] = notebooks
        if not notebooks:
            await self.reply(chat_id, "There are no notebooks yet.")
            return
        current = self.notebook_for(user_id)
        lines = [
            f"{i + 1}. {nb['name']}" + (" (chosen)" if nb["id"] == current else "")
            for i, nb in enumerate(notebooks)
        ]
        await self.reply(chat_id, "\n".join(lines) + "\n\nPick one with /use <number>.")

    async def _use(self, chat_id: int, user_id: int, choice: str) -> None:
        notebooks = self.state.listed.get(user_id) or await self._notebooks()
        picked: Optional[Dict[str, str]] = None
        if choice.isdigit() and 1 <= int(choice) <= len(notebooks):
            picked = notebooks[int(choice) - 1]
        else:
            matches = [nb for nb in notebooks if choice.lower() in nb["name"].lower()]
            picked = matches[0] if choice and len(matches) == 1 else None
        if picked is None:
            await self.reply(
                chat_id, "Which notebook? Send /notebooks, then /use <number>."
            )
            return
        self.state.chosen[user_id] = picked["id"]
        await self.reply(chat_id, f"Using “{picked['name']}”.")

    async def _require_notebook(self, user_id: int, needed: str = NB_VIEWER) -> str:
        notebook = self.notebook_for(user_id)
        if not notebook:
            raise InvalidInputError(
                "Choose a notebook first: /notebooks, then /use <number>."
            )
        try:
            await require_notebook_role(caller(None), notebook, needed)
        except NotFoundError:
            raise InvalidInputError(
                "Your account cannot open that notebook. Choose another one: "
                "/notebooks, then /use <number>."
            ) from None
        except PermissionDeniedError:
            raise InvalidInputError(
                "Your account can only read that notebook, so nothing can be "
                "added to it. Choose another one with /use."
            ) from None
        return notebook

    async def _add(self, chat_id: int, user_id: int, content: str) -> None:
        if not content:
            await self.reply(chat_id, "Send /add followed by a link or some text.")
            return
        notebook = await self._require_notebook(user_id, NB_EDITOR)
        if URL_RE.fullmatch(content):
            source_id = await capture(notebook, url=content)
        else:
            source_id = await capture(notebook, text=content, title=content[:60])
        await set_owner(str(source_id), caller(None))
        await self.reply(chat_id, "Added. It will be ready in the notebook shortly.")

    async def _add_file(
        self,
        chat_id: int,
        user_id: int,
        message: Dict[str, Any],
        attachment: Dict[str, Any],
        caption: str,
    ) -> None:
        notebook = await self._require_notebook(user_id, NB_EDITOR)
        from open_notebook.config import UPLOADS_FOLDER
        from open_notebook.ingest import ingest_source

        if message.get("voice"):
            name = f"voice-note-{message.get('message_id', 'telegram')}.ogg"
        else:
            name = _safe_filename(
                str(attachment.get("file_name") or ""),
                f"telegram-{message.get('message_id', 'file')}",
            )
        limit = min(MAX_FILE_BYTES, _max_upload_bytes())
        if int(attachment.get("file_size") or 0) > limit:
            await self.reply(chat_id, "That file is too large to add.")
            return
        await self.api.send_chat_action(chat_id, "typing")
        data = await self.api.download_file(str(attachment["file_id"]), limit)
        path = await asyncio.to_thread(_write_upload, UPLOADS_FOLDER, name, data)
        try:
            source_id = await ingest_source(
                notebook, file_path=path, title=caption[:200] or None
            )
        except Exception:
            Path(path).unlink(missing_ok=True)
            raise
        await set_owner(str(source_id), caller(None))
        await self.reply(chat_id, "Added. It will be ready in the notebook shortly.")

    async def _ask(self, chat_id: int, user_id: int, question: str) -> None:
        if not question:
            await self.reply(chat_id, "Send /ask followed by your question.")
            return
        await self.api.send_chat_action(chat_id, "typing")
        scope: List[str] = []
        if self.settings.answer_scope == "notebook":
            scope = [await self._require_notebook(user_id)]
        result = await answer_question(question, scope, feature="telegram")
        await self.reply(
            chat_id,
            format_answer(result.answer, [c.as_dict() for c in result.citations]),
        )


def _max_upload_bytes() -> int:
    return get_max_upload_size_bytes()


def _write_upload(folder: str, name: str, data: bytes) -> str:
    path = generate_unique_filename(name, folder)
    with open(path, "wb") as handle:
        handle.write(data)
    return path


# --- polling loop -----------------------------------------------------------


async def poll_once(bot: TelegramBot, settings: TelegramSettings) -> int:
    """Fetch and handle one batch of updates; returns how many were handled."""
    updates = await bot.api.get_updates(settings.last_update_id + 1, POLL_TIMEOUT)
    handled = 0
    for update in updates or []:
        update_id = int(update.get("update_id") or 0)
        # Advance first: a message that crashes the handler is not retried forever.
        if update_id > settings.last_update_id:
            settings.last_update_id = update_id
            await _merge({"last_update_id": update_id})
        await bot.handle_update(update)
        handled += 1
    await _merge({"last_poll": datetime.now(timezone.utc), "last_error": None})
    return handled


async def run_polling(stop: Optional[asyncio.Event] = None) -> None:
    """Poll Telegram until stopped. Re-reads the settings between batches."""
    from open_notebook.observability.local_only import refresh_local_only

    stop = stop or asyncio.Event()
    state = BotState()
    api: Optional[TelegramAPI] = None
    api_token: Optional[str] = None
    logger.info("Telegram bot worker started")
    while not stop.is_set():
        try:
            settings = await load_settings()
            if not settings.enabled or not settings.has_token:
                await _sleep(stop, IDLE_SLEEP)
                continue
            if await refresh_local_only():
                logger.warning("Local-only mode is on: the Telegram bot is paused")
                await _sleep(stop, IDLE_SLEEP)
                continue
            token = settings.token()
            if api is None or token != api_token:
                if api is not None:
                    await api.aclose()
                api, api_token = TelegramAPI(token), token
            await poll_once(TelegramBot(api, settings, state), settings)
        except asyncio.CancelledError:
            break
        except Exception as e:
            logger.warning(f"Telegram bot: {e}")
            try:
                await _merge({"last_error": str(e)[:300]})
            except Exception:
                pass
            await _sleep(stop, 10)
    if api is not None:
        await api.aclose()


async def _sleep(stop: asyncio.Event, seconds: float) -> None:
    try:
        await asyncio.wait_for(stop.wait(), timeout=seconds)
    except asyncio.TimeoutError:
        pass


def main() -> None:  # pragma: no cover - process entry point
    from dotenv import load_dotenv

    load_dotenv()
    from open_notebook.database.repository import apply_database_defaults

    apply_database_defaults()
    try:
        asyncio.run(run_polling())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":  # pragma: no cover
    main()
