# ADR-043: Real-time co-editing of notes with Yjs over server-sent events

- **Status**: Accepted
- **Date**: 2026-12
- **Related**: [ADR-028](ADR-028-user-accounts-and-access-keys.md), [ADR-029](ADR-029-notebook-permissions-and-share-links.md), [ADR-042](ADR-042-permissions-follow-the-request.md)

## Context

With accounts and shared notebooks, several editors can open the same note. The note editor saved the whole text on "Save", so the last person to save silently overwrote everyone else. Rivals (Google's NotebookLM sharing, collaborative editors in general) show each other's cursors and merge changes live.

Constraints: the browser reaches the API only through the Next.js `/api` rewrite proxy or a dedicated route handler (the rewrite proxy buffers and gzips streams and does not carry WebSocket upgrades reliably); many installs sit behind a reverse proxy the owner configured once; the API is one uvicorn process; note text must stay plain Markdown in `note.content`, because search, embeddings, chat context and exports read it.

## Decision

- **A CRDT, not locking or operational transforms.** The browser edits a Yjs document (`Y.Text` named `content`) bound to CodeMirror 6 with `y-codemirror.next`, which also draws other people's cursors and selections from y-protocols *awareness*. The API keeps a pycrdt `Doc` per note being edited and merges every update into it. Yjs updates commute, so whatever order they arrive in, every copy converges and no edit is lost.
- **Server-sent events down, POSTs up.** `GET /api/notes/{id}/collab/stream` (proxied by a Next.js route handler like chat streaming) sends a `sync` frame with the merged state and the cursors present, then `update` and `awareness` frames from the others. The browser sends its own changes and cursor with `POST /api/notes/{id}/collab/push`, merged and batched every 250 ms, so typing stays well inside the per-session API rate limit. After every (re)connection the browser sends everything the server lacks, computed from the `sync` frame's state vector, so edits made while offline are kept. No WebSockets: nothing changes for reverse proxies beyond "do not buffer event streams".
- **Permissions in a dependency.** Joining and pushing need editor on the note (`require_note_role`), checked before the body is read; listing who edits needs viewer. A push names its connection, which must belong to the same account. The server replaces the name in each cursor with the signed-in account's name, and a tab may only move its own cursor.
- **Persistence.** The merged Yjs state goes to `note_collab` (migration 58, one row per note) and its text to `note.content` with a plain UPDATE, debounced (2 s after the last change, at least every 10 s). When the last editor leaves (after a 5 s grace for reloads) the note is saved once through `Note.save()`, which re-embeds it. A blank document never blanks the note (notes may not be empty). If `note.content` was changed outside the session, the next session replaces the document's text with it in one Yjs transaction; a save through `PUT /api/notes/{id}` while a session is open is sent to its editors the same way. The dialog's Save then saves the title only.
- **Presence** ("who's viewing") is a heartbeat every 15 s to `POST /api/notebooks/{id}/presence` (viewer or above), kept in memory and forgotten after 45 s; nothing is written to the database.
- **Limits.** 256 KB per update, 8 MB per document, 32 tabs per note, 16 KB of awareness per push, 200 presence tabs per notebook. Each stream ends after an hour and reconnects.

## Consequences

- Sessions and presence live in one API process's memory. Several API replicas need sticky routing per note (documented in the reverse-proxy guide); a restart drops live sessions, and browsers reconnect and resend what was not saved.
- `note_collab` grows with the edit history of a note (Yjs keeps deleted-item metadata). The 8 MB cap bounds it; a note over it falls back to "too large to edit live".
- Two new frontend dependency families (`yjs`, `y-protocols`, `y-codemirror.next`, CodeMirror 6) and one Python dependency (`pycrdt`).
- The plain Markdown editor remains for new notes and for people who cannot edit live (viewers).
