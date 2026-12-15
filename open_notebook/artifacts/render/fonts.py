"""Find a TrueType font for images and PDFs drawn on the server.

Comic pages, video frames and PDF exports are drawn here, not in a browser,
so they need a font file that covers the text's script. The first one found
wins: ``OPEN_NOTEBOOK_FONT`` (and ``OPEN_NOTEBOOK_FONT_BOLD``), then common
locations on Linux (the Docker image installs DejaVu), macOS and Windows.
When none is found, Pillow's built-in font is used, which covers Latin text
only.
"""

from __future__ import annotations

import os
from functools import lru_cache
from typing import Optional

from PIL import ImageFont

_REGULAR_CANDIDATES = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/TTF/DejaVuSans.ttf",
    "/usr/share/fonts/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
    "/usr/share/fonts/noto/NotoSans-Regular.ttf",
    "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
    "/Library/Fonts/Arial Unicode.ttf",
    "/System/Library/Fonts/Supplemental/Arial.ttf",
    "C:\\Windows\\Fonts\\arial.ttf",
)
_BOLD_CANDIDATES = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/TTF/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
    "/usr/share/fonts/noto/NotoSans-Bold.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "C:\\Windows\\Fonts\\arialbd.ttf",
)


def _first_existing(env: str, candidates: tuple) -> Optional[str]:
    configured = os.environ.get(env, "").strip()
    if configured and os.path.isfile(configured):
        return configured
    return next((path for path in candidates if os.path.isfile(path)), None)


def font_path(bold: bool = False) -> Optional[str]:
    """Path of a TrueType font, or None when only Pillow's built-in exists."""
    if bold:
        return _first_existing(
            "OPEN_NOTEBOOK_FONT_BOLD", _BOLD_CANDIDATES
        ) or font_path(False)
    return _first_existing("OPEN_NOTEBOOK_FONT", _REGULAR_CANDIDATES)


@lru_cache(maxsize=64)
def load_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    """A Pillow font of ``size`` pixels."""
    path = font_path(bold)
    if path:
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            pass
    return ImageFont.load_default(size)  # type: ignore[return-value]
