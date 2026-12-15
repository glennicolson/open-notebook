"""Tables and figures as chunks of their own (ADR-036).

Docling writes a document as Markdown: tables as Markdown tables, pictures as
``<!-- image -->`` placeholders (or ``![alt](...)``) followed or preceded by
their caption ("Figure 3: ..."). Split by the ordinary text splitters, a
table is cut into pieces mid-row and a caption ends up glued to unrelated
text. ``typed_chunks()`` lifts each table (with its "Table N" caption) and
each figure caption out of the text first, keeps them whole (a long table is
split by rows with its header repeated), and chunks the remaining text as
before. Every chunk carries a type: ``text``, ``table`` or ``figure``.
"""

import re
from typing import List, Optional, Tuple

from open_notebook.utils.chunking import CHUNK_SIZE, ContentType, chunk_text
from open_notebook.utils.token_utils import token_count

CHUNK_TYPES = ("text", "table", "figure")
_TABLE_ROW_RE = re.compile(r"^\s*\|.*\|\s*$")
_TABLE_SEPARATOR_RE = re.compile(r"^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?\s*$")
_IMAGE_RE = re.compile(r"^\s*(<!--\s*image\s*-->|!\[[^\]]*\]\([^)]*\))\s*$", re.I)
_FIGURE_CAPTION_RE = re.compile(r"^\s*(\*\*|_)?(figure|fig\.|chart|image)\s*\d+", re.I)
_TABLE_CAPTION_RE = re.compile(r"^\s*(\*\*|_)?table\s*\d+", re.I)

TypedChunk = Tuple[str, str]


def _is_table_start(lines: List[str], index: int) -> bool:
    return (
        index + 1 < len(lines)
        and bool(_TABLE_ROW_RE.match(lines[index]))
        and bool(_TABLE_SEPARATOR_RE.match(lines[index + 1]))
    )


def _split_table(table: str, caption: Optional[str]) -> List[str]:
    """Keep a table whole, or split it by rows with the header repeated."""
    prefix = f"{caption}\n\n" if caption else ""
    if token_count(prefix + table) <= CHUNK_SIZE:
        return [prefix + table]
    rows = table.splitlines()
    header, body = rows[:2], rows[2:]
    pieces: List[str] = []
    current: List[str] = []
    for row in body:
        candidate = "\n".join(header + current + [row])
        if current and token_count(prefix + candidate) > CHUNK_SIZE:
            pieces.append(prefix + "\n".join(header + current))
            current = []
        current.append(row)
    if current or not pieces:
        pieces.append(prefix + "\n".join(header + current))
    return pieces


def has_structure(text: str) -> bool:
    lines = text.splitlines()
    return any(_is_table_start(lines, i) for i in range(len(lines))) or any(
        _IMAGE_RE.match(line) for line in lines
    )


def extract_structures(text: str) -> Tuple[List[TypedChunk], str]:
    """Return the tables and figures found, and the text with them removed."""
    lines = text.splitlines()
    structures: List[TypedChunk] = []
    remaining: List[str] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        if _is_table_start(lines, i):
            start = i
            while i < len(lines) and _TABLE_ROW_RE.match(lines[i]):
                i += 1
            table = "\n".join(lines[start:i])
            caption: Optional[str] = None
            # A "Table N" caption just above (ignoring one blank line) or below.
            while remaining and not remaining[-1].strip():
                remaining.pop()
            if remaining and _TABLE_CAPTION_RE.match(remaining[-1]):
                caption = remaining.pop().strip()
            else:
                j = i
                while j < len(lines) and not lines[j].strip() and j - i < 2:
                    j += 1
                if j < len(lines) and _TABLE_CAPTION_RE.match(lines[j]):
                    caption = lines[j].strip()
                    i = j + 1
            for piece in _split_table(table, caption):
                structures.append(("table", piece))
            continue
        if _IMAGE_RE.match(line):
            caption_lines: List[str] = []
            j = i + 1
            while j < len(lines) and not lines[j].strip() and j - i < 3:
                j += 1
            if j < len(lines) and _FIGURE_CAPTION_RE.match(lines[j]):
                caption_lines.append(lines[j].strip())
                i = j + 1
            else:
                while remaining and not remaining[-1].strip():
                    remaining.pop()
                if remaining and _FIGURE_CAPTION_RE.match(remaining[-1]):
                    caption_lines.append(remaining.pop().strip())
                i += 1
            alt = re.match(r"^\s*!\[([^\]]*)\]", line)
            if alt and alt.group(1).strip():
                caption_lines.insert(0, f"Image: {alt.group(1).strip()}")
            if caption_lines:
                structures.append(("figure", "\n".join(caption_lines)))
            continue
        if _FIGURE_CAPTION_RE.match(line) and len(line) < 600:
            structures.append(("figure", line.strip()))
            i += 1
            continue
        remaining.append(line)
        i += 1
    return structures, "\n".join(remaining)


def typed_chunks(
    text: str,
    content_type: Optional[ContentType] = None,
    file_path: Optional[str] = None,
) -> List[TypedChunk]:
    """Chunk a source's text into (chunk_type, content) pairs.

    Text without tables or pictures is chunked exactly as ``chunk_text()``
    does, every chunk typed ``text``.
    """
    if not text or not text.strip():
        return []
    if not has_structure(text):
        return [("text", chunk) for chunk in chunk_text(text, content_type, file_path)]
    structures, rest = extract_structures(text)
    chunks: List[TypedChunk] = [
        ("text", chunk)
        for chunk in chunk_text(rest, content_type, file_path)
        if chunk.strip()
    ]
    return chunks + [item for item in structures if item[1].strip()]
