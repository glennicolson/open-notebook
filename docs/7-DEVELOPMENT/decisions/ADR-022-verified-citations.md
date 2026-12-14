# ADR-022: Citations are verified against the passages the model was given, deterministically first

- **Status**: Accepted
- **Date**: 2026-12
- **Related**: #294, [ADR-015](ADR-015-graph-streamed-chat-turns.md) (graph-streamed chat), [ADR-016](ADR-016-citation-rendering-remark-plugin.md) (citation rendering), [PDR-002](PDR-002-provider-agnostic-core.md) (provider-agnostic core)

## Context

A citation named a whole record (`[source:abc]`). Nothing checked that the
record says what the sentence claims, that the record was in the model's
context at all, or that a quoted string exists. The reader could only open the
whole source and search it by hand (ADR-016 left "jump to the cited passage"
as a follow-up).

## Decision

**A passage ledger.** For each answer we rebuild what the model was given: one
ledger record per source, note or insight, holding the record's text and the
segments of it that were supplied (the whole text for a full-content source,
the matched chunks for an Ask search hit). Passages are cut from those segments
at paragraph and sentence boundaries (at most 700 characters) and identified by
`<record id>#<start>-<end>`, where the offsets are code points into the
record's stored text. The id is stable for as long as the text is.

**A verifier with two tiers** (`open_notebook/citations/`).

- *Tier 1, always on, no model call.* The answer is split into sentences. Each
  cited sentence is scored against the passages of the records it cites by
  IDF-weighted token overlap, with numbers weighted double and a mismatch in
  numbers capping the verdict at partial. Every quoted string is looked up in
  the cited records, exactly after normalisation and then fuzzily (ratio 0.85);
  a quote that cannot be found is reported as `quote_not_found`. A citation of a
  record that was not in the context is `citation_not_found`. When an embedding
  model is configured and the setting is on, cosine similarity between the
  sentence and its best candidate spans can lift a low overlap score, which
  catches paraphrase. Factual-looking sentences with no citation (a number, or
  two mid-sentence capitalised terms, in a sentence of six words or more) are
  reported as `uncited`.
- *Tier 2, off by default.* An LLM entailment check re-judges cited sentences
  against their best evidence, in batches, through
  `provision_langchain_model()`. The model is configurable; an unparsable or
  failed reply leaves the tier-1 verdict in place.

Thresholds live in `VerifierOptions` (supported at 0.7, partial at 0.4).

**One endpoint, called alongside the chat.** `POST /api/citations/verify` takes
an answer plus either a context selection or explicit passages, and stores the
result in `citation_verification`, keyed by session id and the SHA-256 of the
answer text. Chat message ids differ between the stream and the stored thread,
so the text is the stable key. The chat UI calls the endpoint when a stream
ends and looks stored results up when a session is opened. Ask already knows
its passages, so it emits a `verification` SSE event after `complete`. The
chat routers and graphs are not changed.

**Rendering.** Two more remark plugins run after the ADR-016 citation plugin:
one stamps each citation link with its verdict and best passage, one wraps
flagged sentences. A click passes the passage offsets to the source dialog
(`?hl=<start>-<end>`), which highlights the range and scrolls to it.

## Alternatives considered

- **LLM judge only.** Better at paraphrase, but it costs a call per answer, differs between providers, and can be wrong in the same way as the answer. It is the opt-in second tier instead.
- **Make the model emit passage ids.** Needs prompt changes for every provider and trusts the model to cite honestly; a wrong id would look verified. Checking after the fact works with any model.
- **Verify inside the chat graph.** Would hold the stream open and couple the verifier to a graph another change is restructuring. A separate endpoint keeps a verifier failure from ever failing an answer.
- **Store results on the message.** Message ids are not stable across the checkpointer boundary; a side table keyed by answer hash is.

## Consequences

- "Verified" means *the cited text contains this sentence's content words, or text judged to say the same thing*. It does not mean the sentence is true, that the source is right, or that nothing relevant was left out. The UI and the user guide say so.
- Tier 1 is lexical: a faithful paraphrase in different words can be marked partial or unsupported without embeddings, and a sentence that reuses a passage's words to say something different can be marked supported. Negation is not detected.
- Chat verification rebuilds the ledger from the context selection at the moment the answer finishes. If the selection changed while the answer streamed, the ledger differs from what the model saw.
- Offsets address the record's stored text. Editing or re-extracting a source invalidates stored offsets; the dialog then highlights nothing rather than the wrong text.
- Sentence splitting and tokenising are tuned for space-separated languages, with character bigrams for CJK. Stemming is English-only.
- Answers written before this change have no stored result and show plain citations.
