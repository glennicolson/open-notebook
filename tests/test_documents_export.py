"""Markdown -> DOCX / PDF export of Studio artifacts."""

import io

import pytest
from docx import Document
from docx.oxml.ns import qn
from pypdf import PdfReader

from open_notebook.artifacts import documents
from open_notebook.artifacts.documents import (
    markdown_to_docx,
    markdown_to_pdf,
    parse_inline,
    parse_markdown,
)

RICH = """# Study guide

An intro with **bold words**, *italic*, _also italic_, `inline code` and a
[link](https://example.org/page) plus a [relative one](notes.html).

## Key points

- First point
- Second **important** point
  - Nested detail
    - Deeper detail
1. Step one
2. Step two

> A quoted line
> that continues.

```python
def hello():
    return "world"
```

---

| Term | Meaning |
|------|:-------:|
| **API** | Application programming interface |
| CPU | Central processing unit |

### Third level

Closing paragraph.
"""

NON_LATIN = """# Ελληνικά και русский

Greek: Καλημέρα κόσμε. Cyrillic: Привет, мир. CJK: 你好，世界。日本語のテキスト。
Arabic: مرحبا. Emoji: 🎉 “smart quotes” — dashes … and € signs.

- **Ζήτω** _курсив_ `代码`

| Α | Б | 中 |
|---|---|---|
| α | б | 文 |

```
print("Привет")
```
"""


def _docx(data: bytes):
    return Document(io.BytesIO(data))


def test_parse_markdown_blocks():
    kinds = [block.kind for block in parse_markdown(RICH)]
    assert kinds[0] == "heading"
    for kind in ("paragraph", "list_item", "quote", "code", "hr", "table"):
        assert kind in kinds
    items = [b for b in parse_markdown(RICH) if b.kind == "list_item"]
    assert [b.level for b in items[:4]] == [0, 0, 1, 2]
    assert items[4].label == "1."


def test_parse_inline_spans():
    spans = parse_inline("a **b** *c* `d` [e](https://x.org) \\*f\\*")
    assert any(s.text == "b" and s.bold for s in spans)
    assert any(s.text == "c" and s.italic for s in spans)
    assert any(s.text == "d" and s.code for s in spans)
    assert any(s.text == "e" and s.url == "https://x.org" for s in spans)
    assert "".join(s.text for s in spans).endswith("*f*")


def test_docx_from_rich_markdown():
    document = _docx(markdown_to_docx(RICH, "Study guide"))
    assert document.core_properties.title == "Study guide"

    styles = {p.style.name for p in document.paragraphs}
    assert {"Heading 1", "Heading 2", "Heading 3"} <= styles
    assert "List Bullet" in styles and "List Bullet 2" in styles
    # The title repeats the first heading, so it is not added twice.
    assert sum(p.text == "Study guide" for p in document.paragraphs) == 1

    bold_runs = [r.text for p in document.paragraphs for r in p.runs if r.bold]
    assert "bold words" in bold_runs

    assert len(document.tables) == 1
    table = document.tables[0]
    assert table.cell(0, 0).text == "Term"
    assert table.cell(1, 0).text == "API"

    body = document.element.body
    links = body.findall(".//" + qn("w:hyperlink"))
    assert len(links) == 1
    texts = "\n".join(p.text for p in document.paragraphs)
    assert "relative one (notes.html)" in texts
    assert 'return "world"' in texts
    assert "Step one" in texts


def test_docx_title_added_when_different():
    document = _docx(markdown_to_docx("Just text.", "My briefing"))
    assert document.paragraphs[0].text == "My briefing"
    assert document.paragraphs[0].style.name == "Title"


def test_pdf_from_rich_markdown():
    data = markdown_to_pdf(RICH, "Study guide")
    assert data.startswith(b"%PDF")
    reader = PdfReader(io.BytesIO(data))
    text = "".join(page.extract_text() for page in reader.pages)
    assert "Key points" in text
    assert "Application programming interface" in text


@pytest.mark.parametrize("export", [markdown_to_docx, markdown_to_pdf])
def test_non_latin_text_never_crashes(export):
    assert export(NON_LATIN, "Δοκιμή 测试")


def test_pdf_without_unicode_font_replaces_characters(monkeypatch):
    monkeypatch.setattr(documents, "font_path", lambda bold=False: None)
    data = markdown_to_pdf(NON_LATIN + "\n\n" + RICH, "Δοκιμή 测试")
    assert data.startswith(b"%PDF")
    text = PdfReader(io.BytesIO(data)).pages[0].extract_text()
    assert "?" in text


@pytest.mark.parametrize("markdown", ["", "   \n\n  ", "#", "|a|\n|-|"])
def test_empty_or_degenerate_markdown(markdown):
    assert markdown_to_pdf(markdown, "").startswith(b"%PDF")
    _docx(markdown_to_docx(markdown, ""))


def test_very_long_words_and_wide_tables():
    long_word = "x" * 5000
    wide = "|" + "|".join(f"c{i}" for i in range(12)) + "|\n"
    wide += "|" + "|".join("-" for _ in range(12)) + "|\n"
    wide += "|" + "|".join("v" for _ in range(12)) + "|\n"
    tall_cell = "| a | b |\n|---|---|\n| " + "word " * 3000 + " | z |\n"
    markdown = (
        f"# {long_word}\n\n{long_word}\n\n- {long_word}\n\n```\n{long_word}\n```\n\n"
    )
    markdown += wide + "\n" + tall_cell
    assert markdown_to_pdf(markdown, long_word).startswith(b"%PDF")
    _docx(markdown_to_docx(markdown, long_word))


def test_control_characters_are_dropped():
    document = _docx(markdown_to_docx("bad\x00text\x0b here", "t\x01itle"))
    assert "badtext here" in [p.text for p in document.paragraphs]
    assert markdown_to_pdf("bad\x00text", "x").startswith(b"%PDF")


def test_hostile_emphasis_is_fast():
    import time

    start = time.monotonic()
    markdown_to_docx("a* " * 5000 + "_b " * 5000 + "**c " * 5000, "t")
    assert time.monotonic() - start < 20
