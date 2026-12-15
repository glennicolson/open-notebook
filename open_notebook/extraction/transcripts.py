"""Keep the timestamps of audio and video transcripts.

content-core transcribes audio (and the audio track of videos) through
Esperanto, whose response carries timestamped ``segments`` when the
speech-to-text provider returns them, but content-core keeps only the text.
``capture_transcript_segments()`` swaps content-core's per-file transcription
call for one that also records the segments, for the duration of one
extraction, and turns them into ``[{start, end, text, speaker}]`` in seconds
from the start of the whole recording.

``Source.transcript_segments`` has ONE shape, shared by every writer (this
module, re-sync, voice recordings) and every reader:
``{"start": float, "end": float, "text": str, "speaker": str | None}``.
``clean_transcript_segments()`` produces it; the ``Source`` model runs it on
load and save, so older rows without ``speaker`` read the same way.

Long recordings are split by content-core into files named
``<name>_001.ext``, ``<name>_002.ext``...; each part's segments are shifted by
its index times the part length.
"""

import contextvars
import os
import re
from contextlib import contextmanager
from typing import Any, Dict, Iterable, Iterator, List, Optional

from loguru import logger

_PART_RE = re.compile(r"_(\d{3})\.[^.]+$")
_SINK: contextvars.ContextVar[Optional[Dict[str, Any]]] = contextvars.ContextVar(
    "open_notebook_transcript_sink", default=None
)
_installed = False


def _segment_value(segment: Any, name: str) -> Any:
    if isinstance(segment, dict):
        return segment.get(name)
    return getattr(segment, name, None)


def speaker_label(metadata: Optional[Dict[str, Any]]) -> Optional[str]:
    """Speaker label from a provider's per-segment metadata, if it has one."""
    if not metadata:
        return None
    value = metadata.get("speaker")
    if value is None:
        value = metadata.get("speaker_id")
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        # Deepgram numbers speakers from 0.
        return f"Speaker {int(value) + 1}"
    return str(value)


def clean_transcript_segments(
    segments: Optional[Iterable[Any]],
) -> List[Dict[str, Any]]:
    """The canonical ``transcript_segments`` list, ordered by start time.

    Accepts dicts or objects with ``start``/``end``/``text`` (and optionally
    ``speaker``); drops entries without text or a usable start. ``end``
    defaults to ``start``; ``speaker`` is ``None`` when unknown.
    """
    cleaned: List[Dict[str, Any]] = []
    for segment in segments or []:
        text = str(_segment_value(segment, "text") or "").strip()
        start = _segment_value(segment, "start")
        end = _segment_value(segment, "end")
        if not text or start is None:
            continue
        try:
            start_f = float(start)
            end_f = float(end) if end is not None else start_f
        except (TypeError, ValueError):
            continue
        speaker = _segment_value(segment, "speaker")
        cleaned.append(
            {
                "start": round(start_f, 3),
                "end": round(max(end_f, start_f), 3),
                "text": text,
                "speaker": str(speaker) if speaker not in (None, "") else None,
            }
        )
    cleaned.sort(key=lambda item: (item["start"], item["end"]))
    return cleaned


def normalize_segments(
    parts: Dict[str, List[Any]], part_seconds: float
) -> List[Dict[str, Any]]:
    """Merge the segments recorded per audio file into one ordered list."""
    merged: List[Dict[str, Any]] = []
    for file_name, segments in parts.items():
        match = _PART_RE.search(os.path.basename(file_name))
        offset = (int(match.group(1)) - 1) * part_seconds if match else 0.0
        for segment in segments or []:
            start = _segment_value(segment, "start")
            end = _segment_value(segment, "end")
            try:
                start_f = float(start) + offset if start is not None else None
                end_f = float(end) + offset if end is not None else None
            except (TypeError, ValueError):
                continue
            speaker = _segment_value(segment, "speaker") or speaker_label(
                _segment_value(segment, "metadata")
            )
            merged.append(
                {
                    "start": start_f,
                    "end": end_f,
                    "text": _segment_value(segment, "text"),
                    "speaker": speaker,
                }
            )
    return clean_transcript_segments(merged)


def _install() -> bool:
    """Wrap content-core's per-file transcription once. Returns success."""
    global _installed
    if _installed:
        return True
    try:
        from content_core.processors.media import audio
    except Exception as e:  # pragma: no cover - content-core layout changed
        logger.debug(f"Transcript segments unavailable: {e}")
        return False
    original = getattr(audio, "_transcribe_segment", None)
    retry_factory = getattr(audio, "retry_audio_transcription", None)
    if original is None or retry_factory is None:  # pragma: no cover
        return False

    async def _transcribe_and_keep_segments(audio_file, model):
        response = await model.atranscribe(audio_file)
        sink = _SINK.get()
        if sink is not None:
            segments = getattr(response, "segments", None)
            if segments:
                sink["parts"][str(audio_file)] = list(segments)
        return response.text

    audio._transcribe_segment = retry_factory()(_transcribe_and_keep_segments)
    _installed = True
    return True


@contextmanager
def capture_transcript_segments(
    part_minutes: float = 0.0,
) -> Iterator[Dict[str, Any]]:
    """Record transcript segments made inside the block.

    Yields a dict whose ``"segments"`` key holds the merged list after the
    block ends (empty when the provider returned none).
    """
    state: Dict[str, Any] = {"parts": {}, "segments": []}
    if not _install():
        yield state
        return
    token = _SINK.set(state)
    try:
        yield state
    finally:
        _SINK.reset(token)
        if state["parts"]:
            state["segments"] = normalize_segments(
                state["parts"], float(part_minutes or 0) * 60
            )
