"""Voice endpoints with fake speech models (ADR-040).

The fake models go through the same Esperanto hook a real one does
(`govern_model`), so the tests also cover local-only refusals and the
privacy ledger entries for audio.
"""

import os
from types import SimpleNamespace
from typing import Any, AsyncIterator, List, Optional
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
import pytest_asyncio

from open_notebook.observability import local_only
from open_notebook.observability.esperanto_hook import govern_model
from open_notebook.voice import recordings as recordings_module
from open_notebook.voice.limits import extension_for, get_voice_limits
from open_notebook.voice.podcast_qa import parse_host_lines
from open_notebook.voice.recordings import process_recording, transcript_text
from open_notebook.voice.speech import normalise_transcription
from tests.memdb import memory_database

LOCAL_URL = "http://127.0.0.1:8969/v1"
REMOTE_URL = "https://speech.example.com/v1"


class FakeSTT:
    """Answers every transcription with one or two segments."""

    provider = "openai-compatible"

    def __init__(self, base_url: str = LOCAL_URL, speakers: bool = True):
        self.base_url = base_url
        self.model_name = "fake-whisper"
        self.calls: List[Any] = []
        self.speakers = speakers

    def get_model_name(self) -> str:
        return self.model_name

    async def atranscribe(self, audio_file: Any, language: Optional[str] = None):
        name = getattr(audio_file, "name", "")
        self.calls.append((name, language))
        n = len(self.calls)
        return SimpleNamespace(
            text=f"hello {n} world {n}",
            language=language or "en",
            duration=10.0,
            segments=[
                SimpleNamespace(
                    text=f"hello {n}",
                    start=0.0,
                    end=4.0,
                    metadata={"speaker": 0} if self.speakers else None,
                ),
                SimpleNamespace(
                    text=f"world {n}",
                    start=4.0,
                    end=9.5,
                    metadata={"speaker": 1} if self.speakers else None,
                ),
            ],
        )

    def transcribe(self, audio_file: Any, language: Optional[str] = None):
        raise AssertionError("the async method must be used")


class FakeTTS:
    provider = "openai-compatible"

    def __init__(self, base_url: str = LOCAL_URL):
        self.base_url = base_url
        self.model_name = "fake-kokoro"
        self.calls: List[Any] = []

    def get_model_name(self) -> str:
        return self.model_name

    async def agenerate_speech(self, text: str, voice: str, **kwargs: Any):
        self.calls.append((text, voice))
        return SimpleNamespace(
            audio_data=b"ID3-fake-" + voice.encode(), content_type="audio/mpeg"
        )

    def generate_speech(self, text: str, voice: str, **kwargs: Any):
        raise AssertionError("the async method must be used")

    @property
    def available_voices(self):
        return {
            "af_bella": SimpleNamespace(
                id="af_bella", name="Bella", language_code="en-US", gender="FEMALE"
            )
        }


class FakeLLM:
    def __init__(self, reply: str):
        self.reply = reply
        self.calls: List[Any] = []

    async def ainvoke(self, messages: Any) -> Any:
        self.calls.append(messages)
        return SimpleNamespace(content=self.reply, response_metadata={})


def governed(model: Any, kind: str) -> Any:
    """What the Esperanto factory does to every model it builds."""
    return govern_model(model, kind, "openai_compatible")


@pytest_asyncio.fixture
async def client(tmp_path, monkeypatch) -> AsyncIterator[httpx.AsyncClient]:
    monkeypatch.setattr(recordings_module, "DATA_FOLDER", str(tmp_path / "data"))
    monkeypatch.setattr(recordings_module, "UPLOADS_FOLDER", str(tmp_path / "uploads"))
    async with memory_database() as db:
        await db.query(
            """
            CREATE notebook:nb SET name = 'Team', description = '';
            CREATE episode:ep SET name = 'Moon talk', episode_profile = {language: 'English'},
              speaker_profile = {name: 'duo', voice_model: NONE, speakers: [
                {name: 'Ada', voice_id: 'af_bella', backstory: 'astronomer', personality: 'curious'},
                {name: 'Ben', voice_id: 'am_adam', backstory: 'historian', personality: 'calm'}
              ]},
              briefing = 'b', content = 'Apollo 11 landed on the Moon on 20 July 1969.',
              transcript = {transcript: [{speaker: 'Ada', dialogue: 'Welcome.'}]},
              notebook = notebook:nb;
            """
        )
        from api.main import app

        submit = AsyncMock(return_value="command:job1")
        with (
            patch("api.routers.voice.CommandService.submit_command_job", submit),
            patch(
                "open_notebook.domain.notebook.submit_command",
                MagicMock(return_value="command:e"),
            ),
        ):
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as http:
                http.submit = submit  # type: ignore[attr-defined]
                yield http


def stt_patch(model: Any):
    return patch(
        "open_notebook.voice.speech.model_manager.get_speech_to_text",
        AsyncMock(side_effect=lambda **_: governed(model, "stt")),
    )


def tts_patch(model: Any):
    return patch(
        "open_notebook.voice.speech.model_manager.get_text_to_speech",
        AsyncMock(side_effect=lambda **_: governed(model, "tts")),
    )


# ------------------------------------------------------------------ units --


def test_extension_for_audio_types():
    assert extension_for("audio/webm;codecs=opus") == ".webm"
    assert extension_for("audio/mp4") == ".m4a"
    assert extension_for("application/octet-stream", "talk.MP3") == ".mp3"
    assert extension_for("text/plain", "notes.txt") == ""


def test_limits_fall_back_on_bad_values(monkeypatch):
    monkeypatch.setenv("OPEN_NOTEBOOK_VOICE_SPEAK_MAX_CHARS", "-3")
    monkeypatch.setenv("OPEN_NOTEBOOK_RECORDING_MAX_MINUTES", "30")
    limits = get_voice_limits()
    assert limits.speak_max_chars == 4000
    assert limits.recording_max_minutes == 30


def test_segments_are_offset_and_speakers_labelled():
    response = SimpleNamespace(
        text="a b",
        duration=5.0,
        segments=[
            SimpleNamespace(text="a", start=1.0, end=2.0, metadata={"speaker": 1})
        ],
    )
    result = normalise_transcription(response, offset=300.0)
    assert result.segments[0].as_dict() == {
        "start": 301.0,
        "end": 302.0,
        "text": "a",
        "speaker": "Speaker 2",
    }


def test_text_without_segments_becomes_one_segment():
    response = SimpleNamespace(text=" just text ", duration=None, segments=None)
    result = normalise_transcription(response, offset=10.0, fallback_duration=6.0)
    assert [s.as_dict() for s in result.segments] == [
        {"start": 10.0, "end": 16.0, "text": "just text", "speaker": None}
    ]


def test_transcript_text_has_timestamps():
    text = transcript_text(
        [
            {"start": 3725.2, "end": 3730, "text": "Ship it.", "speaker": "Speaker 1"},
            {"start": 3731, "end": 3732, "text": "Agreed.", "speaker": None},
        ]
    )
    assert text == "[01:02:05] Speaker 1: Ship it.\n[01:02:11] Agreed."


def test_host_lines_keep_to_the_hosts():
    lines = parse_host_lines(
        'Sure! {"lines": [{"speaker": "ada", "text": "Yes."}, '
        '{"speaker": "Zed", "text": "Back to it."}, {"speaker": "Ben", "text": ""}]}',
        ["Ada", "Ben"],
    )
    assert [(line.speaker, line.text) for line in lines] == [
        ("Ada", "Yes."),
        ("Ada", "Back to it."),
    ]
    fallback = parse_host_lines("No JSON here.", ["Ada", "Ben"])
    assert fallback[0].speaker == "Ada" and fallback[0].text == "No JSON here."


# ------------------------------------------------------------- endpoints --


@pytest.mark.asyncio
async def test_status_reports_missing_models_and_limits(client):
    body = (await client.get("/api/voice/status")).json()
    assert body["stt"] is None and body["tts"] is None
    assert body["local_only"] is False
    assert body["limits"]["part_seconds"] == 300


@pytest.mark.asyncio
async def test_transcribe_without_a_model_is_a_configuration_error(client):
    with patch(
        "open_notebook.voice.speech.model_manager.get_speech_to_text",
        AsyncMock(return_value=None),
    ):
        response = await client.post(
            "/api/voice/transcribe",
            files={"audio": ("clip.webm", b"\x1aE\xdf\xa3data", "audio/webm")},
        )
    assert response.status_code == 422
    assert "speech-to-text" in response.json()["detail"]


@pytest.mark.asyncio
async def test_transcribe_sends_audio_to_the_model_and_records_it(
    client, _isolated_observability
):
    stt = FakeSTT()
    with stt_patch(stt):
        response = await client.post(
            "/api/voice/transcribe",
            files={
                "audio": (
                    "clip.webm",
                    b"\x1aE\xdf\xa3" + b"x" * 100,
                    "audio/webm;codecs=opus",
                )
            },
            data={"language": "de"},
        )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["text"] == "hello 1 world 1"
    assert body["segments"][1]["speaker"] == "Speaker 2"
    assert stt.calls == [("clip.webm", "de")]
    events = [row for row in _isolated_observability if row["kind"] == "stt"]
    assert len(events) == 1
    assert events[0]["dest_host"] == "127.0.0.1"
    assert events[0]["feature"] == "voice_input"
    assert events[0]["bytes_sent"] == 104


@pytest.mark.asyncio
async def test_transcribe_refuses_non_audio_and_oversized_clips(client, monkeypatch):
    stt = FakeSTT()
    with stt_patch(stt):
        wrong = await client.post(
            "/api/voice/transcribe",
            files={"audio": ("notes.txt", b"hello", "text/plain")},
        )
        monkeypatch.setenv("OPEN_NOTEBOOK_VOICE_CLIP_MAX_MB", "0.0001")
        big = await client.post(
            "/api/voice/transcribe",
            files={"audio": ("clip.webm", b"x" * 2000, "audio/webm")},
        )
    assert wrong.status_code == 400
    assert big.status_code == 400
    assert stt.calls == []


@pytest.mark.asyncio
async def test_local_only_refuses_a_remote_speech_model(client, monkeypatch):
    monkeypatch.setenv(local_only.LOCAL_ONLY_ENV, "true")
    stt = FakeSTT(base_url=REMOTE_URL)
    with stt_patch(stt):
        response = await client.post(
            "/api/voice/transcribe",
            files={"audio": ("clip.webm", b"audio", "audio/webm")},
        )
    assert response.status_code == 422
    assert "speech.example.com" in response.json()["detail"]
    assert stt.calls == []


@pytest.mark.asyncio
async def test_speak_returns_audio_with_the_chosen_voice(
    client, _isolated_observability
):
    tts = FakeTTS()
    with tts_patch(tts):
        assert (
            await client.put("/api/voice/settings", json={"tts_voice": "af_bella"})
        ).json()["effective_voice"] == "af_bella"
        response = await client.post("/api/voice/speak", json={"text": "Hello there."})
        voices = (await client.get("/api/voice/voices")).json()
    assert response.status_code == 200
    assert response.headers["content-type"] == "audio/mpeg"
    assert response.headers["cache-control"] == "no-store"
    assert response.content == b"ID3-fake-af_bella"
    assert tts.calls == [("Hello there.", "af_bella")]
    assert voices[0]["id"] == "af_bella"
    assert any(row["kind"] == "tts" for row in _isolated_observability)


@pytest.mark.asyncio
async def test_speak_limits_the_text_length(client, monkeypatch):
    monkeypatch.setenv("OPEN_NOTEBOOK_VOICE_SPEAK_MAX_CHARS", "10")
    tts = FakeTTS()
    with tts_patch(tts):
        response = await client.post("/api/voice/speak", json={"text": "x" * 11})
    assert response.status_code == 400
    assert tts.calls == []


@pytest.mark.asyncio
async def test_meeting_recording_in_parts_becomes_source_and_note(client):
    created = await client.post(
        "/api/voice/recordings",
        json={"notebook_id": "notebook:nb", "title": "Weekly sync", "kind": "meeting"},
    )
    assert created.status_code == 200, created.text
    recording_id = created.json()["id"]

    # Second part first: parts may arrive out of order; resending replaces.
    for index, start in ((1, 300), (0, 0), (0, 0)):
        response = await client.put(
            f"/api/voice/recordings/{recording_id}/parts/{index}",
            files={"audio": (f"part{index}.webm", b"audio-part", "audio/webm")},
            data={"start_seconds": str(start), "duration_seconds": "300"},
        )
        assert response.status_code == 200, response.text
    assert response.json()["received_parts"] == [0, 1]
    assert response.json()["duration_seconds"] == 600

    finished = await client.post(
        f"/api/voice/recordings/{recording_id}/finish", json={"duration_seconds": 598}
    )
    assert finished.json()["status"] == "queued"
    client.submit.assert_awaited_once()  # type: ignore[attr-defined]
    late = await client.put(
        f"/api/voice/recordings/{recording_id}/parts/2",
        files={"audio": ("late.webm", b"audio", "audio/webm")},
        data={"start_seconds": "600"},
    )
    assert late.status_code == 409

    stt = FakeSTT()
    llm = FakeLLM("## Summary\nWe met.\n\n## Decisions\n- Ship [00:05:04]")
    with (
        stt_patch(stt),
        patch(
            "open_notebook.ai.provision.provision_langchain_model",
            AsyncMock(return_value=llm),
        ),
    ):
        recording = await process_recording(recording_id)

    assert recording.status == "done", recording.error_message
    assert [os.path.basename(name) for name, _ in stt.calls] == [
        "part-00000.webm",
        "part-00001.webm",
    ]
    from open_notebook.domain.notebook import Note, Source

    assert recording.source and recording.note
    source = await Source.get(recording.source)
    assert source.title == "Weekly sync"
    assert source.transcript_segments == [
        {"start": 0.0, "end": 4.0, "text": "hello 1", "speaker": "Speaker 1"},
        {"start": 4.0, "end": 9.5, "text": "world 1", "speaker": "Speaker 2"},
        {"start": 300.0, "end": 304.0, "text": "hello 2", "speaker": "Speaker 1"},
        {"start": 304.0, "end": 309.5, "text": "world 2", "speaker": "Speaker 2"},
    ]
    assert source.full_text
    assert source.full_text.splitlines()[2] == "[00:05:00] Speaker 1: hello 2"
    note = await Note.get(recording.note)
    assert note.content and note.content.startswith("## Summary")
    assert "[00:05:00] Speaker 1: hello 2" in str(llm.calls[0])

    listed = (await client.get("/api/voice/recordings?notebook_id=notebook:nb")).json()
    assert listed[0]["source_id"] == recording.source
    # The audio is gone once the source exists (auto-delete is the default).
    assert not recordings_module.recording_dir(recording_id).exists()


@pytest.mark.asyncio
async def test_failed_transcription_is_kept_and_can_be_retried(client):
    created = (
        await client.post(
            "/api/voice/recordings",
            json={"notebook_id": "notebook:nb", "title": "Memo", "kind": "note"},
        )
    ).json()
    await client.put(
        f"/api/voice/recordings/{created['id']}/parts/0",
        files={"audio": ("p.webm", b"audio", "audio/webm")},
        data={"start_seconds": "0", "duration_seconds": "5"},
    )
    await client.post(f"/api/voice/recordings/{created['id']}/finish", json={})

    failing = FakeSTT()
    failing.atranscribe = AsyncMock(side_effect=RuntimeError("connection refused"))  # type: ignore[method-assign]
    with stt_patch(failing):
        recording = await process_recording(created["id"])
    assert recording.status == "failed"
    assert recording.error_message

    retried = await client.post(f"/api/voice/recordings/{created['id']}/retry")
    assert retried.json()["status"] == "queued"
    with stt_patch(FakeSTT(speakers=False)):
        recording = await process_recording(created["id"])
    assert recording.status == "done"
    assert recording.note is None  # a voice note has no meeting notes


@pytest.mark.asyncio
async def test_recording_part_limits(client, monkeypatch):
    created = (
        await client.post(
            "/api/voice/recordings", json={"notebook_id": "notebook:nb", "title": "x"}
        )
    ).json()
    monkeypatch.setenv("OPEN_NOTEBOOK_RECORDING_MAX_MINUTES", "1")
    too_long = await client.put(
        f"/api/voice/recordings/{created['id']}/parts/0",
        files={"audio": ("p.webm", b"audio", "audio/webm")},
        data={"start_seconds": "0", "duration_seconds": "600"},
    )
    not_audio = await client.put(
        f"/api/voice/recordings/{created['id']}/parts/0",
        files={"audio": ("p.txt", b"text", "text/plain")},
        data={"start_seconds": "0"},
    )
    assert too_long.status_code == 400
    assert not_audio.status_code == 400
    missing = await client.post(
        "/api/voice/recordings", json={"notebook_id": "notebook:none", "title": "x"}
    )
    assert missing.status_code == 404


@pytest.mark.asyncio
async def test_uploaded_recording_is_queued(client, tmp_path):
    response = await client.post(
        "/api/voice/recordings/upload",
        files={"file": ("lecture.m4a", b"not-really-audio", "audio/mp4")},
        data={"notebook_id": "notebook:nb", "kind": "note"},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["title"] == "lecture"
    assert body["status"] == "queued"
    assert body["part_count"] == 1


@pytest.mark.asyncio
async def test_ask_the_hosts_answers_in_their_voices(client):
    llm = FakeLLM(
        '{"lines": [{"speaker": "Ben", "text": "It landed in July 1969."},'
        ' {"speaker": "Ada", "text": "Back to the episode!"}]}'
    )
    tts = FakeTTS()
    with (
        patch(
            "open_notebook.ai.provision.provision_langchain_model",
            AsyncMock(return_value=llm),
        ),
        tts_patch(tts),
    ):
        answer = await client.post(
            "/api/voice/podcasts/episode:ep/ask",
            json={"question": "When was Apollo 11?"},
        )
        assert answer.status_code == 200, answer.text
        lines = answer.json()["lines"]
        audio = await client.post(
            "/api/voice/podcasts/episode:ep/speak",
            json={"speaker": lines[0]["speaker"], "text": lines[0]["text"]},
        )
        stranger = await client.post(
            "/api/voice/podcasts/episode:ep/speak",
            json={"speaker": "Mallory", "text": "hi"},
        )
    assert [line["speaker"] for line in lines] == ["Ben", "Ada"]
    prompt = str(llm.calls[0])
    assert "Apollo 11 landed on the Moon" in prompt and "When was Apollo 11?" in prompt
    assert audio.status_code == 200
    assert tts.calls == [("It landed in July 1969.", "am_adam")]
    assert stranger.status_code == 400


@pytest.mark.asyncio
async def test_ask_the_hosts_for_a_missing_episode(client):
    response = await client.post(
        "/api/voice/podcasts/episode:nope/ask", json={"question": "Hi?"}
    )
    assert response.status_code == 404


def test_parse_duration_reads_ffmpeg_output():
    from open_notebook.voice.audio_tools import parse_duration

    assert parse_duration("  Duration: 01:02:03.50, start: 0") == 3723.5
    assert parse_duration("no duration here") is None


@pytest.mark.asyncio
async def test_split_audio_cuts_a_long_file(tmp_path):
    import asyncio

    from open_notebook.voice.audio_tools import find_ffmpeg, split_audio

    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        pytest.skip("ffmpeg is not available")
    source = tmp_path / "tone.wav"
    process = await asyncio.create_subprocess_exec(
        ffmpeg,
        "-loglevel",
        "error",
        "-f",
        "lavfi",
        "-i",
        "sine=frequency=440:duration=5",
        str(source),
    )
    assert await process.wait() == 0
    pieces = await split_audio(str(source), 2, str(tmp_path / "pieces"))
    assert pieces is not None
    assert [piece.start for piece in pieces] == [0.0, 2.0, 4.0]
    assert pieces[-1].duration == pytest.approx(1.0, abs=0.2)
