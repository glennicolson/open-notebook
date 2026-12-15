"""Keep the timestamps of audio and video transcripts.

content-core transcribes audio (and the audio track of videos) through
Esperanto, whose response carries timestamped ``segments`` when the
speech-to-text provider returns them, but content-core keeps only the text.
``capture_transcript_segments()`` swaps content-core's per-file transcription
call for one that also records the segments, for the duration of one
extraction, and turns them into ``[{start, end, text}]`` in seconds from the
start of the whole recording.

Long recordings are split by content-core into files named
``<name>_001.ext``, ``<name>_002.ext``...; each part's segments are shifted by
its index times the part length.
"""

import contextvars
import os
import re
from contextlib import contextmanager
from typing import Any, Dict, Iterator, List, Optional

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


def normalize_segments(
    parts: Dict[str, List[Any]], part_seconds: float
) -> List[Dict[str, Any]]:
    """Merge the segments recorded per audio file into one ordered list."""
    merged: List[Dict[str, Any]] = []
    for file_name, segments in parts.items():
        match = _PART_RE.search(os.path.basename(file_name))
        offset = (int(match.group(1)) - 1) * part_seconds if match else 0.0
        for segment in segments or []:
            text = str(_segment_value(segment, "text") or "").strip()
            start = _segment_value(segment, "start")
            end = _segment_value(segment, "end")
            if not text or start is None:
                continue
            try:
                start_f = float(start) + offset
                end_f = float(end) + offset if end is not None else start_f
            except (TypeError, ValueError):
                continue
            merged.append(
                {"start": round(start_f, 3), "end": round(end_f, 3), "text": text}
            )
    merged.sort(key=lambda item: (item["start"], item["end"]))
    return merged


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
