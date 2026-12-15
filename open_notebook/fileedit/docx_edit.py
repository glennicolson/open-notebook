"""Describe a Word document and apply edits to it as tracked changes.

The Studio "Edit a file" action shows the model the document's paragraphs
(``describe_docx``) and applies the edits it returns (``apply_docx_edits``)
to a *copy* of the file. Every change is written as a Word tracked change
(``w:ins`` / ``w:del``) so the user can review, accept or reject it in Word.

Paragraphs are numbered in body order, including paragraphs inside table
cells (text boxes nested in a paragraph are not numbered separately). The
numbering is the same in both functions, so an index from ``describe_docx``
can be passed straight to ``apply_docx_edits``.

How a replaced paragraph is rebuilt, and what is simplified:

* The old and new text are compared word by word (``difflib.SequenceMatcher``
  on word, whitespace and punctuation tokens). Unchanged and removed text
  keeps the formatting (``w:rPr``) of the run it came from; inserted text
  takes the formatting of the text it replaces, else of the character just
  before it, else of the paragraph's first run. New paragraphs use the first
  run's formatting. So formatting of new words may be simplified.
* Hyperlinks, simple fields (``w:fldSimple``), smart tags and content
  controls in a replaced paragraph are flattened to plain runs (their text
  and formatting stay). Images, complex field codes, bookmarks, comment
  ranges, equations and earlier deletions are kept in place untouched.
* Earlier tracked insertions inside a replaced paragraph become normal text.

Shared helpers for checking input files live here too and are reused by
``xlsx_edit`` and ``pdf_form``.
"""

from __future__ import annotations

import copy
import difflib
import os
import re
import zipfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence, Tuple

from docx import Document
from docx.enum.style import WD_STYLE_TYPE
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

from open_notebook.exceptions import InvalidInputError

MAX_FILE_BYTES = 50 * 1024 * 1024
_MAX_UNZIPPED_BYTES = 512 * 1024 * 1024
_MAX_ZIP_ENTRIES = 10_000
MAX_EDITS = 2_000

_XML_INVALID = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f￾￿\ud800-\udfff]")
_TOKEN = re.compile(r"\s+|\w+|[^\w\s]")

_W_P = qn("w:p")
_W_R = qn("w:r")
_W_PPR = qn("w:pPr")
_W_RPR = qn("w:rPr")
_W_ID = qn("w:id")

#: Paragraph children whose runs are read as text (and flattened on rebuild).
_CONTAINERS = {
    qn(tag)
    for tag in (
        "w:hyperlink",
        "w:smartTag",
        "w:ins",
        "w:fldSimple",
        "w:customXml",
        "w:moveTo",
        "w:dir",
        "w:bdo",
        "w:sdt",
        "w:sdtContent",
    )
}
#: Children dropped on rebuild (properties of flattened containers, proofing marks).
_DROPPED = {
    qn(tag)
    for tag in (
        "w:pPr",
        "w:proofErr",
        "w:sdtPr",
        "w:sdtEndPr",
        "w:customXmlPr",
        "w:smartTagPr",
    )
}
_RUN_SKIPPED = {
    qn(tag) for tag in ("w:rPr", "w:softHyphen", "w:lastRenderedPageBreak", "w:delText")
}


# --------------------------------------------------------------------------
# Input checks shared by the file editors
# --------------------------------------------------------------------------


def check_input_file(path: str, extensions: Sequence[str], kind: str) -> None:
    """Refuse missing, empty, oversized or wrongly named input files."""
    extension = os.path.splitext(path)[1].lower()
    if extension not in extensions:
        allowed = ", ".join(extensions)
        raise InvalidInputError(f"Only {allowed} files can be edited as {kind} files.")
    if not os.path.isfile(path):
        raise InvalidInputError("The file to edit could not be found.")
    size = os.path.getsize(path)
    if size == 0:
        raise InvalidInputError("The file is empty.")
    if size > MAX_FILE_BYTES:
        raise InvalidInputError("The file is larger than 50 MB and cannot be edited.")


def check_office_zip(path: str, kind: str) -> List[str]:
    """Check an Office (zip) package for corruption and zip bombs.

    Returns the names of the entries in the package.
    """
    try:
        with zipfile.ZipFile(path) as archive:
            infos = archive.infolist()
    except (zipfile.BadZipFile, zipfile.LargeZipFile, OSError, ValueError) as e:
        raise InvalidInputError(
            f"This file is not a valid {kind} file (it may be damaged)."
        ) from e
    if len(infos) > _MAX_ZIP_ENTRIES or (
        sum(info.file_size for info in infos) > _MAX_UNZIPPED_BYTES
    ):
        raise InvalidInputError(f"This {kind} file is too large to edit.")
    return [info.filename for info in infos]


def check_output_path(src: str, dst: str) -> None:
    """The original is never overwritten: ``dst`` must be another file."""
    if os.path.realpath(os.path.abspath(src)) == os.path.realpath(os.path.abspath(dst)):
        raise ValueError("The edited copy must be written to a different path")


def clean_text(text: str) -> str:
    """Drop characters that XML cannot hold."""
    return _XML_INVALID.sub("", text)


def skipped(where: str, before: str, after: str, reason: str) -> Dict[str, Any]:
    return {
        "where": where,
        "before": before,
        "after": after,
        "status": "skipped",
        "reason": reason,
    }


def applied(where: str, before: str, after: str) -> Dict[str, Any]:
    return {"where": where, "before": before, "after": after, "status": "applied"}


# --------------------------------------------------------------------------
# Reading paragraphs
# --------------------------------------------------------------------------


def _open_docx(path: str) -> Any:
    check_input_file(path, (".docx",), "Word")
    names = check_office_zip(path, "Word")
    if any(name.lower().endswith("vbaproject.bin") for name in names):
        raise InvalidInputError("Macro-enabled Word documents are not supported.")
    try:
        return Document(path)
    except Exception as e:  # python-docx/lxml raise many types on bad input
        raise InvalidInputError(
            "This file could not be opened as a Word document (.docx)."
        ) from e


def _paragraphs(document: Any) -> List[Any]:
    """Body paragraphs in document order, including table cells."""
    body = document.element.body
    found: List[Any] = []
    for paragraph in body.iter(_W_P):
        parent = paragraph.getparent()
        nested = False
        while parent is not None and parent is not body:
            if parent.tag == _W_P:
                nested = True
                break
            parent = parent.getparent()
        if not nested:
            found.append(paragraph)
    return found


@dataclass
class _Content:
    """A paragraph read as characters plus the non-text items between them."""

    chars: List[Tuple[str, Any]] = field(default_factory=list)  # (char, rPr)
    anchors: Dict[int, List[Tuple[Any, bool]]] = field(default_factory=dict)
    first_rpr: Any = None

    @property
    def text(self) -> str:
        return "".join(char for char, _ in self.chars)

    def anchor(self, element: Any, is_run: bool) -> None:
        self.anchors.setdefault(len(self.chars), []).append((element, is_run))


def _read_run(run: Any, content: _Content) -> None:
    rpr = run.find(_W_RPR)
    if content.first_rpr is None and rpr is not None:
        content.first_rpr = rpr
    for child in run:
        tag = child.tag
        if not isinstance(tag, str) or tag in _RUN_SKIPPED:
            continue
        if tag == qn("w:t"):
            content.chars.extend((char, rpr) for char in child.text or "")
        elif tag == qn("w:tab"):
            content.chars.append(("\t", rpr))
        elif tag == qn("w:cr") or (
            tag == qn("w:br") and child.get(qn("w:type")) in (None, "textWrapping")
        ):
            content.chars.append(("\n", rpr))
        elif tag == qn("w:noBreakHyphen"):
            content.chars.append(("-", rpr))
        else:  # drawing, field code, footnote reference, page break, symbol...
            opaque = OxmlElement("w:r")
            if rpr is not None:
                opaque.append(_clean_rpr(rpr))
            opaque.append(copy.deepcopy(child))
            content.anchor(opaque, True)


def _read(element: Any, content: _Content) -> None:
    for child in element:
        tag = child.tag
        if not isinstance(tag, str) or tag in _DROPPED:
            continue
        if tag == _W_R:
            _read_run(child, content)
        elif tag in _CONTAINERS:
            _read(child, content)
        else:  # bookmarks, comment ranges, earlier deletions, equations...
            content.anchor(copy.deepcopy(child), False)


def _content(paragraph: Any) -> _Content:
    content = _Content()
    _read(paragraph, content)
    return content


def _style_names(document: Any) -> Dict[str, str]:
    names = {}
    for style in document.styles:
        try:
            names[style.style_id] = style.name
        except Exception:  # malformed style entries
            continue
    return names


def _paragraph_style(paragraph: Any, names: Dict[str, str], default: str) -> str:
    style = paragraph.find(f"{_W_PPR}/{qn('w:pStyle')}")
    if style is None:
        return default
    style_id = style.get(qn("w:val")) or ""
    return names.get(style_id, style_id or default)


def describe_docx(path: str, max_paragraphs: int = 400) -> List[Dict[str, Any]]:
    """List the document's paragraphs: ``{"index", "text", "style"}``.

    Only the first ``max_paragraphs`` are returned; the indices are the ones
    ``apply_docx_edits`` expects.
    """
    document = _open_docx(path)
    names = _style_names(document)
    try:
        default = document.styles.default(WD_STYLE_TYPE.PARAGRAPH).name or "Normal"
    except Exception:
        default = "Normal"
    described = []
    for index, paragraph in enumerate(_paragraphs(document)):
        if index >= max_paragraphs:
            break
        described.append(
            {
                "index": index,
                "text": _content(paragraph).text,
                "style": _paragraph_style(paragraph, names, default),
            }
        )
    return described


# --------------------------------------------------------------------------
# Writing tracked changes
# --------------------------------------------------------------------------


class _Revisions:
    """Hands out unique ``w:id`` values and builds ``w:ins`` / ``w:del``."""

    def __init__(self, document: Any, author: str) -> None:
        self.author = clean_text(author or "").strip()[:255] or "Open Notebook"
        self.date = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        highest = 0
        for part in document.part.package.iter_parts():
            root = getattr(part, "_element", None)
            if root is None:
                continue
            for node in root.iter():
                value = node.get(_W_ID) if isinstance(node.tag, str) else None
                if value and value.lstrip("-").isdigit():
                    highest = max(highest, int(value))
        self._next = highest + 1

    def change(self, tag: str) -> Any:
        element = OxmlElement(tag)
        element.set(_W_ID, str(self._next))
        element.set(qn("w:author"), self.author)
        element.set(qn("w:date"), self.date)
        self._next += 1
        return element


def _clean_rpr(rpr: Any) -> Any:
    """A copy of run properties without revision marks of their own."""
    clean = copy.deepcopy(rpr)
    for tag in ("w:ins", "w:del", "w:moveFrom", "w:moveTo", "w:rPrChange"):
        for child in clean.findall(qn(tag)):
            clean.remove(child)
    return clean


def _text_run(text: str, rpr: Any, deleted: bool) -> Any:
    run = OxmlElement("w:r")
    if rpr is not None:
        run.append(_clean_rpr(rpr))
    buffer: List[str] = []

    def flush() -> None:
        if buffer:
            node = OxmlElement("w:delText" if deleted else "w:t")
            node.set(qn("xml:space"), "preserve")
            node.text = "".join(buffer)
            run.append(node)
            buffer.clear()

    for char in text:
        if char == "\t":
            flush()
            run.append(OxmlElement("w:tab"))
        elif char == "\n":
            flush()
            run.append(OxmlElement("w:br"))
        else:
            buffer.append(char)
    flush()
    return run


def _mark_run_deleted(run: Any) -> Any:
    for node in run.iter(qn("w:t")):
        node.tag = qn("w:delText")
    for node in run.iter(qn("w:instrText")):
        node.tag = qn("w:delInstrText")
    return run


def _tokens(text: str) -> List[str]:
    return _TOKEN.findall(text)


def _offsets(tokens: Sequence[str]) -> List[int]:
    offsets = [0]
    for token in tokens:
        offsets.append(offsets[-1] + len(token))
    return offsets


def _paragraph_mark(paragraph: Any, change: Any) -> None:
    """Record ``change`` (w:ins or w:del) on the paragraph mark."""
    ppr = paragraph.get_or_add_pPr()
    rpr = ppr.find(_W_RPR)
    if rpr is None:
        rpr = OxmlElement("w:rPr")
        ppr.insert_element_before(rpr, "w:sectPr", "w:pPrChange")
    rpr.insert(0, change)


def _rewrite(
    paragraph: Any,
    content: _Content,
    new_text: str,
    revisions: _Revisions,
    delete_paragraph: bool = False,
) -> None:
    """Replace the paragraph's runs with a tracked diff to ``new_text``."""
    old_text = content.text
    old_tokens, new_tokens = _tokens(old_text), _tokens(new_text)
    old_at, new_at = _offsets(old_tokens), _offsets(new_tokens)
    matcher = difflib.SequenceMatcher(None, old_tokens, new_tokens, autojunk=False)

    for child in list(paragraph):
        if child.tag != _W_PPR:
            paragraph.remove(child)

    emitted_anchors: set = set()
    pending_delete: List[Any] = []

    def flush_delete() -> None:
        if pending_delete:
            wrapper = revisions.change("w:del")
            for run in pending_delete:
                wrapper.append(run)
            paragraph.append(wrapper)
            pending_delete.clear()

    def emit_anchors(position: int, deleted: bool) -> None:
        if position in emitted_anchors:
            return
        emitted_anchors.add(position)
        for element, is_run in content.anchors.get(position, []):
            if deleted and is_run and delete_paragraph:
                pending_delete.append(_mark_run_deleted(element))
            else:
                flush_delete()
                paragraph.append(element)

    def emit_old(start: int, end: int, deleted: bool) -> None:
        position = start
        while position < end:
            emit_anchors(position, deleted)
            rpr = content.chars[position][1]
            stop = position + 1
            while (
                stop < end
                and content.chars[stop][1] is rpr
                and stop not in content.anchors
            ):
                stop += 1
            run = _text_run(old_text[position:stop], rpr, deleted)
            if deleted:
                pending_delete.append(run)
            else:
                flush_delete()
                paragraph.append(run)
            position = stop

    def emit_new(text: str, old_position: int, replacing: bool) -> None:
        flush_delete()
        if not text:
            return
        if replacing and old_position < len(content.chars):
            rpr = content.chars[old_position][1]
        elif old_position > 0:
            rpr = content.chars[old_position - 1][1]
        elif content.chars:
            rpr = content.chars[0][1]
        else:
            rpr = content.first_rpr
        wrapper = revisions.change("w:ins")
        wrapper.append(_text_run(text, rpr, False))
        paragraph.append(wrapper)

    for opcode, i1, i2, j1, j2 in matcher.get_opcodes():
        old_start, old_end = old_at[i1], old_at[i2]
        if opcode == "equal":
            emit_old(old_start, old_end, False)
        else:
            if old_end > old_start:
                emit_old(old_start, old_end, True)
            emit_new(new_text[new_at[j1] : new_at[j2]], old_start, old_end > old_start)
    emit_anchors(len(old_text), delete_paragraph)
    flush_delete()

    if delete_paragraph:
        _paragraph_mark(paragraph, revisions.change("w:del"))


def _insert_after(
    anchor: Any, source: Any, text: str, content: _Content, revisions: _Revisions
) -> Any:
    """A new tracked-inserted paragraph after ``anchor``, styled like ``source``."""
    new_paragraph = OxmlElement("w:p")
    source_ppr = source.find(_W_PPR)
    if source_ppr is not None:
        ppr = copy.deepcopy(source_ppr)
        for tag in ("w:sectPr", "w:pPrChange"):
            for child in ppr.findall(qn(tag)):
                ppr.remove(child)
        mark = ppr.find(_W_RPR)
        if mark is not None:
            ppr.remove(mark)
            ppr.insert_element_before(_clean_rpr(mark), "w:sectPr", "w:pPrChange")
        new_paragraph.append(ppr)
    _paragraph_mark(new_paragraph, revisions.change("w:ins"))
    wrapper = revisions.change("w:ins")
    rpr = content.chars[0][1] if content.chars else content.first_rpr
    wrapper.append(_text_run(text, rpr, False))
    new_paragraph.append(wrapper)
    anchor.addnext(new_paragraph)
    return new_paragraph


def _edit_index(edit: Dict[str, Any], key: str) -> Optional[int]:
    value = edit.get(key)
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value


def apply_docx_edits(
    src: str,
    dst: str,
    edits: List[Dict[str, Any]],
    author: str = "Open Notebook",
) -> List[Dict[str, Any]]:
    """Write a copy of ``src`` to ``dst`` with ``edits`` as tracked changes.

    Each edit is one of:

    * ``{"index": n, "new_text": "..."}`` - replace paragraph ``n``'s text
    * ``{"index": n, "delete": true}`` - delete paragraph ``n``
    * ``{"after_index": n, "insert_text": "..."}`` - new paragraph after ``n``

    Indices are those of ``describe_docx`` on the original file. Returns one
    change record per edit: ``{"where", "before", "after", "status"}`` plus a
    ``"reason"`` when the edit was skipped. ``src`` is never modified.
    """
    check_output_path(src, dst)
    if not isinstance(edits, list):
        raise InvalidInputError("Edits must be a list.")
    if len(edits) > MAX_EDITS:
        raise InvalidInputError(f"Too many edits (at most {MAX_EDITS}).")
    document = _open_docx(src)
    paragraphs = _paragraphs(document)
    revisions = _Revisions(document, author)
    contents: Dict[int, _Content] = {}
    touched: set = set()
    last_inserted: Dict[int, Any] = {}
    records: List[Dict[str, Any]] = []

    def content_of(index: int) -> _Content:
        if index not in contents:
            contents[index] = _content(paragraphs[index])
        return contents[index]

    for edit in edits:
        if not isinstance(edit, dict):
            records.append(skipped("unknown", "", "", "Not a valid edit."))
            continue

        if "after_index" in edit:
            index = _edit_index(edit, "after_index")
            text = edit.get("insert_text")
            where = f"after paragraph {edit.get('after_index')}"
            if index is None or not 0 <= index < len(paragraphs):
                records.append(
                    skipped(where, "", str(text or ""), "No such paragraph.")
                )
                continue
            if not isinstance(text, str) or not clean_text(text).strip():
                records.append(skipped(where, "", "", "No text to insert."))
                continue
            text = clean_text(text)
            anchor = last_inserted.get(index, paragraphs[index])
            last_inserted[index] = _insert_after(
                anchor, paragraphs[index], text, content_of(index), revisions
            )
            records.append(applied(where, "", text))
            continue

        index = _edit_index(edit, "index")
        where = f"paragraph {edit.get('index')}"
        if index is None or not 0 <= index < len(paragraphs):
            after = edit.get("new_text")
            records.append(
                skipped(
                    where,
                    "",
                    after if isinstance(after, str) else "",
                    "No such paragraph.",
                )
            )
            continue
        content = content_of(index)
        before = content.text
        if index in touched:
            records.append(
                skipped(where, before, "", "This paragraph was already edited.")
            )
            continue

        if edit.get("delete") is True:
            _rewrite(paragraphs[index], content, "", revisions, delete_paragraph=True)
            touched.add(index)
            records.append(applied(where, before, ""))
            continue

        new_text = edit.get("new_text")
        if not isinstance(new_text, str):
            records.append(skipped(where, before, "", "Not a valid edit."))
            continue
        new_text = clean_text(new_text)
        if new_text == before:
            records.append(skipped(where, before, new_text, "The text is unchanged."))
            continue
        _rewrite(paragraphs[index], content, new_text, revisions)
        touched.add(index)
        records.append(applied(where, before, new_text))

    document.save(dst)
    return records
