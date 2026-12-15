"""Timed transcripts of audio, video and YouTube sources.

When a source is transcribed, the transcript often comes with timed segments:
YouTube captions always carry ``start``/``duration``, and Esperanto's
speech-to-text models return ``segments`` for Whisper-style providers. This
module keeps those segments in the ``transcript_timing`` table (one record per
source) and maps a cited passage back to the second it was spoken, so a
citation can show ``12:34`` and the player can jump there.

Everything here degrades quietly: no segments means nothing is stored, and a
failure to store or read timing never fails source processing or a chat
answer.

How speech-to-text segments are captured: content-core keeps only the text of
each transcription (``_transcribe_segment`` returns ``response.text``).
``install_stt_segment_capture()`` replaces that one function with an
equivalent that also hands the full response to a per-task collector opened by
``capture_stt_segments()``. Outside such a block it behaves exactly like the
original.
"""

from __future__ import annotations

import bisect
import os
import re
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any, Dict, Iterator, List, Optional, Sequence, Tuple

from loguru import logger

from open_notebook.database.repository import ensure_record_id, repo_query

# Upper bounds for what one source may store (a 10-hour recording with short
# Whisper segments stays far below them).
MAX_SEGMENTS = 50_000
MAX_SEGMENT_TEXT = 2_000

# Key under which content_process hands the timing to save_source, inside the
# extraction's metadata dict.
EXTRACTION_TIMING_KEY = "open_notebook_timing"

MEDIA_KINDS = ("audio", "video", "youtube")

Segment = Dict[str, Any]

# ---------------------------------------------------------------------------
# Normalising segments
# ---------------------------------------------------------------------------


def _as_float(value: Any) -> Optional[float]:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number != number or number < 0:  # NaN or negative
        return None
    return number


def normalize_segments(raw: Any) -> List[Segment]:
    """Turn provider segments into ``[{start, end, text}]``, sorted by start.

    Accepts dicts or objects with ``start`` and ``end`` (or ``duration``) and
    ``text``. Segments without usable times or text are dropped.
    """
    if not isinstance(raw, (list, tuple)):
        return []
    segments: List[Segment] = []
    for item in raw:
        if isinstance(item, dict):
            start, end = item.get("start"), item.get("end")
            duration, text = item.get("duration"), item.get("text")
        else:
            start = getattr(item, "start", None)
            end = getattr(item, "end", None)
            duration = getattr(item, "duration", None)
            text = getattr(item, "text", None)
        start_f = _as_float(start)
        if start_f is None or not isinstance(text, str) or not text.strip():
            continue
        end_f = _as_float(end)
        if end_f is None:
            dur = _as_float(duration)
            end_f = start_f + dur if dur is not None else start_f
        segments.append(
            {
                "start": round(start_f, 3),
                "end": round(max(end_f, start_f), 3),
                "text": text.strip()[:MAX_SEGMENT_TEXT],
            }
        )
        if len(segments) >= MAX_SEGMENTS:
            break
    segments.sort(key=lambda s: s["start"])
    return segments


_SRT_TIME = re.compile(
    r"(\d{1,2}):(\d{2}):(\d{2})[,.](\d{1,3})\s*-->\s*(\d{1,2}):(\d{2}):(\d{2})[,.](\d{1,3})"
)


def _srt_seconds(h: str, m: str, s: str, ms: str) -> float:
    return int(h) * 3600 + int(m) * 60 + int(s) + int(ms.ljust(3, "0")) / 1000


def parse_srt(text: str) -> List[Segment]:
    """Parse SRT captions (content-core's pytubefix fallback) into segments."""
    segments: List[Segment] = []
    for block in re.split(r"\r?\n\s*\r?\n", text or ""):
        lines = [line.strip() for line in block.strip().splitlines()]
        for i, line in enumerate(lines):
            match = _SRT_TIME.search(line)
            if match:
                g = match.groups()
                caption = " ".join(part for part in lines[i + 1 :] if part)
                segments.append(
                    {
                        "start": _srt_seconds(*g[:4]),
                        "end": _srt_seconds(*g[4:]),
                        "text": caption,
                    }
                )
                break
    return normalize_segments(segments)


def segments_from_youtube(transcript: Any) -> List[Segment]:
    """Segments from content-core's YouTube ``metadata["transcript"]``.

    That is a list of ``{text, start, duration}`` from youtube-transcript-api,
    or an SRT string from the pytubefix fallback.
    """
    if isinstance(transcript, str):
        return parse_srt(transcript)
    return normalize_segments(transcript)


# ---------------------------------------------------------------------------
# Capturing speech-to-text segments
# ---------------------------------------------------------------------------

# (audio file path, transcription response) per call, for the current task.
_stt_calls: ContextVar[Optional[List[Tuple[str, Any]]]] = ContextVar(
    "open_notebook_stt_calls", default=None
)
_installed = False


def install_stt_segment_capture() -> bool:
    """Make content-core's speech-to-text calls report their full response.

    Idempotent. Returns False (and changes nothing) when content-core's
    internals are not what this expects, in which case audio sources simply
    get no timing.
    """
    global _installed
    if _installed:
        return True
    try:
        from content_core.common.retry import retry_audio_transcription
        from content_core.processors.media import audio as cc_audio
    except Exception as e:  # pragma: no cover - content-core layout changed
        logger.debug(f"Speech-to-text timing capture unavailable: {e}")
        return False
    if not callable(getattr(cc_audio, "_transcribe_segment", None)):
        logger.debug("Speech-to-text timing capture unavailable: no hook point")
        return False

    @retry_audio_transcription()
    async def _transcribe_segment(audio_file, model):  # type: ignore[no-untyped-def]
        response = await model.atranscribe(audio_file)
        collector = _stt_calls.get()
        if collector is not None:
            collector.append((str(audio_file), response))
        return response.text

    cc_audio._transcribe_segment = _transcribe_segment
    _installed = True
    return True


@contextmanager
def capture_stt_segments() -> Iterator[List[Tuple[str, Any]]]:
    """Collect the speech-to-text responses of the extraction run inside."""
    calls: List[Tuple[str, Any]] = []
    token = _stt_calls.set(calls)
    try:
        yield calls
    finally:
        _stt_calls.reset(token)


_CHUNK_INDEX = re.compile(r"_(\d+)\.[A-Za-z0-9]+$")


def segments_from_stt_calls(
    calls: Sequence[Tuple[str, Any]], chunk_seconds: float
) -> List[Segment]:
    """Join the segments of one transcription, split into chunks or not.

    content-core cuts long audio into ``chunk_seconds`` pieces named
    ``<name>_001.ext``, ``<name>_002.ext``…; each piece's segments start at
    zero, so they are shifted by the piece's offset. Every piece must have
    segments, or nothing is returned (a gap would map passages wrongly).
    """
    if not calls:
        return []
    if len(calls) == 1:
        ordered = [(0.0, calls[0][1])]
    else:
        indexed = []
        for path, response in calls:
            match = _CHUNK_INDEX.search(os.path.basename(path))
            if not match:
                return []
            indexed.append((int(match.group(1)), response))
        indexed.sort(key=lambda pair: pair[0])
        ordered = [((idx - 1) * chunk_seconds, resp) for idx, resp in indexed]
    joined: List[Segment] = []
    for offset, response in ordered:
        segments = normalize_segments(getattr(response, "segments", None))
        if not segments:
            return []
        for seg in segments:
            joined.append(
                {
                    "start": round(seg["start"] + offset, 3),
                    "end": round(seg["end"] + offset, 3),
                    "text": seg["text"],
                }
            )
    return joined[:MAX_SEGMENTS]


def _media_kind(identified_type: str, file_path: Optional[str]) -> Optional[str]:
    kind = (identified_type or "").lower()
    if kind == "youtube":
        return "youtube"
    if kind.startswith("video"):
        return "video"
    if kind.startswith("audio"):
        return "audio"
    if file_path:
        import mimetypes

        guessed = mimetypes.guess_type(file_path)[0] or ""
        if guessed.startswith("video/"):
            return "video"
        if guessed.startswith("audio/"):
            return "audio"
    return None


def timing_from_extraction(
    extraction: Any,
    content_state: Dict[str, Any],
    stt_calls: Sequence[Tuple[str, Any]],
    chunk_seconds: float,
) -> Optional[Dict[str, Any]]:
    """Work out ``{kind, segments, media_url}`` for one extraction.

    None for a source that is not audio, video or YouTube. For a media source
    without usable segments, ``segments`` is empty (which clears any timing a
    previous processing of the source stored).
    """
    metadata = getattr(extraction, "metadata", None)
    if not isinstance(metadata, dict):
        metadata = {}
    kind = _media_kind(
        getattr(extraction, "identified_type", "") or "",
        content_state.get("file_path"),
    )
    if kind == "youtube":
        segments = segments_from_youtube(metadata.get("transcript"))
        media_url = content_state.get("url")
    elif kind in ("audio", "video"):
        segments = segments_from_stt_calls(stt_calls, chunk_seconds)
        media_url = None
    else:
        return None
    return {"kind": kind, "segments": segments, "media_url": media_url}


def chunk_seconds_for(config: Any) -> float:
    """The length content-core splits long audio at, in seconds."""
    minutes = getattr(config, "audio_segment_minutes", None)
    if minutes is None:
        try:
            from content_core.config import get_default_config

            minutes = get_default_config().audio_segment_minutes
        except Exception:
            minutes = 15
    return float(minutes or 0) * 60


# ---------------------------------------------------------------------------
# Storage
# ---------------------------------------------------------------------------


def _source_record(source_id: Any):
    value = str(source_id)
    if not value.startswith("source:"):
        value = f"source:{value}"
    return ensure_record_id(value)


async def store_timing(
    source_id: Any,
    segments: List[Segment],
    kind: str,
    media_url: Optional[str] = None,
) -> None:
    """Replace the source's timing record (or remove it when no segments)."""
    source = _source_record(source_id)
    if not segments:
        await repo_query(
            "DELETE transcript_timing WHERE source = $source", {"source": source}
        )
        return
    await repo_query(
        "DELETE transcript_timing WHERE source = $source; "
        "CREATE transcript_timing CONTENT $data;",
        {
            "source": source,
            "data": {
                "source": source,
                "segments": segments[:MAX_SEGMENTS],
                "kind": kind if kind in MEDIA_KINDS else "audio",
                "media_url": media_url,
            },
        },
    )


async def store_extraction_timing(source_id: Any, extraction: Any) -> None:
    """Store (or clear) the timing ``content_process`` attached to an extraction.

    Nothing happens for a source that is not audio, video or YouTube. A media
    source without segments clears stale timing from an earlier processing.
    Never raises: timing is an extra, not part of processing a source.
    """
    try:
        metadata = getattr(extraction, "metadata", None)
        timing = (
            metadata.get(EXTRACTION_TIMING_KEY) if isinstance(metadata, dict) else None
        )
        if not isinstance(timing, dict):
            return
        await store_timing(
            source_id,
            list(timing.get("segments") or []),
            str(timing.get("kind") or "audio"),
            timing.get("media_url"),
        )
    except Exception as e:
        logger.warning(f"Could not store transcript timing for {source_id}: {e}")


async def timing_for_source(source_id: Any) -> Optional[Dict[str, Any]]:
    """The source's timing record ``{kind, media_url, segments}``, or None."""
    rows = await repo_query(
        "SELECT kind, media_url, segments FROM transcript_timing "
        "WHERE source = $source LIMIT 1",
        {"source": _source_record(source_id)},
    )
    if not rows:
        return None
    row = rows[0]
    segments = normalize_segments(row.get("segments"))
    if not segments:
        return None
    return {
        "kind": row.get("kind") or "audio",
        "media_url": row.get("media_url"),
        "segments": segments,
    }


# ---------------------------------------------------------------------------
# Passage -> timestamp
# ---------------------------------------------------------------------------

_NON_WORD = re.compile(r"[^\w]+", re.UNICODE)


def normalize_text(text: str) -> str:
    """Lowercase, punctuation to spaces, whitespace collapsed."""
    return " ".join(_NON_WORD.sub(" ", (text or "").lower()).split())


def _segment_index(segments: Sequence[Segment]) -> Tuple[str, List[int]]:
    """Concatenate normalized segment texts; return it and each one's offset."""
    parts: List[str] = []
    offsets: List[int] = []
    position = 0
    for seg in segments:
        norm = normalize_text(seg.get("text", ""))
        offsets.append(position)
        parts.append(norm)
        position += len(norm) + 1
    return " ".join(parts), offsets


def _find_words(haystack: str, needle: str, unique: bool) -> Optional[int]:
    padded = f" {haystack} "
    target = f" {needle} "
    first = padded.find(target)
    if first < 0:
        return None
    if unique and padded.find(target, first + 1) >= 0:
        return None
    return first  # index in haystack of the needle's first char (pad offsets)


def _fuzzy_word_match(
    hay_words: List[str], hay_starts: List[int], words: List[str]
) -> Optional[int]:
    """Best position where most of the first words line up, or None."""
    probe = words[:8]
    if len(probe) < 4:
        return None
    best, best_score = None, 0.0
    for i in range(0, max(0, len(hay_words) - len(probe)) + 1):
        hits = sum(1 for j, w in enumerate(probe) if hay_words[i + j] == w)
        score = hits / len(probe)
        if score > best_score:
            best, best_score = i, score
            if score == 1.0:
                break
    if best is None or best_score < 0.75:
        return None
    return hay_starts[best]


def locate_passage(segments: Sequence[Segment], passage: str) -> Optional[float]:
    """Start time of the segment a passage begins in, or None.

    Matching is on normalized words: the first 12 words, then shorter
    prefixes, also skipping one or two leading words (a chunk may start in
    the middle of a word); short prefixes must be unique. Last resort: the
    position where at least 6 of the first 8 words line up.
    """
    if not segments:
        return None
    words = normalize_text(passage).split()
    if not words:
        return None
    haystack, offsets = _segment_index(segments)
    position: Optional[int] = None
    for skip in (0, 1, 2):
        rest = words[skip:]
        if not rest:
            break
        for n in (12, 8, 5, 3):
            if len(rest) < n and n != 3:
                continue
            prefix = rest[:n]
            if len(prefix) < 3 and len(words) >= 3:
                continue
            position = _find_words(haystack, " ".join(prefix), unique=n < 5)
            if position is not None:
                break
        if position is not None:
            break
    if position is None:
        hay_words = haystack.split(" ")
        hay_starts: List[int] = []
        cursor = 0
        for w in hay_words:
            hay_starts.append(cursor)
            cursor += len(w) + 1
        position = _fuzzy_word_match(hay_words, hay_starts, words)
    if position is None:
        return None
    index = max(0, bisect.bisect_right(offsets, position) - 1)
    return float(segments[index]["start"])


def timestamp_for_offset(
    full_text: str, segments: Sequence[Segment], offset: int
) -> Optional[float]:
    """Start time of the segment holding ``full_text[offset]``.

    Works when ``full_text`` is the segment texts joined in order (whatever
    the separator): each segment is found after the previous one, and the
    last segment starting at or before ``offset`` wins. Offsets are Python
    string indices (code points), like citation highlight offsets.
    """
    if not full_text or not segments or offset < 0:
        return None
    anchors: List[int] = []
    starts: List[float] = []
    cursor = 0
    for seg in segments:
        text = (seg.get("text") or "").strip()
        if not text:
            continue
        found = full_text.find(text, cursor)
        if found < 0:
            continue
        anchors.append(found)
        starts.append(float(seg["start"]))
        cursor = found + len(text)
    if not anchors:
        return None
    index = bisect.bisect_right(anchors, offset) - 1
    if index < 0:
        index = 0
    return starts[index]


async def timestamps_for_passages(
    source_id: str, passages: List[str]
) -> List[Optional[float]]:
    """Timestamp of each passage in the source's transcript (None if unknown).

    Never raises; a source without timing gives all None.
    """
    try:
        timing = await timing_for_source(source_id)
    except Exception as e:
        logger.debug(f"No transcript timing for {source_id}: {e}")
        timing = None
    if not timing:
        return [None] * len(passages)
    segments = timing["segments"]
    return [locate_passage(segments, passage) for passage in passages]
