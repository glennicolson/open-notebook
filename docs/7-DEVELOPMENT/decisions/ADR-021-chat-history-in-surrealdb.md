# ADR-021: Chat history lives in SurrealDB, behind an async checkpointer

- **Status**: Accepted
- **Date**: 2026-12
- **Related**: [ADR-001](ADR-001-surrealdb.md) (one database), [ADR-015](ADR-015-graph-streamed-chat-turns.md) (graph-streamed chat turns), #1332

## Context

Chat threads were LangGraph checkpoints in a separate SQLite file (`data/sqlite-db/checkpoints.sqlite`), while everything else lived in SurrealDB. That split had three costs. The app is async-first, but SQLite's saver is synchronous: notebook chat reached it through `HybridSqliteSaver` (each call hopped to a worker thread) and source chat ran a sync node that built its context and provisioned its model on a throwaway `asyncio.new_event_loop()` inside a thread pool. A backup of "the database" silently left out every conversation. And a chat session's metadata (SurrealDB) and its messages (SQLite) could not be exported, merged or deleted together.

## Decision

**Chat checkpoints are stored in SurrealDB by `SurrealCheckpointSaver` (`open_notebook/utils/checkpointing.py`), an async-only `BaseCheckpointSaver`. Both chat graphs use it, and both nodes are `async def`.**

- Tables `chat_checkpoint` and `chat_checkpoint_write` (migration 38). Record ids are derived from the natural key (thread, namespace, checkpoint id), so a repeated write replaces a row. Blobs are LangGraph's serializer output, base64-encoded.
- The saver keeps the newest 10 checkpoints of a thread and prunes the rest on write. Every checkpoint repeats the whole thread and the context sent with it, and the app only reads the latest state.
- The sync saver API (`get_state`, `invoke`, `update_state`) raises `NotImplementedError`. Callers use `aget_state` / `ainvoke` / `aupdate_state`; `graph_utils` has no thread hop left.
- Storage sits behind a small `CheckpointStore` protocol. Tests run real graphs over `InMemoryCheckpointStore`.
- Existing history is imported once, on API startup, by `import_legacy_chat_history()`: the latest checkpoint of each thread is copied byte-for-byte, a thread that already has that checkpoint or a newer one is skipped, and the file is renamed to `checkpoints.sqlite.migrated` only after every thread succeeded. Nothing is deleted.
- Deleting a `ChatSession` deletes its thread.

## Alternatives considered

- **`AsyncSqliteSaver` (aiosqlite)**: removes the bridges but keeps a second datastore that backup, export and merge must each special-case. This was the fallback had the SurrealDB saver not worked.
- **Store messages as rows of a `chat_message` table, no checkpointer**: simplest to query, but re-implements what LangGraph gives (state reducers, `update_state` as a node, pending writes) and breaks ADR-015's "generation stays in the graph".
- **Keep every checkpoint generation**: quadratic growth inside the main database for a history nothing reads.
- **Import all generations from SQLite**: same growth, on first start; the renamed file still has them.

## Consequences

- One datastore: a SurrealDB export contains chat history, and notebook export, import and merge can treat sessions and messages as one thing.
- Each checkpoint operation is a SurrealDB round trip on a fresh connection (the repo layer has no pool). A turn makes a handful; this is small next to a model call, but a pool would help here first.
- Time travel across old checkpoints is not available beyond the kept window.
- ADR-015's streaming design is unchanged; its `HybridSqliteSaver` remains in the module only for test graphs and is no longer used by the app. Settlement of a stopped turn now checks whether the node already checkpointed its answer, which closes a window where the answer could be stored twice.
- Rolling back migration 38 drops history written since; the pre-migration file is the fallback.
