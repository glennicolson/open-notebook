"""Cutting a long uploaded recording into pieces speech-to-text accepts.

Browser recordings arrive already cut into parts (ADR-040), so this is only
for files someone uploads. It needs ffmpeg: a system ``ffmpeg`` on the PATH,
else the binary that ships with the ``imageio-ffmpeg`` package. Without
either, the file is sent whole and a provider with a size limit may refuse
it; the job then fails with that provider's message.
"""

import asyncio
import os
import re
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional

from loguru import logger

#: Longest an ffmpeg run may take before it is stopped.
FFMPEG_TIMEOUT_SECONDS = 15 * 60


@dataclass
class AudioPiece:
    path: str
    start: float
    duration: Optional[float]


def find_ffmpeg() -> Optional[str]:
    found = shutil.which("ffmpeg")
    if found:
        return found
    try:
        import imageio_ffmpeg

        return str(imageio_ffmpeg.get_ffmpeg_exe())
    except Exception as e:  # not installed, or no binary for this platform
        logger.debug(f"No bundled ffmpeg: {e}")
        return None


async def _run(args: List[str]) -> tuple[int, str]:
    process = await asyncio.create_subprocess_exec(
        *args,
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        _, stderr = await asyncio.wait_for(
            process.communicate(), timeout=FFMPEG_TIMEOUT_SECONDS
        )
    except asyncio.TimeoutError:
        process.kill()
        await process.wait()
        return -1, "ffmpeg took too long"
    return process.returncode or 0, (stderr or b"").decode("utf-8", "replace")


_DURATION = re.compile(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)")


def parse_duration(ffmpeg_output: str) -> Optional[float]:
    match = _DURATION.search(ffmpeg_output)
    if not match:
        return None
    hours, minutes, seconds = match.groups()
    return int(hours) * 3600 + int(minutes) * 60 + float(seconds)


async def probe_duration(path: str) -> Optional[float]:
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        return None
    _, output = await _run([ffmpeg, "-hide_banner", "-i", path])
    return parse_duration(output)


async def split_audio(
    path: str, piece_seconds: int, work_dir: str
) -> Optional[List[AudioPiece]]:
    """Re-encode ``path`` as mono 16 kHz MP3 pieces of ``piece_seconds``.

    Returns None when ffmpeg is missing or fails, so the caller can fall
    back to sending the file whole.
    """
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        return None
    duration = await probe_duration(path)
    os.makedirs(work_dir, exist_ok=True)
    pattern = str(Path(work_dir) / "piece-%04d.mp3")
    code, output = await _run(
        [
            ffmpeg,
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-i",
            path,
            "-vn",
            "-ac",
            "1",
            "-ar",
            "16000",
            "-b:a",
            "48k",
            "-f",
            "segment",
            "-segment_time",
            str(piece_seconds),
            "-reset_timestamps",
            "1",
            pattern,
        ]
    )
    if code != 0:
        logger.warning(f"Could not split {path} with ffmpeg: {output[-500:]}")
        return None
    files = sorted(Path(work_dir).glob("piece-*.mp3"))
    pieces: List[AudioPiece] = []
    for index, file in enumerate(files):
        start = float(index * piece_seconds)
        length: Optional[float] = float(piece_seconds)
        if duration is not None:
            length = max(0.0, min(float(piece_seconds), duration - start))
        pieces.append(AudioPiece(path=str(file), start=start, duration=length))
    return pieces or None
