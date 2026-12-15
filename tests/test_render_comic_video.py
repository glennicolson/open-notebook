"""Comic page and narrated-video rendering (Pillow drawing, ffmpeg assembly)."""

import io
import re
import stat
import wave
from pathlib import Path
from typing import List, Optional, Tuple

import pytest
from PIL import Image

from open_notebook.artifacts.render import video
from open_notebook.artifacts.render.comic import (
    MAX_PANELS,
    PAGE_WIDTH,
    panel_prompt,
    render_comic,
)
from open_notebook.artifacts.render.video import (
    FORMATS,
    audio_duration_hint,
    build_video,
    ffmpeg_path,
    render_slide_frame,
    render_title_frame,
)
from open_notebook.exceptions import (
    ConfigurationError,
    ExternalServiceError,
    InvalidInputError,
)

LONG = "Supercalifragilisticexpialidocious-and-then-some " * 40


def _png(color: Tuple[int, int, int], size: Tuple[int, int] = (300, 200)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", size, color).save(buffer, format="PNG")
    return buffer.getvalue()


def _comic(count: int) -> dict:
    return {
        "title": "The Moon Landing",
        "style": "bold ink lines, flat retro colours",
        "characters": [
            {"name": "Ada", "description": "a tall engineer with a red scarf"},
            {"name": "Bo", "description": "a small robot with one blue eye"},
            {"name": "Cy", "description": "an old astronaut with a grey beard"},
        ],
        "panels": [
            {
                "scene": f"Scene {i}: Ada looks at the sky while Bo beeps.",
                "caption": "Houston, 1969." if i % 2 == 0 else LONG,
                "dialogue": [
                    {"speaker": "Ada", "text": "We did it!"},
                    {"speaker": "Bo", "text": LONG if i == 1 else "Beep."},
                    {"speaker": None, "text": 42},
                    "not a dict",
                ],
            }
            for i in range(count)
        ],
    }


def _pdf_pages(pdf: bytes) -> int:
    return len(re.findall(rb"/Type ?/Page\b(?!s)", pdf))


def _decode(data: bytes) -> Image.Image:
    image = Image.open(io.BytesIO(data))
    image.load()
    return image


class TestComic:
    def test_renders_page_and_pdf_with_bad_images(self):
        data = _comic(7)
        images: List[Optional[bytes]] = [
            _png((200, 30, 30)),
            _png((30, 200, 30), (900, 300)),
            _png((30, 30, 200), (100, 900)),
            None,
            b"this is not an image",
        ]  # the last two panels have no image entry at all
        page, pdf = render_comic(data, images)
        image = _decode(page)
        assert image.format == "PNG"
        assert image.width == PAGE_WIDTH
        assert image.height > 4 * 600  # 4 rows
        assert pdf.startswith(b"%PDF")
        assert _pdf_pages(pdf) == 2  # 4 rows -> 3 rows + 1 row

    def test_pdf_page_count(self):
        assert _pdf_pages(render_comic(_comic(6), [])[1]) == 1
        assert _pdf_pages(render_comic(_comic(12), [])[1]) == 2
        assert _pdf_pages(render_comic(_comic(1), [])[1]) == 1

    def test_caps_panels_and_rejects_empty(self):
        page, _ = render_comic(_comic(MAX_PANELS + 5), [])
        rows = (MAX_PANELS + 1) // 2
        assert _decode(page).height < 300 + rows * 700
        with pytest.raises(InvalidInputError):
            render_comic({"title": "x", "panels": []}, [])
        with pytest.raises(InvalidInputError):
            render_comic("garbage", [])  # type: ignore[arg-type]

    def test_tolerates_junk_fields(self):
        data = {
            "title": ["not", "a", "string"],
            "panels": [None, {"scene": 5, "dialogue": "nope", "caption": {}}],
        }
        page, pdf = render_comic(data, [None, None])
        assert _decode(page).width == PAGE_WIDTH
        assert pdf.startswith(b"%PDF")

    def test_panel_prompt_keeps_characters_consistent(self):
        data = _comic(1)
        panel = {
            "scene": "A quiet control room at night.",
            "dialogue": [{"speaker": "Ada", "text": "Look."}],
        }
        prompt = panel_prompt(data, panel)
        assert "bold ink lines, flat retro colours" in prompt
        assert "a tall engineer with a red scarf" in prompt
        assert "a small robot" not in prompt
        assert "grey beard" not in prompt
        assert "A quiet control room at night" in prompt
        assert "no speech bubbles" in prompt
        assert "no lettering" in prompt

    def test_panel_prompt_includes_named_characters_and_is_capped(self):
        data = _comic(1)
        data["characters"].append({"name": "Dee", "description": "x" * 5000})
        panel = {"scene": "Bo rolls past Dee. " + "y" * 5000, "dialogue": []}
        prompt = panel_prompt(data, panel)
        assert "a small robot with one blue eye" in prompt
        assert "a tall engineer" not in prompt
        assert len(prompt) <= 1500
        assert prompt.endswith("no captions.")
        assert panel_prompt({}, {}).endswith("no captions.")


class TestFrames:
    @pytest.mark.parametrize("name", sorted(FORMATS))
    def test_frames_have_format_size(self, name):
        size = FORMATS[name]
        deck = {"title": "Moon landings", "subtitle": "What happened in 1969"}
        title = _decode(render_title_frame(deck, size))
        assert title.size == size
        slide = {
            "title": "Why the Moon",
            "bullets": ["Close to Earth", "Political race", "Science"],
        }
        frame = _decode(render_slide_frame(slide, 3, 8, deck["title"], size))
        assert frame.size == size
        # The background is the dark design colour.
        assert frame.convert("RGB").getpixel((size[0] - 5, size[1] // 2)) == (
            22,
            24,
            29,
        )

    @pytest.mark.parametrize("name", sorted(FORMATS))
    def test_long_and_junk_content_does_not_crash(self, name):
        size = FORMATS[name]
        slide = {
            "title": LONG,
            "bullets": [LONG] * 20 + [None, 7, {"x": 1}],
            "narration": LONG,
        }
        frame = _decode(render_slide_frame(slide, 1, 1, LONG, size))
        assert frame.size == size
        assert _decode(render_slide_frame({}, 2, 2, "", size)).size == size
        assert _decode(render_title_frame({"title": LONG * 3}, size)).size == size
        assert _decode(render_slide_frame("junk", 1, 1, "", (320, 180))).size == (  # type: ignore[arg-type]
            320,
            180,
        )

    def test_audio_duration_hint(self):
        assert audio_duration_hint("word " * 150) == pytest.approx(60.0)
        assert audio_duration_hint("") == 2.0
        assert audio_duration_hint("word " * 300, words_per_minute=0) == 120.0


def _silent_wav(path: Path, seconds: float = 1.0, rate: int = 16000) -> Path:
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(b"\x00\x00" * int(rate * seconds))
    return path


def _script(path: Path, body: str) -> str:
    path.write_text("#!/bin/sh\n" + body + "\n")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return str(path)


class TestBuildVideo:
    @pytest.mark.asyncio
    @pytest.mark.skipif(ffmpeg_path() is None, reason="ffmpeg is not available")
    async def test_builds_mp4(self, tmp_path):
        size = (320, 180)
        frames = []
        for number in range(2):
            frame = tmp_path / f"frame {number}.png"
            frame.write_bytes(
                render_slide_frame(
                    {"title": f"Slide {number}", "bullets": ["a", "b"]},
                    number + 1,
                    2,
                    "Deck",
                    size,
                )
            )
            frames.append(frame)
        audio = _silent_wav(tmp_path / "narration's 1.wav")
        progress: List[Tuple[int, int]] = []

        async def on_progress(done: int, total: int) -> None:
            progress.append((done, total))

        output = tmp_path / "out dir" / "video.mp4"
        duration = await build_video(
            frames, [audio, None], output, size=size, on_progress=on_progress
        )
        data = output.read_bytes()
        assert data[4:8] == b"ftyp"
        assert 4.8 < duration < 7.5  # ~1.6 s narrated + ~4 s silent
        assert progress == [(1, 2), (2, 2)]
        # Only the video is left next to the output: segments are cleaned up.
        assert [p.name for p in output.parent.iterdir()] == ["video.mp4"]

    @pytest.mark.asyncio
    async def test_failing_ffmpeg_raises(self, tmp_path, monkeypatch):
        fake = _script(tmp_path / "ffmpeg", 'echo "boom: encoder exploded" >&2\nexit 1')
        monkeypatch.setattr(video, "ffmpeg_path", lambda: fake)
        frame = tmp_path / "f.png"
        frame.write_bytes(_png((0, 0, 0)))
        output = tmp_path / "out" / "v.mp4"
        with pytest.raises(ExternalServiceError) as caught:
            await build_video([frame], [None], output, size=(320, 180))
        assert "boom: encoder exploded" in str(caught.value)
        assert len(str(caught.value)) < 700
        assert not output.exists()
        assert list(output.parent.iterdir()) == []

    @pytest.mark.asyncio
    async def test_hanging_ffmpeg_is_killed(self, tmp_path, monkeypatch):
        fake = _script(tmp_path / "ffmpeg", "exec sleep 30")
        monkeypatch.setattr(video, "ffmpeg_path", lambda: fake)
        frame = tmp_path / "f.png"
        frame.write_bytes(_png((0, 0, 0)))
        with pytest.raises(ExternalServiceError, match="timed out"):
            await build_video(
                [frame], [None], tmp_path / "v.mp4", size=(320, 180), timeout=0.5
            )

    @pytest.mark.asyncio
    async def test_missing_ffmpeg_is_a_configuration_error(self, tmp_path, monkeypatch):
        monkeypatch.setattr(video, "ffmpeg_path", lambda: None)
        frame = tmp_path / "f.png"
        frame.write_bytes(_png((0, 0, 0)))
        with pytest.raises(ConfigurationError, match="ffmpeg"):
            await build_video([frame], [None], tmp_path / "v.mp4", size=(320, 180))
        with pytest.raises(InvalidInputError):
            await build_video([], [], tmp_path / "v.mp4", size=(320, 180))
