"""Draw an infographic as a standalone SVG from a plan written by a model.

The plan is model output, so every field is read defensively: wrong types are
ignored, long strings are cut, and all text is XML-escaped. The SVG has no
scripts, no ``<foreignObject>`` and no external references, so it is safe to
show as an ``<img>`` and to rasterize to PNG in a browser canvas. Text is
wrapped here (SVG has no text flow) by estimating glyph widths, which keeps the
layout deterministic and free of font files on the server.
"""

from __future__ import annotations

import base64
import re
import unicodedata
from typing import Any, Dict, List, Optional, Tuple

FONT_STACK = "system-ui, -apple-system, 'Segoe UI', Roboto, sans-serif"

# Average glyph width as a fraction of the font size. Wide (CJK) glyphs take a
# full em, so they count as WIDE_UNITS narrow units.
CHAR_EM = 0.55
WIDE_UNITS = 1.0 / CHAR_EM
BOLD_FACTOR = 1.07

ELLIPSIS = "…"

# Stroke icons on a 24x24 grid, drawn with round caps and joins. A ``v.01``
# segment draws a dot thanks to the round cap.
ICONS: Dict[str, str] = {
    "book": (
        "M4 19.5A2.5 2.5 0 0 1 6.5 17H20V3H6.5A2.5 2.5 0 0 0 4 5.5v14z "
        "M6.5 17A2.5 2.5 0 0 0 4 19.5 2.5 2.5 0 0 0 6.5 22H20v-5"
    ),
    "building": (
        "M4 21V5l8-3v19 M12 8h8v13 M2 21h20 M7 8h2 M7 12h2 M7 16h2 M15 12h2 M15 16h2"
    ),
    "chart": "M3 3v18h18 M8 17v-5 M13 17V8 M18 17v-9",
    "check": "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18z M8 12l3 3 5-6",
    "clock": "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18z M12 7v5l3 3",
    "flask": (
        "M9 3h6 M10 3v6l-5.5 9.5A1.7 1.7 0 0 0 6 21h12a1.7 1.7 0 0 0 1.5-2.5"
        "L14 9V3 M7 15h10"
    ),
    "gear": (
        "M12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6z M12 6a6 6 0 1 0 0 12 6 6 0 0 0 0-12z "
        "M12 2v4 M12 18v4 M2 12h4 M18 12h4 M4.9 4.9l2.8 2.8 M16.3 16.3l2.8 2.8 "
        "M4.9 19.1l2.8-2.8 M16.3 7.7l2.8-2.8"
    ),
    "globe": (
        "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18z M3 12h18 "
        "M12 3c2.5 2.5 3.8 5.5 3.8 9s-1.3 6.5-3.8 9 "
        "M12 3c-2.5 2.5-3.8 5.5-3.8 9s1.3 6.5 3.8 9"
    ),
    "heart": (
        "M12 20s-7-4.4-9-8.6C1.6 8.4 3.4 5 6.6 5c2 0 3.3 1.1 5.4 3.2"
        "C14.1 6.1 15.4 5 17.4 5c3.2 0 5 3.4 3.6 6.4C19 15.6 12 20 12 20z"
    ),
    "idea": (
        "M9 18h6 M10 21h4 M12 3a6 6 0 0 0-3.5 10.9c.6.5 1 1.2 1 2.1h5"
        "c0-.9.4-1.6 1-2.1A6 6 0 0 0 12 3z"
    ),
    "leaf": "M5 19c0-8 5-14 15-15-1 10-7 15-15 15z M5 19l7-7",
    "money": (
        "M3 6h18v12H3z M12 9.5a2.5 2.5 0 1 0 0 5 2.5 2.5 0 0 0 0-5z "
        "M6.5 9v.01 M17.5 15v.01"
    ),
    "people": (
        "M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2 "
        "M9 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8z "
        "M22 21v-2a4 4 0 0 0-3-3.9 M16 3.1a4 4 0 0 1 0 7.8"
    ),
    "shield": "M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6l8-3z M9 12l2 2 4-4",
    "target": (
        "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18z M12 7a5 5 0 1 0 0 10 5 5 0 0 0 0-10z "
        "M12 11a1 1 0 1 0 0 2 1 1 0 0 0 0-2z"
    ),
    "warning": "M12 3L2 20h20L12 3z M12 9v5 M12 17v.01",
}

ICON_NAMES: List[str] = sorted(ICONS)

# A plain ringed dot, for icon names the model made up.
FALLBACK_ICON = (
    "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18z M12 10a2 2 0 1 0 0 4 2 2 0 0 0 0-4z"
)

# Common synonyms, so a near miss still gets a meaningful icon.
_ICON_ALIASES: Dict[str, str] = {
    "bulb": "idea",
    "lightbulb": "idea",
    "users": "people",
    "user": "people",
    "time": "clock",
    "world": "globe",
    "dollar": "money",
    "cash": "money",
    "alert": "warning",
    "settings": "gear",
    "science": "flask",
    "lab": "flask",
    "goal": "target",
    "security": "shield",
    "health": "heart",
    "nature": "leaf",
    "graph": "chart",
}

PALETTES: Dict[str, Dict[str, str]] = {
    "teal": {
        "background": "#F3F9F8",
        "accent": "#0F766E",
        "accent_soft": "#CDEBE6",
        "text": "#10292A",
        "muted": "#4A6262",
    },
    "plum": {
        "background": "#FAF5FA",
        "accent": "#7A3B7C",
        "accent_soft": "#EBD8EC",
        "text": "#2A1630",
        "muted": "#685470",
    },
    "gold": {
        "background": "#FCF8EE",
        "accent": "#9A5B06",
        "accent_soft": "#F4E4BC",
        "text": "#2B2210",
        "muted": "#695B3F",
    },
    "sage": {
        "background": "#F4F8F1",
        "accent": "#467548",
        "accent_soft": "#D9E7D3",
        "text": "#1E2A1C",
        "muted": "#586655",
    },
}
DEFAULT_PALETTE = "teal"

_CARD_FILL = "#FFFFFF"
_ON_ACCENT = "#FFFFFF"

# Illustrations are accepted only in raster formats whose leading bytes match
# the declared type: an SVG or HTML payload could carry script or references.
_IMAGE_MAGIC: Dict[str, Tuple[bytes, ...]] = {
    "image/png": (b"\x89PNG\r\n\x1a\n",),
    "image/jpeg": (b"\xff\xd8\xff",),
    "image/webp": (b"RIFF",),
}
_MAX_ILLUSTRATION_BYTES = 12 * 1024 * 1024

MAX_KEY_NUMBERS = 4
MAX_SECTIONS = 8

# Characters XML 1.0 forbids (controls, lone surrogates, U+FFFE/U+FFFF).
_INVALID_XML = re.compile("[^\u0009\u000a\u000d -퟿-�\U00010000-\U0010ffff]")


# --- text helpers, shared with the diagram renderer --------------------------


def clean_text(value: Any, limit: int) -> str:
    """Return ``value`` as one line of XML-safe text, at most ``limit`` chars.

    Numbers are accepted because models often emit ``42`` for ``"42"``; any
    other non-string becomes empty so a malformed field never crashes a render.
    """
    if value is None or isinstance(value, bool):
        return ""
    if isinstance(value, (int, float)):
        value = str(value)
    if not isinstance(value, str):
        return ""
    value = _INVALID_XML.sub("", value[: limit * 4 + 64])
    value = " ".join(value.split())
    if len(value) > limit:
        value = value[: max(limit - 1, 0)].rstrip() + ELLIPSIS
    return value


def escape_xml(text: str) -> str:
    """Escape text for both element content and quoted attribute values."""
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
        .replace("'", "&#39;")
    )


def text_units(text: str) -> float:
    """Width of ``text`` in narrow-glyph units (one unit = CHAR_EM of an em)."""
    return sum(
        WIDE_UNITS if unicodedata.east_asian_width(ch) in ("W", "F") else 1.0
        for ch in text
    )


def _fit_prefix(text: str, limit: float) -> int:
    """Length of the longest prefix within ``limit`` units, at least one char."""
    used = 0.0
    for i, ch in enumerate(text):
        used += text_units(ch)
        if used > limit:
            return max(i, 1)
    return len(text)


def _ellipsize(line: str, limit: float) -> str:
    line = line.rstrip(ELLIPSIS).rstrip()
    while line and text_units(line + ELLIPSIS) > limit:
        line = line[:-1]
    return line.rstrip() + ELLIPSIS


def wrap_text(text: str, limit: float, max_lines: int) -> List[str]:
    """Greedy word wrap to ``limit`` units per line, at most ``max_lines`` lines.

    Words longer than a line (URLs, CJK runs without spaces) are broken by
    character. Overflowing text ends with an ellipsis on the last line.
    """
    limit = max(limit, 2.0)
    max_lines = max(max_lines, 1)
    lines: List[str] = []
    current = ""
    for word in text.split():
        if len(lines) > max_lines:
            break
        while text_units(word) > limit and len(lines) <= max_lines:
            room = limit - text_units(current) - (1 if current else 0)
            if room >= 4:
                cut = _fit_prefix(word, room)
                lines.append(f"{current} {word[:cut]}" if current else word[:cut])
            else:
                if current:
                    lines.append(current)
                cut = _fit_prefix(word, limit)
                lines.append(word[:cut])
            current = ""
            word = word[cut:]
        if not word:
            continue
        candidate = f"{current} {word}" if current else word
        if text_units(candidate) <= limit:
            current = candidate
        else:
            if current:
                lines.append(current)
            current = word
    if current:
        lines.append(current)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        lines[-1] = _ellipsize(lines[-1], limit)
    return lines


def _wrap_px(
    text: str, width: float, size: float, max_lines: int, bold: bool = False
) -> List[str]:
    unit = size * CHAR_EM * (BOLD_FACTOR if bold else 1.0)
    return wrap_text(text, width / unit, max_lines)


def _n(value: float) -> str:
    """Compact number formatting keeps the SVG small and diff-friendly."""
    text = f"{value:.1f}"
    if text.endswith(".0"):
        text = text[:-2]
    return "0" if text == "-0" else text


def _text_block(
    lines: List[str],
    x: float,
    top: float,
    size: float,
    line_height: float,
    fill: str,
    weight: int = 400,
    anchor: str = "start",
    extra: str = "",
) -> str:
    """Emit one ``<text>`` with a ``<tspan>`` per line; ``top`` is the box top."""
    if not lines:
        return ""
    first = top + size * 0.95 + (line_height - size) / 2
    spans = "".join(
        f'<tspan x="{_n(x)}" y="{_n(first + i * line_height)}">'
        f"{escape_xml(line)}</tspan>"
        for i, line in enumerate(lines)
    )
    return (
        f'<text font-size="{_n(size)}" font-weight="{weight}" fill="{fill}" '
        f'text-anchor="{anchor}"{extra}>{spans}</text>'
    )


# --- input reading -----------------------------------------------------------


def _items(value: Any, limit: int) -> List[Dict[str, Any]]:
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, dict)][: limit * 4]


def _illustration_uri(illustration: Any) -> Optional[str]:
    """Data URI for an allowed raster illustration, or None to leave it out."""
    if not isinstance(illustration, (tuple, list)) or len(illustration) != 2:
        return None
    raw, media_type = illustration
    if not isinstance(raw, (bytes, bytearray)) or not isinstance(media_type, str):
        return None
    media_type = media_type.split(";", 1)[0].strip().lower()
    if media_type == "image/jpg":
        media_type = "image/jpeg"
    magics = _IMAGE_MAGIC.get(media_type)
    if not magics or not raw or len(raw) > _MAX_ILLUSTRATION_BYTES:
        return None
    data = bytes(raw)
    if not any(data.startswith(magic) for magic in magics):
        return None
    if media_type == "image/webp" and data[8:12] != b"WEBP":
        return None
    return f"data:{media_type};base64,{base64.b64encode(data).decode('ascii')}"


def _icon_path(name: Any) -> str:
    key = clean_text(name, 40).lower().strip()
    key = _ICON_ALIASES.get(key, key)
    return ICONS.get(key, FALLBACK_ICON)


# --- rendering ---------------------------------------------------------------


def render_infographic_svg(
    data: Dict[str, Any],
    illustration: Optional[Tuple[bytes, str]] = None,
    width: int = 1080,
) -> str:
    """Render an infographic plan to a complete standalone SVG document.

    Layout, top to bottom: header band, optional illustration, key-number
    cards, a two-column grid of section cards, a takeaway band and a footer.
    The height follows from the content.
    """
    plan: Dict[str, Any] = data if isinstance(data, dict) else {}
    try:
        page_w = int(width)
    except (TypeError, ValueError):
        page_w = 1080
    page_w = min(max(page_w, 480), 2400)
    s = page_w / 1080
    palette_name = clean_text(plan.get("palette"), 20).lower()
    pal = PALETTES.get(palette_name, PALETTES[DEFAULT_PALETTE])

    title = clean_text(plan.get("title"), 160) or "Infographic"
    subtitle = clean_text(plan.get("subtitle"), 300)
    takeaway = clean_text(plan.get("takeaway"), 420)

    key_numbers: List[Tuple[str, str]] = []
    sections: List[Tuple[str, str, str]] = []
    source_ids = set()
    for item in _items(plan.get("key_numbers"), MAX_KEY_NUMBERS):
        value = clean_text(item.get("value"), 24)
        label = clean_text(item.get("label"), 120)
        if value or label:
            key_numbers.append((value, label))
            sid = clean_text(item.get("source_id"), 200)
            if sid:
                source_ids.add(sid)
        if len(key_numbers) >= MAX_KEY_NUMBERS:
            break
    for item in _items(plan.get("sections"), MAX_SECTIONS):
        heading = clean_text(item.get("heading"), 120)
        body = clean_text(item.get("text"), 600)
        if heading or body:
            sections.append((heading, body, _icon_path(item.get("icon"))))
            sid = clean_text(item.get("source_id"), 200)
            if sid:
                source_ids.add(sid)
        if len(sections) >= MAX_SECTIONS:
            break

    margin = 56 * s
    inner = page_w - 2 * margin
    parts: List[str] = []
    defs: List[str] = []

    # Header band.
    title_fs = 50 * s
    title_lh = title_fs * 1.15
    title_lines = _wrap_px(title, inner, title_fs, 3, bold=True)
    sub_fs = 24 * s
    sub_lh = sub_fs * 1.4
    sub_lines = _wrap_px(subtitle, inner, sub_fs, 3)
    y = 64 * s
    header_parts = [
        _text_block(title_lines, margin, y, title_fs, title_lh, _ON_ACCENT, 800)
    ]
    y += len(title_lines) * title_lh
    if sub_lines:
        y += 14 * s
        header_parts.append(
            _text_block(
                sub_lines,
                margin,
                y,
                sub_fs,
                sub_lh,
                _ON_ACCENT,
                400,
                extra=' fill-opacity="0.88"',
            )
        )
        y += len(sub_lines) * sub_lh
    header_h = y + 56 * s
    parts.append(
        f'<rect x="0" y="0" width="{_n(page_w)}" height="{_n(header_h)}" '
        f'fill="{pal["accent"]}"/>'
    )
    parts.append(
        f'<circle cx="{_n(page_w - 40 * s)}" cy="{_n(30 * s)}" r="{_n(150 * s)}" '
        f'fill="{pal["accent_soft"]}" fill-opacity="0.16"/>'
        f'<circle cx="{_n(page_w - 170 * s)}" cy="{_n(header_h - 60 * s)}" '
        f'r="{_n(44 * s)}" fill="{pal["accent_soft"]}" fill-opacity="0.12"/>'
    )
    parts.extend(header_parts)
    y = header_h + 44 * s

    # Illustration.
    uri = _illustration_uri(illustration)
    if uri:
        img_h = inner * 0.5
        radius = 20 * s
        defs.append(
            f'<clipPath id="ill-clip"><rect x="{_n(margin)}" y="{_n(y)}" '
            f'width="{_n(inner)}" height="{_n(img_h)}" rx="{_n(radius)}"/></clipPath>'
        )
        parts.append(
            f'<rect x="{_n(margin)}" y="{_n(y)}" width="{_n(inner)}" '
            f'height="{_n(img_h)}" rx="{_n(radius)}" fill="{pal["accent_soft"]}"/>'
        )
        parts.append(
            f'<image x="{_n(margin)}" y="{_n(y)}" width="{_n(inner)}" '
            f'height="{_n(img_h)}" preserveAspectRatio="xMidYMid slice" '
            f'clip-path="url(#ill-clip)" href="{uri}" xlink:href="{uri}"/>'
        )
        y += img_h + 44 * s

    # Key-number cards.
    if key_numbers:
        count = len(key_numbers)
        gap = 20 * s
        card_w = (inner - gap * (count - 1)) / count
        pad = 24 * s
        label_fs = 17 * s
        label_lh = label_fs * 1.35
        laid: List[Tuple[str, float, List[str]]] = []
        for value, label in key_numbers:
            avail = card_w - 2 * pad
            value_fs = 46 * s
            if value:
                needed = text_units(value) * CHAR_EM * BOLD_FACTOR
                value_fs = max(min(value_fs, avail / needed), 18 * s)
                limit = avail / (value_fs * CHAR_EM * BOLD_FACTOR)
                if text_units(value) > limit:
                    value = _ellipsize(value, limit)
            laid.append((value, value_fs, _wrap_px(label, avail, label_fs, 3)))
        value_box = max(fs for _, fs, _ in laid) * 1.15
        max_label = max(len(lines) for _, _, lines in laid)
        card_h = pad + value_box + 8 * s + max(max_label, 1) * label_lh + pad
        for i, (value, value_fs, label_lines) in enumerate(laid):
            x = margin + i * (card_w + gap)
            cx = x + card_w / 2
            parts.append(
                f'<rect x="{_n(x)}" y="{_n(y)}" width="{_n(card_w)}" '
                f'height="{_n(card_h)}" rx="{_n(18 * s)}" fill="{_CARD_FILL}" '
                f'stroke="{pal["accent_soft"]}" stroke-width="{_n(2 * s)}"/>'
                f'<rect x="{_n(cx - 24 * s)}" y="{_n(y)}" width="{_n(48 * s)}" '
                f'height="{_n(5 * s)}" rx="{_n(2.5 * s)}" fill="{pal["accent"]}"/>'
            )
            value_top = y + pad + (value_box - value_fs * 1.15) / 2
            parts.append(
                _text_block(
                    [value] if value else [],
                    cx,
                    value_top,
                    value_fs,
                    value_fs * 1.15,
                    pal["accent"],
                    800,
                    "middle",
                )
            )
            parts.append(
                _text_block(
                    label_lines,
                    cx,
                    y + pad + value_box + 8 * s,
                    label_fs,
                    label_lh,
                    pal["muted"],
                    500,
                    "middle",
                )
            )
        y += card_h + 44 * s

    # Section cards, two per row; an odd last card spans the full width.
    if sections:
        gap = 24 * s
        col_w = (inner - gap) / 2
        pad = 28 * s
        icon_d = 56 * s
        head_fs = 23 * s
        head_lh = head_fs * 1.25
        body_fs = 17.5 * s
        body_lh = body_fs * 1.5
        for row_start in range(0, len(sections), 2):
            row = sections[row_start : row_start + 2]
            card_w = col_w if len(row) == 2 else inner
            cards = []
            for heading, body, icon in row:
                head_w = card_w - 2 * pad - icon_d - 18 * s
                head_lines = _wrap_px(heading, head_w, head_fs, 3, bold=True)
                body_lines = _wrap_px(body, card_w - 2 * pad, body_fs, 16)
                top_h = max(icon_d, len(head_lines) * head_lh)
                height = pad + top_h + pad
                if body_lines:
                    height += 16 * s + len(body_lines) * body_lh
                cards.append((head_lines, body_lines, icon, top_h, height))
            row_h = max(card[4] for card in cards)
            for col, (head_lines, body_lines, icon, top_h, _) in enumerate(cards):
                x = margin + col * (col_w + gap)
                parts.append(
                    f'<rect x="{_n(x)}" y="{_n(y)}" width="{_n(card_w)}" '
                    f'height="{_n(row_h)}" rx="{_n(20 * s)}" fill="{_CARD_FILL}" '
                    f'stroke="{pal["accent_soft"]}" stroke-width="{_n(2 * s)}"/>'
                )
                cx = x + pad + icon_d / 2
                cy = y + pad + icon_d / 2
                icon_size = 28 * s
                parts.append(
                    f'<circle cx="{_n(cx)}" cy="{_n(cy)}" r="{_n(icon_d / 2)}" '
                    f'fill="{pal["accent_soft"]}"/>'
                    f'<g transform="translate({_n(cx - icon_size / 2)} '
                    f'{_n(cy - icon_size / 2)}) scale({icon_size / 24:.4f})">'
                    f'<path d="{escape_xml(icon)}" fill="none" '
                    f'stroke="{pal["accent"]}" stroke-width="2" '
                    f'stroke-linecap="round" stroke-linejoin="round"/></g>'
                )
                head_top = y + pad + (top_h - len(head_lines) * head_lh) / 2
                parts.append(
                    _text_block(
                        head_lines,
                        x + pad + icon_d + 18 * s,
                        head_top,
                        head_fs,
                        head_lh,
                        pal["text"],
                        700,
                    )
                )
                parts.append(
                    _text_block(
                        body_lines,
                        x + pad,
                        y + pad + top_h + 16 * s,
                        body_fs,
                        body_lh,
                        pal["muted"],
                    )
                )
            y += row_h + gap
        y += 20 * s

    # Takeaway band.
    if takeaway:
        pad = 32 * s
        bar = 8 * s
        label_fs = 15 * s
        text_fs = 24 * s
        text_lh = text_fs * 1.35
        text_lines = _wrap_px(takeaway, inner - 2 * pad - bar, text_fs, 6, bold=True)
        band_h = pad + label_fs * 1.3 + 10 * s + len(text_lines) * text_lh + pad
        parts.append(
            f'<rect x="{_n(margin)}" y="{_n(y)}" width="{_n(inner)}" '
            f'height="{_n(band_h)}" rx="{_n(20 * s)}" fill="{pal["accent_soft"]}"/>'
            f'<rect x="{_n(margin)}" y="{_n(y)}" width="{_n(bar)}" '
            f'height="{_n(band_h)}" rx="{_n(bar / 2)}" fill="{pal["accent"]}"/>'
        )
        parts.append(
            _text_block(
                ["KEY TAKEAWAY"],
                margin + bar + pad,
                y + pad,
                label_fs,
                label_fs * 1.3,
                pal["accent"],
                800,
                extra=f' letter-spacing="{_n(1.5 * s)}"',
            )
        )
        parts.append(
            _text_block(
                text_lines,
                margin + bar + pad,
                y + pad + label_fs * 1.3 + 10 * s,
                text_fs,
                text_lh,
                pal["text"],
                600,
            )
        )
        y += band_h + 32 * s

    # Footer.
    footer = "Made with Open Notebook"
    if source_ids:
        count = len(source_ids)
        footer += f" · based on {count} source{'s' if count != 1 else ''}"
    foot_fs = 14 * s
    parts.append(_text_block([footer], margin, y, foot_fs, foot_fs * 1.3, pal["muted"]))
    page_h = y + foot_fs * 1.3 + 40 * s

    head = (
        f'<svg xmlns="http://www.w3.org/2000/svg" '
        f'xmlns:xlink="http://www.w3.org/1999/xlink" width="{_n(page_w)}" '
        f'height="{_n(page_h)}" viewBox="0 0 {_n(page_w)} {_n(page_h)}" '
        f'role="img" aria-labelledby="ig-title">'
        f'<title id="ig-title">{escape_xml(title)}</title>'
    )
    if subtitle:
        head += f"<desc>{escape_xml(subtitle)}</desc>"
    if defs:
        head += "<defs>" + "".join(defs) + "</defs>"
    background = (
        f'<rect x="0" y="0" width="{_n(page_w)}" height="{_n(page_h)}" '
        f'fill="{pal["background"]}"/>'
    )
    body = "".join(part for part in parts if part)
    return f'{head}<g font-family="{FONT_STACK}">{background}{body}</g></svg>'
