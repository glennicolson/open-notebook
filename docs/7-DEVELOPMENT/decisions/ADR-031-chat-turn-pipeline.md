# ADR-031: A turn pipeline for chat: retrieval, answer settings and answers that outlive the page

- **Status**: Accepted
- **Date**: 2026-12
- **Related**: [ADR-020](ADR-020-privacy-ledger-and-local-only.md), [ADR-021](ADR-021-chat-history-in-surrealdb.md), [ADR-022](ADR-022-verified-citations.md), [ADR-032](ADR-032-notebook-knowledge-graph.md)

## Context

Notebook chat sent whatever the user ticked, whole, to the model. Large notebooks did not fit, and nothing said how relevant the context was. Library Chat had its own search (vector hits, then text hits appended), so two places ranked passages differently. A batch of chat features then needed to touch every turn: hybrid and graph retrieval, reranking, a similarity threshold, documents-only answers, custom instructions, answer length and style, long-term memory, web search, model routing and images. Each could have been added to the router or the graph node, which would have made both long and hard to test.

Two other limits came from the stream owning the turn: leaving the page closed the connection, which stopped the model, and the model's reasoning was stripped and thrown away (`clean_thinking_content()`).

## Decision

- **One pipeline runs before the model** (`open_notebook/chat/pipeline.py`, `prepare_turn()`). It reads the effective settings (notebook options over the global default, a chosen preset's instructions over the notebook's own), decides the context, gathers memories, web results and the routed model, checks images, and returns three things: the context, the prompt extras rendered by `prompts/chat/system.jinja`, and `meta`. Optional steps never fail the turn; a failure becomes a step or a notice. Invalid input (an image the model cannot read) raises before anything is streamed.
- **Retrieval is chunk-level and fused by reciprocal rank** (`open_notebook/chat/retrieval.py`, `fusion.py`). Vector similarity and BM25 (the question and its keywords) each rank `source_embedding` chunks and notes; graph retrieval adds a third ranking; RRF (k = 60) merges them. Library Chat's search uses the same `rrf_fuse`. A reranker, when configured, re-scores the top 30.
- **Scores shown are absolute when they can be.** A passage's score is the reranker score, else its cosine similarity, both 0 to 1, so the threshold (off/low 0.2/medium 0.35/high 0.5) means the same thing in every notebook. With no embedding model the scores are relative to the best full-text match, and the threshold is not applied. The low-relevance warning appears when nothing was found or the best passage scores below 0.3.
- **"Auto" is the default mode**: whole sources while the context fits 24,000 tokens (configurable), retrieval above. Nothing changes for small notebooks.
- **What an answer rests on is stored with it**, in the answer message's `additional_kwargs["on_meta"]`: passages with their scores and offsets, retrieval steps, the reasoning trace, the route, web results and memories used. The checkpoint keeps it, so it survives reloads and exports, and no new table was needed.
- **Reasoning is kept, not shown as the answer.** `parse_thinking_content()` and provider reasoning fields (`reasoning_content`, thinking content blocks) go to `meta.thinking`, capped at 20,000 characters; the stream sends it live as `thinking` events.
- **A streamed turn runs in its own task** (`api/routers/_chat_turns.py`). The HTTP response only follows it. Leaving the page stops nothing; `POST /api/chat/sessions/{id}/stop` does, through the same path that a disconnect used to take, so a stopped answer is settled exactly as before. `GET /api/chat/sessions/{id}/stream` replays the frames so far and follows the rest; the session reports `generating: true` while a turn runs. The global setting `background_completion` turns this off.
- **Regenerate and edit-and-resend** remove the last question and everything after it (`RemoveMessage`) under the session lock before the new turn.

## Consequences

- One function to test for what a turn does before the model, with fakes for each optional step.
- Background turns live in the API process's memory. A restart ends them (the question stays, unanswered), and resume only works with one API process, which is the default.
- `meta` makes answer messages larger; passages are capped at 600 characters each and 40 passages per turn.
- Settings that change the prompt (instructions, documents-only) apply to the next turn, not to the history.
- The eval harness reports a `hybrid.*` row using this retrieval (recall@1 0.968, passage recall@5 1.0 on the offline corpus, against 0.926 for vector search alone).

## Alternatives considered

- **Separate retrieval code per chat**: was the situation for Library Chat; two rankings for the same question.
- **Scores from RRF alone**: RRF scores depend on the number of rankers and are meaningless across notebooks; a threshold on them could not be explained.
- **A table for turn metadata**: a join for every message read, and another thing to delete with a session. The checkpoint already holds the message.
- **Running background turns as worker jobs**: survives restarts, but the stream would need a channel between worker and API (polling the database for tokens) and every turn would wait for the worker's queue.
