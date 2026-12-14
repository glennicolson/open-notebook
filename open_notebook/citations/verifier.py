"""Check an answer's citations against the passages the model was given.

Tier 1 (always on, no model call): every cited sentence is scored by weighted
token overlap against the passages of the records it cites, and every quoted
string is looked up - exactly, then fuzzily - in those records. With an
``embed`` function the score can be lifted by embedding similarity, which
catches paraphrase the token overlap misses. Tier 2 (opt-in): an ``entail``
function, normally an LLM, re-judges each cited sentence against its best
evidence.

"Supported" means the cited text contains the sentence's content words (or,
with the later tiers, text judged to say the same thing). It is evidence that
the citation points at relevant text - not a proof that the sentence is true.
"""

from __future__ import annotations

import asyncio
import math
import re
from collections import Counter
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Awaitable, Callable, Dict, List, Optional, Sequence, Tuple

from loguru import logger

from .models import (
    CitationVerdict,
    Passage,
    QuoteCheck,
    SentenceVerdict,
    SpanMatch,
    VerificationResult,
    VerificationSummary,
)
from .passages import LedgerRecord, PassageLedger
from .text import (
    Sentence,
    extract_quotes,
    looks_factual,
    normalize,
    normalize_with_map,
    numbers_in,
    sentence_windows,
    split_elided_quote,
    split_sentences,
    tokenize,
)

EmbedFn = Callable[[List[str]], Awaitable[List[List[float]]]]


@dataclass
class EntailmentItem:
    claim: str
    evidence: List[str]


EntailFn = Callable[[List[EntailmentItem]], Awaitable[List[Optional[str]]]]

_LEVELS = ["unsupported", "partially_supported", "supported"]
_MIN_CLAIM_TOKENS = 2


@dataclass
class VerifierOptions:
    support_threshold: float = 0.7
    partial_threshold: float = 0.4
    quote_fuzzy_threshold: float = 0.85
    semantic_threshold: float = 0.75
    flag_uncited: bool = True
    max_candidates: int = 4
    max_entailment_items: int = 40


@dataclass
class _Candidate:
    score: float
    passage: Passage
    span: Tuple[int, int]

    def match(self) -> SpanMatch:
        start, end = self.span
        offset = start - self.passage.char_start
        return SpanMatch(
            passage_id=self.passage.id,
            ref_id=self.passage.ref_id,
            kind=self.passage.kind,
            parent_id=self.passage.parent_id,
            char_start=start,
            char_end=end,
            text=self.passage.text[offset : offset + (end - start)],
            score=round(min(1.0, max(0.0, self.score)), 4),
            located=self.passage.located,
        )


@dataclass
class _Work:
    sentence: Sentence
    verdict: SentenceVerdict
    candidates: List[_Candidate] = field(default_factory=list)
    best_citation: Optional[int] = None
    capped: bool = False


class _Index:
    """Token sets and document frequencies for the passages of cited records."""

    def __init__(self, ledger: PassageLedger, ref_ids: Sequence[str]) -> None:
        self.ledger = ledger
        self.tokens: Dict[str, frozenset[str]] = {}
        self.by_ref: Dict[str, List[Passage]] = {}
        self.records: Dict[str, List[LedgerRecord]] = {}
        self._normalized: Dict[Tuple[str, int], Tuple[str, List[int]]] = {}
        frequency: Counter[str] = Counter()
        for ref_id in dict.fromkeys(ref_ids):
            records = ledger.records_for(ref_id)
            self.records[ref_id] = records
            passages = [p for record in records for p in record.passages()]
            self.by_ref[ref_id] = passages
            for passage in passages:
                if passage.id not in self.tokens:
                    self.tokens[passage.id] = frozenset(tokenize(passage.text))
                    frequency.update(self.tokens[passage.id])
        self.frequency = frequency
        self.total = max(1, len(self.tokens))

    def weight(self, token: str) -> float:
        idf = math.log(1.0 + self.total / (1.0 + self.frequency.get(token, 0)))
        return idf * (2.0 if token[:1].isdigit() else 1.0)

    def normalized(
        self, record: LedgerRecord, start: int, end: int
    ) -> Tuple[str, List[int]]:
        key = (record.ref_id, start)
        if key not in self._normalized:
            self._normalized[key] = normalize_with_map(record.text[start:end])
        return self._normalized[key]


def _recall(claim: Dict[str, float], tokens: frozenset[str] | set[str]) -> float:
    total = sum(claim.values())
    if total <= 0:
        return 0.0
    return sum(weight for token, weight in claim.items() if token in tokens) / total


def _rank(
    claim: Dict[str, float], passages: Sequence[Passage], index: _Index, limit: int
) -> List[_Candidate]:
    scored = sorted(
        (
            (_recall(claim, index.tokens[p.id]), position, p)
            for position, p in enumerate(passages)
        ),
        key=lambda item: (-item[0], item[1]),
    )
    candidates: List[_Candidate] = []
    for passage_score, _, passage in scored[:limit]:
        if passage_score <= 0:
            break
        best_span = (passage.char_start, passage.char_end)
        best_window = 0.0
        for start, end in sentence_windows(passage.text, passage.char_start):
            offset = start - passage.char_start
            window = set(tokenize(passage.text[offset : offset + (end - start)]))
            window_score = _recall(claim, window)
            if window_score > best_window + 1e-9:
                best_window, best_span = window_score, (start, end)
        whole = 0.85 * passage_score
        if best_window >= whole:
            candidates.append(_Candidate(best_window, passage, best_span))
        else:
            candidates.append(
                _Candidate(whole, passage, (passage.char_start, passage.char_end))
            )
    candidates.sort(key=lambda c: -c.score)
    return candidates


# A claim spread over several passages of one record scores a little below the
# same claim found in a single passage.
_COMBINED_PASSAGES = 3
_COMBINED_DISCOUNT = 0.85


def _with_combined(
    claim: Dict[str, float], candidates: List[_Candidate], index: _Index
) -> List[_Candidate]:
    """Add the score of the best few passages of one record taken together.

    A sentence that draws on two paragraphs of the source it cites is supported
    by that source, though no single paragraph holds all of it. The match shown
    to the reader stays the best single passage.
    """
    if len(candidates) < 2:
        return candidates
    tokens: set[str] = set()
    for candidate in candidates[:_COMBINED_PASSAGES]:
        tokens |= index.tokens[candidate.passage.id]
    combined = _COMBINED_DISCOUNT * _recall(claim, tokens)
    if combined <= candidates[0].score:
        return candidates
    best = candidates[0]
    return [_Candidate(combined, best.passage, best.span), *candidates]


def _status_for(score: float, options: VerifierOptions) -> str:
    if score >= options.support_threshold:
        return "supported"
    if score >= options.partial_threshold:
        return "partially_supported"
    return "unsupported"


def _fuzzy_find(quote: str, text: str) -> Optional[Tuple[float, int, int]]:
    """Best approximate occurrence of ``quote`` in ``text`` (both normalized)."""
    quote_words = quote.split()
    if len(quote_words) < 4:
        return None
    words = [(m.group(0), m.start(), m.end()) for m in re.finditer(r"\S+", text)]
    if not words:
        return None
    size = min(len(quote_words), len(words))
    wanted = Counter(quote_words)
    counts: Counter[str] = Counter()
    overlap = 0
    starts: List[Tuple[int, int]] = []
    for position, (word, _, _) in enumerate(words):
        counts[word] += 1
        if counts[word] <= wanted.get(word, 0):
            overlap += 1
        if position >= size:
            dropped = words[position - size][0]
            if counts[dropped] <= wanted.get(dropped, 0):
                overlap -= 1
            counts[dropped] -= 1
        if position >= size - 1:
            starts.append((overlap, position - size + 1))
    best: Optional[Tuple[float, int, int]] = None
    for window_overlap, start in sorted(starts, key=lambda item: (-item[0], item[1]))[
        :5
    ]:
        if window_overlap < 0.6 * len(quote_words):
            break
        last = min(len(words), start + size) - 1
        char_start, char_end = words[start][1], words[last][2]
        ratio = SequenceMatcher(
            None, quote, text[char_start:char_end], autojunk=False
        ).ratio()
        if best is None or ratio > best[0]:
            best = (ratio, char_start, char_end)
    return best


def locate_quote(
    text: str, quote: str, fuzzy_threshold: float = 0.85
) -> Optional[Tuple[int, int, float]]:
    """Where ``quote`` occurs in ``text``: ``(start, end, similarity)`` with
    offsets into ``text``, exact match first, then the best fuzzy one."""
    haystack, index_map = normalize_with_map(text or "")
    needle = normalize(quote or "")
    if not haystack or not needle:
        return None
    found = haystack.find(needle)
    if found >= 0:
        return index_map[found], index_map[found + len(needle) - 1] + 1, 1.0
    fuzzy = _fuzzy_find(needle, haystack)
    if fuzzy and fuzzy[0] >= fuzzy_threshold:
        return index_map[fuzzy[1]], index_map[fuzzy[2] - 1] + 1, round(fuzzy[0], 4)
    return None


def _quote_match(record: LedgerRecord, start: int, end: int, score: float) -> SpanMatch:
    passage_start, passage_end = start, end
    for passage in record.passages():
        if passage.char_start <= start < passage.char_end:
            passage_start, passage_end = passage.char_start, passage.char_end
            break
    return SpanMatch(
        passage_id=f"{record.ref_id}#{passage_start}-{passage_end}",
        ref_id=record.ref_id,
        kind=record.kind,
        parent_id=record.parent_id or record.ref_id,
        char_start=start,
        char_end=end,
        text=record.text[start:end],
        score=round(score, 4),
        located=record.located,
    )


def _check_quote(
    quote: str, records: Sequence[LedgerRecord], index: _Index, options: VerifierOptions
) -> QuoteCheck:
    parts = split_elided_quote(quote) or [quote]
    needles = [normalize(part) for part in parts]
    best_fuzzy: Optional[Tuple[float, LedgerRecord, int, int]] = None
    for record in records:
        for seg_start, seg_end in record.spans():
            haystack, index_map = index.normalized(record, seg_start, seg_end)
            if not haystack:
                continue
            cursor = 0
            first: Optional[int] = None
            last_end = 0
            for needle in needles:
                found = haystack.find(needle, cursor) if needle else -1
                if found < 0:
                    first = None
                    break
                first = found if first is None else first
                last_end = found + len(needle)
                cursor = last_end
            if first is not None and last_end > first:
                start = seg_start + index_map[first]
                end = seg_start + index_map[last_end - 1] + 1
                return QuoteCheck(
                    quote=quote,
                    status="exact",
                    similarity=1.0,
                    match=_quote_match(record, start, end, 1.0),
                )
            if len(needles) == 1:
                fuzzy = _fuzzy_find(needles[0], haystack)
                if fuzzy and (best_fuzzy is None or fuzzy[0] > best_fuzzy[0]):
                    start = seg_start + index_map[fuzzy[1]]
                    end = seg_start + index_map[fuzzy[2] - 1] + 1
                    best_fuzzy = (fuzzy[0], record, start, end)
    if best_fuzzy and best_fuzzy[0] >= options.quote_fuzzy_threshold:
        ratio, record, start, end = best_fuzzy
        return QuoteCheck(
            quote=quote,
            status="fuzzy",
            similarity=round(ratio, 4),
            match=_quote_match(record, start, end, ratio),
        )
    return QuoteCheck(
        quote=quote,
        status="quote_not_found",
        similarity=round(best_fuzzy[0], 4) if best_fuzzy else 0.0,
    )


def _analyze(
    answer: str, ledger: PassageLedger, options: VerifierOptions
) -> List[_Work]:
    sentences = split_sentences(answer)
    cited_refs = [m.ref_id for s in sentences for m in s.markers]
    index = _Index(ledger, [ref for ref in cited_refs if ref in ledger])
    cited_blocks: Dict[int, int] = {}
    for sentence in sentences:
        if sentence.markers:
            cited_blocks[sentence.block] = sentence.index

    works: List[_Work] = []
    citation_index = 0
    for sentence in sentences:
        verdict = SentenceVerdict(
            index=sentence.index,
            start=sentence.start,
            end=sentence.end,
            text=sentence.text,
            status="not_checked",
        )
        work = _Work(sentence=sentence, verdict=verdict)
        works.append(work)

        if not sentence.markers:
            if (
                options.flag_uncited
                and sentence.is_claim
                and cited_blocks.get(sentence.block, -1) < sentence.index
                and looks_factual(sentence.text, len(tokenize(sentence.text)))
            ):
                verdict.status = "uncited"
            continue

        claim_text = sentence.text
        claim_tokens = set(tokenize(claim_text))
        if len(claim_tokens) < _MIN_CLAIM_TOKENS and works[:-1]:
            # "…as the report shows. See [source:x]." - a pointer sentence
            # vouches for the uncited sentence right before it.
            previous = works[-2]
            if (
                previous.sentence.block == sentence.block
                and not previous.sentence.markers
            ):
                claim_text = previous.sentence.text
                claim_tokens = set(tokenize(claim_text))
                if previous.verdict.status == "uncited":
                    previous.verdict.status = "not_checked"
        checkable = sentence.is_claim and len(claim_tokens) >= _MIN_CLAIM_TOKENS
        weights = {token: index.weight(token) for token in claim_tokens}

        found_any = False
        for marker in sentence.markers:
            exists = marker.ref_id in ledger
            citation = CitationVerdict(
                index=citation_index,
                ref_type=marker.ref_type,  # type: ignore[arg-type]
                ref_id=marker.ref_id,
                marker=marker.marker,
                status="citation_not_found",
            )
            citation_index += 1
            verdict.citations.append(citation)
            if not exists:
                continue
            found_any = True
            records = index.records.get(marker.ref_id, [])
            citation.in_context = any(record.supplied for record in records)
            if not checkable:
                citation.status = "not_checked"
                continue
            candidates = _rank(
                weights,
                index.by_ref.get(marker.ref_id, []),
                index,
                options.max_candidates,
            )
            candidates = _with_combined(weights, candidates, index)
            if candidates:
                citation.score = round(min(1.0, candidates[0].score), 4)
                citation.match = candidates[0].match()
            citation.status = _status_for(citation.score, options)  # type: ignore[assignment]
            if candidates and (
                not work.candidates or candidates[0].score > work.candidates[0].score
            ):
                work.best_citation = len(verdict.citations) - 1
            work.candidates = sorted(
                [*work.candidates, *candidates], key=lambda c: -c.score
            )[: options.max_candidates]
            if work.best_citation is None:
                work.best_citation = len(verdict.citations) - 1

        if not found_any:
            verdict.status = "citation_not_found"
            verdict.flags.append("citation_not_found")
            continue
        if any(c.status == "citation_not_found" for c in verdict.citations):
            verdict.flags.append("citation_not_found")
        if any(
            not c.in_context
            for c in verdict.citations
            if c.status != "citation_not_found"
        ):
            verdict.flags.append("not_in_context")
        if not checkable:
            continue

        verdict.method = "lexical"
        if work.candidates:
            verdict.score = round(min(1.0, work.candidates[0].score), 4)
            verdict.match = work.candidates[0].match()
        verdict.status = _status_for(verdict.score, options)  # type: ignore[assignment]

        claim_numbers = set(numbers_in(claim_text))
        if claim_numbers and work.candidates:
            # Every passage of the cited records counts: an answer often puts
            # two figures from different paragraphs of one source in a sentence.
            evidence: set[str] = set()
            for citation in verdict.citations:
                for passage in index.by_ref.get(citation.ref_id, []):
                    evidence |= index.tokens[passage.id]
            if not claim_numbers <= evidence:
                # A figure the cited records do not contain is never fully
                # supported, and similarity must not lift it later: a wrong
                # number sits very close to the right one in embedding space.
                if verdict.status == "supported":
                    verdict.status = "partially_supported"
                verdict.flags.append("number_mismatch")
                work.capped = True

        cited_records = [
            record
            for citation in verdict.citations
            if citation.status != "citation_not_found"
            for record in index.records.get(citation.ref_id, [])
        ]
        for quote in extract_quotes(
            claim_text if claim_text != sentence.text else sentence.raw
        ):
            check = _check_quote(quote, cited_records, index, options)
            verdict.quotes.append(check)
            if check.status == "quote_not_found":
                verdict.status = "unsupported"
                work.capped = True
                if "quote_not_found" not in verdict.flags:
                    verdict.flags.append("quote_not_found")
            elif check.status == "fuzzy" and "quote_fuzzy" not in verdict.flags:
                verdict.flags.append("quote_fuzzy")
        _sync_best_citation(work)
        for check in verdict.quotes:
            # A citation whose record holds the quotation word for word is
            # supported for that quotation, whatever the rest of the sentence does.
            if check.status != "exact" or check.match is None:
                continue
            for citation in verdict.citations:
                if citation.ref_id in (check.match.ref_id, check.match.parent_id):
                    citation.status = "supported"
                    citation.score = 1.0
                    citation.match = check.match
    return works


def _sync_best_citation(work: _Work) -> None:
    """Keep the citation that carries the sentence's evidence in step with it."""
    if work.best_citation is None:
        return
    citation = work.verdict.citations[work.best_citation]
    if citation.status in ("citation_not_found", "not_checked"):
        return
    if work.verdict.status in _LEVELS:
        citation.status = work.verdict.status  # type: ignore[assignment]


def _summarize(
    works: Sequence[_Work], ledger: PassageLedger, tiers: List[str]
) -> VerificationResult:
    summary = VerificationSummary()
    for work in works:
        verdict = work.verdict
        summary.citations += len(verdict.citations)
        summary.quotes_checked += len(verdict.quotes)
        summary.quotes_not_found += sum(
            1 for q in verdict.quotes if q.status == "quote_not_found"
        )
        if verdict.status == "uncited":
            summary.uncited += 1
        elif verdict.status == "supported":
            summary.supported += 1
        elif verdict.status == "partially_supported":
            summary.partially_supported += 1
        elif verdict.status == "unsupported":
            summary.unsupported += 1
        elif verdict.status == "citation_not_found":
            summary.citation_not_found += 1
    summary.cited_sentences = (
        summary.supported
        + summary.partially_supported
        + summary.unsupported
        + summary.citation_not_found
    )
    return VerificationResult(
        summary=summary,
        sentences=[work.verdict for work in works],
        tiers=tiers,
        passage_count=ledger.passage_count(),
    )


def verify_answer_sync(
    answer: str, ledger: PassageLedger, options: Optional[VerifierOptions] = None
) -> VerificationResult:
    """Tier 1 only: deterministic, no model calls."""
    options = options or VerifierOptions()
    return _summarize(_analyze(answer or "", ledger, options), ledger, ["lexical"])


def _cosine(left: Sequence[float], right: Sequence[float]) -> float:
    if len(left) != len(right) or not left:
        return 0.0
    dot = sum(a * b for a, b in zip(left, right))
    norm = math.sqrt(sum(a * a for a in left)) * math.sqrt(sum(b * b for b in right))
    return dot / norm if norm else 0.0


async def _apply_embeddings(
    works: Sequence[_Work], embed: EmbedFn, options: VerifierOptions
) -> bool:
    pending = [
        work
        for work in works
        if work.candidates
        and not work.capped
        and work.verdict.status in ("unsupported", "partially_supported")
    ]
    if not pending:
        return False
    texts: List[str] = []
    slots: List[Tuple[_Work, int, List[int]]] = []
    for work in pending:
        claim_slot = len(texts)
        texts.append(work.verdict.text)
        evidence_slots = []
        for candidate in work.candidates:
            evidence_slots.append(len(texts))
            texts.append(candidate.match().text)
        slots.append((work, claim_slot, evidence_slots))
    vectors = await embed(texts)
    if len(vectors) != len(texts):
        raise ValueError("embedding function returned a different number of vectors")
    for work, claim_slot, evidence_slots in slots:
        similarities = [
            _cosine(vectors[claim_slot], vectors[slot]) for slot in evidence_slots
        ]
        best = max(range(len(similarities)), key=lambda i: similarities[i])
        work.verdict.method = "lexical+embedding"
        if similarities[best] >= options.semantic_threshold:
            level = _LEVELS.index(work.verdict.status)
            work.verdict.status = _LEVELS[min(level + 1, 2)]  # type: ignore[assignment]
            if (
                work.verdict.match is None
                or work.verdict.score < options.partial_threshold
            ):
                work.verdict.match = work.candidates[best].match()
            work.verdict.flags.append("semantic_match")
            _sync_best_citation(work)
    return True


async def _apply_entailment(
    works: Sequence[_Work], entail: EntailFn, options: VerifierOptions
) -> bool:
    pending = [
        work
        for work in works
        if work.candidates
        and work.verdict.status in _LEVELS
        and "quote_not_found" not in work.verdict.flags
    ][: options.max_entailment_items]
    if not pending:
        return False
    items = [
        EntailmentItem(
            claim=work.verdict.text,
            evidence=[c.passage.text for c in work.candidates[:2]],
        )
        for work in pending
    ]
    labels = await entail(items)
    for work, label in zip(pending, labels):
        if label in _LEVELS:
            work.verdict.status = label  # type: ignore[assignment]
            work.verdict.method = "llm"
            _sync_best_citation(work)
    return True


async def verify_answer(
    answer: str,
    ledger: PassageLedger,
    *,
    options: Optional[VerifierOptions] = None,
    embed: Optional[EmbedFn] = None,
    entail: Optional[EntailFn] = None,
) -> VerificationResult:
    """Verify an answer. A failing ``embed`` or ``entail`` step is logged and
    skipped: the deterministic result is always returned."""
    options = options or VerifierOptions()
    works = await asyncio.to_thread(_analyze, answer or "", ledger, options)
    tiers = ["lexical"]
    notes: List[str] = []
    if embed is not None:
        try:
            if await _apply_embeddings(works, embed, options):
                tiers.append("embedding")
        except Exception as e:
            logger.warning(f"Citation verification: embedding tier skipped: {e}")
            notes.append("embedding_failed")
    if entail is not None:
        try:
            if await _apply_entailment(works, entail, options):
                tiers.append("llm")
        except Exception as e:
            logger.warning(f"Citation verification: entailment tier skipped: {e}")
            notes.append("entailment_failed")
    result = _summarize(works, ledger, tiers)
    result.notes = notes
    return result
