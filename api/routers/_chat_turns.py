"""Chat answers that finish in the background (ADR-031).

A streamed turn used to belong to its HTTP response: leaving the page closed
the connection, which stopped the model and kept the partial answer. With
background completion the turn runs in its own task and the response only
*watches* it:

- `start_turn()` runs the turn's frame generator in a task and keeps every
  frame it produces, so a client that comes back can replay the answer so far
  and follow the rest (`subscribe()`, `GET /chat/sessions/{id}/stream`).
- Leaving the page no longer stops the model. Stop is explicit:
  `POST /chat/sessions/{id}/stop` sets the turn's stop flag, which the turn
  reads where it used to read "client disconnected", so a stopped turn is
  settled exactly as before (partial answer kept).

Turns live in this process's memory: an API restart ends them, and the
question (checkpointed before generation) stays without an answer. Run the
API as a single process (the default) for resume to find the turn.
"""

import asyncio
import time
from dataclasses import dataclass, field
from typing import AsyncIterator, Awaitable, Callable, Dict, List, Optional

from loguru import logger

from api.routers import _sse

# A finished turn stays readable this long, for a client resuming just as the
# answer completes.
FINISHED_TURN_GRACE_SECONDS = 60.0
# Upper bound on kept frames (a token is a frame); older ones collapse.
MAX_FRAMES = 20000

FrameFactory = Callable[[Callable[[], Awaitable[bool]]], AsyncIterator[str]]


@dataclass
class ActiveTurn:
    session_id: str
    question: str
    frames: List[str] = field(default_factory=list)
    done: bool = False
    started: float = field(default_factory=time.monotonic)
    stop_requested: asyncio.Event = field(default_factory=asyncio.Event)
    changed: asyncio.Condition = field(default_factory=asyncio.Condition)
    task: Optional["asyncio.Task[None]"] = None

    async def append(self, frame: str) -> None:
        async with self.changed:
            if len(self.frames) < MAX_FRAMES:
                self.frames.append(frame)
            self.changed.notify_all()

    async def finish(self) -> None:
        async with self.changed:
            self.done = True
            self.changed.notify_all()


_turns: Dict[str, ActiveTurn] = {}


def get_turn(session_id: str) -> Optional[ActiveTurn]:
    turn = _turns.get(session_id)
    if turn is None:
        return None
    return turn


def is_generating(session_id: str) -> bool:
    turn = _turns.get(session_id)
    return bool(turn and not turn.done)


async def _forget_later(turn: ActiveTurn) -> None:
    await asyncio.sleep(FINISHED_TURN_GRACE_SECONDS)
    if _turns.get(turn.session_id) is turn:
        _turns.pop(turn.session_id, None)


def start_turn(session_id: str, question: str, frames: FrameFactory) -> ActiveTurn:
    """Run a turn's frame generator in the background and keep its frames.

    `frames(is_stopped)` builds the generator; `is_stopped` is what it polls
    instead of the HTTP disconnect.
    """
    turn = ActiveTurn(session_id=session_id, question=question)

    async def is_stopped() -> bool:
        return turn.stop_requested.is_set()

    async def pump() -> None:
        try:
            async for frame in frames(is_stopped):
                if frame.startswith(":"):
                    continue  # keepalives are the subscriber's business
                await turn.append(frame)
        except asyncio.CancelledError:
            raise
        except Exception as e:  # pragma: no cover - the generator reports its own
            logger.error(f"Background chat turn of {session_id} failed: {e}")
            await turn.append(_sse.format_error_event(e))
        finally:
            await turn.finish()
            asyncio.ensure_future(_forget_later(turn))

    previous = _turns.get(session_id)
    if previous is not None and not previous.done:
        # A turn queued behind a running one: the session lock orders them;
        # the newer turn is the one a returning client follows.
        logger.debug(f"Session {session_id} has a turn in progress; queueing")
    _turns[session_id] = turn
    turn.task = asyncio.create_task(pump())
    return turn


async def subscribe(
    turn: ActiveTurn,
    *,
    from_frame: int = 0,
    is_disconnected: Optional[Callable[[], Awaitable[bool]]] = None,
) -> AsyncIterator[str]:
    """Replay a turn's frames from `from_frame`, then follow it to its end."""
    position = max(0, from_frame)
    ping = _sse.KEEPALIVE_INTERVAL_SECONDS
    while True:
        async with turn.changed:
            if position >= len(turn.frames) and not turn.done:
                try:
                    await asyncio.wait_for(turn.changed.wait(), timeout=ping)
                except asyncio.TimeoutError:
                    pass
            pending = turn.frames[position:]
            done = turn.done
        if pending:
            position += len(pending)
            for frame in pending:
                yield frame
        elif done:
            return
        else:
            if is_disconnected is not None and await is_disconnected():
                return
            yield _sse.sse_keepalive()


def request_stop(session_id: str) -> bool:
    """Ask a running turn to stop; False when nothing is running."""
    turn = _turns.get(session_id)
    if turn is None or turn.done:
        return False
    turn.stop_requested.set()
    return True


def partial_answer(turn: ActiveTurn) -> str:
    """The answer text streamed so far (tokens after the last reset)."""
    import json

    text = ""
    for frame in turn.frames:
        if not frame.startswith("data: "):
            continue
        try:
            payload = json.loads(frame[6:])
        except ValueError:
            continue
        if payload.get("type") == "token":
            text += str(payload.get("content") or "")
        elif payload.get("type") == "complete":
            text = str(payload.get("content") or "")
    return text
