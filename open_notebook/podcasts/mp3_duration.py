"""Duration of an MP3 file, read from its headers.

Podcast apps show ``<itunes:duration>`` before they download anything, so the
feed needs the length of each episode. This reads the first MPEG audio frame:
a Xing/Info header gives the exact frame count; without one the file is
treated as constant bitrate. No decoding and no ffprobe call.
"""

import os
from pathlib import Path
from typing import Optional, Union

# kbit/s by bitrate index, for (MPEG version, layer).
_BITRATES = {
    (1, 1): (0, 32, 64, 96, 128, 160, 192, 224, 256, 288, 320, 352, 384, 416, 448),
    (1, 2): (0, 32, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320, 384),
    (1, 3): (0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320),
    (2, 1): (0, 32, 48, 56, 64, 80, 96, 112, 128, 144, 160, 176, 192, 224, 256),
    (2, 2): (0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160),
    (2, 3): (0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160),
}
# Hz by sample-rate index, for the version bits of the frame header.
_SAMPLE_RATES = {
    3: (44100, 48000, 32000),  # MPEG 1
    2: (22050, 24000, 16000),  # MPEG 2
    0: (11025, 12000, 8000),  # MPEG 2.5
}
_HEAD_BYTES = 256 * 1024


def _id3v2_size(head: bytes) -> int:
    """Length of a leading ID3v2 tag (0 when there is none)."""
    if len(head) < 10 or head[:3] != b"ID3":
        return 0
    size = 0
    for byte in head[6:10]:
        size = (size << 7) | (byte & 0x7F)
    return 10 + size


def estimate_mp3_duration(path: Union[str, Path]) -> Optional[int]:
    """Return the duration in whole seconds, or None when it can't be read."""
    try:
        file_size = os.path.getsize(path)
        with open(path, "rb") as handle:
            head = handle.read(_HEAD_BYTES)
            tag_size = _id3v2_size(head)
            if tag_size and tag_size + 4 > len(head):
                # A large tag (embedded artwork): continue reading after it.
                handle.seek(tag_size)
                head = handle.read(_HEAD_BYTES)
                offset_base = tag_size
                start = 0
            else:
                offset_base = 0
                start = tag_size
    except OSError:
        return None

    position = start
    while position + 4 <= len(head):
        position = head.find(b"\xff", position)
        if position < 0 or position + 4 > len(head):
            return None
        b1, b2, b3 = head[position + 1], head[position + 2], head[position + 3]
        version_bits = (b1 >> 3) & 0x03
        layer_bits = (b1 >> 1) & 0x03
        bitrate_index = (b2 >> 4) & 0x0F
        rate_index = (b2 >> 2) & 0x03
        if (
            (b1 & 0xE0) != 0xE0
            or version_bits == 1
            or layer_bits == 0
            or bitrate_index in (0, 15)
            or rate_index == 3
        ):
            position += 1
            continue

        layer = 4 - layer_bits
        version = 1 if version_bits == 3 else 2
        bitrate = _BITRATES[(version, layer)][bitrate_index] * 1000
        sample_rate = _SAMPLE_RATES[version_bits][rate_index]
        if layer == 1:
            samples_per_frame = 384
        elif layer == 2 or version == 1:
            samples_per_frame = 1152
        else:
            samples_per_frame = 576

        # Xing/Info header (VBR, and CBR files written by LAME/ffmpeg): sits
        # after the side information, whose size depends on version and mode.
        mono = ((b3 >> 6) & 0x03) == 3
        if version == 1:
            side_info = 17 if mono else 32
        else:
            side_info = 9 if mono else 17
        xing = position + 4 + side_info
        if head[xing : xing + 4] in (b"Xing", b"Info"):
            flags = int.from_bytes(head[xing + 4 : xing + 8], "big")
            if flags & 0x01:
                frames = int.from_bytes(head[xing + 8 : xing + 12], "big")
                if frames > 0:
                    return max(1, round(frames * samples_per_frame / sample_rate))

        audio_bytes = file_size - (offset_base + position)
        if bitrate <= 0 or audio_bytes <= 0:
            return None
        return max(1, round(audio_bytes * 8 / bitrate))
    return None


def format_itunes_duration(seconds: int) -> str:
    """Format seconds as HH:MM:SS, the form every podcast app accepts."""
    seconds = max(0, int(seconds))
    return f"{seconds // 3600:02d}:{(seconds % 3600) // 60:02d}:{seconds % 60:02d}"
