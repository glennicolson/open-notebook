"""Text primitives for citation verification: markers, sentences, tokens, quotes.

Everything here is deterministic and dependency-free so the first verification
tier behaves the same on every install, whatever models are configured.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Dict, Iterator, List, Optional, Sequence, Tuple

# Same grammar as `frontend/src/lib/utils/source-references.tsx`: `insight:` is
# an alias of `source_insight:`, and a repeated prefix (`source:source:abc`)
# is skipped. Keep the two in step - the UI pairs its links with these matches.
REFERENCE_RE = re.compile(
    r"(source_insight|insight|note|source):(?:\1:)*([a-zA-Z0-9_]+)"
)
MAX_REFERENCE_ID_LENGTH = 100
# `[notebook:abc123…]` and the like: a bracketed record id of another table.
_OTHER_RECORD_RE = re.compile(r"\[[a-z][a-z_]{2,30}:[a-zA-Z0-9_]{6,100}\]")

_FENCE_RE = re.compile(
    r"(?:^|(?<=\n))[ \t>]*(```|~~~)[^\n]*\n.*?(?:\n[ \t>]*\1[ \t]*(?=\n|$)|\Z)", re.S
)
_INLINE_CODE_RE = re.compile(r"`[^`\n]+`")
_BRACKET_GROUP_RE = re.compile(r"\[([^\[\]\n]{1,400})\]")
_TERMINATOR_RE = re.compile(r"([.!?]+[\"'”’»)\]]*)(\s+)|([。！？]+[”’」』]*)")
_HEADING_RE = re.compile(r"^\s{0,3}#{1,6}\s")
_TABLE_RULE_RE = re.compile(r"^\s*\|?[\s:|-]+\|?\s*$")
_LIST_MARKER_RE = re.compile(r"^\s*(?:[-*+]|\d{1,3}[.)])\s+")
_MD_LINK_RE = re.compile(r"!?\[([^\[\]\n]*)\]\([^)\n]*\)")
_CJK_RE = re.compile(r"[぀-ヿ㐀-䶿一-鿿豈-﫿가-힯]")
_TOKEN_RE = re.compile(r"(\d+(?:[.,]\d+)*)|([^\W\d_]+)")

_ABBREVIATIONS = frozenset(
    "e.g i.e etc vs cf dr mr mrs ms prof sr jr st no fig eq vol approx ca est "
    "inc ltd co dept univ jan feb mar apr jun jul aug sep sept oct nov dec al".split()
)

# Function words for the languages the UI ships most often. Anything missed is
# still down-weighted by the inverse-document-frequency weights in the scorer.
_STOPWORDS = frozenset(
    """
    a an the and or but if then else of to in on at by for with from into over under as is are was
    were be been being it its this that these those there here which who whom whose what when where
    why how not no nor so than too very can could may might must shall should will would do does did
    has have had having also such both each any all some more most other only own same about above
    after again against between during before below up down out off just now they them their he she
    his her him we our us you your i me my
    el la los las un una unos unas de del y o que en es por con para se su sus al lo como mas pero
    o a os as um uma uns umas do da dos das e que em no na nos nas por com para se seu sua ao como mais mas nao
    le les des du et ou que qui dans est pour par sur avec ce cette ces son sa ses au aux pas plus ne
    der die das den dem des ein eine einer eines und oder dass ist sind war mit von zu im auf fuer
    nicht auch als wie bei aus nach sich
    il lo gli i le un una di del della e che in per con su non si come piu ma
    """.split()
)

_SUFFIXES = ("ingly", "edly", "ing", "ies", "ied", "ed", "es", "ly", "s")

_QUOTE_PATTERNS: Tuple[re.Pattern[str], ...] = (
    re.compile(r"“([^“”\n]{2,600})”"),
    re.compile(r"„([^„“”\n]{2,600})[“”]"),
    re.compile(r"«\s?([^«»\n]{2,600}?)\s?»"),
    re.compile(r"「([^「」\n]{2,600})」"),
    re.compile(r"『([^『』\n]{2,600})』"),
    re.compile(r"(?<![\w=])\"([^\"\n]{2,600})\"(?!\w)"),
)
_ELLIPSIS_RE = re.compile(r"\s*(?:\[\s*(?:\.\.\.|…)\s*\]|\.\.\.|…)\s*")

_META_RE = re.compile(
    r"\b(i|i'm|i'll|i've|we|you|your|let me|here is|here are|here's|in summary|to summarize|"
    r"in conclusion|overall|feel free|hope this|as an ai|based on the (provided |given )?(context|"
    r"documents?|sources?)|the (context|documents?|sources?) (do|does) not|not mentioned|"
    r"no information|couldn't find|could not find|cannot find|can't find|unclear|it seems|"
    r"might|may|perhaps|possibly|probably)\b"
)


@dataclass
class Marker:
    """A citation marker found in the answer."""

    ref_type: str
    ref_id: str  # canonical "<type>:<key>"
    marker: str  # as written, without brackets
    start: int
    end: int


@dataclass
class Sentence:
    index: int
    block: int
    start: int
    end: int
    raw: str
    text: str
    markers: List[Marker] = field(default_factory=list)
    is_claim: bool = True


def canonical_ref(raw_type: str, key: str) -> Tuple[str, str]:
    ref_type = "source_insight" if raw_type == "insight" else raw_type
    return ref_type, f"{ref_type}:{key}"


def mask_code(text: str) -> str:
    """Blank out fenced and inline code, keeping every offset and newline."""

    def blank(match: re.Match[str]) -> str:
        return re.sub(r"[^\n]", " ", match.group(0))

    return _INLINE_CODE_RE.sub(blank, _FENCE_RE.sub(blank, text))


def find_markers(text: str, offset: int = 0) -> List[Marker]:
    markers: List[Marker] = []
    for match in REFERENCE_RE.finditer(text):
        if len(match.group(2)) > MAX_REFERENCE_ID_LENGTH:
            continue
        ref_type, ref_id = canonical_ref(match.group(1), match.group(2))
        markers.append(
            Marker(
                ref_type,
                ref_id,
                match.group(0),
                offset + match.start(),
                offset + match.end(),
            )
        )
    return markers


def _leading_markers_end(line: str, pos: int) -> int:
    """End of any citation markers (and their punctuation) starting at ``pos``.

    Models write both ``…data [note:x]. Next`` and ``…data. [note:x]. Next``;
    in the second form the marker sits after the full stop but still belongs
    to the sentence before it.
    """
    cursor = pos
    advanced = pos
    while cursor < len(line):
        while cursor < len(line) and line[cursor] in " \t":
            cursor += 1
        group = _BRACKET_GROUP_RE.match(line, cursor)
        if group and REFERENCE_RE.search(group.group(1)):
            cursor = group.end()
        else:
            bare = REFERENCE_RE.match(line, cursor)
            if not bare:
                break
            cursor = bare.end()
        while cursor < len(line) and line[cursor] in ".,;":
            cursor += 1
        advanced = cursor
    return advanced


def _sentence_bounds(line: str) -> Iterator[Tuple[int, int]]:
    start = 0
    for match in _TERMINATOR_RE.finditer(line):
        if match.start() < start:
            continue
        if match.group(3) is None:
            before = line[start : match.start()]
            last_word = re.search(r"([^\s(\[\"“]+)$", before)
            word = (last_word.group(1) if last_word else "").casefold().rstrip(".")
            following = line[match.end() : match.end() + 1]
            if word in _ABBREVIATIONS or re.fullmatch(r"[a-z]", word):
                continue
            if following.islower():
                continue
            boundary = match.start(2)
        else:
            boundary = match.end()
        boundary = max(boundary, _leading_markers_end(line, boundary))
        if line[start:boundary].strip():
            yield start, boundary
        start = boundary
    if line[start:].strip():
        yield start, len(line)


def clean_claim_text(raw: str) -> str:
    """The sentence a reader sees: no markers, no markdown syntax."""
    text = _MD_LINK_RE.sub(r"\1", raw)

    def drop_group(match: re.Match[str]) -> str:
        return "" if REFERENCE_RE.search(match.group(1)) else match.group(0)

    text = _BRACKET_GROUP_RE.sub(drop_group, text)
    text = REFERENCE_RE.sub("", text)
    # A model that is shown other record ids (a notebook's, say) sometimes
    # brackets those too. They cite nothing, and are not part of the claim.
    text = _OTHER_RECORD_RE.sub("", text)
    text = _LIST_MARKER_RE.sub("", text)
    text = re.sub(r"^\s*(?:>\s*)+", "", text)
    text = re.sub(r"^\s{0,3}#{1,6}\s+", "", text)
    text = re.sub(r"[*_~`]+", "", text)
    text = re.sub(r"\(\s*\)|\[\s*\]", "", text)
    text = re.sub(r"\s+", " ", text)
    text = re.sub(r"\s+([.,;:!?])", r"\1", text)
    text = re.sub(r"([.!?])(?:\s*[.,;])+", r"\1", text)
    return text.strip()


def split_sentences(answer: str) -> List[Sentence]:
    """Split an answer into sentences with offsets and their citation markers."""
    masked = mask_code(answer)
    sentences: List[Sentence] = []
    block = 0
    for line_match in re.finditer(r"[^\n]*", masked):
        line = line_match.group(0)
        if not line.strip():
            block += 1 if line_match.start() == line_match.end() else 0
            continue
        line_start = line_match.start()
        structural = bool(_HEADING_RE.match(line) or _TABLE_RULE_RE.match(line))
        for start, end in _sentence_bounds(line):
            raw = answer[line_start + start : line_start + end]
            lead = len(raw) - len(raw.lstrip())
            trail = len(raw.rstrip())
            abs_start = line_start + start + lead
            abs_end = line_start + start + trail
            masked_raw = masked[abs_start:abs_end]
            text = clean_claim_text(masked_raw)
            sentences.append(
                Sentence(
                    index=len(sentences),
                    block=block,
                    start=abs_start,
                    end=abs_end,
                    raw=answer[abs_start:abs_end],
                    text=text,
                    markers=find_markers(masked_raw, abs_start),
                    is_claim=not structural and bool(re.search(r"\w", text)),
                )
            )
        block += 1
    return sentences


def _stem(token: str) -> str:
    if len(token) <= 3 or not token.isascii():
        return token
    for suffix in _SUFFIXES:
        if token.endswith(suffix) and len(token) - len(suffix) >= 3:
            token = token[: -len(suffix)] + ("y" if suffix in ("ies", "ied") else "")
            break
    return token[:-1] if len(token) > 4 and token.endswith("e") else token


def _normalize_number(number: str) -> str:
    if re.fullmatch(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?", number):
        return number.replace(",", "")
    if re.fullmatch(r"\d{1,3}(?:\.\d{3})+(?:,\d+)?", number) and number.count(".") > 1:
        return number.replace(".", "").replace(",", ".")
    return number.replace(",", ".")


def tokenize(text: str, *, keep_stopwords: bool = False) -> List[str]:
    """Content tokens: stemmed words, normalized numbers, CJK character bigrams."""
    tokens: List[str] = []
    for match in _TOKEN_RE.finditer(text.casefold()):
        number, word = match.group(1), match.group(2)
        if number:
            tokens.append(_normalize_number(number))
            continue
        if _CJK_RE.search(word):
            tokens.extend(word[i : i + 2] for i in range(max(1, len(word) - 1)))
            continue
        if not keep_stopwords and (word in _STOPWORDS or len(word) < 2):
            continue
        tokens.append(_stem(word))
    return tokens


def numbers_in(text: str) -> List[str]:
    return [
        _normalize_number(m.group(1)) for m in _TOKEN_RE.finditer(text) if m.group(1)
    ]


def extract_quotes(text: str) -> List[str]:
    """Quoted strings long enough to be a quotation rather than a scare quote."""
    found: List[Tuple[int, str]] = []
    for pattern in _QUOTE_PATTERNS:
        for match in pattern.finditer(text):
            quote = match.group(1).strip()
            words = len(re.findall(r"\w+", quote))
            cjk = len(_CJK_RE.findall(quote))
            if (words >= 3 and len(quote) >= 12) or cjk >= 6:
                found.append((match.start(), quote))
    seen: set[str] = set()
    ordered: List[str] = []
    for _, quote in sorted(found):
        if quote not in seen:
            seen.add(quote)
            ordered.append(quote)
    return ordered


def split_elided_quote(quote: str) -> List[str]:
    return [
        part for part in _ELLIPSIS_RE.split(quote) if len(re.findall(r"\w+", part)) >= 2
    ]


_CHAR_MAP: Dict[str, str] = {
    "“": '"', "”": '"', "„": '"', "«": '"', "»": '"', "‘": "'", "’": "'", "‚": "'",
    "–": "-", "—": "-", "‐": "-", "‑": "-", "−": "-", " ": " ",
}  # fmt: skip
_DROPPED = frozenset("*_`~​­")


def normalize_with_map(text: str) -> Tuple[str, List[int]]:
    """Fold case, quotes, dashes and whitespace; return the folded text and,
    for each folded character, the index of the original character."""
    chars: List[str] = []
    index_map: List[int] = []
    previous_space = True
    for index, char in enumerate(text):
        if char in _DROPPED:
            continue
        char = _CHAR_MAP.get(char, char)
        if char.isspace():
            if previous_space:
                continue
            chars.append(" ")
            index_map.append(index)
            previous_space = True
            continue
        lowered = char.lower()
        chars.append(lowered if len(lowered) == 1 else char)
        index_map.append(index)
        previous_space = False
    if chars and chars[-1] == " ":
        chars.pop()
        index_map.pop()
    return "".join(chars), index_map


def normalize(text: str) -> str:
    return normalize_with_map(text)[0]


def looks_factual(text: str, token_count: int) -> bool:
    """Conservative guess that a sentence states a checkable fact."""
    stripped = text.strip()
    if token_count < 6 or stripped.endswith(("?", ":", "？", "：")):
        return False
    if _META_RE.search(stripped.casefold()):
        return False
    if re.search(r"\d", stripped):
        return True
    # Two capitalized words that do not open the sentence: names, places, terms.
    inner = re.findall(r"(?<=[a-z,;] )[A-Z][\w-]+", stripped)
    return len(inner) >= 2


def sentence_windows(
    text: str, base: int, max_sentences: int = 3
) -> Sequence[Tuple[int, int]]:
    """Offsets of every run of 1..max_sentences consecutive sentences in ``text``."""
    bounds: List[Tuple[int, int]] = []
    for line in re.finditer(r"[^\n]+", text):
        for start, end in _sentence_bounds(line.group(0)):
            raw = line.group(0)[start:end]
            lead = len(raw) - len(raw.lstrip())
            bounds.append(
                (line.start() + start + lead, line.start() + start + len(raw.rstrip()))
            )
    windows: List[Tuple[int, int]] = []
    for first in range(len(bounds)):
        for last in range(first, min(first + max_sentences, len(bounds))):
            windows.append((base + bounds[first][0], base + bounds[last][1]))
    return windows


def first_or_none(items: Sequence[str]) -> Optional[str]:
    return items[0] if items else None
