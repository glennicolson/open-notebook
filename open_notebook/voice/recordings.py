"""Recordings made in the browser or uploaded, turned into sources.

A browser recording arrives in parts while it runs: the browser stops and
restarts its recorder every few minutes, so each part is a complete audio
file with its own start time (ADR-040). Nothing has to be stitched or
re-encoded to transcribe it, and a dropped connection loses at most the part
in flight. An uploaded file is stored as a single part and cut into pieces
with ffmpeg when it is too long to send whole.

When the recording ends, the ``process_voice_recording`` job transcribes the
parts in order, makes a source whose text is the timestamped transcript (and
whose ``transcript_segments`` keep each passage's start, end and speaker),
and for a meeting writes the summary, decisions and action items as a note.
"""

import asyncio
import os
import re
import shutil
from pathlib import Path
from typing import Any, ClassVar, Dict, List, Literal, Optional

from ai_prompter import Prompter
from langchain_core.messages import HumanMessage, SystemMessage
from loguru import logger
from pydantic import Field, field_validator

from open_notebook.ai.models import DefaultModels
from open_notebook.config import DATA_FOLDER, UPLOADS_FOLDER
from open_notebook.database.repository import ensure_record_id, repo_query
from open_notebook.domain.base import ObjectModel
from open_notebook.extraction.transcripts import clean_transcript_segments
from open_notebook.domain.content_settings import ContentSettings
from open_notebook.domain.notebook import Asset, Note, Source
from open_notebook.exceptions import (
    ConflictError,
    InvalidInputError,
    NotFoundError,
    OpenNotebookError,
)
from open_notebook.observability.context import usage_scope
from open_notebook.utils import clean_thinking_content
from open_notebook.utils.error_classifier import classify_error
from open_notebook.utils.text_utils import extract_text_content
from open_notebook.voice.audio_tools import find_ffmpeg, probe_duration, split_audio
from open_notebook.voice.limits import VoiceLimits, extension_for, get_voice_limits
from open_notebook.voice.settings import get_voice_settings
from open_notebook.voice.speech import get_stt_model, transcribe_file

RecordingKind = Literal["meeting", "note"]
RecordingStatus = Literal["recording", "queued", "processing", "done", "failed"]

#: Characters of transcript handed to the summary model.
SUMMARY_MAX_CHARS = 400_000
#: Slack on top of the recording length limit, for parts that run a little long.
_DURATION_SLACK_SECONDS = 60


def _unique_upload_path(filename: str) -> str:
    """A new, empty file in the uploads folder named after ``filename``."""
    folder = Path(UPLOADS_FOLDER).resolve()
    folder.mkdir(parents=True, exist_ok=True)
    stem, suffix = Path(filename).stem, Path(filename).suffix
    counter = 0
    while True:
        name = filename if counter == 0 else f"{stem} ({counter}){suffix}"
        candidate = folder / name
        try:
            candidate.touch(exist_ok=False)
            return str(candidate)
        except FileExistsError:
            counter += 1


def recordings_folder() -> str:
    folder = os.path.join(DATA_FOLDER, "recordings")
    os.makedirs(folder, exist_ok=True)
    return folder


def _folder_key(recording_id: str) -> str:
    key = str(recording_id).split(":", 1)[-1]
    key = re.sub(r"[^A-Za-z0-9_-]", "", key)
    if not key:
        raise InvalidInputError("Invalid recording id")
    return key


def recording_dir(recording_id: str) -> Path:
    root = Path(recordings_folder()).resolve()
    path = (root / _folder_key(recording_id)).resolve()
    if path.parent != root:
        raise InvalidInputError("Invalid recording id")
    return path


class VoiceRecording(ObjectModel):
    table_name: ClassVar[str] = "voice_recording"
    nullable_fields: ClassVar[set[str]] = {"error_message", "progress"}

    title: str
    kind: RecordingKind = "meeting"
    status: RecordingStatus = "recording"
    notebook: Optional[str] = None
    language: Optional[str] = None
    mime_type: Optional[str] = None
    parts: List[Dict[str, Any]] = Field(default_factory=list)
    bytes: int = 0
    duration_seconds: Optional[float] = None
    source: Optional[str] = None
    note: Optional[str] = None
    command: Optional[str] = None
    progress: Optional[Dict[str, Any]] = None
    error_message: Optional[str] = None
    created_by: Optional[str] = None

    def _prepare_save_data(self) -> Dict[str, Any]:
        data = super()._prepare_save_data()
        for key in ("notebook", "source", "note"):
            if data.get(key):
                data[key] = ensure_record_id(data[key])
        return data

    @field_validator("notebook", "source", "note", mode="before")
    @classmethod
    def _record_link_as_text(cls, value: Any) -> Any:
        # Record links come back from the database as RecordIDs.
        return str(value) if value is not None else None


async def create_recording(
    *,
    title: str,
    kind: RecordingKind,
    notebook_id: str,
    language: Optional[str] = None,
    mime_type: Optional[str] = None,
    created_by: Optional[str] = None,
) -> VoiceRecording:
    from open_notebook.domain.notebook import Notebook

    await Notebook.get(notebook_id)  # NotFoundError for a missing notebook
    recording = VoiceRecording(
        title=(title or "").strip()[:200] or "Recording",
        kind=kind,
        notebook=notebook_id,
        language=(language or "").strip()[:20] or None,
        mime_type=mime_type,
        created_by=created_by,
    )
    await recording.save()
    return recording


def _max_parts(limits: VoiceLimits) -> int:
    per_recording = (limits.recording_max_minutes * 60) // max(1, limits.part_seconds)
    # Parts may be cut short (pause, a lost connection), so allow some extra.
    return int(per_recording * 2 + 8)


def _write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "wb") as handle:
        handle.write(data)
    os.replace(tmp, path)


async def add_part(
    recording: VoiceRecording,
    *,
    index: int,
    data: bytes,
    content_type: str,
    filename: str = "",
    start_seconds: float,
    duration_seconds: Optional[float],
    limits: Optional[VoiceLimits] = None,
) -> VoiceRecording:
    """Store one part of a recording that is still running. Sending the same
    index again replaces that part, so the browser can resend after a
    failed upload."""
    limits = limits or get_voice_limits()
    if recording.status != "recording":
        raise ConflictError("This recording has already ended")
    if not data:
        raise InvalidInputError("The recording part is empty")
    if len(data) > limits.part_max_bytes:
        raise InvalidInputError(
            f"A recording part may be at most "
            f"{limits.part_max_bytes // (1024 * 1024)} MB"
        )
    if index < 0 or index >= _max_parts(limits):
        raise InvalidInputError("Too many parts for one recording")
    extension = extension_for(content_type, filename)
    if not extension:
        raise InvalidInputError("The recording part is not a supported audio type")
    start = max(0.0, float(start_seconds))
    duration = float(duration_seconds) if duration_seconds else None
    end = start + (duration or 0.0)
    if end > limits.recording_max_minutes * 60 + _DURATION_SLACK_SECONDS:
        raise InvalidInputError(
            f"Recordings are limited to {limits.recording_max_minutes} minutes"
        )

    name = f"part-{index:05d}{extension}"
    await asyncio.to_thread(_write, recording_dir(str(recording.id)) / name, data)

    parts = [part for part in recording.parts if part.get("index") != index]
    parts.append(
        {
            "index": index,
            "file": name,
            "start": round(start, 3),
            "duration": round(duration, 3) if duration else None,
            "bytes": len(data),
            "mime_type": content_type,
        }
    )
    parts.sort(key=lambda part: int(part["index"]))
    recording.parts = parts
    recording.bytes = sum(int(part.get("bytes") or 0) for part in parts)
    recording.duration_seconds = max(
        (float(p["start"]) + float(p.get("duration") or 0.0) for p in parts),
        default=0.0,
    )
    if not recording.mime_type:
        recording.mime_type = content_type
    await recording.save()
    return recording


async def add_uploaded_file(
    recording: VoiceRecording,
    *,
    temp_path: str,
    content_type: str,
    filename: str = "",
    limits: Optional[VoiceLimits] = None,
) -> VoiceRecording:
    """Make an uploaded recording file (already written to ``temp_path``)
    the recording's only part. The file is moved, not copied."""
    limits = limits or get_voice_limits()
    extension = extension_for(content_type, filename)
    if not extension:
        Path(temp_path).unlink(missing_ok=True)
        raise InvalidInputError("The file is not a supported audio or video type")
    size = os.path.getsize(temp_path)
    name = f"part-00000{extension}"
    target = recording_dir(str(recording.id)) / name
    target.parent.mkdir(parents=True, exist_ok=True)
    await asyncio.to_thread(shutil.move, temp_path, target)
    duration = await probe_duration(str(target))
    if (
        duration
        and duration > limits.recording_max_minutes * 60 + _DURATION_SLACK_SECONDS
    ):
        await asyncio.to_thread(shutil.rmtree, target.parent, ignore_errors=True)
        raise InvalidInputError(
            f"Recordings are limited to {limits.recording_max_minutes} minutes"
        )
    recording.parts = [
        {
            "index": 0,
            "file": name,
            "start": 0.0,
            "duration": round(duration, 3) if duration else None,
            "bytes": size,
            "mime_type": content_type,
            "uploaded": True,
        }
    ]
    recording.bytes = size
    recording.duration_seconds = duration
    recording.mime_type = content_type
    await recording.save()
    return recording


def _hms(seconds: float) -> str:
    total = int(max(0.0, seconds))
    return f"{total // 3600:02d}:{(total % 3600) // 60:02d}:{total % 60:02d}"


def transcript_text(segments: List[Dict[str, Any]]) -> str:
    """The source's text: one line per passage, '[hh:mm:ss] Speaker: text'."""
    lines = []
    for segment in segments:
        speaker = segment.get("speaker")
        prefix = f"[{_hms(float(segment.get('start') or 0.0))}]"
        if speaker:
            prefix = f"{prefix} {speaker}:"
        lines.append(f"{prefix} {segment.get('text', '').strip()}")
    return "\n".join(lines)


async def _part_segments(
    recording: VoiceRecording,
    part: Dict[str, Any],
    *,
    stt: Any,
    language: Optional[str],
    limits: VoiceLimits,
) -> List[Dict[str, Any]]:
    folder = recording_dir(str(recording.id))
    path = folder / str(part["file"])
    if not path.exists():
        raise NotFoundError(f"Recording part {part['index']} is missing on disk")
    start = float(part.get("start") or 0.0)
    duration = part.get("duration")
    too_long = (
        duration is None or float(duration) > limits.stt_chunk_seconds * 1.1
    ) and part.get("uploaded")
    too_big = int(part.get("bytes") or 0) > limits.part_max_bytes
    if too_long or too_big:
        pieces = await split_audio(
            str(path), limits.stt_chunk_seconds, str(folder / f"pieces-{part['index']}")
        )
        if pieces:
            segments: List[Dict[str, Any]] = []
            for piece in pieces:
                result = await transcribe_file(
                    piece.path,
                    language=language,
                    offset=start + piece.start,
                    duration=piece.duration,
                    model=stt,
                )
                segments.extend(segment.as_dict() for segment in result.segments)
            return segments
        logger.info(
            f"Sending recording part {part['index']} whole (ffmpeg unavailable)"
        )
    result = await transcribe_file(
        str(path),
        language=language,
        offset=start,
        duration=float(duration) if duration else None,
        model=stt,
    )
    return [segment.as_dict() for segment in result.segments]


async def summarize_meeting(title: str, transcript: str) -> str:
    if len(transcript) > SUMMARY_MAX_CHARS:
        transcript = transcript[:SUMMARY_MAX_CHARS] + "\n[… transcript truncated …]"
    from open_notebook.ai.provision import provision_langchain_model

    system = Prompter(prompt_template="voice/meeting_summary").render(
        data={"title": title, "transcript": transcript}
    )
    messages = [
        SystemMessage(content=system),
        HumanMessage(content="Write the meeting notes now."),
    ]
    try:
        model = await provision_langchain_model(
            system, None, "transformation", max_tokens=4096
        )
        response = await model.ainvoke(messages)
    except OpenNotebookError:
        raise
    except Exception as e:
        exc_class, message = classify_error(e)
        raise exc_class(message) from e
    content = clean_thinking_content(extract_text_content(response.content)).strip()
    if not content:
        raise InvalidInputError("The model returned empty meeting notes")
    return content


async def _keep_audio(recording: VoiceRecording) -> Optional[str]:
    """Copy the recording into the uploads folder as one file, so the source
    can offer it for download. Returns its path, or None when it cannot be
    made into one file (several parts and no ffmpeg)."""
    folder = recording_dir(str(recording.id))
    parts = [folder / str(part["file"]) for part in recording.parts]
    parts = [path for path in parts if path.exists()]
    if not parts:
        return None
    base = re.sub(r"[^\w\- ]", "", recording.title).strip()[:60] or "recording"
    if len(parts) == 1:
        target = await asyncio.to_thread(
            _unique_upload_path, f"{base}{parts[0].suffix}"
        )
        await asyncio.to_thread(shutil.copyfile, parts[0], target)
        return target
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        return None
    listing = folder / "parts.txt"
    listing.write_text(
        "".join(f"file '{path.name}'\n" for path in parts), encoding="utf-8"
    )
    target = await asyncio.to_thread(_unique_upload_path, f"{base}.mp3")
    process = await asyncio.create_subprocess_exec(
        ffmpeg,
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-f",
        "concat",
        "-safe",
        "0",
        "-i",
        str(listing),
        "-vn",
        "-ac",
        "1",
        "-b:a",
        "64k",
        target,
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.DEVNULL,
    )
    if await process.wait() != 0:
        Path(target).unlink(missing_ok=True)
        return None
    return target


async def _embed_if_configured(source: Source) -> None:
    try:
        settings: Any = await ContentSettings.get_instance()
        if settings.default_embedding_option == "never":
            return
        defaults = await DefaultModels.get_instance()
        if not defaults.default_embedding_model:
            return
        await source.vectorize()
    except Exception as e:
        logger.warning(f"Could not queue embedding for {source.id}: {e}")


async def process_recording(recording_id: str) -> VoiceRecording:
    """Transcribe a finished recording and turn it into a source (and, for a
    meeting, a note). Every failure ends up on the record as ``failed`` with
    a readable message. Parts already transcribed by an earlier attempt are
    not sent again."""
    recording = await VoiceRecording.get(recording_id)
    if recording.status == "done":
        return recording
    limits = get_voice_limits()
    try:
        if not recording.parts:
            raise InvalidInputError("The recording has no audio")
        if not recording.notebook:
            raise InvalidInputError("The recording has no notebook")
        recording.status = "processing"
        recording.error_message = None
        recording.progress = {"done": 0, "total": len(recording.parts)}
        await recording.save()

        settings = await get_voice_settings()
        language = recording.language or settings.get("stt_language")
        stt = await get_stt_model()
        with usage_scope(feature="voice_recording", notebook_id=recording.notebook):
            # Index into recording.parts each time: save() replaces the list.
            for position in range(len(recording.parts)):
                part = recording.parts[position]
                if part.get("segments") is None:
                    segments_for_part = await _part_segments(
                        recording, part, stt=stt, language=language, limits=limits
                    )
                    recording.parts[position] = {
                        **part,
                        "segments": segments_for_part,
                    }
                    recording.progress = {
                        "done": position + 1,
                        "total": len(recording.parts),
                    }
                    await recording.save()

            segments: List[Dict[str, Any]] = [
                segment
                for part in recording.parts
                for segment in (part.get("segments") or [])
            ]
            segments.sort(key=lambda segment: float(segment.get("start") or 0.0))
            if not any(str(segment.get("text", "")).strip() for segment in segments):
                raise InvalidInputError("No speech was recognised in the recording")
            text = transcript_text(segments)

            if not recording.source:
                source = Source(
                    title=recording.title,
                    topics=[],
                    full_text=text,
                    transcript_segments=clean_transcript_segments(segments),
                )
                content_settings: Any = await ContentSettings.get_instance()
                if content_settings.auto_delete_files != "yes":
                    kept = await _keep_audio(recording)
                    if kept:
                        source.asset = Asset(file_path=kept)
                await source.save()
                await source.add_to_notebook(recording.notebook)
                recording.source = str(source.id)
                await recording.save()
                await _embed_if_configured(source)

            if recording.kind == "meeting" and not recording.note:
                try:
                    notes = await summarize_meeting(recording.title, text)
                except OpenNotebookError as e:
                    # The transcript is saved; say why the notes are missing.
                    recording.error_message = f"Transcript saved; no notes: {e}"
                else:
                    note = Note(
                        title=f"{recording.title}: meeting notes",
                        note_type="ai",
                        content=notes,
                    )
                    await note.save()
                    await note.add_to_notebook(recording.notebook)
                    recording.note = str(note.id)

        recording.status = "done"
        await recording.save()
        await asyncio.to_thread(
            shutil.rmtree, recording_dir(str(recording.id)), ignore_errors=True
        )
    except Exception as e:
        message = str(e) if isinstance(e, OpenNotebookError) else classify_error(e)[1]
        logger.error(f"Recording {recording_id} failed: {e}")
        recording.status = "failed"
        recording.error_message = message
        await recording.save()
    return recording


async def delete_recording(recording: VoiceRecording) -> None:
    """Remove a recording and its audio. The source and note it produced
    stay; they belong to the notebook now."""
    await asyncio.to_thread(
        shutil.rmtree, recording_dir(str(recording.id)), ignore_errors=True
    )
    await recording.delete()


async def list_recordings(notebook_id: Optional[str] = None) -> List[VoiceRecording]:
    if notebook_id:
        rows = await repo_query(
            "SELECT * FROM voice_recording WHERE notebook = $notebook "
            "ORDER BY created DESC LIMIT 50",
            {"notebook": ensure_record_id(notebook_id)},
        )
    else:
        rows = await repo_query(
            "SELECT * FROM voice_recording ORDER BY created DESC LIMIT 50"
        )
    return [VoiceRecording(**row) for row in rows]
