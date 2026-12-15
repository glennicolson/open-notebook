"""Timed transcripts and the original media of audio/video sources.

- ``GET /sources/{id}/timing``: the transcript's timed segments (empty when
  the source has none), and, given ``start``/``end`` offsets into the
  source's text, the second that passage starts at.
- ``GET /sources/{id}/media``: the uploaded audio or video file itself, with
  HTTP Range support so a player can seek. Only files inside the uploads
  folder, and only audio/video types, are served.
"""

import mimetypes
import os
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse
from loguru import logger
from pydantic import BaseModel

from api.permissions import NB_VIEWER, Principal, get_principal, require_source_role
from open_notebook.chat.media import (
    locate_segment,
    segment_for_offset,
    timing_for_source,
)
from open_notebook.config import UPLOADS_FOLDER
from open_notebook.domain.notebook import Source
from open_notebook.exceptions import NotFoundError, OpenNotebookError

router = APIRouter()

# Containers browsers play that mimetypes may not know on every platform.
_EXTRA_TYPES = {
    ".m4a": "audio/mp4",
    ".opus": "audio/ogg",
    ".oga": "audio/ogg",
    ".ogg": "audio/ogg",
    ".flac": "audio/flac",
    ".wav": "audio/wav",
    ".weba": "audio/webm",
    ".webm": "video/webm",
    ".mkv": "video/x-matroska",
    ".mov": "video/quicktime",
    ".m4v": "video/mp4",
}


class TimingSegment(BaseModel):
    start: float
    end: float
    text: str
    # Who spoke, when the speech-to-text provider labels speakers.
    speaker: Optional[str] = None


class SourceTimingResponse(BaseModel):
    source_id: str
    kind: Optional[str] = None
    media_url: Optional[str] = None
    segments: List[TimingSegment] = []
    # Second at which the passage ``start``..``end`` begins, when asked for
    # and found, and who was speaking then (when known).
    timestamp: Optional[float] = None
    speaker: Optional[str] = None


def _source_key(source_id: str) -> str:
    return source_id if source_id.startswith("source:") else f"source:{source_id}"


async def _get_source(source_id: str) -> Source:
    try:
        source = await Source.get(_source_key(source_id))
    except NotFoundError:
        raise HTTPException(status_code=404, detail="Source not found")
    if not source:
        raise HTTPException(status_code=404, detail="Source not found")
    return source


def media_type_for(path: str) -> Optional[str]:
    """Audio/video content type of a file name, or None for anything else."""
    ext = os.path.splitext(path)[1].lower()
    media_type = _EXTRA_TYPES.get(ext) or mimetypes.guess_type(path)[0]
    if media_type and media_type.split("/", 1)[0] in ("audio", "video"):
        return media_type
    return None


def resolve_media_path(file_path: Optional[str]) -> str:
    """The real path of a source's file, refusing anything outside uploads."""
    if not file_path:
        raise HTTPException(status_code=404, detail="Source has no media file")
    safe_root = os.path.realpath(UPLOADS_FOLDER)
    resolved = os.path.realpath(file_path)
    if not resolved.startswith(safe_root + os.sep):
        logger.warning(f"Blocked media access outside uploads directory: {resolved}")
        raise HTTPException(status_code=403, detail="Access to file denied")
    if not os.path.isfile(resolved):
        raise HTTPException(status_code=404, detail="File not found on server")
    return resolved


@router.get("/sources/{source_id}/timing", response_model=SourceTimingResponse)
async def get_source_timing(
    source_id: str,
    start: Optional[int] = Query(None, ge=0),
    end: Optional[int] = Query(None, ge=0),
    principal: Principal = Depends(get_principal),
):
    """Timed transcript segments of an audio, video or YouTube source."""
    try:
        await require_source_role(principal, source_id, NB_VIEWER)
        source = await _get_source(source_id)
        timing = await timing_for_source(str(source.id))
        response = SourceTimingResponse(source_id=str(source.id))
        if not timing:
            return response
        response.kind = timing["kind"]
        response.media_url = timing.get("media_url")
        response.segments = [TimingSegment(**s) for s in timing["segments"]]
        if start is not None:
            text = source.full_text or ""
            stop = end if end is not None and end > start else start + 400
            segment = locate_segment(timing["segments"], text[start:stop])
            if segment is None:
                segment = segment_for_offset(text, timing["segments"], start)
            if segment is not None:
                response.timestamp = float(segment["start"])
                response.speaker = segment.get("speaker")
        return response
    except HTTPException:
        raise
    except OpenNotebookError:
        raise
    except Exception as e:
        logger.error(f"Error reading timing for source {source_id}: {e}")
        raise HTTPException(status_code=500, detail="Failed to read source timing")


@router.get("/sources/{source_id}/media")
async def get_source_media(
    source_id: str, principal: Principal = Depends(get_principal)
):
    """Stream the original uploaded audio/video file (Range requests allowed)."""
    try:
        await require_source_role(principal, source_id, NB_VIEWER)
        source = await _get_source(source_id)
        resolved = resolve_media_path(source.asset.file_path if source.asset else None)
        media_type = media_type_for(resolved)
        if not media_type:
            raise HTTPException(
                status_code=415, detail="This source's file is not audio or video"
            )
        # FileResponse answers Range / If-Range with 206 / 416 itself.
        return FileResponse(
            path=resolved,
            media_type=media_type,
            content_disposition_type="inline",
            filename=os.path.basename(resolved),
            headers={
                "Cache-Control": "private, max-age=300",
                "X-Content-Type-Options": "nosniff",
            },
        )
    except HTTPException:
        raise
    except OpenNotebookError:
        raise
    except Exception as e:
        logger.error(f"Error streaming media for source {source_id}: {e}")
        raise HTTPException(status_code=500, detail="Failed to stream source media")
