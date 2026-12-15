"""Size and time limits for audio sent through the voice features.

Every limit can be changed with an environment variable; a value that is not
a positive number falls back to the default with a warning. The browser gets
the same numbers from ``GET /api/voice/status`` so it can stop a recording
before the server would refuse it.
"""

import os
from dataclasses import asdict, dataclass
from typing import Dict, Union

from loguru import logger

#: Audio container types the voice endpoints accept, with the file extension
#: the speech-to-text providers recognise them by.
AUDIO_EXTENSIONS: Dict[str, str] = {
    "audio/webm": ".webm",
    "video/webm": ".webm",
    "audio/ogg": ".ogg",
    "audio/opus": ".opus",
    "audio/mp4": ".m4a",
    "audio/x-m4a": ".m4a",
    "audio/m4a": ".m4a",
    "audio/aac": ".aac",
    "video/mp4": ".mp4",
    "audio/mpeg": ".mp3",
    "audio/mp3": ".mp3",
    "audio/wav": ".wav",
    "audio/x-wav": ".wav",
    "audio/wave": ".wav",
    "audio/flac": ".flac",
    "audio/x-flac": ".flac",
}

_EXTENSION_TYPES = {ext: mime for mime, ext in AUDIO_EXTENSIONS.items()}


def base_mime_type(content_type: str) -> str:
    """``audio/webm;codecs=opus`` -> ``audio/webm``."""
    return (content_type or "").split(";", 1)[0].strip().lower()


def extension_for(content_type: str, filename: str = "") -> str:
    """The file extension to store an upload under, or "" when not audio."""
    ext = AUDIO_EXTENSIONS.get(base_mime_type(content_type))
    if ext:
        return ext
    lowered = (filename or "").lower()
    for candidate in _EXTENSION_TYPES:
        if lowered.endswith(candidate):
            return candidate
    return ""


def _positive(name: str, default: Union[int, float]) -> float:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return float(default)
    try:
        value = float(raw)
    except ValueError:
        value = -1
    if value <= 0:
        logger.warning(f"{name}={raw!r} is not a positive number; using {default}")
        return float(default)
    return value


@dataclass(frozen=True)
class VoiceLimits:
    #: One dictation clip or question (POST /api/voice/transcribe).
    clip_max_bytes: int
    clip_max_seconds: int
    #: Characters of text per speech request (POST /api/voice/speak).
    speak_max_chars: int
    #: One uploaded part of a browser recording, and one uploaded file.
    part_max_bytes: int
    #: One uploaded recording file (meeting or lecture).
    upload_max_bytes: int
    #: Length of the parts the browser cuts a long recording into.
    part_seconds: int
    #: Longest recording, browser or uploaded.
    recording_max_minutes: int
    #: Audio sent to the speech-to-text model in one request; longer uploaded
    #: files are cut into pieces of this length first (needs ffmpeg).
    stt_chunk_seconds: int

    def as_dict(self) -> Dict[str, int]:
        return asdict(self)


def get_voice_limits() -> VoiceLimits:
    mb = 1024 * 1024
    return VoiceLimits(
        clip_max_bytes=int(_positive("OPEN_NOTEBOOK_VOICE_CLIP_MAX_MB", 10) * mb),
        clip_max_seconds=int(_positive("OPEN_NOTEBOOK_VOICE_CLIP_MAX_SECONDS", 120)),
        speak_max_chars=int(_positive("OPEN_NOTEBOOK_VOICE_SPEAK_MAX_CHARS", 4000)),
        part_max_bytes=int(_positive("OPEN_NOTEBOOK_RECORDING_PART_MAX_MB", 24) * mb),
        upload_max_bytes=int(
            _positive("OPEN_NOTEBOOK_RECORDING_UPLOAD_MAX_MB", 100) * mb
        ),
        part_seconds=int(_positive("OPEN_NOTEBOOK_RECORDING_PART_SECONDS", 300)),
        recording_max_minutes=int(
            _positive("OPEN_NOTEBOOK_RECORDING_MAX_MINUTES", 240)
        ),
        stt_chunk_seconds=int(_positive("OPEN_NOTEBOOK_STT_CHUNK_SECONDS", 600)),
    )
