"""Timestamped audio/video citations: timing capture, storage, passage mapping
and the media endpoint (Range requests, uploads-folder containment)."""

from pathlib import Path
from types import SimpleNamespace
from typing import Any, AsyncIterator
from unittest.mock import AsyncMock, patch

import httpx
import pytest
import pytest_asyncio
from content_core.common import ExtractionOutput

from open_notebook.chat import media
from open_notebook.graphs import source as source_graph
from tests.memdb import memory_database

# ---------------------------------------------------------------------------
# Fakes
# ---------------------------------------------------------------------------

SEGMENTS: list[dict[str, Any]] = [
    {"start": 0.0, "end": 4.0, "text": "Welcome to the show about lighthouses."},
    {
        "start": 4.0,
        "end": 9.5,
        "text": "Today we talk about the keepers of Cape Verity,",
    },
    {
        "start": 9.5,
        "end": 15.0,
        "text": "who rotated every three months because of the rock.",
    },
    {
        "start": 15.0,
        "end": 21.0,
        "text": "The lamp burned whale oil until nineteen oh two.",
    },
]
FULL_TEXT = " ".join(s["text"] for s in SEGMENTS)


class FakeSttModel:
    """An Esperanto-like speech-to-text model returning timed segments."""

    def __init__(self, responses: dict[str, Any]):
        self.responses = responses

    async def atranscribe(self, audio_file):
        return self.responses[Path(audio_file).name]


def stt_response(segments, text=None):
    return SimpleNamespace(
        text=text if text is not None else " ".join(s["text"] for s in segments),
        segments=[SimpleNamespace(**s) for s in segments],
    )


# ---------------------------------------------------------------------------
# Segment normalisation and capture
# ---------------------------------------------------------------------------


def test_normalize_segments_accepts_objects_dicts_and_durations():
    raw = [
        {"text": " b ", "start": 5, "duration": 2.5},
        SimpleNamespace(text="a", start=1.0, end=2.0),
        {"text": "", "start": 3, "end": 4},  # no text: dropped
        {"text": "x", "start": "bad"},  # no time: dropped
        {"text": "neg", "start": -1, "end": 2},  # negative: dropped
    ]
    assert media.normalize_segments(raw) == [
        {"start": 1.0, "end": 2.0, "text": "a"},
        {"start": 5.0, "end": 7.5, "text": "b"},
    ]
    assert media.normalize_segments(None) == []
    assert media.normalize_segments("nope") == []


def test_youtube_entries_and_srt_fallback_become_segments():
    entries = [
        {"text": "hello there", "start": 0.0, "duration": 1.5},
        {"text": "general kenobi", "start": 1.5, "duration": 2.0},
    ]
    assert media.segments_from_youtube(entries) == [
        {"start": 0.0, "end": 1.5, "text": "hello there"},
        {"start": 1.5, "end": 3.5, "text": "general kenobi"},
    ]
    srt = (
        "1\n00:00:01,000 --> 00:00:02,500\nfirst line\n\n"
        "2\n00:01:02,250 --> 00:01:04,000\nsecond\nline two\n"
    )
    assert media.segments_from_youtube(srt) == [
        {"start": 1.0, "end": 2.5, "text": "first line"},
        {"start": 62.25, "end": 64.0, "text": "second line two"},
    ]


@pytest.mark.asyncio
async def test_capture_records_stt_responses_and_keeps_text_result():
    assert media.install_stt_segment_capture()
    from content_core.processors.media import audio as cc_audio

    response = stt_response(SEGMENTS[:2])
    model = FakeSttModel({"talk.mp3": response})
    # Outside a capture block: plain text, nothing recorded anywhere.
    assert await cc_audio._transcribe_segment("/x/talk.mp3", model) == response.text
    with media.capture_stt_segments() as calls:
        text = await cc_audio._transcribe_segment("/x/talk.mp3", model)
    assert text == response.text
    assert calls == [("/x/talk.mp3", response)]


def test_split_audio_chunks_are_shifted_by_their_offset():
    first = stt_response([{"start": 0, "end": 10, "text": "one"}])
    second = stt_response([{"start": 2, "end": 5, "text": "two"}])
    # Out of order on purpose: chunks finish concurrently.
    calls = [("/tmp/rec_002.mp3", second), ("/tmp/rec_001.mp3", first)]
    assert media.segments_from_stt_calls(calls, 900) == [
        {"start": 0.0, "end": 10.0, "text": "one"},
        {"start": 902.0, "end": 905.0, "text": "two"},
    ]
    # A chunk without segments: no timing rather than a wrong one.
    gap = [("/tmp/rec_001.mp3", first), ("/tmp/rec_002.mp3", stt_response([]))]
    assert media.segments_from_stt_calls(gap, 900) == []
    assert media.segments_from_stt_calls([], 900) == []


def test_timing_from_extraction_by_kind():
    youtube = ExtractionOutput(
        content="hi",
        identified_type="youtube",
        metadata={"transcript": [{"text": "hi", "start": 3.0, "duration": 1.0}]},
    )
    timing = media.timing_from_extraction(
        youtube, {"url": "https://www.youtube.com/watch?v=abcdefghijk"}, [], 900
    )
    assert timing == {
        "kind": "youtube",
        "segments": [{"start": 3.0, "end": 4.0, "text": "hi"}],
        "media_url": "https://www.youtube.com/watch?v=abcdefghijk",
    }
    video = ExtractionOutput(content="x", identified_type="video/*")
    calls = [("/tmp/a_audio.mp3", stt_response(SEGMENTS))]
    video_timing = media.timing_from_extraction(video, {}, calls, 900)
    assert video_timing is not None and video_timing["kind"] == "video"
    # Media without segments: empty, which clears stale timing.
    audio = ExtractionOutput(content="x", identified_type="audio/*")
    audio_timing = media.timing_from_extraction(audio, {}, [], 900)
    assert audio_timing is not None and audio_timing["segments"] == []
    # Not media at all.
    pdf = ExtractionOutput(content="x", identified_type="application/pdf")
    assert media.timing_from_extraction(pdf, {}, [], 900) is None


# ---------------------------------------------------------------------------
# content_process attaches timing; failures never break it
# ---------------------------------------------------------------------------


async def _run_content_process(state, extract):
    settings = SimpleNamespace(
        youtube_preferred_languages=None,
        default_content_processing_engine_url=None,
        default_content_processing_engine_doc=None,
        docling_ocr=None,
        docling_formulas=None,
        docling_vision=None,
        docling_vision_url=None,
        docling_vision_model=None,
        docling_vision_prompt=None,
    )
    with (
        patch.object(
            source_graph.ContentSettings,
            "get_instance",
            new=AsyncMock(return_value=settings),
        ),
        patch.object(
            source_graph.ModelManager,
            "get_defaults",
            new=AsyncMock(
                return_value=SimpleNamespace(default_speech_to_text_model=None)
            ),
        ),
        patch.object(source_graph, "extract_content", new=extract),
    ):
        return await source_graph.content_process({"content_state": state})  # type: ignore[typeddict-item]


@pytest.mark.asyncio
async def test_content_process_attaches_stt_timing(monkeypatch, tmp_path):
    monkeypatch.setattr(source_graph, "UPLOADS_FOLDER", str(tmp_path))
    from content_core.processors.media import audio as cc_audio

    model = FakeSttModel({"talk.mp3": stt_response(SEGMENTS)})

    async def fake_extract(**kwargs):
        # What content-core's transcribe_audio does for a short file.
        text = await cc_audio._transcribe_segment(kwargs["file_path"], model)
        return ExtractionOutput(content=text, identified_type="audio/*")

    result = await _run_content_process(
        {"file_path": str(tmp_path / "talk.mp3")}, fake_extract
    )
    timing = result["extraction"].metadata[media.EXTRACTION_TIMING_KEY]
    assert timing["kind"] == "audio"
    assert [s["start"] for s in timing["segments"]] == [0.0, 4.0, 9.5, 15.0]


@pytest.mark.asyncio
async def test_content_process_survives_a_timing_failure(monkeypatch, tmp_path):
    monkeypatch.setattr(source_graph, "UPLOADS_FOLDER", str(tmp_path))

    async def fake_extract(**kwargs):
        return ExtractionOutput(content="spoken words", identified_type="audio/*")

    with patch.object(
        source_graph, "timing_from_extraction", side_effect=RuntimeError("boom")
    ):
        result = await _run_content_process(
            {"file_path": str(tmp_path / "talk.mp3")}, fake_extract
        )
    assert result["extraction"].content == "spoken words"
    assert media.EXTRACTION_TIMING_KEY not in result["extraction"].metadata


@pytest.mark.asyncio
async def test_store_extraction_timing_never_raises_and_skips_non_media():
    with patch.object(media, "repo_query", AsyncMock(side_effect=RuntimeError("db"))):
        extraction = ExtractionOutput(
            content="x",
            metadata={
                media.EXTRACTION_TIMING_KEY: {"kind": "audio", "segments": SEGMENTS}
            },
        )
        await media.store_extraction_timing("source:a", extraction)  # no raise
    query = AsyncMock()
    with patch.object(media, "repo_query", query):
        await media.store_extraction_timing("source:a", ExtractionOutput(content="x"))
    query.assert_not_called()


# ---------------------------------------------------------------------------
# Storage round trip (embedded SurrealDB)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_store_and_read_timing_round_trip():
    async with memory_database() as db:
        await db.query("CREATE source:talk SET title = 'Talk', full_text = 'x';")
        await media.store_timing("source:talk", SEGMENTS, "audio")
        # Replacing keeps one record per source.
        await media.store_timing(
            "talk", SEGMENTS[:2], "youtube", "https://youtu.be/abcdefghijk"
        )
        timing = await media.timing_for_source("source:talk")
        assert timing is not None
        assert timing["kind"] == "youtube"
        assert timing["media_url"] == "https://youtu.be/abcdefghijk"
        assert len(timing["segments"]) == 2
        rows = await db.query("SELECT count() AS n FROM transcript_timing GROUP ALL;")
        assert rows[0]["n"] == 1

        stamps = await media.timestamps_for_passages(
            "source:talk", ["the keepers of Cape Verity", "nothing like it"]
        )
        assert stamps == [4.0, None]

        # Empty segments clear the record.
        await media.store_timing("source:talk", [], "audio")
        assert await media.timing_for_source("source:talk") is None
        assert await media.timestamps_for_passages("source:talk", ["a"]) == [None]


# ---------------------------------------------------------------------------
# Passage -> timestamp
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "passage,expected",
    [
        ("Welcome to the show", 0.0),
        # Different whitespace, case and punctuation.
        ("TODAY  we talk about\nthe keepers -- of Cape Verity", 4.0),
        # Starts across a segment boundary: the segment it begins in.
        ("Cape Verity, who rotated every three months", 4.0),
        # Chunk cut mid-word: the first word is a fragment.
        ("tated every three months because of the rock", 9.5),
        # One word wrong in the first eight.
        ("The lamp burned walrus oil until nineteen oh two", 15.0),
        ("Something never said on the show at all", None),
        ("", None),
    ],
)
def test_locate_passage(passage, expected):
    assert media.locate_passage(SEGMENTS, passage) == expected


def test_timestamp_for_offset_in_joined_full_text():
    offset = FULL_TEXT.index("who rotated")
    assert media.timestamp_for_offset(FULL_TEXT, SEGMENTS, offset) == 9.5
    assert media.timestamp_for_offset(FULL_TEXT, SEGMENTS, 0) == 0.0
    newline_joined = "\n".join(s["text"] for s in SEGMENTS)
    offset = newline_joined.index("lamp")
    assert media.timestamp_for_offset(newline_joined, SEGMENTS, offset) == 15.0
    assert media.timestamp_for_offset("", SEGMENTS, 0) is None
    assert media.timestamp_for_offset(FULL_TEXT, [], 0) is None


# ---------------------------------------------------------------------------
# API: timing and media endpoints
# ---------------------------------------------------------------------------


@pytest_asyncio.fixture
async def api(monkeypatch, tmp_path) -> AsyncIterator[tuple[httpx.AsyncClient, Path]]:
    uploads = tmp_path / "uploads"
    uploads.mkdir()
    outside = tmp_path / "outside.mp3"
    outside.write_bytes(b"secret")
    (uploads / "talk.mp3").write_bytes(bytes(range(256)) * 4)  # 1024 bytes
    (uploads / "notes.html").write_bytes(b"<script>alert(1)</script>")
    monkeypatch.setattr("api.routers.source_media.UPLOADS_FOLDER", str(uploads))
    async with memory_database() as db:
        await db.query(
            """
            CREATE source:talk SET title = 'Talk', full_text = $text,
                asset = {file_path: $talk};
            CREATE source:page SET title = 'Page', full_text = 'x',
                asset = {file_path: $html};
            CREATE source:escape SET title = 'Escape', full_text = 'x',
                asset = {file_path: $outside};
            CREATE source:dotdot SET title = 'Dotdot', full_text = 'x',
                asset = {file_path: $dotdot};
            CREATE source:text SET title = 'Text', full_text = 'plain';
            """,
            {
                "text": FULL_TEXT,
                "talk": str(uploads / "talk.mp3"),
                "html": str(uploads / "notes.html"),
                "outside": str(outside),
                "dotdot": str(uploads / ".." / "outside.mp3"),
            },
        )
        await media.store_timing("source:talk", SEGMENTS, "audio")
        from api.main import app

        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://test"
        ) as http:
            yield http, uploads


@pytest.mark.asyncio
async def test_timing_endpoint(api):
    client, _ = api
    response = await client.get("/api/sources/source:talk/timing")
    assert response.status_code == 200
    body = response.json()
    assert body["kind"] == "audio"
    assert len(body["segments"]) == 4
    assert body["timestamp"] is None

    start = FULL_TEXT.index("who rotated")
    end = start + 40
    response = await client.get(
        "/api/sources/talk/timing", params={"start": start, "end": end}
    )
    assert response.json()["timestamp"] == 9.5

    empty = (await client.get("/api/sources/source:text/timing")).json()
    assert empty["segments"] == [] and empty["kind"] is None
    assert (await client.get("/api/sources/source:ghost/timing")).status_code == 404


@pytest.mark.asyncio
async def test_media_endpoint_streams_with_ranges(api):
    client, uploads = api
    full = await client.get("/api/sources/source:talk/media")
    assert full.status_code == 200
    assert full.headers["content-type"] == "audio/mpeg"
    assert full.headers["accept-ranges"] == "bytes"
    assert full.headers["content-disposition"].startswith("inline")
    assert full.content == (uploads / "talk.mp3").read_bytes()

    part = await client.get(
        "/api/sources/source:talk/media", headers={"Range": "bytes=10-19"}
    )
    assert part.status_code == 206
    assert part.headers["content-range"] == "bytes 10-19/1024"
    assert part.content == bytes(range(10, 20))

    tail = await client.get(
        "/api/sources/source:talk/media", headers={"Range": "bytes=-4"}
    )
    assert tail.status_code == 206
    assert tail.content == bytes(range(252, 256))

    bad = await client.get(
        "/api/sources/source:talk/media", headers={"Range": "bytes=5000-6000"}
    )
    assert bad.status_code == 416


@pytest.mark.asyncio
async def test_media_endpoint_refuses_other_files(api):
    client, _ = api
    # Not audio/video: never served inline.
    assert (await client.get("/api/sources/source:page/media")).status_code == 415
    # Outside the uploads folder, directly or through "..".
    assert (await client.get("/api/sources/source:escape/media")).status_code == 403
    assert (await client.get("/api/sources/source:dotdot/media")).status_code == 403
    # No file at all / unknown source.
    assert (await client.get("/api/sources/source:text/media")).status_code == 404
    assert (await client.get("/api/sources/source:ghost/media")).status_code == 404


@pytest.mark.asyncio
async def test_media_endpoint_refuses_symlink_escape(api, tmp_path):
    client, uploads = api
    link = uploads / "link.mp3"
    link.symlink_to(tmp_path / "outside.mp3")
    from open_notebook.database.repository import repo_query

    await repo_query(
        "CREATE source:link SET title = 'L', full_text = 'x', asset = {file_path: $p};",
        {"p": str(link)},
    )
    assert (await client.get("/api/sources/source:link/media")).status_code == 403


def test_media_type_for():
    from api.routers.source_media import media_type_for

    assert media_type_for("a.MP3") == "audio/mpeg"
    assert media_type_for("a.m4a") == "audio/mp4"
    assert media_type_for("a.mp4") == "video/mp4"
    assert media_type_for("a.webm") == "video/webm"
    assert media_type_for("a.pdf") is None
    assert media_type_for("a.html") is None
    assert media_type_for("noext") is None
