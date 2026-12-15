import time
from typing import Optional

from loguru import logger
from surreal_commands import CommandInput, CommandOutput, command

from open_notebook.exceptions import NotFoundError
from open_notebook.voice.recordings import process_recording


class ProcessRecordingInput(CommandInput):
    recording_id: str


class ProcessRecordingOutput(CommandOutput):
    success: bool
    recording_id: str
    processing_time: float
    source_id: Optional[str] = None
    note_id: Optional[str] = None
    error_message: Optional[str] = None


# One attempt: process_recording stores every failure on the recording, and
# "Try again" in the UI is the explicit retry. Parts already transcribed are
# not sent to the speech-to-text model again.
@command("process_voice_recording", app="open_notebook", retry={"max_attempts": 1})
async def process_voice_recording_command(
    input_data: ProcessRecordingInput,
) -> ProcessRecordingOutput:
    start_time = time.time()
    try:
        recording = await process_recording(input_data.recording_id)
    except NotFoundError as e:
        logger.info(f"Recording {input_data.recording_id} is gone: {e}")
        return ProcessRecordingOutput(
            success=False,
            recording_id=input_data.recording_id,
            processing_time=time.time() - start_time,
            error_message=str(e),
        )
    return ProcessRecordingOutput(
        success=recording.status == "done",
        recording_id=input_data.recording_id,
        processing_time=time.time() - start_time,
        source_id=recording.source,
        note_id=recording.note,
        error_message=recording.error_message,
    )
