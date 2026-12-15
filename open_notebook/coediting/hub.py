"""One live editing session per note (ADR-043).

A ``NoteHub`` holds the note's Yjs document as a pycrdt ``Doc`` with one
``Text`` named ``content``. Browsers join through a server-sent event stream
(``join``) and send their Yjs updates and awareness (cursor) updates with
POSTs (``apply_update`` / ``apply_awareness``). Every update is merged into
the server document, so a newcomer gets the merged state at once, and is
relayed to the other editors. Yjs updates commute: whatever order they
arrive in, every copy ends up with the same text and no edit is lost.

The merged document is saved, debounced, to ``note_collab`` (its Yjs state)
and to the note's ``content`` (its text) with a plain UPDATE, so typing does
not queue an embedding job per keystroke. When the last editor leaves, the
note is saved once through ``Note.save()``, which embeds it again.

If the note's text was changed outside the live editor (the API, an agent,
a restore) the next session starts from that text: the document's text is
replaced inside one transaction, which is itself an ordinary Yjs change.
"""

import asyncio
import base64
import binascii
import secrets
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from loguru import logger
from pycrdt import Doc, Text

from open_notebook.coediting.awareness import (
    AwarenessEntry,
    decode_update,
    encode_update,
    stamp_user,
)
from open_notebook.database.repository import ensure_record_id, repo_query
from open_notebook.exceptions import InvalidInputError, NotFoundError

TEXT_NAME = "content"
# One POST carries what a person typed since the last one: small.
MAX_UPDATE_BYTES = 256 * 1024
# The whole document, history included; far above any note anyone writes.
MAX_DOC_BYTES = 8 * 1024 * 1024
MAX_EDITORS_PER_NOTE = 32
# Save at most this long after a change (debounce), and at least this often
# while people keep typing.
SAVE_DELAY_SECONDS = 2.0
SAVE_AT_LEAST_EVERY_SECONDS = 10.0
# Keep the hub for a moment after the last editor leaves (a page reload).
CLOSE_GRACE_SECONDS = 5.0
QUEUE_SIZE = 1000


def b64encode(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def b64decode(value: str, limit: int) -> bytes:
    if len(value) > (limit * 4) // 3 + 8:
        raise InvalidInputError("The update is too large")
    try:
        data = base64.b64decode(value, validate=True)
    except (binascii.Error, ValueError) as e:
        raise InvalidInputError("The update is not valid base64") from e
    if not data:
        raise InvalidInputError("The update is empty")
    return data


@dataclass
class Editor:
    """One browser tab in the session."""

    connection_id: str
    user_id: Optional[str]
    name: str
    queue: "asyncio.Queue[Dict[str, Any]]" = field(
        default_factory=lambda: asyncio.Queue(maxsize=QUEUE_SIZE)
    )
    # Yjs client ids this tab has announced in its awareness.
    client_ids: set = field(default_factory=set)
    dropped: bool = False


class NoteHub:
    def __init__(self, note_id: str) -> None:
        self.note_id = note_id
        self.doc: Doc = Doc()
        self.text = self.doc.get(TEXT_NAME, type=Text)
        self.editors: Dict[str, Editor] = {}
        # client id -> (clock, stamped state, connection id)
        self.awareness: Dict[int, AwarenessEntry] = {}
        self.awareness_owner: Dict[int, str] = {}
        self.saved_text: Optional[str] = None
        self.embedded_text: Optional[str] = None
        self.last_editor: Optional[str] = None
        self._save_task: Optional["asyncio.Task[None]"] = None
        self._close_task: Optional["asyncio.Task[None]"] = None
        self._first_unsaved: Optional[float] = None
        self.closed = False

    # --- loading and saving --------------------------------------------------

    async def load(self) -> None:
        rows = await repo_query(
            "SELECT content FROM $id", {"id": ensure_record_id(self.note_id)}
        )
        if not rows:
            raise NotFoundError("Note not found")
        content = str(rows[0].get("content") or "")
        state_rows = await repo_query(
            "SELECT state FROM note_collab WHERE note = $note LIMIT 1",
            {"note": ensure_record_id(self.note_id)},
        )
        if state_rows and state_rows[0].get("state"):
            try:
                self.doc.apply_update(base64.b64decode(state_rows[0]["state"]))
            except Exception as e:  # a damaged row must not block editing
                logger.warning(
                    f"Ignoring saved co-editing state of {self.note_id}: {e}"
                )
                self.doc = Doc()
                self.text = self.doc.get(TEXT_NAME, type=Text)
        if str(self.text) != content:
            self.replace_text(content)
        self.saved_text = content
        self.embedded_text = content

    def replace_text(self, content: str) -> None:
        """Make the document's text ``content``, as one Yjs change."""
        with self.doc.transaction():
            if len(self.text):
                del self.text[0 : len(self.text)]
            if content:
                self.text.insert(0, content)

    def state(self) -> bytes:
        return self.doc.get_update()

    async def save(self, final: bool = False) -> None:
        """Write the merged document and its text. ``final`` also re-embeds."""
        self._first_unsaved = None
        text = str(self.text)
        state = b64encode(self.state())
        note = ensure_record_id(self.note_id)
        try:
            # One row per note, keyed by the note's own id.
            await repo_query(
                "UPSERT type::thing('note_collab', $key) SET note = $note, "
                "state = $state, updated_by = $by, updated = time::now() "
                "RETURN NONE",
                {
                    "key": self.note_id.split(":", 1)[1],
                    "note": note,
                    "state": state,
                    "by": self.last_editor,
                },
            )
            # A note's content may not be blank (Note validates it): an
            # emptied note keeps its last words until someone types again.
            if text.strip() and text != self.saved_text:
                await repo_query(
                    "UPDATE $id SET content = $content, updated = time::now() "
                    "RETURN NONE",
                    {"id": note, "content": text},
                )
                self.saved_text = text
            if final and text.strip() and text != self.embedded_text:
                from open_notebook.domain.notebook import Note

                stored = await Note.get(self.note_id)
                stored.content = text
                await stored.save()  # re-embeds
                self.embedded_text = text
        except NotFoundError:
            logger.info(f"Note {self.note_id} was deleted while being edited")
        except Exception as e:
            logger.error(f"Could not save co-edited note {self.note_id}: {e}")

    def _schedule_save(self) -> None:
        loop = asyncio.get_running_loop()
        now = loop.time()
        if self._first_unsaved is None:
            self._first_unsaved = now
        overdue = now - self._first_unsaved >= SAVE_AT_LEAST_EVERY_SECONDS
        if self._save_task and not self._save_task.done():
            if overdue:
                return  # the pending save runs soon enough
            self._save_task.cancel()
        delay = 0.0 if overdue else SAVE_DELAY_SECONDS
        self._save_task = asyncio.create_task(self._save_later(delay))

    async def _save_later(self, delay: float) -> None:
        try:
            await asyncio.sleep(delay)
        except asyncio.CancelledError:
            return
        await self.save()

    # --- editors -----------------------------------------------------------------

    def join(self, user_id: Optional[str], name: str) -> Editor:
        if len(self.editors) >= MAX_EDITORS_PER_NOTE:
            raise InvalidInputError("Too many people are editing this note")
        if self._close_task and not self._close_task.done():
            self._close_task.cancel()
        editor = Editor(secrets.token_urlsafe(12), user_id, name)
        self.editors[editor.connection_id] = editor
        editor.queue.put_nowait(
            {
                "type": "sync",
                "connection_id": editor.connection_id,
                "update": b64encode(self.state()),
                "awareness": b64encode(encode_update(list(self.awareness.values())))
                if self.awareness
                else None,
            }
        )
        return editor

    def editor(self, connection_id: str, user_id: Optional[str]) -> Editor:
        """The tab behind a POST; it must be the caller's own."""
        editor = self.editors.get(connection_id)
        if editor is None or editor.user_id != user_id:
            raise InvalidInputError("This editing connection has ended. Reload.")
        return editor

    async def leave(self, editor: Editor) -> None:
        if self.editors.pop(editor.connection_id, None) is None:
            return
        gone = [
            AwarenessEntry(cid, self.awareness[cid].clock + 1, None)
            for cid, owner in list(self.awareness_owner.items())
            if owner == editor.connection_id and cid in self.awareness
        ]
        for entry in gone:
            self.awareness.pop(entry.client_id, None)
            self.awareness_owner.pop(entry.client_id, None)
        if gone:
            self._broadcast(
                {"type": "awareness", "update": b64encode(encode_update(gone))},
                skip=None,
            )
        if not self.editors:
            self._close_task = asyncio.create_task(self._close_later())

    async def _close_later(self) -> None:
        try:
            await asyncio.sleep(CLOSE_GRACE_SECONDS)
        except asyncio.CancelledError:
            return
        if self.editors:
            return
        await close_hub(self)

    async def close(self) -> None:
        self.closed = True
        if self._save_task and not self._save_task.done():
            self._save_task.cancel()
        await self.save(final=True)

    # --- updates ---------------------------------------------------------------------

    def _broadcast(self, message: Dict[str, Any], skip: Optional[str]) -> None:
        for editor in list(self.editors.values()):
            if editor.connection_id == skip:
                continue
            try:
                editor.queue.put_nowait(message)
            except asyncio.QueueFull:
                # A tab that stopped reading: drop it; it resyncs on reconnect.
                editor.dropped = True

    def apply_update(self, editor: Editor, update: bytes) -> None:
        if len(update) > MAX_UPDATE_BYTES:
            raise InvalidInputError("The update is too large")
        # Checked before applying: an applied update cannot be taken back.
        if len(self.state()) + len(update) > MAX_DOC_BYTES:
            raise InvalidInputError("This note is too large to edit live")
        try:
            self.doc.apply_update(update)
        except Exception as e:
            raise InvalidInputError("The update could not be read") from e
        self.last_editor = editor.user_id
        self._broadcast(
            {"type": "update", "update": b64encode(update)}, skip=editor.connection_id
        )
        self._schedule_save()

    def apply_awareness(self, editor: Editor, update: bytes) -> None:
        entries = decode_update(update)
        kept: List[AwarenessEntry] = []
        for entry in entries:
            owner = self.awareness_owner.get(entry.client_id)
            if owner is not None and owner != editor.connection_id:
                continue  # another tab's cursor: not this one's to move
            stamped = AwarenessEntry(
                entry.client_id,
                entry.clock,
                stamp_user(entry.state, {"name": editor.name, "id": editor.user_id}),
            )
            if stamped.state is None:
                self.awareness.pop(entry.client_id, None)
                self.awareness_owner.pop(entry.client_id, None)
            else:
                self.awareness[entry.client_id] = stamped
                self.awareness_owner[entry.client_id] = editor.connection_id
                editor.client_ids.add(entry.client_id)
            kept.append(stamped)
        if kept:
            self._broadcast(
                {"type": "awareness", "update": b64encode(encode_update(kept))},
                skip=editor.connection_id,
            )

    def external_change(self, content: str) -> None:
        """The note was saved outside the live editor: everyone gets that text."""
        if str(self.text) == content:
            return
        before = self.doc.get_state()
        self.replace_text(content)
        update = self.doc.get_update(before)
        self.saved_text = content
        self.embedded_text = content
        self._broadcast({"type": "update", "update": b64encode(update)}, skip=None)


_hubs: Dict[str, NoteHub] = {}
_lock = asyncio.Lock()


def note_key(note_id: str) -> str:
    raw = str(note_id).strip()
    return raw if raw.startswith("note:") else f"note:{raw}"


async def get_hub(note_id: str) -> NoteHub:
    key = note_key(note_id)
    async with _lock:
        hub = _hubs.get(key)
        if hub is None or hub.closed:
            hub = NoteHub(key)
            await hub.load()
            _hubs[key] = hub
        return hub


def live_hub(note_id: str) -> Optional[NoteHub]:
    hub = _hubs.get(note_key(note_id))
    return hub if hub is not None and not hub.closed else None


async def close_hub(hub: NoteHub) -> None:
    async with _lock:
        if _hubs.get(hub.note_id) is hub:
            del _hubs[hub.note_id]
    await hub.close()


async def note_saved_elsewhere(note_id: str, content: Optional[str]) -> None:
    """Called after a note is saved through the API: tell its live editors."""
    hub = live_hub(note_id)
    if hub is not None and content is not None:
        hub.external_change(content)


async def close_all() -> None:
    """Save every open session (API shutdown, tests)."""
    for hub in list(_hubs.values()):
        await close_hub(hub)


def active_editors(note_id: str) -> List[Dict[str, Any]]:
    hub = live_hub(note_id)
    if hub is None:
        return []
    seen: Dict[str, Dict[str, Any]] = {}
    for editor in hub.editors.values():
        key = editor.user_id or editor.connection_id
        seen.setdefault(key, {"user_id": editor.user_id, "name": editor.name})
    return list(seen.values())
