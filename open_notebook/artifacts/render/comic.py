"""Draw a comic page from model-written panels and generated panel images.

The model writes the script (title, style, characters, panels with scene,
caption and dialogue); an image model draws each panel without any text; this
module letters the page: title, captions and speech boxes, then exports one
PNG of the whole page and a PDF split into pages of at most three rows.

Everything the model wrote is untrusted: fields are read defensively, text is
wrapped with font metrics and shrunk or cut so it never leaves its panel, and
panel images are decoded with size limits.
"""

from __future__ import annotations

import io
import re
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence, Tuple

from PIL import Image, ImageDraw, ImageFont, ImageOps

from open_notebook.artifacts.render.fonts import load_font
from open_notebook.exceptions import InvalidInputError

MAX_PANELS = 12
PAGE_WIDTH = 1600
ROWS_PER_PDF_PAGE = 3
PDF_RESOLUTION = 150.0

_MARGIN = 48
_GUTTER = 28
_PANEL_HEIGHT = 640
_BORDER = 5
_COLUMN_WIDTH = (PAGE_WIDTH - 2 * _MARGIN - _GUTTER) // 2

# A panel image larger than this (in pixels or bytes) is not decoded at all.
_MAX_SOURCE_PIXELS = 40_000_000
_MAX_SOURCE_BYTES = 40 * 1024 * 1024

_PROMPT_LIMIT = 1500
_NO_TEXT = "No text, no speech bubbles, no lettering, no captions."

_BLACK = (0, 0, 0)
_WHITE = (255, 255, 255)
_CAPTION_FILL = (255, 224, 102)
_PLACEHOLDER_FILL = (226, 226, 226)
_PLACEHOLDER_TEXT = (90, 90, 90)
_ELLIPSIS = "…"

_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")

Font = ImageFont.FreeTypeFont


# --------------------------------------------------------------------------
# Defensive field access
# --------------------------------------------------------------------------


def _text(value: Any, limit: int = 2000) -> str:
    """A clean string from an untrusted value ('' for anything unusable)."""
    if isinstance(value, bool) or value is None:
        return ""
    if isinstance(value, (int, float)):
        value = str(value)
    if not isinstance(value, str):
        return ""
    cleaned = _CONTROL_CHARS.sub(" ", value).replace("\t", " ").strip()
    return cleaned[:limit]


def _dicts(value: Any) -> List[Dict[str, Any]]:
    """The dict items of an untrusted list (non-dicts become empty dicts)."""
    if not isinstance(value, list):
        return []
    return [item if isinstance(item, dict) else {} for item in value]


# --------------------------------------------------------------------------
# Text layout helpers (also used by the video renderer)
# --------------------------------------------------------------------------


def line_height(font: Font) -> int:
    """Height of one line of ``font`` including a little leading."""
    ascent, descent = font.getmetrics()
    return int((ascent + descent) * 1.15) + 1


def _break_word(word: str, font: Font, max_width: float) -> int:
    """How many leading characters of ``word`` fit in ``max_width`` (>= 1)."""
    low, high = 1, len(word)
    while low < high:
        mid = (low + high + 1) // 2
        if font.getlength(word[:mid]) <= max_width:
            low = mid
        else:
            high = mid - 1
    return low


def wrap_text(text: str, font: Font, max_width: float) -> List[str]:
    """Wrap ``text`` to lines no wider than ``max_width`` pixels.

    Words longer than a line (and text without spaces, such as Chinese or
    Japanese) are broken between characters. Newlines start new lines.
    """
    lines: List[str] = []
    for paragraph in text.split("\n"):
        current = ""
        for word in paragraph.split():
            candidate = f"{current} {word}" if current else word
            if font.getlength(candidate) <= max_width:
                current = candidate
                continue
            if current:
                lines.append(current)
                current = ""
            while len(word) > 1 and font.getlength(word) > max_width:
                cut = _break_word(word, font, max_width)
                lines.append(word[:cut])
                word = word[cut:]
            current = word
        if current:
            lines.append(current)
    return lines


def ellipsize(text: str, font: Font, max_width: float) -> str:
    """``text`` with a trailing ellipsis, shortened until it fits."""
    text = text.rstrip()
    while text and font.getlength(text + _ELLIPSIS) > max_width:
        text = text[:-1].rstrip()
    return text + _ELLIPSIS if font.getlength(_ELLIPSIS) <= max_width else ""


def truncate_lines(
    lines: List[str], max_lines: int, font: Font, max_width: float
) -> List[str]:
    """At most ``max_lines`` lines, the last one ellipsized if any were cut."""
    if max_lines <= 0:
        return []
    if len(lines) <= max_lines:
        return lines
    kept = lines[:max_lines]
    kept[-1] = ellipsize(kept[-1], font, max_width)
    return kept


def fit_text(
    text: str,
    max_width: float,
    max_height: float,
    start_size: int,
    min_size: int,
    bold: bool = False,
) -> Tuple[Font, List[str], int]:
    """The largest font (from ``start_size`` down to ``min_size``) at which
    ``text`` fits the box; at the smallest size extra lines are cut.

    Returns the font, the lines to draw and the line height.
    """
    min_size = max(6, min_size)
    size = max(min_size, start_size)
    while True:
        font = load_font(size, bold)
        lines = wrap_text(text, font, max_width)
        height = line_height(font)
        if len(lines) * height <= max_height or size <= min_size:
            break
        size = max(min_size, min(size - 1, int(size * 0.92)))
    lines = truncate_lines(lines, int(max_height // height), font, max_width)
    return font, lines, height


def _sizes(start: int, minimum: int) -> List[int]:
    sizes = []
    size = max(start, minimum)
    while size > minimum:
        sizes.append(size)
        size = max(minimum, min(size - 1, int(size * 0.92)))
    sizes.append(minimum)
    return sizes


# --------------------------------------------------------------------------
# Prompt
# --------------------------------------------------------------------------


def _mentions(name: str, text: str) -> bool:
    pattern = r"(?<!\w)" + re.escape(name) + r"(?!\w)"
    return re.search(pattern, text, flags=re.IGNORECASE) is not None


def panel_prompt(data: Dict[str, Any], panel: Dict[str, Any]) -> str:
    """The image-generation prompt for one panel.

    It carries the comic's style, the descriptions of the characters who speak
    in or are named by the panel (so they look the same in every panel), the
    scene, and an instruction not to draw any text: we letter the page.
    """
    data = data if isinstance(data, dict) else {}
    panel = panel if isinstance(panel, dict) else {}
    style = _text(data.get("style"), 300)
    scene = _text(panel.get("scene"), 700)
    speakers = {
        _text(line.get("speaker"), 100).casefold()
        for line in _dicts(panel.get("dialogue"))
    }
    speakers.discard("")

    cast: List[str] = []
    for character in _dicts(data.get("characters")):
        name = _text(character.get("name"), 100)
        description = _text(character.get("description"), 300)
        if not name or not description:
            continue
        if name.casefold() in speakers or _mentions(name, scene):
            cast.append(f"{name}: {description}")

    head = "Comic book panel illustration."
    if style:
        head += f" Art style: {style.rstrip('.')}."
    tail = f" Scene: {scene.rstrip('.')}." if scene else ""
    tail += f" {_NO_TEXT}"

    budget = _PROMPT_LIMIT - len(head) - len(tail)
    characters = ""
    for entry in cast:
        piece = (" Characters: " if not characters else " ") + entry.rstrip(".") + "."
        if len(characters) + len(piece) > budget:
            break
        characters += piece
    return (head + characters + tail)[:_PROMPT_LIMIT]


# --------------------------------------------------------------------------
# Panel images
# --------------------------------------------------------------------------


def _decode_image(raw: Optional[bytes]) -> Optional[Image.Image]:
    """An RGB image from untrusted bytes, or None when they are unusable."""
    if not raw or not isinstance(raw, (bytes, bytearray)):
        return None
    if len(raw) > _MAX_SOURCE_BYTES:
        return None
    try:
        with Image.open(io.BytesIO(raw)) as opened:
            width, height = opened.size
            if width <= 0 or height <= 0 or width * height > _MAX_SOURCE_PIXELS:
                return None
            opened.seek(0)
            if opened.mode in ("RGBA", "LA", "P", "PA"):
                rgba = opened.convert("RGBA")
                flat = Image.new("RGB", rgba.size, _WHITE)
                flat.paste(rgba, mask=rgba.getchannel("A"))
                return flat
            return opened.convert("RGB")
    except Exception:
        # Pillow raises many types (UnidentifiedImageError, OSError,
        # DecompressionBombError, ValueError, SyntaxError...) on bad input.
        return None


def _placeholder(width: int, height: int, scene: str) -> Image.Image:
    image = Image.new("RGB", (width, height), _PLACEHOLDER_FILL)
    draw = ImageDraw.Draw(image)
    # The scene text sits in the band between the caption (top-left) and the
    # speech boxes (bottom) so the lettering covers as little of it as possible.
    pad = 40
    text = scene or "Image unavailable"
    font, lines, height_per_line = fit_text(
        text, width - 2 * pad, height * 0.22, 28, 14
    )
    y = int(height * 0.41) - len(lines) * height_per_line // 2
    for line in lines:
        line_width = font.getlength(line)
        draw.text(
            ((width - line_width) / 2, y), line, font=font, fill=_PLACEHOLDER_TEXT
        )
        y += height_per_line
    return image


# --------------------------------------------------------------------------
# Lettering
# --------------------------------------------------------------------------


@dataclass
class _Bubble:
    name_lines: List[str]
    text_lines: List[str]
    width: int
    height: int
    column: int


def _caption_box(
    draw: ImageDraw.ImageDraw, caption: str, x: int, y: int, width: int, height: int
) -> int:
    """Draw the caption at the panel's top-left; returns the box's bottom."""
    if not caption:
        return y
    pad = 12
    max_width = min(width * 0.62, 720) - 2 * pad
    font, lines, height_per_line = fit_text(
        caption, max_width, height * 0.28 - 2 * pad, 24, 13, bold=False
    )
    if not lines:
        return y
    box_width = int(max(font.getlength(line) for line in lines)) + 2 * pad
    box_height = len(lines) * height_per_line + 2 * pad
    left, top = x + _BORDER + 10, y + _BORDER + 10
    draw.rectangle(
        (left, top, left + box_width, top + box_height),
        fill=_CAPTION_FILL,
        outline=_BLACK,
        width=3,
    )
    text_y = top + pad
    for line in lines:
        draw.text((left + pad, text_y), line, font=font, fill=_BLACK)
        text_y += height_per_line
    return top + box_height


def _layout_bubbles(
    entries: Sequence[Tuple[str, str, int]],
    inner_width: float,
    available: float,
    pad: int,
    gap: int,
) -> Tuple[List[_Bubble], Font, Font, int, int]:
    """Fit speech boxes into ``available`` height, shrinking then cutting."""

    def build(
        size: int, max_text_lines: Optional[int]
    ) -> Tuple[List[_Bubble], Font, Font, int, int]:
        body = load_font(size)
        bold = load_font(size, bold=True)
        body_height, bold_height = line_height(body), line_height(bold)
        bubbles: List[_Bubble] = []
        for speaker, text, column in entries:
            name_lines: List[str] = []
            if speaker:
                label = speaker + ":"
                if bold.getlength(label) > inner_width:
                    label = ellipsize(label, bold, inner_width)
                name_lines = [label]
            text_lines = wrap_text(text, body, inner_width)
            if max_text_lines is not None:
                text_lines = truncate_lines(
                    text_lines, max_text_lines, body, inner_width
                )
            widths = [bold.getlength(line) for line in name_lines] + [
                body.getlength(line) for line in text_lines
            ]
            width = int(max(widths, default=0)) + 2 * pad
            height = len(name_lines) * bold_height + len(text_lines) * body_height
            bubbles.append(
                _Bubble(name_lines, text_lines, width, height + 2 * pad, column)
            )
        return bubbles, body, bold, body_height, bold_height

    def total(bubbles: List[_Bubble]) -> int:
        return sum(b.height for b in bubbles) + gap * max(0, len(bubbles) - 1)

    # Shrink everything a little first, then cap long speeches (so one long
    # line of dialogue does not make every box tiny), then shrink further.
    attempts: List[Tuple[int, Optional[int]]] = [(s, None) for s in _sizes(24, 18)]
    attempts += [(18, cap) for cap in range(6, 2, -1)]
    attempts += [(s, 3) for s in _sizes(17, 13)]
    attempts += [(13, cap) for cap in (2, 1)]
    for size, cap in attempts:
        laid = build(size, cap)
        if total(laid[0]) <= available:
            return laid
    # Still too tall: keep as many whole boxes (one line each) as fit.
    bubbles, body, bold, body_height, bold_height = laid
    kept: List[_Bubble] = []
    for bubble in bubbles:
        if total(kept + [bubble]) > available:
            break
        kept.append(bubble)
    return kept, body, bold, body_height, bold_height


def _speech_boxes(
    draw: ImageDraw.ImageDraw,
    dialogue: List[Dict[str, Any]],
    x: int,
    y: int,
    width: int,
    height: int,
    top_limit: int,
) -> None:
    """Draw the dialogue as rounded white boxes stacked at the panel's bottom."""
    columns: Dict[str, int] = {}
    entries: List[Tuple[str, str, int]] = []
    for line in dialogue[:6]:
        text = _text(line.get("text"), 600)
        if not text:
            continue
        speaker = _text(line.get("speaker"), 60)
        column = columns.setdefault(speaker.casefold(), len(columns) % 2)
        entries.append((speaker, text, column))
    if not entries:
        return

    pad, gap, inset = 12, 10, _BORDER + 14
    max_box_width = min(width * 0.8, 980)
    inner_width = max_box_width - 2 * pad
    bottom = y + height - inset
    available = min(height * 0.6, bottom - max(top_limit + 12, y + inset))
    if available <= 0:
        return
    bubbles, body, bold, body_height, bold_height = _layout_bubbles(
        entries, inner_width, available, pad, gap
    )
    stack_height = sum(b.height for b in bubbles) + gap * max(0, len(bubbles) - 1)
    cursor = bottom - stack_height
    for bubble in bubbles:
        if bubble.column == 0:
            left = x + inset
        else:
            left = x + width - inset - bubble.width
        draw.rounded_rectangle(
            (left, cursor, left + bubble.width, cursor + bubble.height),
            radius=18,
            fill=_WHITE,
            outline=_BLACK,
            width=3,
        )
        text_y = cursor + pad
        for name in bubble.name_lines:
            draw.text((left + pad, text_y), name, font=bold, fill=_BLACK)
            text_y += bold_height
        for text_line in bubble.text_lines:
            draw.text((left + pad, text_y), text_line, font=body, fill=_BLACK)
            text_y += body_height
        cursor += bubble.height + gap


def _draw_panel(
    page: Image.Image,
    panel: Dict[str, Any],
    raw_image: Optional[bytes],
    box: Tuple[int, int, int, int],
) -> None:
    x, y, width, height = box
    scene = _text(panel.get("scene"), 600)
    source = _decode_image(raw_image)
    if source is None:
        art = _placeholder(width, height, scene)
    else:
        art = ImageOps.fit(source, (width, height), method=Image.Resampling.LANCZOS)
    page.paste(art, (x, y))
    draw = ImageDraw.Draw(page)
    draw.rectangle((x, y, x + width - 1, y + height - 1), outline=_BLACK, width=_BORDER)
    caption_bottom = _caption_box(
        draw, _text(panel.get("caption"), 400), x, y, width, height
    )
    _speech_boxes(
        draw, _dicts(panel.get("dialogue")), x, y, width, height, caption_bottom
    )


# --------------------------------------------------------------------------
# Page
# --------------------------------------------------------------------------


def _rows(count: int) -> List[List[int]]:
    """Panel indexes per row: pairs, with a lone last panel on its own row."""
    return [list(range(start, min(start + 2, count))) for start in range(0, count, 2)]


def _png(image: Image.Image) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, format="PNG", optimize=True)
    return buffer.getvalue()


def render_comic(
    data: Dict[str, Any], panel_images: List[Optional[bytes]]
) -> Tuple[bytes, bytes]:
    """Draw the comic: returns (page PNG bytes, PDF bytes).

    ``panel_images[i]`` is the image for ``data["panels"][i]``; a missing or
    undecodable image becomes a grey placeholder showing the scene text. At
    most ``MAX_PANELS`` panels are drawn. The PDF holds the same page cut into
    pages of at most three rows.
    """
    data = data if isinstance(data, dict) else {}
    panels = _dicts(data.get("panels"))[:MAX_PANELS]
    if not panels:
        raise InvalidInputError("The comic has no panels to draw.")
    images = list(panel_images or [])

    title = _text(data.get("title"), 200) or "Comic"
    title_font, title_lines, title_line_height = fit_text(
        title, PAGE_WIDTH - 2 * _MARGIN, 2 * 72, 56, 28, bold=True
    )
    title_height = _MARGIN + len(title_lines) * title_line_height + _MARGIN // 2

    rows = _rows(len(panels))
    row_tops = [title_height + i * (_PANEL_HEIGHT + _GUTTER) for i in range(len(rows))]
    page_height = row_tops[-1] + _PANEL_HEIGHT + _MARGIN
    page = Image.new("RGB", (PAGE_WIDTH, page_height), _WHITE)

    draw = ImageDraw.Draw(page)
    text_y = _MARGIN
    for line in title_lines:
        line_width = title_font.getlength(line)
        draw.text(
            ((PAGE_WIDTH - line_width) / 2, text_y), line, font=title_font, fill=_BLACK
        )
        text_y += title_line_height

    for row, top in zip(rows, row_tops):
        if len(row) == 1:
            boxes = [(_MARGIN, top, PAGE_WIDTH - 2 * _MARGIN, _PANEL_HEIGHT)]
        else:
            boxes = [
                (
                    _MARGIN + column * (_COLUMN_WIDTH + _GUTTER),
                    top,
                    _COLUMN_WIDTH,
                    _PANEL_HEIGHT,
                )
                for column in range(len(row))
            ]
        for index, box in zip(row, boxes):
            raw = images[index] if index < len(images) else None
            _draw_panel(page, panels[index], raw, box)

    slices: List[Image.Image] = []
    for first in range(0, len(rows), ROWS_PER_PDF_PAGE):
        last = min(first + ROWS_PER_PDF_PAGE, len(rows)) - 1
        top = 0 if first == 0 else row_tops[first] - _MARGIN
        bottom = row_tops[last] + _PANEL_HEIGHT + _MARGIN
        slices.append(page.crop((0, top, PAGE_WIDTH, min(bottom, page_height))))

    pdf = io.BytesIO()
    slices[0].save(
        pdf,
        format="PDF",
        save_all=True,
        append_images=slices[1:],
        resolution=PDF_RESOLUTION,
        title=title,
    )
    return _png(page), pdf.getvalue()
