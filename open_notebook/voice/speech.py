"""Speech-to-text and text-to-speech through the configured models.

Both go through ``model_manager`` and so through the Esperanto factory hook
(ADR-020): local-only mode refuses a non-local model, and every call lands in
the usage log and the privacy ledger with its size, never its content. No
audio is sent anywhere else.
"""

import io
from dataclasses import dataclass, field
from typing import Any, Dict, List, NoReturn, Optional

from loguru import logger

from open_notebook.ai.models import DefaultModels, Model, model_manager
from open_notebook.exceptions import (
    ConfigurationError,
    InvalidInputError,
    OpenNotebookError,
)
from open_notebook.observability.local_only import find_local_only_error
from open_notebook.utils.error_classifier import classify_error

#: Voice used when none is set in Settings > Voice and the model offers no
#: list to pick from. OpenAI-style servers (OpenAI, Speaches, Kokoro-FastAPI)
#: accept these names.
PROVIDER_DEFAULT_VOICES: Dict[str, str] = {
    "openai": "alloy",
    "openai_compatible": "alloy",
    "openrouter": "alloy",
    "azure": "alloy",
    "google": "Kore",
    "vertex": "Kore",
    "gemini": "Kore",
    "xai": "eve",
    "elevenlabs": "21m00Tcm4TlvDq8ikWAM",
    "deepgram": "aura-2-thalia-en",
}
FALLBACK_VOICE = "alloy"


@dataclass
class TranscriptSegment:
    start: float
    end: float
    text: str
    speaker: Optional[str] = None

    def as_dict(self) -> Dict[str, Any]:
        return {
            "start": round(self.start, 2),
            "end": round(self.end, 2),
            "text": self.text,
            "speaker": self.speaker,
        }


@dataclass
class Transcription:
    text: str
    language: Optional[str] = None
    duration: Optional[float] = None
    segments: List[TranscriptSegment] = field(default_factory=list)


@dataclass
class SpeechAudio:
    audio: bytes
    content_type: str


def _speaker_label(metadata: Optional[Dict[str, Any]]) -> Optional[str]:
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


def normalise_transcription(
    response: Any, offset: float = 0.0, fallback_duration: Optional[float] = None
) -> Transcription:
    """Turn an Esperanto TranscriptionResponse into our own shape, with every
    timestamp moved by ``offset`` seconds (the start of the part it came
    from). Without segments from the provider, the whole text becomes one
    segment spanning the part."""
    text = (getattr(response, "text", "") or "").strip()
    duration = getattr(response, "duration", None) or fallback_duration
    segments: List[TranscriptSegment] = []
    for raw in getattr(response, "segments", None) or []:
        segment_text = (getattr(raw, "text", "") or "").strip()
        if not segment_text:
            continue
        segments.append(
            TranscriptSegment(
                start=offset + float(getattr(raw, "start", 0.0) or 0.0),
                end=offset + float(getattr(raw, "end", 0.0) or 0.0),
                text=segment_text,
                speaker=_speaker_label(getattr(raw, "metadata", None)),
            )
        )
    if not segments and text:
        segments.append(
            TranscriptSegment(
                start=offset,
                end=offset + float(duration or 0.0),
                text=text,
            )
        )
    return Transcription(
        text=text,
        language=getattr(response, "language", None),
        duration=float(duration) if duration else None,
        segments=segments,
    )


async def get_stt_model() -> Any:
    model = await model_manager.get_speech_to_text()
    if model is None:
        raise ConfigurationError(
            "No speech-to-text model is set. Choose one in Settings > Models "
            "(default speech-to-text model)."
        )
    return model


async def get_tts_model() -> Any:
    model = await model_manager.get_text_to_speech()
    if model is None:
        raise ConfigurationError(
            "No text-to-speech model is set. Choose one in Settings > Models "
            "(default text-to-speech model)."
        )
    return model


def _raise_classified(error: Exception, what: str) -> NoReturn:
    local_only = find_local_only_error(error)
    if local_only is not None:
        raise local_only from error
    if isinstance(error, OpenNotebookError):
        raise error
    exc_class, message = classify_error(error)
    logger.warning(f"{what} failed: {error}")
    raise exc_class(message) from error


async def transcribe_bytes(
    audio: bytes,
    filename: str,
    *,
    language: Optional[str] = None,
    offset: float = 0.0,
    model: Any = None,
) -> Transcription:
    """Transcribe one piece of audio held in memory."""
    if not audio:
        raise InvalidInputError("The recording is empty")
    stt = model or await get_stt_model()
    buffer = io.BytesIO(audio)
    buffer.name = filename  # providers read the type from the name
    try:
        response = await stt.atranscribe(buffer, language=language or None)
    except Exception as e:
        _raise_classified(e, "Speech-to-text")
    return normalise_transcription(response, offset=offset)


async def transcribe_file(
    path: str,
    *,
    language: Optional[str] = None,
    offset: float = 0.0,
    duration: Optional[float] = None,
    model: Any = None,
) -> Transcription:
    """Transcribe one audio file on disk."""
    stt = model or await get_stt_model()
    try:
        with open(path, "rb") as handle:
            response = await stt.atranscribe(handle, language=language or None)
    except Exception as e:
        _raise_classified(e, "Speech-to-text")
    return normalise_transcription(response, offset=offset, fallback_duration=duration)


async def default_voice(model_record: Optional[Model] = None) -> str:
    """The voice for spoken replies: the one chosen in Settings > Voice, else
    a name the provider is known to accept."""
    from open_notebook.voice.settings import get_voice_settings

    settings = await get_voice_settings()
    if settings.get("tts_voice"):
        return str(settings["tts_voice"])
    provider = ""
    if model_record is None:
        defaults = await DefaultModels.get_instance()
        if defaults.default_text_to_speech_model:
            try:
                model_record = await Model.get(defaults.default_text_to_speech_model)
            except Exception:
                model_record = None
    if model_record is not None:
        provider = str(model_record.provider or "")
    return PROVIDER_DEFAULT_VOICES.get(provider, FALLBACK_VOICE)


async def synthesize(
    text: str,
    *,
    voice: Optional[str] = None,
    model: Any = None,
    max_chars: Optional[int] = None,
) -> SpeechAudio:
    """Speak ``text`` with the default text-to-speech model (or ``model``)."""
    text = (text or "").strip()
    if not text:
        raise InvalidInputError("There is no text to speak")
    if max_chars is not None and len(text) > max_chars:
        raise InvalidInputError(
            f"The text is too long to speak in one request ({len(text)} characters, "
            f"limit {max_chars}). Send it in shorter pieces."
        )
    tts = model or await get_tts_model()
    chosen_voice = voice or await default_voice()
    try:
        response = await tts.agenerate_speech(text=text, voice=chosen_voice)
    except Exception as e:
        _raise_classified(e, "Text-to-speech")
    audio = getattr(response, "audio_data", b"") or b""
    if not audio:
        raise ConfigurationError("The text-to-speech model returned no audio")
    return SpeechAudio(
        audio=audio,
        content_type=getattr(response, "content_type", None) or "audio/mpeg",
    )


def list_voices(tts: Any) -> List[Dict[str, str]]:
    """Voices a text-to-speech model offers, when it can list them."""
    try:
        voices = tts.available_voices or {}
    except Exception as e:
        logger.debug(f"Voice list unavailable: {e}")
        return []
    listed: List[Dict[str, str]] = []
    for voice_id, voice in voices.items():
        listed.append(
            {
                "id": str(getattr(voice, "id", None) or voice_id),
                "name": str(getattr(voice, "name", None) or voice_id),
                "language": str(getattr(voice, "language_code", None) or ""),
                "gender": str(getattr(voice, "gender", None) or ""),
            }
        )
    return listed
