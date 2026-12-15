# ADR-036: Tables and figures as typed chunks, searchable by type

- **Status**: Accepted
- **Date**: 2026-12
- **Related**: [ADR-008](ADR-008-notebook-scoped-search.md) (scoped search), migration 51

## Context

Docling writes documents as Markdown: tables as Markdown tables, pictures as `<!-- image -->` placeholders with their "Figure N" captions nearby. The token-based text splitter cut a table mid-row, so a chunk held half a table without its header, and figure captions were glued to unrelated paragraphs. Questions like "what were the totals in table 2?" retrieved fragments, and there was no way to search tables only.

## Decision

- **Lift structures out before splitting.** `open_notebook/utils/structured_chunks.py` `typed_chunks()` finds each Markdown table (a header row followed by a separator row) with its "Table N" caption above or below, and each figure (placeholder or image with a "Figure/Fig./Chart N" caption, or a standalone figure caption). These become chunks of their own; a table larger than the chunk size is split by rows with the header repeated in every piece. The remaining text is chunked exactly as before (`chunk_text()`), so text without tables or figures produces the same chunks as before.
- **Every chunk carries a type.** `source_embedding.chunk_type` (`text`, `table`, `figure`; migration 51). Rows written earlier have no value and are read as `text`.
- **Filter by type without touching existing search.** A new database function `fn::chunk_search` (vector) and a BM25 query (`open_notebook/chunk_search.py`) search source chunks of the requested types, with the same notebook scoping as ADR-008. `POST /api/search` takes an optional `chunk_types`; without it the existing `fn::vector_search` / `fn::text_search` path runs unchanged.

## Alternatives considered

- **Use Docling's document model (`DoclingDocument`) directly**: precise, but only for sources processed by Docling in this process, and content-core hands back Markdown. Parsing the Markdown works for every engine that writes Markdown tables.
- **Add a `chunk_types` parameter to `fn::vector_search`**: changes a function other code and other batches call, and its result shape; a separate function keeps the existing contract.
- **Tag chunks in their text (e.g. a "[TABLE]" prefix)**: pollutes embeddings and citations.

## Consequences

- Existing sources keep untyped (`text`) chunks until they are embedded again (re-embed from the source, or **Rebuild embeddings**).
- Detection is heuristic: a table not written as a Markdown pipe table (for example an image of a table without OCR) stays text; a "Figure 3" sentence at the start of a paragraph is treated as a caption.
- Structure chunks are stored after the text chunks of a source, so chunk `order` no longer follows document order for documents with tables or figures.
- The UI does not yet offer the filter; it is an API option.
