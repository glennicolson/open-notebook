"""Export Markdown as a Word document (DOCX) or a PDF.

Every text Studio artifact (briefing, study guide, FAQ, and the Markdown
rendering of any other artifact) can be downloaded as ``.docx`` or ``.pdf``.
Both exporters share one small Markdown reader that understands the subset
the generators write:

* ``#`` .. ``######`` headings, paragraphs, hard line breaks
* ``-`` / ``*`` / ``+`` and ``1.`` / ``1)`` lists, nested by indentation
* ``>`` block quotes, fenced code blocks (````` or ``~~~``), ``---`` rules
* GitHub tables (``| a | b |`` with a ``|---|---|`` separator row)
* inline ``**bold**``, ``*italic*`` / ``_italic_``, ```code```,
  ``~~strike~~`` and ``[text](url)`` links

Nothing is fetched or executed: images (``![alt](src)``) are written as their
alt text and URL, and only ``http``, ``https`` and ``mailto`` links become
clickable. Both functions are synchronous; run them with
``asyncio.to_thread`` from async code.
"""

from __future__ import annotations

import io
import re
from dataclasses import dataclass, replace
from typing import Any, List, Optional, Sequence, Tuple, Union

from docx import Document
from docx.enum.text import WD_COLOR_INDEX
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor
from fpdf import FPDF
from fpdf.enums import XPos, YPos

from open_notebook.artifacts.render.fonts import font_path

# --------------------------------------------------------------------------
# Markdown reader (shared by both exporters)
# --------------------------------------------------------------------------

#: Characters XML 1.0 forbids; python-docx refuses strings containing them.
_XML_INVALID = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f￾￿\ud800-\udfff]")
_MAX_LIST_DEPTH = 5
_LINK_SCHEMES = ("http://", "https://", "mailto:")

_FENCE = re.compile(r"^\s{0,3}(`{3,}|~{3,})(.*)$")
_HEADING = re.compile(r"^\s{0,3}(#{1,6})(?:\s+(.*?))?\s*$")
_HR = re.compile(r"^\s{0,3}([-*_])(?:\s*\1){2,}\s*$")
_QUOTE = re.compile(r"^\s{0,3}>\s?(.*)$")
_LIST_ITEM = re.compile(r"^(\s*)([-*+]|\d{1,9}[.)])\s+(.*)$")
_TABLE_SEPARATOR = re.compile(r"^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$")

# Bounded repetitions keep matching linear on hostile input such as a long run
# of unmatched asterisks.
_INLINE = re.compile(
    r"(?P<esc>\\[\\`*_{}\[\]()#+\-.!|>~])"
    r"|(?P<tick>`{1,3})(?P<code>.{1,2000}?)(?P=tick)"
    r"|\*\*(?P<b1>[^\s*].{0,2000}?)\*\*"
    r"|(?<![A-Za-z0-9])__(?P<b2>[^\s_].{0,2000}?)__(?![A-Za-z0-9])"
    r"|~~(?P<strike>[^\s~].{0,2000}?)~~"
    r"|\*(?P<i1>[^\s*](?:.{0,2000}?[^\s\\*])?)\*(?!\*)"
    r"|(?<![A-Za-z0-9_])_(?P<i2>[^\s_](?:.{0,2000}?[^\s\\_])?)_(?![A-Za-z0-9_])"
    r"|(?P<img>!)?\[(?P<ltext>[^\]]{0,2000})\]\((?P<url>[^)\s]{0,2000})"
    r"(?:\s+\"[^\"]{0,500}\")?\)"
    r"|<(?P<auto>(?:https?://|mailto:)[^>\s]{1,2000})>"
)


@dataclass(frozen=True)
class Span:
    """A piece of inline text with uniform formatting."""

    text: str
    bold: bool = False
    italic: bool = False
    code: bool = False
    strike: bool = False
    url: Optional[str] = None


@dataclass
class Block:
    """One block of the document.

    ``kind`` is one of heading, paragraph, list_item, quote, code, hr, table.
    """

    kind: str
    text: str = ""
    level: int = 0  # heading level, or list depth (0 = top level)
    label: str = ""  # list marker: "" for bullets, "3." for numbered items
    rows: Optional[List[List[str]]] = None


def clean_text(text: str) -> str:
    """Drop characters that XML (and therefore DOCX) cannot hold."""
    return _XML_INVALID.sub("", text)


def parse_inline(text: str, base: Optional[Span] = None) -> List[Span]:
    """Split inline Markdown into formatted spans."""
    style = base or Span("")
    spans: List[Span] = []
    pos = 0
    for match in _INLINE.finditer(text):
        if match.start() > pos:
            spans.append(replace(style, text=text[pos : match.start()]))
        pos = match.end()
        groups = match.groupdict()
        if groups["esc"]:
            spans.append(replace(style, text=groups["esc"][1]))
        elif groups["tick"]:
            code = groups["code"]
            if len(code) > 1 and code.startswith(" ") and code.endswith(" "):
                code = code[1:-1]
            spans.append(replace(style, text=code, code=True))
        elif groups["b1"] or groups["b2"]:
            inner = groups["b1"] or groups["b2"]
            spans.extend(parse_inline(inner, replace(style, bold=True)))
        elif groups["strike"]:
            spans.extend(parse_inline(groups["strike"], replace(style, strike=True)))
        elif groups["i1"] or groups["i2"]:
            inner = groups["i1"] or groups["i2"]
            spans.extend(parse_inline(inner, replace(style, italic=True)))
        elif groups["auto"]:
            spans.append(replace(style, text=groups["auto"], url=groups["auto"]))
        elif groups["url"] is not None:
            label = groups["ltext"] or ""
            url = groups["url"]
            if groups["img"]:
                label = f"[image: {label}]" if label else "[image]"
            if not url:
                spans.extend(parse_inline(label, style))
            elif label and not groups["img"]:
                for span in parse_inline(label, style):
                    spans.append(replace(span, url=url))
            else:
                spans.append(replace(style, text=label or url, url=url))
    if pos < len(text):
        spans.append(replace(style, text=text[pos:]))
    return [span for span in spans if span.text]


def plain_text(text: str) -> str:
    """Inline Markdown flattened to plain text (links as ``text (url)``)."""
    out: List[str] = []
    for span in parse_inline(text):
        out.append(span.text)
        if span.url and span.url != span.text:
            out.append(f" ({span.url})")
    return "".join(out)


def _split_row(line: str) -> List[str]:
    line = line.strip()
    if line.startswith("|"):
        line = line[1:]
    if line.endswith("|") and not line.endswith("\\|"):
        line = line[:-1]
    cells = re.split(r"(?<!\\)\|", line)
    return [cell.strip().replace("\\|", "|") for cell in cells]


def parse_markdown(markdown: str) -> List[Block]:
    """Read Markdown into a flat list of blocks."""
    text = clean_text((markdown or "").replace("\r\n", "\n").replace("\r", "\n"))
    lines = text.expandtabs(4).split("\n")
    blocks: List[Block] = []
    paragraph: List[str] = []
    list_indents: List[int] = []
    i = 0

    def flush_paragraph() -> None:
        if paragraph:
            joined = ""
            for n, line in enumerate(paragraph):
                hard_break = line.endswith("  ") or line.endswith("\\")
                piece = line.rstrip("\\").strip() if hard_break else line.strip()
                joined += piece
                if n < len(paragraph) - 1:
                    joined += "\n" if hard_break else " "
            blocks.append(Block("paragraph", text=joined))
            paragraph.clear()

    while i < len(lines):
        line = lines[i]
        stripped = line.strip()

        fence = _FENCE.match(line)
        if fence:
            flush_paragraph()
            list_indents.clear()
            marker = fence.group(1)
            code_lines: List[str] = []
            i += 1
            while i < len(lines):
                closing = lines[i].strip()
                if closing.startswith(marker[0] * len(marker)) and not closing.strip(
                    marker[0]
                ):
                    break
                code_lines.append(lines[i])
                i += 1
            blocks.append(Block("code", text="\n".join(code_lines)))
            i += 1
            continue

        if not stripped:
            flush_paragraph()
            i += 1
            continue

        heading = _HEADING.match(line)
        if heading:
            flush_paragraph()
            list_indents.clear()
            title = re.sub(r"\s+#+\s*$", "", heading.group(2) or "").strip()
            blocks.append(Block("heading", text=title, level=len(heading.group(1))))
            i += 1
            continue

        if _HR.match(line):
            flush_paragraph()
            list_indents.clear()
            blocks.append(Block("hr"))
            i += 1
            continue

        if (
            "|" in line
            and i + 1 < len(lines)
            and "|" in lines[i + 1]
            and _TABLE_SEPARATOR.match(lines[i + 1])
        ):
            flush_paragraph()
            list_indents.clear()
            rows = [_split_row(line)]
            i += 2
            while i < len(lines) and lines[i].strip() and "|" in lines[i]:
                rows.append(_split_row(lines[i]))
                i += 1
            blocks.append(Block("table", rows=rows))
            continue

        quote = _QUOTE.match(line)
        if quote:
            flush_paragraph()
            list_indents.clear()
            parts: List[str] = []
            while i < len(lines):
                inner = _QUOTE.match(lines[i])
                if not inner:
                    break
                content = inner.group(1).strip()
                if content:
                    parts.append(content)
                elif parts:
                    blocks.append(Block("quote", text=" ".join(parts)))
                    parts = []
                i += 1
            if parts:
                blocks.append(Block("quote", text=" ".join(parts)))
            continue

        item = _LIST_ITEM.match(line)
        if item:
            flush_paragraph()
            indent = len(item.group(1))
            while list_indents and indent < list_indents[-1]:
                list_indents.pop()
            if not list_indents or indent > list_indents[-1]:
                list_indents.append(indent)
            depth = min(len(list_indents) - 1, _MAX_LIST_DEPTH)
            marker = item.group(2)
            label = "" if marker in "-*+" else marker.rstrip(")").rstrip(".") + "."
            blocks.append(
                Block("list_item", text=item.group(3).strip(), level=depth, label=label)
            )
            i += 1
            continue

        # Continuation of a list item (indented or lazy) or of a paragraph.
        if not paragraph and blocks and blocks[-1].kind == "list_item":
            blocks[-1].text += " " + stripped
            i += 1
            continue
        list_indents.clear()
        paragraph.append(line)
        i += 1

    flush_paragraph()
    return blocks


def _repeats_title(blocks: Sequence[Block], title: str) -> bool:
    return bool(
        blocks
        and blocks[0].kind == "heading"
        and blocks[0].level == 1
        and plain_text(blocks[0].text).strip().casefold() == title.strip().casefold()
    )


def _is_linkable(url: Optional[str]) -> bool:
    return bool(url) and str(url).lower().startswith(_LINK_SCHEMES)


# --------------------------------------------------------------------------
# DOCX
# --------------------------------------------------------------------------

_MONO_FONT = "Courier New"
_PPR_ORDER = (
    "w:pStyle",
    "w:keepNext",
    "w:keepLines",
    "w:pageBreakBefore",
    "w:framePr",
    "w:widowControl",
    "w:numPr",
    "w:suppressLineNumbers",
    "w:pBdr",
    "w:shd",
    "w:tabs",
    "w:suppressAutoHyphens",
    "w:kinsoku",
    "w:wordWrap",
    "w:overflowPunct",
    "w:topLinePunct",
    "w:autoSpaceDE",
    "w:autoSpaceDN",
    "w:bidi",
    "w:adjustRightInd",
    "w:snapToGrid",
    "w:spacing",
    "w:ind",
    "w:contextualSpacing",
    "w:mirrorIndents",
    "w:suppressOverlap",
    "w:jc",
    "w:textDirection",
    "w:textAlignment",
    "w:textboxTightWrap",
    "w:outlineLvl",
    "w:divId",
    "w:cnfStyle",
    "w:rPr",
    "w:sectPr",
    "w:pPrChange",
)


def _add_ppr_child(paragraph: Any, element: Any) -> None:
    """Insert ``element`` into the paragraph's pPr at its schema position."""
    p_pr = paragraph._p.get_or_add_pPr()
    names = [qn(name) for name in _PPR_ORDER]
    position = names.index(element.tag) + 1 if element.tag in names else 0
    successors = _PPR_ORDER[position:] if position else ()
    p_pr.insert_element_before(element, *successors)


def _shade(paragraph: Any, fill: str) -> None:
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), fill)
    _add_ppr_child(paragraph, shd)


def _bottom_border(paragraph: Any) -> None:
    border = OxmlElement("w:pBdr")
    bottom = OxmlElement("w:bottom")
    bottom.set(qn("w:val"), "single")
    bottom.set(qn("w:sz"), "6")
    bottom.set(qn("w:space"), "1")
    bottom.set(qn("w:color"), "999999")
    border.append(bottom)
    _add_ppr_child(paragraph, border)


def _style_or_none(document: Any, name: str) -> Optional[str]:
    try:
        document.styles[name]
    except KeyError:
        return None
    return name


def _add_spans(paragraph: Any, spans: Sequence[Span], force_bold: bool = False) -> None:
    for span in spans:
        url = span.url
        text = span.text
        hyperlink = _is_linkable(url)
        if url and not hyperlink and url != text:
            text = f"{text} ({url})"
        run = paragraph.add_run(text)
        if span.bold or force_bold:
            run.bold = True
        if span.italic:
            run.italic = True
        if span.strike:
            run.font.strike = True
        if span.code:
            run.font.name = _MONO_FONT
            run.font.size = Pt(9.5)
            run.font.highlight_color = WD_COLOR_INDEX.GRAY_25
        if hyperlink:
            run.font.color.rgb = RGBColor(0x1A, 0x56, 0xDB)
            run.font.underline = True
            r_id = paragraph.part.relate_to(url, RT.HYPERLINK, is_external=True)
            link = OxmlElement("w:hyperlink")
            link.set(qn("r:id"), r_id)
            paragraph._p.append(link)
            link.append(run._r)


def markdown_to_docx(markdown: str, title: str) -> bytes:
    """Render Markdown as a Word document and return the ``.docx`` bytes."""
    title = clean_text(title or "").strip()
    blocks = parse_markdown(markdown)
    document = Document()
    document.core_properties.title = title[:255]
    document.core_properties.author = "Open Notebook"

    if title and not _repeats_title(blocks, title):
        document.add_paragraph(title, style="Title")

    quote_style = _style_or_none(document, "Quote")
    for block in blocks:
        if block.kind == "heading":
            level = max(1, min(block.level, 6))
            paragraph = document.add_paragraph(style=f"Heading {level}")
            _add_spans(paragraph, parse_inline(block.text))
        elif block.kind == "paragraph":
            paragraph = document.add_paragraph()
            _add_spans(paragraph, parse_inline(block.text))
        elif block.kind == "list_item":
            depth = block.level
            if block.label:
                paragraph = document.add_paragraph()
                paragraph.paragraph_format.left_indent = Cm(0.75 * (depth + 1))
                paragraph.paragraph_format.first_line_indent = Cm(-0.6)
                paragraph.paragraph_format.space_after = Pt(2)
                paragraph.add_run(f"{block.label} ")
            else:
                style = (
                    "List Bullet" if depth == 0 else f"List Bullet {min(depth + 1, 3)}"
                )
                paragraph = document.add_paragraph(style=style)
                if depth > 2:
                    paragraph.paragraph_format.left_indent = Cm(0.75 * (depth + 1))
            _add_spans(paragraph, parse_inline(block.text))
        elif block.kind == "quote":
            if quote_style:
                paragraph = document.add_paragraph(style=quote_style)
            else:
                paragraph = document.add_paragraph()
                paragraph.paragraph_format.left_indent = Cm(1)
            spans = [replace(span, italic=True) for span in parse_inline(block.text)]
            _add_spans(paragraph, spans)
        elif block.kind == "code":
            paragraph = document.add_paragraph()
            _shade(paragraph, "F2F2F2")
            paragraph.paragraph_format.space_after = Pt(8)
            run = paragraph.add_run(block.text)
            run.font.name = _MONO_FONT
            run.font.size = Pt(9)
        elif block.kind == "hr":
            paragraph = document.add_paragraph()
            _bottom_border(paragraph)
        elif block.kind == "table" and block.rows:
            _add_docx_table(document, block.rows)

    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def _add_docx_table(document: Any, rows: List[List[str]]) -> None:
    max_cols = 63  # Word's limit
    width = min(max(len(row) for row in rows), max_cols)
    table = document.add_table(rows=len(rows), cols=width)
    if _style_or_none(document, "Table Grid"):
        table.style = "Table Grid"
    for r, row in enumerate(rows):
        cells = list(row[:width])
        if len(row) > width:
            cells[-1] = " | ".join(row[width - 1 :])
        cells += [""] * (width - len(cells))
        for c, value in enumerate(cells):
            paragraph = table.cell(r, c).paragraphs[0]
            _add_spans(paragraph, parse_inline(value), force_bold=r == 0)
    document.add_paragraph()


# --------------------------------------------------------------------------
# PDF
# --------------------------------------------------------------------------

_FAMILY = "onbody"
_FALLBACK_FAMILY = "onfallback"
_MARGIN = 18.0
_BODY_SIZE = 10.5
_HEADING_SIZES = {1: 20.0, 2: 16.0, 3: 13.5, 4: 12.0, 5: 11.0, 6: 10.5}
_TABLE_MAX_COLUMNS = 6
_ASCII_FALLBACKS = str.maketrans(
    {
        "‘": "'",
        "’": "'",
        "‚": "'",
        "“": '"',
        "”": '"',
        "„": '"',
        "–": "-",
        "—": "-",
        "−": "-",
        "•": "-",
        "…": "...",
        "€": "EUR",
        " ": " ",
        "​": "",
    }
)


class _Pdf(FPDF):
    def __init__(self) -> None:
        super().__init__(orientation="portrait", unit="mm", format="A4")
        self.unicode_font = False
        self.base_family = "helvetica"

    def footer(self) -> None:
        self.set_y(-12)
        self.set_font(self.base_family, "", 8)
        self.set_text_color(120, 120, 120)
        self.cell(0, 6, f"{self.page_no()} / {{nb}}", align="C")
        self.set_text_color(0, 0, 0)


def _setup_fonts(pdf: _Pdf) -> None:
    regular = font_path(False)
    if not regular:
        return
    bold = font_path(True) or regular
    try:
        pdf.add_font(_FAMILY, "", regular)
        pdf.add_font(_FAMILY, "B", bold)
        # No italic files are bundled: italic text uses the upright faces.
        pdf.add_font(_FAMILY, "I", regular)
        pdf.add_font(_FAMILY, "BI", bold)
        if bold != regular:
            pdf.add_font(_FALLBACK_FAMILY, "", regular)
            pdf.set_fallback_fonts([_FALLBACK_FAMILY], exact_match=False)
    except Exception:  # unreadable or unsupported font file: use core fonts
        pdf.fonts.pop(_FAMILY, None)
        pdf.fonts.pop(_FAMILY + "B", None)
        pdf.fonts.pop(_FAMILY + "I", None)
        pdf.fonts.pop(_FAMILY + "BI", None)
        return
    pdf.unicode_font = True
    pdf.base_family = _FAMILY


def _pdf_text(pdf: _Pdf, text: str) -> str:
    if pdf.unicode_font:
        return text
    text = text.translate(_ASCII_FALLBACKS)
    return text.encode("latin-1", "replace").decode("latin-1")


def _is_latin1(text: str) -> bool:
    try:
        text.encode("latin-1")
    except UnicodeEncodeError:
        return False
    return True


def _set_span_font(pdf: _Pdf, span: Span, size: float, force_bold: bool) -> str:
    style = ("B" if span.bold or force_bold else "") + ("I" if span.italic else "")
    if span.code and (not pdf.unicode_font or _is_latin1(span.text)):
        pdf.set_font("courier", style, size * 0.92)
    else:
        pdf.set_font(pdf.base_family, style, size)
    return _pdf_text(pdf, span.text)


def _write_spans(
    pdf: _Pdf,
    spans: Sequence[Span],
    size: float,
    indent: float = 0.0,
    force_bold: bool = False,
    color: Tuple[int, int, int] = (0, 0, 0),
    marker: str = "",
) -> None:
    """Flow formatted spans as one paragraph, wrapping at the right margin."""
    line_height = size * 0.5
    pdf.set_left_margin(_MARGIN + indent)
    pdf.set_x(_MARGIN + indent)
    if marker:
        pdf.set_font(pdf.base_family, "", size)
        marker_text = _pdf_text(pdf, marker)
        width = max(pdf.get_string_width(marker_text) + 1.5, 5.0)
        pdf.set_x(_MARGIN + indent - width)
        pdf.cell(width, line_height, marker_text)
    for span in spans:
        text = _set_span_font(pdf, span, size, force_bold)
        url = span.url
        if url and not _is_linkable(url) and url != span.text:
            text += _pdf_text(pdf, f" ({url})")
            url = None
        if url:
            pdf.set_text_color(26, 86, 219)
            pdf.write(line_height, text, link=url)
        else:
            pdf.set_text_color(*color)
            pdf.write(line_height, text)
    pdf.set_text_color(0, 0, 0)
    pdf.ln(line_height)
    pdf.set_left_margin(_MARGIN)
    pdf.set_x(_MARGIN)


def _pdf_code(pdf: _Pdf, code: str) -> None:
    if pdf.unicode_font and not _is_latin1(code):
        pdf.set_font(pdf.base_family, "", 9)
    else:
        pdf.set_font("courier", "", 9)
    pdf.set_fill_color(242, 242, 242)
    pdf.multi_cell(
        0,
        4.6,
        _pdf_text(pdf, code) or " ",
        fill=True,
        padding=2,
        new_x=XPos.LMARGIN,
        new_y=YPos.NEXT,
    )
    pdf.ln(2.5)


def _pdf_table(pdf: _Pdf, rows: List[List[str]]) -> None:
    width = max(len(row) for row in rows)
    texts = [
        [_pdf_text(pdf, plain_text(cell)) for cell in row] + [""] * (width - len(row))
        for row in rows
    ]
    pdf.set_font(pdf.base_family, "", 9)
    column_width = pdf.epw / width
    fits = width <= _TABLE_MAX_COLUMNS
    if fits:
        limit = pdf.eph * 0.8
        for row in texts:
            for cell in row:
                height = pdf.multi_cell(
                    column_width - 2,
                    4.5,
                    cell or " ",
                    dry_run=True,
                    output="HEIGHT",
                    padding=1,
                )
                if not isinstance(height, (int, float)) or height > limit:
                    fits = False
                    break
            if not fits:
                break
    if fits:
        with pdf.table(
            first_row_as_headings=True,
            line_height=4.5,
            text_align="LEFT",
            padding=1,
        ) as table:
            for row in texts:
                table_row = table.row()
                for cell in row:
                    table_row.cell(cell)
        pdf.ln(3)
        return
    # Too wide (or a cell taller than a page): one "a | b | c" line per row.
    for index, row in enumerate(texts):
        _write_spans(pdf, [Span(" | ".join(row))], 9.5, force_bold=index == 0)
    pdf.ln(2)


def markdown_to_pdf(markdown: str, title: str) -> bytes:
    """Render Markdown as an A4 PDF and return the bytes."""
    title = clean_text(title or "").strip()
    blocks = parse_markdown(markdown)
    pdf = _Pdf()
    _setup_fonts(pdf)
    pdf.set_margins(_MARGIN, _MARGIN, _MARGIN)
    pdf.set_auto_page_break(True, margin=_MARGIN)
    pdf.set_title(_pdf_text(pdf, title) if title else "Document")
    pdf.set_creator("Open Notebook")
    pdf.add_page()

    if title and not _repeats_title(blocks, title):
        _write_spans(pdf, [Span(title)], 22.0, force_bold=True)
        pdf.ln(3)

    for block in blocks:
        if block.kind == "heading":
            size = _HEADING_SIZES.get(block.level, _BODY_SIZE)
            pdf.ln(size * 0.25)
            _write_spans(pdf, parse_inline(block.text), size, force_bold=True)
            pdf.ln(1.5)
        elif block.kind == "paragraph":
            _write_spans(pdf, parse_inline(block.text), _BODY_SIZE)
            pdf.ln(2.5)
        elif block.kind == "list_item":
            indent = 6.0 * (block.level + 1)
            if block.label:
                marker = block.label
            else:
                bullets = ("•", "◦", "▪")
                marker = bullets[block.level % 3] if pdf.unicode_font else "-"
            _write_spans(
                pdf, parse_inline(block.text), _BODY_SIZE, indent=indent, marker=marker
            )
            pdf.ln(1)
        elif block.kind == "quote":
            spans = [replace(span, italic=True) for span in parse_inline(block.text)]
            top = pdf.get_y()
            _write_spans(pdf, spans, _BODY_SIZE, indent=6.0, color=(90, 90, 90))
            if pdf.get_y() > top:  # same page: draw the quote bar
                pdf.set_draw_color(190, 190, 190)
                pdf.set_line_width(0.8)
                pdf.line(_MARGIN + 2, top, _MARGIN + 2, pdf.get_y())
                pdf.set_line_width(0.2)
                pdf.set_draw_color(0, 0, 0)
            pdf.ln(2.5)
        elif block.kind == "code":
            _pdf_code(pdf, block.text)
        elif block.kind == "hr":
            y = pdf.get_y() + 2
            pdf.set_draw_color(170, 170, 170)
            pdf.line(_MARGIN, y, pdf.w - _MARGIN, y)
            pdf.set_draw_color(0, 0, 0)
            pdf.set_y(y + 3)
        elif block.kind == "table" and block.rows:
            _pdf_table(pdf, block.rows)

    output: Union[bytes, bytearray] = pdf.output()
    return bytes(output)
