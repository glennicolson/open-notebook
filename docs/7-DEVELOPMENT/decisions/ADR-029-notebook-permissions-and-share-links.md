# ADR-029: Notebook permissions in one helper, and read-only share links

- **Status**: Accepted
- **Date**: 2026-12
- **Related**: [ADR-028](ADR-028-user-accounts-and-access-keys.md), [ADR-030](ADR-030-audit-log-totp-sso-and-rate-limits.md)

## Context

With accounts (ADR-028) every route that reads or changes a notebook, or anything inside one, has to ask who is asking. Over thirty routers reach notebooks directly or through sources, notes, chats, Studio artifacts, flashcards, podcasts, feeds and discovery runs. Checks written ad hoc in each would drift.

## Decision

- **Roles on a notebook**: viewer (read), editor (change its content), owner (also delete, share and give it away). An admin is owner of every notebook. The user in a notebook's `owner` field (migration 44) is its owner; existing notebooks, sources, notes and chats go to the first admin. A notebook without an owner belongs to the instance: admins only. `notebook_share` rows give named users viewer or editor.
- **Account roles**: admins do everything; editors create notebooks and edit those they own or that are shared with them as editor; viewers read only what is shared with them.
- **One helper, `api/permissions.py`**, used by every router: `require_notebook_role(principal, notebook_id, needed)`, a `notebook_access(...)` dependency, resolvers from sources, notes, chat sessions, artifacts, episodes and rows with a `notebook` field to their notebooks, `accessible_notebook_ids` and `scope_notebook_ids` for lists, search, ask and library chat, and `set_owner` for new records. A notebook the caller cannot see answers 404, as if it did not exist; one they can read but not change answers 403 (`PermissionDeniedError`).
- **Sources and notes** can be in several notebooks: reading needs the role on one of them (or owning the item), deleting needs editor on every one.
- **Chats are personal**: a user sees only their own chat sessions, in notebooks they can read.
- **Instance-wide settings are admin only**: settings, models, credentials, transformations and artifact types (changing them), episode and speaker profiles, jobs, usage, the privacy switch, backups and restore, tags (renaming and deleting), and the podcast feed of all notebooks.
- **Read-only share links** per notebook, Studio artifact or chat (a snapshot taken when the link is made). Made, listed and revoked by the notebook's editors and owner. The token is `onl_` plus 256 random bits, shown once and stored as its SHA-256, like private podcast feeds. `GET /api/shared/{token}` needs no login; it is the only route the auth middleware lets through by pattern besides the feeds. It shows the notebook's notes, source titles and public links, and finished Studio artifacts, never source text, files, server paths, credentials or another notebook. Every answer carries `X-Robots-Tag: noindex`, `Cache-Control: no-store` and `Referrer-Policy: no-referrer`; unknown, revoked, expired and malformed tokens all answer 404; callers are rate-limited per address (`OPEN_NOTEBOOK_SHARE_RATE_LIMIT`, default 60 a minute).

## Consequences

- A new router must take the principal (`Depends(get_principal)`) and call the helper; `open_notebook/AGENTS.md` says so.
- Route functions called directly from Python (tests) get a `Depends` default instead of a principal; the helper treats that as the open principal, which only ever happens without an HTTP caller.
- Tags stay global names; only their assignments are filtered.
- Sharing is opt-in per notebook; share links are opt-in per item and documented in `docs/5-CONFIGURATION/security.md`.
