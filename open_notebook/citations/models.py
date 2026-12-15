"""Data shapes shared by the citation verifier, its API and its storage.

Offsets are Python string indices (Unicode code points) into the text they
refer to: ``Passage.char_start``/``char_end`` index the *parent record's* text
(a source's ``full_text``, a note's or insight's ``content``), and
``SentenceVerdict.start``/``end`` index the answer.
"""

from __future__ import annotations

from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

RefType = Literal["source", "note", "source_insight"]
PassageKind = Literal["source", "note", "source_insight"]

#: Outcome for one cited sentence or one citation inside it.
SupportStatus = Literal[
    "supported",
    "partially_supported",
    "unsupported",
    "citation_not_found",
]
CitationStatus = Literal[
    "supported",
    "partially_supported",
    "unsupported",
    "citation_not_found",
    "not_checked",
]
#: Outcome for a sentence. ``uncited`` is a factual-looking sentence with no
#: citation; ``not_checked`` is everything the verifier has no opinion about.
SentenceStatus = Literal[
    "supported",
    "partially_supported",
    "unsupported",
    "citation_not_found",
    "uncited",
    "not_checked",
]

VERIFIER_VERSION = "1"


class Passage(BaseModel):
    """One stretch of text that was supplied to the model."""

    id: str = Field(..., description="Stable id: '<ref_id>#<char_start>-<char_end>'")
    ref_id: str = Field(..., description="Record the text belongs to, e.g. source:abc")
    kind: PassageKind
    parent_id: Optional[str] = Field(
        None, description="Owning source for a chunk or insight; else the ref itself"
    )
    title: Optional[str] = None
    text: str
    char_start: int = Field(..., ge=0)
    char_end: int = Field(..., ge=0)
    supplied: bool = Field(
        True,
        description=(
            "False when the passage was loaded for verification only: the "
            "record exists but its text was not part of the model's context"
        ),
    )
    located: bool = Field(
        True,
        description=(
            "False when the offsets do not index the stored record (an Ask "
            "chunk that could not be placed in its source's text)"
        ),
    )


class SpanMatch(BaseModel):
    """The best-matching stretch of a passage for a claim or a quote."""

    passage_id: str
    ref_id: str
    kind: PassageKind
    parent_id: Optional[str] = None
    char_start: int
    char_end: int
    text: str
    score: float = Field(..., ge=0.0, le=1.0)
    located: bool = True


class QuoteCheck(BaseModel):
    quote: str
    status: Literal["exact", "fuzzy", "quote_not_found"]
    similarity: float = Field(0.0, ge=0.0, le=1.0)
    match: Optional[SpanMatch] = None


class CitationVerdict(BaseModel):
    """One citation marker inside a sentence."""

    index: int = Field(..., description="Position among the answer's citations")
    ref_type: RefType
    ref_id: str = Field(..., description="Canonical id, e.g. source:abc")
    marker: str = Field(..., description="The marker as written, e.g. source:abc")
    status: CitationStatus
    score: float = Field(0.0, ge=0.0, le=1.0)
    in_context: bool = Field(
        True, description="False when the record exists but was not supplied"
    )
    match: Optional[SpanMatch] = None


class SentenceVerdict(BaseModel):
    index: int
    start: int
    end: int
    text: str = Field(..., description="The sentence without markers or markdown")
    status: SentenceStatus
    score: float = Field(0.0, ge=0.0, le=1.0)
    method: Literal["none", "lexical", "lexical+embedding", "llm"] = "none"
    flags: List[str] = Field(default_factory=list)
    citations: List[CitationVerdict] = Field(default_factory=list)
    quotes: List[QuoteCheck] = Field(default_factory=list)
    match: Optional[SpanMatch] = None


class VerificationSummary(BaseModel):
    cited_sentences: int = 0
    supported: int = 0
    partially_supported: int = 0
    unsupported: int = 0
    citation_not_found: int = 0
    uncited: int = 0
    quotes_checked: int = 0
    quotes_not_found: int = 0
    citations: int = 0


class VerificationResult(BaseModel):
    version: str = VERIFIER_VERSION
    summary: VerificationSummary = Field(default_factory=VerificationSummary)
    sentences: List[SentenceVerdict] = Field(default_factory=list)
    tiers: List[str] = Field(
        default_factory=lambda: ["lexical"],
        description="Checks that ran: lexical, embedding, llm",
    )
    passage_count: int = 0
    notes: List[str] = Field(default_factory=list)
    stale_passages: List[str] = Field(
        default_factory=list,
        description=(
            "Passage ids (source:x#start-end) whose text changed in a re-sync "
            "after this answer: citations to them may be out of date (ADR-035)"
        ),
    )

    def citations(self) -> List[CitationVerdict]:
        return [c for s in self.sentences for c in s.citations]

    def status_by_ref(self) -> Dict[str, List[str]]:
        grouped: Dict[str, List[str]] = {}
        for citation in self.citations():
            grouped.setdefault(citation.ref_id, []).append(citation.status)
        return grouped
