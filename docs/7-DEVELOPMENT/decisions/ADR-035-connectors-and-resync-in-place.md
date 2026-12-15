# ADR-035: Connectors as per-notebook syncs, and re-sync that updates sources in place

- **Status**: Accepted
- **Date**: 2026-12
- **Related**: [ADR-023](ADR-023-scheduler-loop-in-the-worker.md) (scheduler), [ADR-027](ADR-027-what-a-stolen-session-cannot-do.md) (saved keys and new addresses), [ADR-022](ADR-022-verified-citations.md) (citation passages)

## Context

Sources should come from where people keep their material (Google Drive, Notion, GitHub, GitLab, Confluence, Paperless-ngx, an Obsidian vault, Dropbox, OneDrive) and stay current when it changes there. Web pages, feed items, watched-folder files and Zotero items change too. Until now a source was a snapshot: a changed original meant adding a second source, losing the notes and citations attached to the first.

Constraints: one shared login today (accounts arrive separately), credentials encrypted at rest, the URL rules of [security.md](../security.md#code-review-security-checklist), the existing source pipeline (`ingest_source` → `process_source`), and the scheduler of ADR-023.

## Decision

**1. Three tables, one interface.** Migration 50 adds:

- `connector`: an account (type, name, non-secret `config`, `secret`, status, account label, last error). `secret` is one Fernet-encrypted JSON string (the provider-credential encryption), decrypted only in `open_notebook/connectors/service.py` and never returned: the API reports which secret fields are set.
- `connector_sync`: "this selection of that connector goes into this notebook", with auto-sync interval, cap per run and the last outcome. Its schedule is a `schedule` row of kind `connector_sync`.
- `connector_item`: one row per imported item with the version it had; unique on (sync, external id). It is the de-duplication and the change detector.

Each service is a `Connector` subclass (`open_notebook/connectors/`) with `test`, `browse`, `list_items` (each item with a cheap **version**: Drive `version`, Notion `last_edited_time`, a git blob sha, Confluence version number, Paperless `modified`, Dropbox `rev`, Graph `eTag`, file mtime and size) and `fetch` (Markdown text, or a file placed in uploads). The sync imports new items through `ingest_source(..., origin=...)`, so everything downstream (extraction, embedding, transformations, the privacy ledger) is unchanged. Connector types declare their form fields; the frontend renders them, so adding a connector needs no frontend change.

**2. Owner-supplied OAuth apps.** Google Drive, Dropbox and OneDrive use the owner's own OAuth client. The state is `<record key>.<nonce>`, single use, 10 minutes, compared in constant time; PKCE S256 is always sent; the redirect address must end in `/settings/connectors/oauth` (a frontend page that posts the code to the authenticated API). Refreshed tokens are written back encrypted.

**3. Content someone else wrote is data.** Connectors never follow links inside the content they import. Pagination links returned by a service are followed only on that service's host; download links handed back by an API go through `validate_public_url` on every hop and carry no credentials. Changing a self-hosted service's address requires the token again (as ADR-027 does for provider keys).

**4. Every source records its origin.** `source.origin` (`{kind: url|feed|folder|zotero|connector|crawl|paste, ...}`), plus `content_hash`, `remote_etag`, `remote_last_modified`, `remote_hash`, `remote_version`, `last_checked_at`, `check_status`. Watchers, connectors, crawls and paste set it; older sources with an asset URL count as `url`.

**5. Re-sync replaces the text in place** (`open_notebook/resync.py`). A check is as cheap as the origin allows (conditional GET, file hash, item version) and re-extracts only on a change. If the new text's SHA-256 differs, the same `source` record gets the new `full_text` and is re-embedded if it was embedded. The id, notebook links, notes and chat references survive. Insights are kept and not regenerated (that would cost model calls nobody asked for).

**6. Citations to changed text are flagged, not rewritten.** A `source_change` row stores the character ranges of the *old* text that changed (line-level `difflib` opcodes). Citation passages are `source:x#start-end` offsets into the old text ([ADR-022](ADR-022-verified-citations.md)); any `citation_verification` whose passages overlap a changed range gets them in `stale_passages`. Offsets of unchanged passages may shift; the passage id still names the text that was verified.

**7. Policy per notebook.** `notebook.resync_policy` (`off`/`daily`/`weekly`) is a `schedule` row of kind `resync` targeting the notebook, running `resync_notebook` (at most 300 sources per run, least recently checked first). Migration 50's events delete a notebook's syncs, items and schedules with it.

## Alternatives considered

- **Replace the source with a new one on change**: simplest, but breaks notes, chat references and citations, which is exactly what users want kept.
- **Store versions of a source**: a full history doubles storage and needs UI to choose a version; the change ranges are enough to warn about stale citations.
- **One generic "remote file" connector with per-service adapters in the frontend**: the services differ too much (blocks, repos, spaces, tags); a small class per service is clearer and testable with mocked APIs.
- **A bundled OAuth app**: would make Open Notebook a data processor for every user's Drive and require Google verification; the owner's own app keeps the data path between their server and their account.
- **Per-user connectors**: accounts are being added in parallel. Connectors are instance-wide for now and record an optional `created_by`, so ownership can be added without a migration of the data.

## Consequences

- No worker means no scheduled sync or re-sync; the panels show last results and "Sync now"/"Check for updates" still queue jobs.
- Google's "Testing" OAuth apps expire refresh tokens after 7 days; the docs say to publish the app.
- A re-synced source's insights describe the old text until a transformation is run again.
- `stale_passages` is stored on the verification record, not in its result: the citation API adds it to stored results, the chat marks those citations "may be out of date", and a new verification of the answer clears it.
- Each connector has mocked-API tests; real-account behavior (rate limits, unusual content) is only as good as those mocks.
