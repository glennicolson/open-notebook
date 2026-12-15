"""Voice: dictation, spoken replies, recordings and the interactive podcast.

All audio goes to the default speech-to-text and text-to-speech models (or
a podcast host's own voice model), through the Esperanto hook, so local-only
mode and the privacy ledger apply to every request (ADR-020, ADR-040).
Uploads are size-limited before anything is sent; see
``open_notebook/voice/limits.py``.
"""

import asyncio
import os
import tempfile
from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile
from fastapi.responses import Response
from loguru import logger
from pydantic import BaseModel, Field

from api.command_service import CommandService
from api.permissions import (
    NB_EDITOR,
    NB_VIEWER,
    Principal,
    accessible_notebook_ids,
    acting_user_id,
    can_see_chat_session,
    get_principal,
    require_admin,
    require_episode_role,
    require_notebook_role,
)
from open_notebook.ai.models import DefaultModels, Model
from open_notebook.exceptions import (
    ConflictError,
    InvalidInputError,
    NotFoundError,
    OpenNotebookError,
)
from open_notebook.observability.context import usage_scope
from open_notebook.observability.local_only import refresh_local_only
from open_notebook.podcasts.models import PodcastEpisode
from open_notebook.voice import podcast_qa
from open_notebook.voice.limits import (
    base_mime_type,
    extension_for,
    get_voice_limits,
)
from open_notebook.voice.recordings import (
    VoiceRecording,
    add_part,
    add_uploaded_file,
    create_recording,
    delete_recording,
    list_recordings,
    recordings_folder,
)
from open_notebook.voice.settings import get_voice_settings, save_voice_settings
from open_notebook.voice.speech import (
    default_voice,
    get_tts_model,
    list_voices,
    synthesize,
    transcribe_bytes,
)

router = APIRouter(prefix="/voice")

_NO_STORE = {"Cache-Control": "no-store"}


# ---------------------------------------------------------------- models --


class VoiceModelInfo(BaseModel):
    id: str
    name: str
    provider: str


class VoiceLimitsResponse(BaseModel):
    clip_max_bytes: int
    clip_max_seconds: int
    speak_max_chars: int
    part_max_bytes: int
    upload_max_bytes: int
    part_seconds: int
    recording_max_minutes: int
    stt_chunk_seconds: int


class VoiceStatusResponse(BaseModel):
    stt: Optional[VoiceModelInfo] = None
    tts: Optional[VoiceModelInfo] = None
    local_only: bool = False
    limits: VoiceLimitsResponse


class VoiceSettingsBody(BaseModel):
    tts_voice: Optional[str] = Field(None, max_length=200)
    stt_language: Optional[str] = Field(None, max_length=20)


class VoiceSettingsResponse(BaseModel):
    tts_voice: Optional[str] = None
    stt_language: Optional[str] = None
    effective_voice: str


class VoiceOption(BaseModel):
    id: str
    name: str
    language: str = ""
    gender: str = ""


class TranscriptSegmentResponse(BaseModel):
    start: float
    end: float
    text: str
    speaker: Optional[str] = None


class TranscribeResponse(BaseModel):
    text: str
    language: Optional[str] = None
    duration: Optional[float] = None
    segments: List[TranscriptSegmentResponse] = Field(default_factory=list)


class SpeakRequest(BaseModel):
    text: str = Field(..., min_length=1)
    voice: Optional[str] = Field(None, max_length=200)


class RecordingCreate(BaseModel):
    notebook_id: str
    title: str = Field("", max_length=200)
    kind: Literal["meeting", "note"] = "meeting"
    language: Optional[str] = Field(None, max_length=20)
    mime_type: Optional[str] = Field(None, max_length=100)


class RecordingFinish(BaseModel):
    duration_seconds: Optional[float] = Field(None, ge=0)


class RecordingResponse(BaseModel):
    id: str
    title: str
    kind: str
    status: str
    notebook_id: Optional[str] = None
    language: Optional[str] = None
    part_count: int
    received_parts: List[int]
    bytes: int
    duration_seconds: Optional[float] = None
    source_id: Optional[str] = None
    note_id: Optional[str] = None
    command_id: Optional[str] = None
    progress: Optional[Dict[str, Any]] = None
    error_message: Optional[str] = None
    created: Optional[str] = None
    updated: Optional[str] = None


class AskHostsRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=podcast_qa.QUESTION_MAX_CHARS)
    language: Optional[str] = Field(None, max_length=40)


class HostLineResponse(BaseModel):
    speaker: str
    text: str


class AskHostsResponse(BaseModel):
    lines: List[HostLineResponse]


class HostSpeakRequest(BaseModel):
    speaker: str = Field(..., min_length=1, max_length=200)
    text: str = Field(..., min_length=1)


# --------------------------------------------------------------- helpers --


async def _model_info(model_id: Optional[str]) -> Optional[VoiceModelInfo]:
    if not model_id:
        return None
    try:
        model = await Model.get(model_id)
    except Exception:
        return None
    return VoiceModelInfo(id=str(model.id), name=model.name, provider=model.provider)


async def _read_limited(upload: UploadFile, max_bytes: int) -> bytes:
    """Read an upload, refusing it as soon as it passes ``max_bytes``."""
    chunks: List[bytes] = []
    total = 0
    while True:
        chunk = await upload.read(1024 * 1024)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise InvalidInputError(
                f"The audio is too large (limit {max_bytes // (1024 * 1024)} MB)"
            )
        chunks.append(chunk)
    return b"".join(chunks)


async def _save_limited(upload: UploadFile, max_bytes: int, suffix: str) -> str:
    """Stream an upload to a temporary file in the recordings folder."""
    handle, path = tempfile.mkstemp(
        prefix="upload-", suffix=suffix, dir=recordings_folder()
    )
    total = 0
    try:
        with os.fdopen(handle, "wb") as out:
            while True:
                chunk = await upload.read(1024 * 1024)
                if not chunk:
                    break
                total += len(chunk)
                if total > max_bytes:
                    raise InvalidInputError(
                        f"The recording is too large "
                        f"(limit {max_bytes // (1024 * 1024)} MB)"
                    )
                await asyncio.to_thread(out.write, chunk)
    except BaseException:
        os.unlink(path)
        raise
    if total == 0:
        os.unlink(path)
        raise InvalidInputError("The file is empty")
    return path


def _audio_type(upload: UploadFile) -> str:
    content_type = base_mime_type(upload.content_type or "")
    if not extension_for(content_type, upload.filename or ""):
        raise InvalidInputError("That is not a supported audio type")
    return content_type


def _recording_response(recording: VoiceRecording) -> RecordingResponse:
    return RecordingResponse(
        id=str(recording.id),
        title=recording.title,
        kind=recording.kind,
        status=recording.status,
        notebook_id=recording.notebook,
        language=recording.language,
        part_count=len(recording.parts),
        received_parts=[int(part["index"]) for part in recording.parts],
        bytes=recording.bytes,
        duration_seconds=recording.duration_seconds,
        source_id=recording.source,
        note_id=recording.note,
        command_id=recording.command,
        progress=recording.progress,
        error_message=recording.error_message,
        created=str(recording.created) if recording.created else None,
        updated=str(recording.updated) if recording.updated else None,
    )


async def _get_recording(
    recording_id: str, principal: Principal, needed: str = NB_EDITOR
) -> VoiceRecording:
    """A recording is its maker's (like a chat) and lands in a notebook."""
    if not recording_id.startswith("voice_recording:"):
        recording_id = f"voice_recording:{recording_id}"
    recording = await VoiceRecording.get(recording_id)
    if not isinstance(recording, VoiceRecording):
        raise NotFoundError("Recording not found")
    if not can_see_chat_session(principal, recording.created_by):
        raise NotFoundError("Recording not found")
    if recording.notebook:
        await require_notebook_role(principal, str(recording.notebook), needed)
    return recording


async def _submit_processing(recording: VoiceRecording) -> VoiceRecording:
    import commands.voice_commands  # noqa: F401  (registers the command)

    recording.status = "queued"
    recording.error_message = None
    await recording.save()
    try:
        recording.command = await CommandService.submit_command_job(
            "open_notebook",
            "process_voice_recording",
            {"recording_id": str(recording.id)},
        )
    except Exception as e:
        logger.error(f"Could not queue recording {recording.id}: {e}")
        recording.status = "failed"
        recording.error_message = (
            "Could not start transcription. Is the background worker running?"
        )
    await recording.save()
    return recording


async def _get_episode(episode_id: str) -> PodcastEpisode:
    if not episode_id.startswith("episode:"):
        episode_id = f"episode:{episode_id}"
    episode = await PodcastEpisode.get(episode_id)
    if not isinstance(episode, PodcastEpisode):
        raise NotFoundError("Episode not found")
    return episode


# ----------------------------------------------------- status & settings --


@router.get("/status", response_model=VoiceStatusResponse)
async def voice_status():
    """Which speech models are set, whether local-only mode is on, and the
    limits the browser should keep to."""
    defaults = await DefaultModels.get_instance()
    try:
        local_only = await refresh_local_only()
    except OpenNotebookError:
        local_only = True
    return VoiceStatusResponse(
        stt=await _model_info(defaults.default_speech_to_text_model),
        tts=await _model_info(defaults.default_text_to_speech_model),
        local_only=local_only,
        limits=VoiceLimitsResponse(**get_voice_limits().as_dict()),
    )


@router.get("/settings", response_model=VoiceSettingsResponse)
async def get_settings():
    settings = await get_voice_settings()
    return VoiceSettingsResponse(**settings, effective_voice=await default_voice())


@router.put(
    "/settings",
    response_model=VoiceSettingsResponse,
    dependencies=[Depends(require_admin)],
)
async def update_settings(body: VoiceSettingsBody):
    settings = await save_voice_settings(body.model_dump(exclude_unset=True))
    return VoiceSettingsResponse(**settings, effective_voice=await default_voice())


@router.get("/voices", response_model=List[VoiceOption])
async def get_voices():
    """Voices the default text-to-speech model offers (empty when it cannot
    list them; any voice name can still be typed in)."""
    tts = await get_tts_model()
    voices = await asyncio.to_thread(list_voices, tts)
    return [VoiceOption(**voice) for voice in voices[:500]]


# ------------------------------------------------------ dictation & speech --


@router.post("/transcribe", response_model=TranscribeResponse)
async def transcribe(
    audio: UploadFile = File(...),
    language: Optional[str] = Form(None, max_length=20),
):
    """Turn a short recording (a dictated message or question) into text."""
    limits = get_voice_limits()
    content_type = _audio_type(audio)
    data = await _read_limited(audio, limits.clip_max_bytes)
    settings = await get_voice_settings()
    extension = extension_for(content_type, audio.filename or "")
    with usage_scope(feature="voice_input"):
        result = await transcribe_bytes(
            data,
            f"clip{extension}",
            language=language or settings.get("stt_language"),
        )
    return TranscribeResponse(
        text=result.text,
        language=result.language,
        duration=result.duration,
        segments=[
            TranscriptSegmentResponse(**segment.as_dict())
            for segment in result.segments
        ],
    )


@router.post(
    "/speak",
    response_class=Response,
    responses={200: {"content": {"audio/mpeg": {}}}},
)
async def speak(body: SpeakRequest):
    """Speak a piece of text with the default text-to-speech model. The
    browser sends a long reply sentence by sentence, so playback starts
    after the first one."""
    limits = get_voice_limits()
    with usage_scope(feature="voice_reply"):
        speech = await synthesize(
            body.text, voice=body.voice, max_chars=limits.speak_max_chars
        )
    return Response(
        content=speech.audio, media_type=speech.content_type, headers=_NO_STORE
    )


# ------------------------------------------------------------ recordings --


@router.get("/recordings", response_model=List[RecordingResponse])
async def get_recordings(
    notebook_id: Optional[str] = Query(None),
    principal: Principal = Depends(get_principal),
):
    if notebook_id:
        await require_notebook_role(principal, notebook_id, NB_VIEWER)
    readable = await accessible_notebook_ids(principal)
    return [
        _recording_response(r)
        for r in await list_recordings(notebook_id)
        if can_see_chat_session(principal, r.created_by)
        and (readable is None or str(r.notebook) in readable)
    ]


@router.post("/recordings", response_model=RecordingResponse)
async def start_recording(
    body: RecordingCreate, principal: Principal = Depends(get_principal)
):
    """Start a browser recording; its audio follows in parts."""
    await require_notebook_role(principal, body.notebook_id, NB_EDITOR)
    recording = await create_recording(
        title=body.title,
        kind=body.kind,
        notebook_id=body.notebook_id,
        language=body.language,
        mime_type=body.mime_type,
        created_by=acting_user_id(principal),
    )
    return _recording_response(recording)


@router.get("/recordings/{recording_id}", response_model=RecordingResponse)
async def get_recording(
    recording_id: str, principal: Principal = Depends(get_principal)
):
    return _recording_response(await _get_recording(recording_id, principal, NB_VIEWER))


@router.put(
    "/recordings/{recording_id}/parts/{index}", response_model=RecordingResponse
)
async def upload_part(
    recording_id: str,
    index: int,
    audio: UploadFile = File(...),
    start_seconds: float = Form(..., ge=0),
    duration_seconds: Optional[float] = Form(None, ge=0),
    principal: Principal = Depends(get_principal),
):
    """Store one part of a running recording. Resending an index replaces it."""
    limits = get_voice_limits()
    recording = await _get_recording(recording_id, principal)
    content_type = _audio_type(audio)
    data = await _read_limited(audio, limits.part_max_bytes)
    recording = await add_part(
        recording,
        index=index,
        data=data,
        content_type=content_type,
        filename=audio.filename or "",
        start_seconds=start_seconds,
        duration_seconds=duration_seconds,
        limits=limits,
    )
    return _recording_response(recording)


@router.post("/recordings/{recording_id}/finish", response_model=RecordingResponse)
async def finish_recording(
    recording_id: str,
    body: RecordingFinish,
    principal: Principal = Depends(get_principal),
):
    """The recording has ended: transcribe it in the background."""
    recording = await _get_recording(recording_id, principal)
    if recording.status != "recording":
        raise ConflictError("This recording has already ended")
    if not recording.parts:
        raise InvalidInputError("No audio was received for this recording")
    if body.duration_seconds:
        recording.duration_seconds = max(
            recording.duration_seconds or 0.0, body.duration_seconds
        )
    return _recording_response(await _submit_processing(recording))


@router.post("/recordings/upload", response_model=RecordingResponse)
async def upload_recording(
    file: UploadFile = File(...),
    notebook_id: str = Form(...),
    title: str = Form("", max_length=200),
    kind: Literal["meeting", "note"] = Form("meeting"),
    language: Optional[str] = Form(None, max_length=20),
    principal: Principal = Depends(get_principal),
):
    """Transcribe a recording made elsewhere (a meeting, a lecture)."""
    await require_notebook_role(principal, notebook_id, NB_EDITOR)
    limits = get_voice_limits()
    content_type = _audio_type(file)
    suffix = extension_for(content_type, file.filename or "")
    temp_path = await _save_limited(file, limits.upload_max_bytes, suffix)
    try:
        recording = await create_recording(
            title=title or os.path.splitext(os.path.basename(file.filename or ""))[0],
            kind=kind,
            notebook_id=notebook_id,
            language=language,
            mime_type=content_type,
            created_by=acting_user_id(principal),
        )
    except BaseException:
        os.unlink(temp_path)
        raise
    try:
        recording = await add_uploaded_file(
            recording,
            temp_path=temp_path,
            content_type=content_type,
            filename=file.filename or "",
            limits=limits,
        )
    except OpenNotebookError:
        await delete_recording(recording)
        raise
    return _recording_response(await _submit_processing(recording))


@router.post("/recordings/{recording_id}/retry", response_model=RecordingResponse)
async def retry_recording(
    recording_id: str, principal: Principal = Depends(get_principal)
):
    recording = await _get_recording(recording_id, principal)
    if recording.status != "failed":
        raise ConflictError("Only a failed recording can be tried again")
    return _recording_response(await _submit_processing(recording))


@router.delete("/recordings/{recording_id}")
async def remove_recording(
    recording_id: str, principal: Principal = Depends(get_principal)
):
    """Discard a recording and its audio. A source or note it already made
    stays in the notebook."""
    recording = await _get_recording(recording_id, principal, NB_VIEWER)
    if recording.status in ("queued", "processing"):
        raise ConflictError("The recording is being transcribed; try again later")
    await delete_recording(recording)
    return {"deleted": True}


# ------------------------------------------------------ podcast: ask hosts --


@router.post("/podcasts/{episode_id}/ask", response_model=AskHostsResponse)
async def ask_the_hosts(
    episode_id: str,
    body: AskHostsRequest,
    principal: Principal = Depends(get_principal),
):
    """The hosts answer a listener's question, grounded in the episode's
    material. The browser then speaks each line with /speak below."""
    await require_episode_role(principal, episode_id, NB_VIEWER)
    episode = await _get_episode(episode_id)
    lines = await podcast_qa.answer_question(episode, body.question, body.language)
    return AskHostsResponse(
        lines=[HostLineResponse(speaker=line.speaker, text=line.text) for line in lines]
    )


@router.post(
    "/podcasts/{episode_id}/speak",
    response_class=Response,
    responses={200: {"content": {"audio/mpeg": {}}}},
)
async def speak_as_host(
    episode_id: str,
    body: HostSpeakRequest,
    principal: Principal = Depends(get_principal),
):
    """Speak one line in a host's voice."""
    await require_episode_role(principal, episode_id, NB_VIEWER)
    episode = await _get_episode(episode_id)
    limits = get_voice_limits()
    speech = await podcast_qa.speak_as_host(
        episode, body.speaker, body.text, max_chars=limits.speak_max_chars
    )
    return Response(
        content=speech.audio, media_type=speech.content_type, headers=_NO_STORE
    )
