"""Image sources, Kindle books, transcripts, rich paste, chunk types."""

import struct
from types import SimpleNamespace
from typing import Any, Dict, List
from unittest.mock import AsyncMock, patch

import pytest

from open_notebook.exceptions import InvalidInputError
from open_notebook.extraction import ebooks, extract_special_file, images
from open_notebook.extraction.rich_text import (
    html_to_markdown,
    pasted_content_to_markdown,
)
from open_notebook.extraction.transcripts import normalize_segments
from open_notebook.utils.content_hash import content_hash
from open_notebook.utils.structured_chunks import (
    extract_structures,
    has_structure,
    typed_chunks,
)

# --- Kindle books ----------------------------------------------------------------


def palmdoc_literal(data: bytes) -> bytes:
    """Encode bytes as PalmDOC literals only (valid, uncompressed LZ77)."""
    out = bytearray()
    for start in range(0, len(data), 8):
        chunk = data[start : start + 8]
        out.append(len(chunk))
        out += chunk
    return bytes(out)


def build_mobi(
    html: bytes,
    *,
    compression: int = 1,
    encryption: int = 0,
    title: str = "Test Book",
    record_size: int = 64,
    trailing: bool = False,
) -> bytes:
    """A minimal MOBI file: PalmDB header, record 0, text records."""
    texts = [html[i : i + record_size] for i in range(0, len(html), record_size)]
    records_data = []
    for text in texts:
        body = palmdoc_literal(text) if compression == 2 else text
        if trailing:
            # flags bit 1: one trailing entry whose size byte is 0x83 (3 bytes)
            body += b"\x00\x00\x83"
        records_data.append(body)

    title_bytes = title.encode()
    mobi_length = 0xE8
    header = bytearray(16 + mobi_length)
    struct.pack_into(
        ">HHLHHH",
        header,
        0,
        compression,
        0,
        len(html),
        len(texts),
        record_size,
        encryption,
    )
    header[16:20] = b"MOBI"
    # header length, type, codepage (utf-8), uid, version
    struct.pack_into(">LLLLL", header, 20, mobi_length, 2, 65001, 1, 6)
    struct.pack_into(">LL", header, 0x54, len(header), len(title_bytes))
    if trailing:
        struct.pack_into(">H", header, 0xF2, 0b10)
    record0 = bytes(header) + title_bytes

    all_records = [record0] + records_data
    count = len(all_records)
    palm = bytearray(78 + 8 * count + 2)
    palm[0:9] = b"test_book"
    palm[60:68] = b"BOOKMOBI"
    struct.pack_into(">H", palm, 76, count)
    offset = len(palm)
    for index, record in enumerate(all_records):
        struct.pack_into(">LL", palm, 78 + 8 * index, offset, index)
        offset += len(record)
    return bytes(palm) + b"".join(all_records)


BOOK_HTML = (
    b"<html><body><h1>Chapter One</h1><p>It was a bright cold day.</p>"
    b"<mbp:pagebreak/><h2>Part Two</h2><p>The clocks were striking.</p>"
    b"<script>alert(1)</script></body></html>"
)


@pytest.mark.parametrize("compression", [1, 2])
def test_kindle_book_reads_both_compressions(tmp_path, compression):
    path = tmp_path / "book.azw3"
    path.write_bytes(build_mobi(BOOK_HTML, compression=compression))
    title, markdown = ebooks.extract_kindle_book(str(path))
    assert title == "Test Book"
    assert "# Chapter One" in markdown
    assert "## Part Two" in markdown
    assert "The clocks were striking." in markdown
    assert "alert" not in markdown


def test_kindle_trailing_entries_are_stripped(tmp_path):
    path = tmp_path / "book.mobi"
    path.write_bytes(build_mobi(BOOK_HTML, compression=2, trailing=True))
    _, markdown = ebooks.extract_kindle_book(str(path))
    assert "\x83" not in markdown
    assert "bright cold day" in markdown


def test_kindle_drm_is_refused(tmp_path):
    path = tmp_path / "book.azw"
    path.write_bytes(build_mobi(BOOK_HTML, encryption=2))
    with pytest.raises(ebooks.EbookError, match="DRM"):
        ebooks.extract_kindle_book(str(path))


def test_kindle_huffman_is_refused(tmp_path):
    path = tmp_path / "book.mobi"
    path.write_bytes(build_mobi(BOOK_HTML, compression=17480))
    with pytest.raises(ebooks.EbookError, match="Huffman"):
        ebooks.extract_kindle_book(str(path))


def test_not_a_kindle_file(tmp_path):
    path = tmp_path / "book.mobi"
    path.write_bytes(b"not a book" * 20)
    with pytest.raises(ebooks.EbookError):
        ebooks.extract_kindle_book(str(path))


def test_kindle_detected_by_magic(tmp_path):
    path = tmp_path / "book.bin"
    path.write_bytes(build_mobi(BOOK_HTML))
    assert ebooks.is_kindle_file(str(path))
    assert not ebooks.is_kindle_file(str(tmp_path / "missing.bin"))


def test_palmdoc_back_reference():
    # "abcabc": three literals, then distance 3 / length 3.
    pair = (3 << 3) | (3 - 3)
    data = b"abc" + bytes([0x80 | (pair >> 8), pair & 0xFF])
    assert ebooks.palmdoc_decompress(data) == b"abcabc"
    # 0xC0 and above: a space, then the byte XOR 0x80.
    assert ebooks.palmdoc_decompress(bytes([ord("x") ^ 0x80])) == b" x"


@pytest.mark.asyncio
async def test_special_file_routes_kindle_books(tmp_path):
    path = tmp_path / "book.mobi"
    path.write_bytes(build_mobi(BOOK_HTML))
    output = await extract_special_file(str(path))
    assert output is not None
    assert output.title == "Test Book"
    assert "Chapter One" in output.content


# --- images --------------------------------------------------------------------


def make_png(path, size=(40, 20)):
    from PIL import Image

    Image.new("RGB", size, (255, 255, 255)).save(path)
    return str(path)


def test_order_ocr_result_reads_lines_in_order():
    result = [
        [[[120, 50], [200, 50], [200, 70], [120, 70]], "world", 0.9],
        [[[10, 52], [100, 52], [100, 70], [10, 70]], "Hello", 0.9],
        [[[10, 10], [100, 10], [100, 30], [10, 30]], "Title", 0.9],
        [[[10, 100], [100, 100]], "", 0.1],
        "garbage",
    ]
    assert images.order_ocr_result(result) == ["Title", "Hello world"]


@pytest.mark.asyncio
async def test_image_without_any_reader_says_what_to_do(tmp_path):
    path = make_png(tmp_path / "scan.png")
    with patch.object(images, "local_ocr_available", return_value=False):
        with pytest.raises(ValueError) as error:
            await images.extract_image_text(path, vision_model_id=None)
    assert str(error.value) == images.NO_IMAGE_READER_MESSAGE


@pytest.mark.asyncio
async def test_image_with_local_ocr_only(tmp_path):
    path = make_png(tmp_path / "scan.png")
    with (
        patch.object(images, "local_ocr_available", return_value=True),
        patch.object(images, "_ocr_lines", return_value=["Invoice 42", "Total 10"]),
    ):
        text = await images.extract_image_text(path, vision_model_id=None)
    assert text.startswith("## Text in the image")
    assert "Invoice 42\nTotal 10" in text


@pytest.mark.asyncio
async def test_image_with_vision_model_gets_ocr_hint(tmp_path):
    path = make_png(tmp_path / "photo.jpg")
    describe = AsyncMock(return_value="## Description\n\nA white square.")
    with (
        patch.object(images, "local_ocr_available", return_value=True),
        patch.object(images, "_ocr_lines", return_value=["hint"]),
        patch.object(images, "describe_with_vision_model", describe),
    ):
        text = await images.extract_image_text(path, vision_model_id="model:vision")
    assert text == "## Description\n\nA white square."
    args = describe.await_args_list[-1].args
    assert args[1] == "model:vision" and args[2] == "photo.jpg" and args[3] == "hint"


@pytest.mark.asyncio
async def test_image_with_no_text_and_no_model_fails_clearly(tmp_path):
    path = make_png(tmp_path / "blank.png")
    with (
        patch.object(images, "local_ocr_available", return_value=True),
        patch.object(images, "_ocr_lines", return_value=[]),
    ):
        with pytest.raises(ValueError, match="No text was found"):
            await images.extract_image_text(path, vision_model_id=None)


@pytest.mark.asyncio
async def test_describe_with_vision_model_sends_the_image(tmp_path):
    from PIL import Image

    image = Image.new("RGB", (4000, 1000))
    model = SimpleNamespace(
        ainvoke=AsyncMock(return_value=SimpleNamespace(content="<think>x</think>Done"))
    )
    with patch(
        "open_notebook.ai.provision.provision_langchain_model",
        AsyncMock(return_value=model),
    ) as provision:
        text = await images.describe_with_vision_model(image, "model:v", "a.png", "ocr")
    assert text == "Done"
    assert provision.await_args_list[-1].args[1] == "model:v"
    message = model.ainvoke.await_args_list[-1].args[0][0]
    image_part = message.content[1]
    assert image_part["image_url"]["url"].startswith("data:image/")


def test_image_to_data_url_downscales():
    from PIL import Image

    url = images.image_to_data_url(Image.new("RGB", (5000, 100)), max_side=100)
    assert url.startswith("data:image/")


def test_heic_and_gif_are_images(tmp_path):
    from PIL import Image

    gif = tmp_path / "anim.gif"
    Image.new("P", (10, 10)).save(gif)
    assert images.is_image_file(str(gif))
    assert images.is_image_file("photo.HEIC")
    assert images.load_image(str(gif)).mode == "RGB"


@pytest.mark.asyncio
async def test_special_file_leaves_images_to_docling(tmp_path):
    path = make_png(tmp_path / "scan.png")
    assert await extract_special_file(str(path), document_engine="docling") is None
    assert await extract_special_file(str(tmp_path / "doc.pdf")) is None
    assert await extract_special_file(None) is None


# --- transcripts -----------------------------------------------------------------


def test_normalize_segments_offsets_split_parts():
    parts: Dict[str, List[Any]] = {
        "/tmp/talk_002.mp3": [
            {"start": 1.0, "end": 2.0, "text": "second part"},
        ],
        "/tmp/talk_001.mp3": [
            SimpleNamespace(start=0.0, end=1.5, text=" hello "),
            {"start": None, "end": 1, "text": "skipped"},
            {"start": 3, "end": 4, "text": ""},
        ],
    }
    merged = normalize_segments(parts, part_seconds=600)
    assert merged == [
        {"start": 0.0, "end": 1.5, "text": "hello", "speaker": None},
        {"start": 601.0, "end": 602.0, "text": "second part", "speaker": None},
    ]


def test_normalize_segments_single_file():
    merged = normalize_segments({"/tmp/audio.wav": [{"start": "2", "text": "x"}]}, 0)
    assert merged == [{"start": 2.0, "end": 2.0, "text": "x", "speaker": None}]


def test_normalize_segments_keeps_provider_speaker_labels():
    merged = normalize_segments(
        {
            "/tmp/a.wav": [
                SimpleNamespace(start=0, end=1, text="hi", metadata={"speaker": 0}),
                {"start": 1, "end": 2, "text": "yo", "speaker": "Ana"},
            ]
        },
        0,
    )
    assert [m["speaker"] for m in merged] == ["Speaker 1", "Ana"]


def test_clean_transcript_segments_is_the_one_shape():
    from open_notebook.extraction.transcripts import clean_transcript_segments

    cleaned = clean_transcript_segments(
        [
            {"start": "4", "end": 5, "text": " later ", "speaker": ""},
            {"start": 1, "text": "first"},
            {"start": 2, "end": 3, "text": "   "},
            {"end": 3, "text": "no start"},
        ]
    )
    assert cleaned == [
        {"start": 1.0, "end": 1.0, "text": "first", "speaker": None},
        {"start": 4.0, "end": 5.0, "text": "later", "speaker": None},
    ]


def test_source_model_reads_old_and_new_segments_alike():
    from open_notebook.domain.notebook import Source

    old_row = Source(transcript_segments=[{"start": 0, "end": 1, "text": "a"}])
    voice_row = Source(
        transcript_segments=[{"start": 0, "end": 1, "text": "a", "speaker": "S1"}]
    )
    assert old_row.transcript_segments == [
        {"start": 0.0, "end": 1.0, "text": "a", "speaker": None}
    ]
    assert voice_row.transcript_segments == [
        {"start": 0.0, "end": 1.0, "text": "a", "speaker": "S1"}
    ]
    assert Source(transcript_segments=None).transcript_segments is None


# --- rich paste ------------------------------------------------------------------


def test_html_paste_keeps_headings_and_links_and_drops_scripts():
    html = (
        "<h1>Report</h1><p>See <a href='https://example.org/a'>this</a> and "
        "<a href='javascript:alert(1)'>that</a>.</p><script>evil()</script>"
        "<ul><li>one</li><li>two</li></ul><img src='https://example.org/x.png'>"
    )
    markdown, title = pasted_content_to_markdown(html=html)
    assert title == "Report"
    assert markdown.startswith("# Report")
    assert "[this](https://example.org/a)" in markdown
    assert "javascript" not in markdown and "evil" not in markdown
    assert "- one" in markdown
    assert "x.png" not in markdown


def test_markdown_paste_strips_unsafe_links():
    markdown, title = pasted_content_to_markdown(
        markdown="## Notes\n[ok](https://example.org) [bad](data:text/html,x)"
    )
    assert title == "Notes"
    assert "[ok](https://example.org)" in markdown
    assert "data:" not in markdown


def test_empty_paste_is_refused():
    with pytest.raises(InvalidInputError):
        pasted_content_to_markdown(html="  ", markdown="")
    with pytest.raises(InvalidInputError):
        pasted_content_to_markdown(html="<script>x</script>")


def test_html_to_markdown_tables():
    markdown = html_to_markdown(
        "<table><tr><th>A</th><th>B</th></tr><tr><td>1</td><td>2</td></tr></table>"
    )
    assert "| A | B |" in markdown


# --- content hash and chunk types ----------------------------------------------------


def test_content_hash_ignores_surrounding_whitespace():
    assert content_hash("  text\n") == content_hash("text")
    assert content_hash(b"text") == content_hash("text")
    assert content_hash("a") != content_hash("b")


DOCLING_TEXT = """# Results

Some introduction text about the study.

Table 1: Yearly totals

| Year | Total |
|------|-------|
| 2023 | 10 |
| 2024 | 12 |

More discussion after the table.

<!-- image -->
Figure 2: Growth over time

Closing words.
"""


def test_structured_chunks_find_tables_and_figures():
    assert has_structure(DOCLING_TEXT)
    structures, rest = extract_structures(DOCLING_TEXT)
    kinds = [kind for kind, _ in structures]
    assert kinds == ["table", "figure"]
    table = structures[0][1]
    assert table.startswith("Table 1: Yearly totals")
    assert "| 2024 | 12 |" in table
    assert "Figure 2: Growth over time" in structures[1][1]
    assert "| Year |" not in rest
    assert "More discussion" in rest


def test_typed_chunks_plain_text_is_all_text():
    chunks = typed_chunks("Just a paragraph of text.\n\nAnother one.")
    assert chunks and all(kind == "text" for kind, _ in chunks)
    assert typed_chunks("   ") == []


def test_typed_chunks_mixed():
    chunks = typed_chunks(DOCLING_TEXT)
    kinds = {kind for kind, _ in chunks}
    assert kinds == {"text", "table", "figure"}


def test_large_table_is_split_with_its_header():
    rows = "\n".join(f"| {i} | {'word ' * 40} |" for i in range(200))
    text = f"| Id | Text |\n|----|------|\n{rows}\n"
    structures, _ = extract_structures(text)
    tables = [content for kind, content in structures if kind == "table"]
    assert len(tables) > 1
    assert all(table.lstrip().startswith("| Id | Text |") for table in tables)
