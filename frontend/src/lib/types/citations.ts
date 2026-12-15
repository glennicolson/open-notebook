import type { Schemas } from '@/lib/api/schema'

// Mirrors open_notebook/citations/models.py. Offsets are Unicode code points
// into the record's text (Python string indices), not UTF-16 units: convert
// with `codePointToUtf16Offset()` before slicing a JavaScript string.

export type CitationStatus =
  | 'supported'
  | 'partially_supported'
  | 'unsupported'
  | 'citation_not_found'
  | 'not_checked'

export type SentenceStatus = CitationStatus | 'uncited'

export interface SpanMatch {
  passage_id: string
  ref_id: string
  kind: Schemas['SpanMatch']['kind']
  parent_id?: string | null
  char_start: number
  char_end: number
  text: string
  score: number
  located: boolean
}

export interface QuoteCheck {
  quote: string
  status: 'exact' | 'fuzzy' | 'quote_not_found'
  similarity: number
  match?: SpanMatch | null
}

export interface CitationVerdict {
  index: number
  ref_type: string
  ref_id: string
  marker: string
  status: CitationStatus
  score: number
  in_context: boolean
  match?: SpanMatch | null
}

export interface SentenceVerdict {
  index: number
  start: number
  end: number
  text: string
  status: SentenceStatus
  score: number
  method: string
  flags: string[]
  citations: CitationVerdict[]
  quotes: QuoteCheck[]
  match?: SpanMatch | null
}

export interface VerificationSummary {
  cited_sentences: number
  supported: number
  partially_supported: number
  unsupported: number
  citation_not_found: number
  uncited: number
  quotes_checked: number
  quotes_not_found: number
  citations: number
}

export interface VerificationResult {
  version: string
  summary: VerificationSummary
  sentences: SentenceVerdict[]
  tiers: string[]
  passage_count: number
  notes: string[]
  /**
   * Passage ids (`source:x#start-end`) whose text changed in a re-sync after
   * this answer (ADR-035): citations to them may be out of date.
   */
  stale_passages?: string[]
}

export interface CitationVerifyRequest {
  answer: string
  notebook_id?: string
  context_config?: { sources: Record<string, string>; notes: Record<string, string> }
  source_id?: string
  session_id?: string
  message_id?: string
}

export interface CitationSettings {
  enabled: boolean
  use_embeddings: boolean
  flag_uncited: boolean
  llm_entailment: boolean
  entailment_model: string | null
}

/** Where a citation click should land: a passage inside a source's text. */
export interface PassageHighlight {
  sourceId: string
  start: number
  end: number
}
