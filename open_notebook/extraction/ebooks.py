"""Kindle e-books (MOBI, AZW, AZW3/KF8) without DRM, in pure Python.

The format is a Palm database: record 0 holds the PalmDOC and MOBI headers,
the next ``record_count`` records hold the book's HTML, each compressed on its
own. This reader handles the two compressions DRM-free books use in practice
(none and PalmDOC LZ77), strips the per-record trailing entries, joins the
records, and turns the HTML into Markdown. Encrypted (DRM) books and the rare
Huffman/CDIC compression are refused with a clear message.

No third-party converter is used: the common Python MOBI tools derive from
GPL code, and text extraction needs only this much of the format.
"""

import re
import struct
from pathlib import Path
from typing import List, Optional, Tuple

KINDLE_EXTENSIONS = {".mobi", ".azw", ".azw3", ".prc", ".kf8"}
MAX_BOOK_BYTES = 200 * 1024 * 1024

_COMPRESSION_NONE = 1
_COMPRESSION_PALMDOC = 2
_COMPRESSION_HUFFCDIC = 17480


class EbookError(ValueError):
    """The e-book cannot be read (DRM, unsupported compression, corrupt)."""


def is_kindle_file(file_path: Optional[str]) -> bool:
    if not file_path:
        return False
    if Path(str(file_path)).suffix.lower() in KINDLE_EXTENSIONS:
        return True
    try:
        with open(file_path, "rb") as handle:
            header = handle.read(68)
    except OSError:
        return False
    return len(header) >= 68 and header[60:68] == b"BOOKMOBI"


def palmdoc_decompress(data: bytes) -> bytes:
    """Decompress one PalmDOC (LZ77) record."""
    out = bytearray()
    i = 0
    length = len(data)
    while i < length:
        c = data[i]
        i += 1
        if 1 <= c <= 8:
            out += data[i : i + c]
            i += c
        elif c < 0x80:
            out.append(c)
        elif c >= 0xC0:
            out.append(0x20)
            out.append(c ^ 0x80)
        else:
            if i >= length:
                break
            pair = (c << 8) | data[i]
            i += 1
            distance = (pair >> 3) & 0x07FF
            count = (pair & 7) + 3
            if distance == 0 or distance > len(out):
                raise EbookError("The e-book's text is corrupt.")
            for _ in range(count):
                out.append(out[-distance])
    return bytes(out)


def _trailing_entry_size(data: bytes, size: int) -> int:
    bitpos = 0
    result = 0
    while size > 0:
        value = data[size - 1]
        result |= (value & 0x7F) << bitpos
        bitpos += 7
        size -= 1
        if (value & 0x80) or bitpos >= 28 or size == 0:
            return result
    return result


def trailing_data_size(data: bytes, flags: int) -> int:
    """Size of the extra entries a record carries after its text."""
    size = len(data)
    total = 0
    test = flags >> 1
    while test:
        if test & 1:
            total += _trailing_entry_size(data, size - total)
        test >>= 1
    if flags & 1 and size - total - 1 >= 0:
        total += (data[size - total - 1] & 0x3) + 1
    return min(total, size)


def _records(data: bytes) -> List[Tuple[int, int]]:
    if len(data) < 78 or data[60:68] not in (b"BOOKMOBI", b"TEXtREAd"):
        raise EbookError("This file is not a MOBI/AZW e-book.")
    (count,) = struct.unpack_from(">H", data, 76)
    offsets = [
        struct.unpack_from(">L", data, 78 + 8 * index)[0] for index in range(count)
    ]
    offsets.append(len(data))
    return [(offsets[i], offsets[i + 1]) for i in range(count)]


def _title(data: bytes, header: bytes, mobi_length: int) -> str:
    title = ""
    if mobi_length >= 0x5C - 16 and len(header) >= 0x5C:
        offset, length = struct.unpack_from(">LL", header, 0x54)
        if 0 < length < 1024 and offset + length <= len(header):
            title = header[offset : offset + length].decode("utf-8", "replace")
    if not title:
        title = data[0:32].split(b"\x00", 1)[0].decode("latin-1").replace("_", " ")
    return title.strip()


def read_kindle_html(data: bytes) -> Tuple[str, str]:
    """Return (title, html) of a DRM-free Kindle book."""
    records = _records(data)
    if not records:
        raise EbookError("The e-book has no records.")
    start, end = records[0]
    header = data[start:end]
    if len(header) < 16:
        raise EbookError("The e-book's header is missing.")
    compression, _, _, record_count, _, encryption = struct.unpack_from(
        ">HHLHHH", header, 0
    )
    if encryption != 0:
        raise EbookError(
            "This e-book is protected by DRM and cannot be read. Only DRM-free "
            "MOBI/AZW3 files are supported."
        )
    if compression == _COMPRESSION_HUFFCDIC:
        raise EbookError(
            "This e-book uses Huffman/CDIC compression, which is not supported. "
            "Convert it to EPUB and add that instead."
        )
    if compression not in (_COMPRESSION_NONE, _COMPRESSION_PALMDOC):
        raise EbookError("This e-book uses an unknown compression.")

    encoding = "cp1252"
    extra_flags = 0
    mobi_length = 0
    if header[16:20] == b"MOBI":
        mobi_length, _, codepage, _, version = struct.unpack_from(">LLLLL", header, 20)
        if codepage == 65001:
            encoding = "utf-8"
        if mobi_length >= 0xE4 and version >= 5 and len(header) >= 0xF4:
            (extra_flags,) = struct.unpack_from(">H", header, 0xF2)

    parts: List[bytes] = []
    total = 0
    for index in range(1, min(record_count, len(records) - 1) + 1):
        record_start, record_end = records[index]
        record = data[record_start:record_end]
        if extra_flags:
            record = record[: len(record) - trailing_data_size(record, extra_flags)]
        text = (
            palmdoc_decompress(record)
            if compression == _COMPRESSION_PALMDOC
            else record
        )
        total += len(text)
        if total > MAX_BOOK_BYTES:
            raise EbookError("The e-book's text is too large.")
        parts.append(text)
    html = b"".join(parts).decode(encoding, "replace")
    return _title(data, header, mobi_length), html


_DROP_TAGS_RE = re.compile(
    r"<(script|style)\b[^>]*>.*?</\1>", flags=re.IGNORECASE | re.DOTALL
)


def kindle_html_to_markdown(html: str) -> str:
    from markdownify import markdownify

    cleaned = _DROP_TAGS_RE.sub("", html)
    cleaned = re.sub(r"<mbp:pagebreak\s*/?>", "\n\n", cleaned, flags=re.IGNORECASE)
    text = markdownify(cleaned, heading_style="ATX", strip=["img", "a"])
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def extract_kindle_book(file_path: str) -> Tuple[str, str]:
    """Return (title, markdown) for a DRM-free MOBI/AZW/AZW3 file."""
    path = Path(file_path)
    if path.stat().st_size > MAX_BOOK_BYTES:
        raise EbookError("The e-book is too large.")
    title, html = read_kindle_html(path.read_bytes())
    markdown = kindle_html_to_markdown(html)
    if not markdown:
        raise EbookError("No text was found in this e-book.")
    return title, markdown
