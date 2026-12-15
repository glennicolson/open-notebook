"""Timed transcripts of audio, video and YouTube sources, for citations.

The timed segments live on the source itself, in ``Source.transcript_segments``
(one shape for every writer and reader: ``{start, end, text, speaker}``, see
``open_notebook/extraction/transcripts.py``):

- speech-to-text transcripts (audio, the audio of a video, voice recordings)
  are captured by ``capture_transcript_segments()`` during extraction;
- YouTube captions (``start``/``duration`` entries, or SRT from content-core's
  fallback) are turned into the same shape here, by ``segments_from_youtube``.

This module maps a cited passage back to the segment it was spoken in, so a
citation can show ``12:34`` (and the speaker, when the provider named one) and
the player can jump there. Everything degrades quietly: no segments means no
timestamp, never a failed answer.
"""

from __future__ import annotations

import bisect
import mimetypes
import os
import re
from typing import Any, Dict, List, Optional, Sequence, Tuple
from urllib.parse import urlparse

from loguru import logger

from open_notebook.database.repository import ensure_record_id, repo_query
from open_notebook.extraction.transcripts import clean_transcript_segments

# Upper bounds for what one source may store (a 10-hour recording with short
# Whisper segments stays far below them).
MAX_SEGMENTS = 50_000
MAX_SEGMENT_TEXT = 2_000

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
        return clean_transcript_segments(parse_srt(transcript))
    return clean_transcript_segments(normalize_segments(transcript))


def youtube_transcript_segments(extraction: Any) -> List[Segment]:
    """``transcript_segments`` for a YouTube extraction (empty otherwise)."""
    if (getattr(extraction, "identified_type", "") or "").lower() != "youtube":
        return []
    metadata = getattr(extraction, "metadata", None)
    if not isinstance(metadata, dict):
        return []
    return segments_from_youtube(metadata.get("transcript"))


# ---------------------------------------------------------------------------
# Reading a source's timing
# ---------------------------------------------------------------------------


def _source_record(source_id: Any):
    value = str(source_id)
    if not value.startswith("source:"):
        value = f"source:{value}"
    return ensure_record_id(value)


def _is_youtube_url(url: Optional[str]) -> bool:
    host = (urlparse(url or "").hostname or "").lower()
    return host in ("youtube.com", "youtu.be") or host.endswith(".youtube.com")


def media_kind(asset: Any) -> Tuple[str, Optional[str]]:
    """``(kind, media_url)`` of a source with a timed transcript.

    YouTube links play from YouTube; uploaded video files are ``video``;
    anything else with a transcript (audio files, voice recordings whose file
    is gone) is ``audio``.
    """
    asset = asset if isinstance(asset, dict) else {}
    url = asset.get("url")
    if url and _is_youtube_url(url):
        return "youtube", url
    file_path = asset.get("file_path") or ""
    guessed = (mimetypes.guess_type(file_path)[0] or "") if file_path else ""
    ext = os.path.splitext(file_path)[1].lower()
    if guessed.startswith("video/") or ext in (".webm", ".mkv", ".mov", ".m4v"):
        return "video", None
    return "audio", None


async def timing_for_source(source_id: Any) -> Optional[Dict[str, Any]]:
    """``{kind, media_url, segments}`` from the source's transcript_segments,
    or None when it has none."""
    rows = await repo_query(
        "SELECT transcript_segments, asset FROM $source",
        {"source": _source_record(source_id)},
    )
    if not rows:
        return None
    row = rows[0]
    segments = clean_transcript_segments(row.get("transcript_segments"))
    if not segments:
        return None
    kind, media_url = media_kind(row.get("asset"))
    return {"kind": kind, "media_url": media_url, "segments": segments}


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
    """Start time of the segment a passage begins in, or None."""
    segment = locate_segment(segments, passage)
    return float(segment["start"]) if segment else None


def locate_segment(segments: Sequence[Segment], passage: str) -> Optional[Segment]:
    """The segment a passage begins in, or None.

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
    return segments[index]


def timestamp_for_offset(
    full_text: str, segments: Sequence[Segment], offset: int
) -> Optional[float]:
    """Start time of the segment holding ``full_text[offset]``."""
    segment = segment_for_offset(full_text, segments, offset)
    return float(segment["start"]) if segment else None


def segment_for_offset(
    full_text: str, segments: Sequence[Segment], offset: int
) -> Optional[Segment]:
    """The segment holding ``full_text[offset]``.

    Works when ``full_text`` is the segment texts joined in order (whatever
    the separator): each segment is found after the previous one, and the
    last segment starting at or before ``offset`` wins. Offsets are Python
    string indices (code points), like citation highlight offsets.
    """
    if not full_text or not segments or offset < 0:
        return None
    anchors: List[int] = []
    found_segments: List[Segment] = []
    cursor = 0
    for seg in segments:
        text = (seg.get("text") or "").strip()
        if not text:
            continue
        found = full_text.find(text, cursor)
        if found < 0:
            continue
        anchors.append(found)
        found_segments.append(seg)
        cursor = found + len(text)
    if not anchors:
        return None
    index = max(0, bisect.bisect_right(anchors, offset) - 1)
    return found_segments[index]


async def timestamps_for_passages(
    source_id: str, passages: List[str]
) -> List[Optional[float]]:
    """Timestamp of each passage in the source's transcript (None if unknown).

    Never raises; a source without timing gives all None.
    """
    return [
        float(seg["start"]) if seg else None
        for seg in await segments_for_passages(source_id, passages)
    ]


async def segments_for_passages(
    source_id: str, passages: List[str]
) -> List[Optional[Segment]]:
    """The transcript segment each passage begins in (``{start, end, text,
    speaker}``), or None. Never raises."""
    try:
        timing = await timing_for_source(source_id)
    except Exception as e:
        logger.debug(f"No transcript timing for {source_id}: {e}")
        timing = None
    if not timing:
        return [None] * len(passages)
    segments = timing["segments"]
    return [locate_segment(segments, passage) for passage in passages]
