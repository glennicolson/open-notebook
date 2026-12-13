"""The passage ledger: what text the model was actually given.

A ledger holds one :class:`LedgerRecord` per record supplied to the model (a
source, a note, an insight). Each record keeps the record's text and the
segments of it that were supplied - the whole text for a full-content source,
only the matched chunks for an Ask search hit. Passages are cut from those
segments on demand, each with a stable id and offsets into the record's text,
so a verified claim can point at the exact characters that support it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from .models import Passage, PassageKind

PASSAGE_MAX_CHARS = 700
_PARAGRAPH_RE = re.compile(r"\n\s*\n")
_SENTENCE_END_RE = re.compile(r"(?<=[.!?。！？])\s+|\n")
_KIND_BY_TABLE: Dict[str, PassageKind] = {
    "source": "source",
    "note": "note",
    "source_insight": "source_insight",
}


def passage_id(ref_id: str, start: int, end: int) -> str:
    return f"{ref_id}#{start}-{end}"


def kind_of(ref_id: str) -> Optional[PassageKind]:
    return _KIND_BY_TABLE.get(ref_id.split(":", 1)[0])


def split_spans(
    text: str, start: int, end: int, max_chars: int
) -> List[Tuple[int, int]]:
    """Cut ``text[start:end]`` into spans of at most ``max_chars``, breaking at
    paragraph ends, then sentence ends, then whitespace."""
    spans: List[Tuple[int, int]] = []

    def emit(span_start: int, span_end: int) -> None:
        while span_start < span_end and text[span_start].isspace():
            span_start += 1
        while span_end > span_start and text[span_end - 1].isspace():
            span_end -= 1
        if span_end > span_start:
            spans.append((span_start, span_end))

    def pack(pieces: Iterable[Tuple[int, int]]) -> None:
        current: Optional[Tuple[int, int]] = None
        for piece_start, piece_end in pieces:
            if piece_end - piece_start > max_chars:
                if current:
                    emit(*current)
                    current = None
                cursor = piece_start
                while piece_end - cursor > max_chars:
                    cut = text.rfind(" ", cursor + max_chars // 2, cursor + max_chars)
                    cut = cut if cut > cursor else cursor + max_chars
                    emit(cursor, cut)
                    cursor = cut
                current = (cursor, piece_end)
            elif current and piece_end - current[0] <= max_chars:
                current = (current[0], piece_end)
            else:
                if current:
                    emit(*current)
                current = (piece_start, piece_end)
        if current:
            emit(*current)

    def pieces_between(
        pattern: re.Pattern[str], lo: int, hi: int
    ) -> List[Tuple[int, int]]:
        pieces: List[Tuple[int, int]] = []
        cursor = lo
        for match in pattern.finditer(text, lo, hi):
            pieces.append((cursor, match.start()))
            cursor = match.end()
        pieces.append((cursor, hi))
        return [piece for piece in pieces if piece[1] > piece[0]]

    for para_start, para_end in pieces_between(_PARAGRAPH_RE, start, end):
        if para_end - para_start <= max_chars:
            emit(para_start, para_end)
        else:
            pack(pieces_between(_SENTENCE_END_RE, para_start, para_end))
    return spans


def locate_span(text: str, chunk: str) -> Optional[Tuple[int, int]]:
    """Find where a stored chunk sits in its source's full text.

    Chunkers strip and sometimes re-join whitespace, so after an exact search
    this falls back to a whitespace-insensitive one. Returns ``None`` when the
    chunk cannot be placed (for example the source was edited after embedding).
    """
    chunk = chunk.strip()
    if not chunk or not text:
        return None
    index = text.find(chunk)
    if index >= 0:
        return index, index + len(chunk)
    words = chunk.split()
    if len(words) < 2:
        return None
    pattern = r"\s+".join(re.escape(word) for word in words[:400])
    match = re.search(pattern, text)
    if match and len(words) <= 400:
        return match.start(), match.end()
    if match:
        return match.start(), min(len(text), match.start() + len(chunk))
    return None


@dataclass
class LedgerRecord:
    ref_id: str
    kind: PassageKind
    text: str
    title: Optional[str] = None
    parent_id: Optional[str] = None
    #: Supplied stretches of ``text``; ``None`` means all of it.
    segments: Optional[List[Tuple[int, int]]] = None
    supplied: bool = True
    #: False when ``text`` is not the stored record (unplaced Ask chunks).
    located: bool = True
    _passages: Optional[List[Passage]] = field(default=None, repr=False)

    def spans(self) -> List[Tuple[int, int]]:
        if self.segments is None:
            return [(0, len(self.text))]
        return sorted(set(self.segments))

    def passages(self, max_chars: int = PASSAGE_MAX_CHARS) -> List[Passage]:
        if self._passages is None:
            seen: set[Tuple[int, int]] = set()
            built: List[Passage] = []
            for seg_start, seg_end in self.spans():
                for start, end in split_spans(self.text, seg_start, seg_end, max_chars):
                    if (start, end) in seen:
                        continue
                    seen.add((start, end))
                    built.append(
                        Passage(
                            id=passage_id(self.ref_id, start, end),
                            ref_id=self.ref_id,
                            kind=self.kind,
                            parent_id=self.parent_id or self.ref_id,
                            title=self.title,
                            text=self.text[start:end],
                            char_start=start,
                            char_end=end,
                            supplied=self.supplied,
                            located=self.located,
                        )
                    )
            self._passages = built
        return self._passages


class PassageLedger:
    """Records supplied to the model, addressable by the ids a citation uses."""

    def __init__(self) -> None:
        self._records: Dict[str, LedgerRecord] = {}

    def __len__(self) -> int:
        return len(self._records)

    def __contains__(self, ref_id: object) -> bool:
        return ref_id in self._records or any(
            record.parent_id == ref_id for record in self._records.values()
        )

    def ref_ids(self) -> List[str]:
        return list(self._records)

    def get(self, ref_id: str) -> Optional[LedgerRecord]:
        return self._records.get(ref_id)

    def add(
        self,
        ref_id: str,
        text: Optional[str],
        *,
        title: Optional[str] = None,
        parent_id: Optional[str] = None,
        segments: Optional[Sequence[Tuple[int, int]]] = None,
        supplied: bool = True,
        located: bool = True,
    ) -> Optional[LedgerRecord]:
        """Add a record, or merge more supplied segments into one already there."""
        kind = kind_of(ref_id)
        if kind is None or not isinstance(text, str) or not text.strip():
            return None
        existing = self._records.get(ref_id)
        if existing is not None:
            if existing.segments is not None and existing.supplied == supplied:
                existing.segments = (
                    None if segments is None else [*existing.segments, *segments]
                )
                existing._passages = None
            elif supplied and not existing.supplied:
                existing.supplied = True
                existing.segments = None if segments is None else list(segments)
                existing._passages = None
            return existing
        record = LedgerRecord(
            ref_id=ref_id,
            kind=kind,
            text=text,
            title=title,
            parent_id=parent_id,
            segments=None if segments is None else list(segments),
            supplied=supplied,
            located=located,
        )
        self._records[ref_id] = record
        return record

    def records_for(self, ref_id: str) -> List[LedgerRecord]:
        """The cited record plus, for a source, the insights supplied from it."""
        records: List[LedgerRecord] = []
        own = self._records.get(ref_id)
        if own is not None:
            records.append(own)
        records.extend(
            record
            for record in self._records.values()
            if record.parent_id == ref_id and record.ref_id != ref_id
        )
        return records

    def passage_count(self) -> int:
        return sum(len(record.passages()) for record in self._records.values())

    def manifest(self, limit: int = 500) -> List[Passage]:
        """Supplied passages, for clients that want to show or store the ledger."""
        passages: List[Passage] = []
        for record in self._records.values():
            if not record.supplied:
                continue
            for passage in record.passages():
                passages.append(passage)
                if len(passages) >= limit:
                    return passages
        return passages


def _prefixed(table: str, value: Any) -> Optional[str]:
    if value is None:
        return None
    text = str(value)
    if not text:
        return None
    return text if text.startswith(f"{table}:") else f"{table}:{text.split(':')[-1]}"


def ledger_from_context(context: Optional[Dict[str, Any]]) -> PassageLedger:
    """Build a ledger from the context object chat sends to the model.

    Accepts both shapes in use: the notebook-chat context
    (``{"sources": [{id, title, insights, full_text?}], "notes": [...]}``) and
    the source-chat context, which lists insights at the top level.
    """
    ledger = PassageLedger()
    if not isinstance(context, dict):
        return ledger

    def add_insight(insight: Any, source_id: Optional[str]) -> None:
        if not isinstance(insight, dict):
            return
        ref_id = _prefixed("source_insight", insight.get("id"))
        if not ref_id:
            return
        parent = _prefixed("source", insight.get("source_id") or insight.get("source"))
        ledger.add(
            ref_id,
            insight.get("content"),
            title=insight.get("insight_type"),
            parent_id=parent or source_id,
        )

    for source in context.get("sources") or []:
        if not isinstance(source, dict):
            continue
        source_id = _prefixed("source", source.get("id"))
        if not source_id:
            continue
        ledger.add(source_id, source.get("full_text"), title=source.get("title"))
        for insight in source.get("insights") or []:
            add_insight(insight, source_id)

    for insight in context.get("insights") or []:
        add_insight(insight, None)

    for note in context.get("notes") or []:
        if not isinstance(note, dict):
            continue
        note_id = _prefixed("note", note.get("id"))
        if note_id:
            ledger.add(note_id, note.get("content"), title=note.get("title"))
    return ledger


def ledger_from_search_results(
    results: Iterable[Dict[str, Any]], texts: Optional[Dict[str, str]] = None
) -> PassageLedger:
    """Build a ledger from Ask search hits.

    Each hit is ``{id, parent_id, title, matches: [chunk text, ...]}``. With the
    parent record's text in ``texts`` a chunk becomes a segment of that text,
    so its offsets point into the source; without it the chunk is recorded as
    its own small record, still verifiable but not locatable.
    """
    ledger = PassageLedger()
    texts = texts or {}
    for row in results:
        ref_id = str(row.get("id") or "")
        if kind_of(ref_id) is None:
            continue
        parent_id = str(row.get("parent_id") or ref_id)
        matches = row.get("matches") or row.get("content") or []
        if isinstance(matches, str):
            matches = [matches]
        chunks = [
            chunk for chunk in matches if isinstance(chunk, str) and chunk.strip()
        ]
        full_text = texts.get(ref_id)
        title = row.get("title")
        if full_text:
            located = [
                span for span in (locate_span(full_text, c) for c in chunks) if span
            ]
            if located or not chunks:
                ledger.add(
                    ref_id,
                    full_text,
                    title=title,
                    parent_id=parent_id,
                    segments=located or None,
                )
                continue
        if chunks:
            # No parent text to anchor to: keep the chunks themselves.
            joined = "\n\n".join(chunks)
            ledger.add(ref_id, joined, title=title, parent_id=parent_id, located=False)
    return ledger
