"""Citation verification: check that an answer's citations are grounded in the
passages the model was given. See ADR-022."""

from .models import (
    CitationVerdict,
    Passage,
    QuoteCheck,
    SentenceVerdict,
    SpanMatch,
    VerificationResult,
    VerificationSummary,
)
from .passages import (
    LedgerRecord,
    PassageLedger,
    ledger_from_context,
    ledger_from_search_results,
    locate_span,
    passage_id,
)
from .verifier import (
    EntailmentItem,
    VerifierOptions,
    locate_quote,
    verify_answer,
    verify_answer_sync,
)

__all__ = [
    "CitationVerdict",
    "EntailmentItem",
    "LedgerRecord",
    "Passage",
    "PassageLedger",
    "QuoteCheck",
    "SentenceVerdict",
    "SpanMatch",
    "VerificationResult",
    "VerificationSummary",
    "VerifierOptions",
    "ledger_from_context",
    "ledger_from_search_results",
    "locate_quote",
    "locate_span",
    "passage_id",
    "verify_answer",
    "verify_answer_sync",
]
