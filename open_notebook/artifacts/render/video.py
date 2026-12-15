"""Draw the frames of a narrated slide video and assemble them with ffmpeg.

The model writes a deck (title, subtitle, slides with bullets and narration).
Each slide becomes a still PNG frame; each frame is encoded as an MP4 segment
that lasts as long as its narration audio (or a silent fallback), and the
segments are joined into one MP4.

ffmpeg comes from ``imageio-ffmpeg`` (which ships a static binary) or the
system ``PATH``. Every ffmpeg call runs through ``asyncio`` with a deadline;
a process that overruns it is killed.
"""

from __future__ import annotations

import asyncio
import io
import os
import re
import shutil
import tempfile
from pathlib import Path
from typing import (
    Any,
    Awaitable,
    Callable,
    Dict,
    List,
    Optional,
    Sequence,
    Tuple,
)

from PIL import Image, ImageDraw, ImageFont

from open_notebook.artifacts.render.comic import (
    ellipsize,
    fit_text,
    line_height,
    truncate_lines,
    wrap_text,
)
from open_notebook.artifacts.render.fonts import load_font
from open_notebook.exceptions import (
    ConfigurationError,
    ExternalServiceError,
    InvalidInputError,
)

FORMATS: Dict[str, Tuple[int, int]] = {
    "explainer": (1920, 1080),
    "short": (1080, 1920),
}

FRAME_RATE = 25
TAIL_PAD_SECONDS = 0.6
_SAMPLE_RATE = 44100
_ERROR_TAIL = 500
_MAX_BULLETS = 8

_BACKGROUND = (22, 24, 29)  # #16181d
_TEXT = (241, 243, 245)
_MUTED = (154, 160, 166)
_ACCENT = (42, 157, 143)  # #2a9d8f
_RULE = (44, 48, 56)

_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
_DURATION = re.compile(r"Duration:\s*(\d+):(\d{2}):(\d{2}(?:\.\d+)?)")


def _text(value: Any, limit: int = 1000) -> str:
    """A clean string from an untrusted value ('' for anything unusable)."""
    if isinstance(value, bool) or value is None:
        return ""
    if isinstance(value, (int, float)):
        value = str(value)
    if not isinstance(value, str):
        return ""
    return _CONTROL_CHARS.sub(" ", value).replace("\t", " ").strip()[:limit]


def _size(size: Tuple[int, int]) -> Tuple[int, int]:
    width, height = (int(size[0]), int(size[1]))
    return max(64, width), max(64, height)


def _png(image: Image.Image) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, format="PNG", optimize=True)
    return buffer.getvalue()


# --------------------------------------------------------------------------
# Frames
# --------------------------------------------------------------------------


def _scale(width: int, height: int) -> float:
    return min(width, height) / 1080


def _px(value: float) -> int:
    return max(1, int(round(value)))


def _layout_bullets(
    bullets: Sequence[str],
    max_width: float,
    max_height: float,
    start_size: int,
    min_size: int,
) -> Tuple[ImageFont.FreeTypeFont, List[List[str]], int, int]:
    """Wrap the bullets at the largest size that fits; cut lines at the
    smallest. Returns (font, lines per bullet, line height, gap)."""
    size = max(min_size, start_size)
    while True:
        font = load_font(size)
        height = line_height(font)
        gap = int(height * 0.55)
        indent = size * 1.2
        wrapped = [wrap_text(bullet, font, max_width - indent) for bullet in bullets]
        wrapped = [lines for lines in wrapped if lines]
        total = sum(len(lines) * height for lines in wrapped)
        total += gap * max(0, len(wrapped) - 1)
        if total <= max_height or size <= min_size:
            break
        size = max(min_size, min(size - 1, int(size * 0.92)))

    kept: List[List[str]] = []
    used = 0
    for lines in wrapped:
        room = int((max_height - used - (gap if kept else 0)) // height)
        if room <= 0:
            break
        fitted = truncate_lines(lines, room, font, max_width - size * 1.2)
        kept.append(fitted)
        used += (gap if len(kept) > 1 else 0) + len(fitted) * height
        if len(fitted) < len(lines):
            break
    return font, kept, height, gap


def render_title_frame(data: Dict[str, Any], size: Tuple[int, int]) -> bytes:
    """The opening frame: deck title and subtitle (PNG bytes)."""
    data = data if isinstance(data, dict) else {}
    width, height = _size(size)
    vertical = height > width
    s = _scale(width, height)
    image = Image.new("RGB", (width, height), _BACKGROUND)
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, width, _px(12 * s)), fill=_ACCENT)

    margin = _px((90 if vertical else 140) * s)
    text_width = width - 2 * margin
    title = _text(data.get("title"), 200) or "Untitled"
    subtitle = _text(data.get("subtitle"), 300)

    title_font, title_lines, title_lh = fit_text(
        title,
        text_width,
        (5 if vertical else 3) * _px((112 if vertical else 100) * s) * 1.2,
        _px((112 if vertical else 100) * s),
        _px(40 * s),
        bold=True,
    )
    sub_font, sub_lines, sub_lh = fit_text(
        subtitle,
        text_width,
        3 * _px((52 if vertical else 46) * s) * 1.2,
        _px((52 if vertical else 46) * s),
        _px(24 * s),
    )
    bar_gap = _px(36 * s)
    bar_height = _px(10 * s)
    block = len(title_lines) * title_lh + bar_gap * 2 + bar_height
    block += len(sub_lines) * sub_lh
    y = max(_px(40 * s), (height - block) // 2)
    for line in title_lines:
        draw.text((margin, y), line, font=title_font, fill=_TEXT)
        y += title_lh
    y += bar_gap
    draw.rectangle((margin, y, margin + _px(180 * s), y + bar_height), fill=_ACCENT)
    y += bar_height + bar_gap
    for line in sub_lines:
        draw.text((margin, y), line, font=sub_font, fill=_MUTED)
        y += sub_lh
    return _png(image)


def render_slide_frame(
    slide: Dict[str, Any],
    index: int,
    total: int,
    deck_title: str,
    size: Tuple[int, int],
) -> bytes:
    """One slide's frame (PNG bytes).

    ``index`` is the 1-based position shown in the footer counter
    ("``index`` / ``total``").
    """
    slide = slide if isinstance(slide, dict) else {}
    width, height = _size(size)
    vertical = height > width
    s = _scale(width, height)
    image = Image.new("RGB", (width, height), _BACKGROUND)
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, _px(14 * s), height), fill=_ACCENT)

    margin = _px((90 if vertical else 130) * s)
    text_width = width - 2 * margin
    footer_height = _px((150 if vertical else 96) * s)
    footer_top = height - footer_height

    # Title
    title = _text(slide.get("title"), 200) or f"Slide {index}"
    title_size = _px((96 if vertical else 76) * s)
    title_font, title_lines, title_lh = fit_text(
        title,
        text_width,
        (4 if vertical else 2) * title_size * 1.2,
        title_size,
        _px(36 * s),
        bold=True,
    )
    y = _px((200 if vertical else 100) * s)
    for line in title_lines:
        draw.text((margin, y), line, font=title_font, fill=_TEXT)
        y += title_lh
    y += _px(24 * s)
    draw.rectangle((margin, y, margin + _px(150 * s), y + _px(8 * s)), fill=_ACCENT)
    y += _px((80 if vertical else 56) * s)

    # Bullets
    raw_bullets = slide.get("bullets")
    bullets = [
        _text(item, 400)
        for item in (raw_bullets if isinstance(raw_bullets, list) else [])
    ]
    bullets = [bullet for bullet in bullets if bullet][:_MAX_BULLETS]
    bullet_bottom = footer_top - _px(40 * s)
    if bullets and bullet_bottom > y:
        font, groups, lh, gap = _layout_bullets(
            bullets,
            text_width,
            bullet_bottom - y,
            _px((60 if vertical else 46) * s),
            _px((30 if vertical else 24) * s),
        )
        indent = int(font.size * 1.2)
        radius = max(2, int(font.size * 0.17))
        ascent, _ = font.getmetrics()
        for lines in groups:
            dot_y = y + int(ascent * 0.6)
            draw.ellipse(
                (
                    margin + radius,
                    dot_y - radius,
                    margin + 3 * radius,
                    dot_y + radius,
                ),
                fill=_ACCENT,
            )
            for line in lines:
                draw.text((margin + indent, y), line, font=font, fill=_TEXT)
                y += lh
            y += gap

    # Footer
    draw.line(
        (margin, footer_top, width - margin, footer_top), fill=_RULE, width=_px(2 * s)
    )
    footer_font = load_font(_px((36 if vertical else 28) * s))
    counter = f"{index} / {total}"
    counter_width = footer_font.getlength(counter)
    ascent, descent = footer_font.getmetrics()
    text_y = footer_top + (footer_height - ascent - descent) // 2
    draw.text(
        (width - margin - counter_width, text_y),
        counter,
        font=footer_font,
        fill=_ACCENT,
    )
    deck = _text(deck_title, 200)
    room = text_width - counter_width - _px(40 * s)
    if deck and room > 0:
        if footer_font.getlength(deck) > room:
            deck = ellipsize(deck, footer_font, room)
        draw.text((margin, text_y), deck, font=footer_font, fill=_MUTED)
    return _png(image)


# --------------------------------------------------------------------------
# ffmpeg
# --------------------------------------------------------------------------


def ffmpeg_path() -> Optional[str]:
    """The ffmpeg executable: imageio-ffmpeg's bundled one, else ``PATH``."""
    try:
        import imageio_ffmpeg

        exe = imageio_ffmpeg.get_ffmpeg_exe()
        if exe and os.path.isfile(exe) and os.access(exe, os.X_OK):
            return str(exe)
    except Exception:
        pass
    return shutil.which("ffmpeg")


def audio_duration_hint(text: str, words_per_minute: int = 150) -> float:
    """Roughly how many seconds it takes to read ``text`` aloud.

    Used to size silent segments when narration audio is missing. Text
    without spaces (Chinese, Japanese) counts about one word per two
    characters. Never less than 2 seconds.
    """
    text = text if isinstance(text, str) else ""
    rate = words_per_minute if words_per_minute and words_per_minute > 0 else 150
    words = len(text.split())
    compact = len("".join(text.split()))
    if compact and words and compact / words > 12:
        words = compact // 2
    return max(2.0, round(words * 60.0 / rate, 2))


def _tail(stderr: str) -> str:
    text = stderr.strip()
    return text[-_ERROR_TAIL:] if text else "(no output)"


async def _run(command: List[str], timeout: float) -> Tuple[int, str]:
    """Run ``command``; returns (exit code, stderr). Kills it on timeout."""
    if timeout <= 0:
        raise ExternalServiceError("ffmpeg timed out before the video was finished.")
    try:
        process = await asyncio.create_subprocess_exec(
            *command,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE,
        )
    except OSError as exc:
        raise ExternalServiceError(f"ffmpeg could not be started: {exc}") from exc
    try:
        _, stderr = await asyncio.wait_for(process.communicate(), timeout)
    except asyncio.TimeoutError:
        await _kill(process)
        raise ExternalServiceError(
            f"ffmpeg timed out after {timeout:.0f} s while making the video."
        ) from None
    except BaseException:
        await _kill(process)
        raise
    code = process.returncode if process.returncode is not None else -1
    return code, stderr.decode("utf-8", errors="replace")


async def _kill(process: asyncio.subprocess.Process) -> None:
    if process.returncode is None:
        try:
            process.kill()
        except ProcessLookupError:
            pass
        try:
            await asyncio.wait_for(process.wait(), 10)
        except asyncio.TimeoutError:
            pass


async def _ffmpeg(command: List[str], timeout: float, step: str) -> str:
    code, stderr = await _run(command, timeout)
    if code != 0:
        raise ExternalServiceError(
            f"ffmpeg failed while {step} (exit code {code}): {_tail(stderr)}"
        )
    return stderr


def _parse_duration(text: str) -> Optional[float]:
    match = _DURATION.search(text)
    if not match:
        return None
    hours, minutes, seconds = match.groups()
    return int(hours) * 3600 + int(minutes) * 60 + float(seconds)


def _segment_command(
    exe: str,
    frame: Path,
    audio: Optional[Path],
    segment: Path,
    width: int,
    height: int,
    silent_seconds: float,
) -> List[str]:
    scale = (
        f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
        f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color=0x16181d,"
        "setsar=1,format=yuv420p"
    )
    command = [exe, "-hide_banner", "-nostdin", "-loglevel", "error", "-y"]
    command += ["-loop", "1", "-framerate", str(FRAME_RATE), "-i", str(frame)]
    if audio is not None:
        command += ["-i", str(audio)]
        audio_filter = ["-af", f"apad=pad_dur={TAIL_PAD_SECONDS}"]
        limit: List[str] = []
    else:
        command += [
            "-f",
            "lavfi",
            "-t",
            f"{silent_seconds:.3f}",
            "-i",
            f"anullsrc=channel_layout=stereo:sample_rate={_SAMPLE_RATE}",
        ]
        audio_filter = []
        limit = ["-t", f"{silent_seconds:.3f}"]
    command += ["-map", "0:v:0", "-map", "1:a:0", "-vf", scale] + audio_filter
    command += [
        "-c:v",
        "libx264",
        "-tune",
        "stillimage",
        "-preset",
        "veryfast",
        "-pix_fmt",
        "yuv420p",
        "-r",
        str(FRAME_RATE),
        "-c:a",
        "aac",
        "-b:a",
        "128k",
        "-ar",
        str(_SAMPLE_RATE),
        "-ac",
        "2",
        "-shortest",
    ]
    command += limit + ["-f", "mp4", str(segment)]
    return command


async def build_video(
    frames: List[Path],
    audios: List[Optional[Path]],
    output: Path,
    *,
    size: Tuple[int, int],
    silent_seconds: float = 4.0,
    timeout: float = 900.0,
    on_progress: Optional[Callable[[int, int], Awaitable[None]]] = None,
) -> float:
    """Make an MP4 at ``output`` from still frames and their narration.

    Frame ``i`` is shown for the length of ``audios[i]`` plus a short tail
    of silence, or for ``silent_seconds`` when that audio is None. ``timeout``
    bounds the whole build. ``on_progress(done, total)`` is awaited after
    each segment. Returns the video's duration in seconds.

    Raises ConfigurationError when no ffmpeg is available and
    ExternalServiceError when ffmpeg fails or runs out of time.
    """
    if not frames:
        raise InvalidInputError("A video needs at least one frame.")
    exe = ffmpeg_path()
    if not exe:
        raise ConfigurationError(
            "ffmpeg was not found. Install the imageio-ffmpeg package or put "
            "ffmpeg on the PATH to make videos."
        )
    width, height = _size(size)
    width -= width % 2  # yuv420p needs even dimensions
    height -= height % 2
    silent = max(0.5, float(silent_seconds))
    tracks = list(audios) + [None] * max(0, len(frames) - len(audios))

    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    workdir = Path(tempfile.mkdtemp(prefix=".video-", dir=output.parent))
    try:
        names: List[str] = []
        for number, frame in enumerate(frames):
            name = f"segment_{number:04d}.mp4"
            track = tracks[number]
            command = _segment_command(
                exe,
                Path(frame),
                Path(track) if track is not None else None,
                workdir / name,
                width,
                height,
                silent,
            )
            await _ffmpeg(
                command,
                deadline - loop.time(),
                f"encoding segment {number + 1} of {len(frames)}",
            )
            names.append(name)
            if on_progress is not None:
                await on_progress(number + 1, len(frames))

        # Relative names: the concat demuxer resolves them next to the list,
        # so paths with spaces or quotes never need escaping.
        listing = workdir / "segments.txt"
        listing.write_text("".join(f"file '{name}'\n" for name in names))
        joined = workdir / "joined.mp4"
        await _ffmpeg(
            [
                exe,
                "-hide_banner",
                "-nostdin",
                "-loglevel",
                "error",
                "-y",
                "-f",
                "concat",
                "-safe",
                "0",
                "-i",
                str(listing),
                "-c",
                "copy",
                "-movflags",
                "+faststart",
                "-f",
                "mp4",
                str(joined),
            ],
            deadline - loop.time(),
            "joining the segments",
        )
        # `ffmpeg -i file` with no output exits 1 but prints the duration.
        _, info = await _run(
            [exe, "-hide_banner", "-nostdin", "-i", str(joined)],
            deadline - loop.time(),
        )
        duration = _parse_duration(info)
        if duration is None:
            raise ExternalServiceError(
                f"ffmpeg made a video whose duration could not be read: {_tail(info)}"
            )
        os.replace(joined, output)
        return duration
    finally:
        shutil.rmtree(workdir, ignore_errors=True)
