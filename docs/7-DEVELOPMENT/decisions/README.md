# Decision Records

The project's decision log: short, dated, immutable records of structural decisions. They answer *"why is it like this?"* months later, and prevent settled discussions from being reopened without knowing they were settled.

Two kinds, same format:

- **ADR** (Architecture Decision Record) — technical choices: `ADR-NNN-slug.md`
- **PDR** (Product Decision Record) — product direction and scope: `PDR-NNN-slug.md`

The **current rules** distilled from these records live in [VISION.md](../../../VISION.md) (product identity + posture) and [design-principles.md](../design-principles.md) (engineering practices). Records are the memory; those pages are the law.

## Rules

1. **Records are immutable.** Reversing a decision means writing a *new* record and marking the old one `Superseded by ADR-NNN` in its Status line — never editing history.
2. **Write it in the same PR.** A design that resolves an open structural question ships with its record. Half a page, written while the context is loaded — not a documentation session later.
3. **Keep it to half a page.** Four sections: Context, Decision, Alternatives considered, Consequences. If it needs more, link an issue or doc for the depth.
4. **Number sequentially** within each prefix (ADR-005 comes after ADR-004, independent of PDRs). The maintainer assigns the number at merge: in a PR, name the file `ADR-0XX-<slug>.md`, and the next free number and the index row below are added when it lands. This avoids several open PRs claiming the same number. ADR-010 is currently unassigned: it was once set aside for the unmerged PR #1332, so the index jumps from 009 to 011.

## Template

```markdown
# ADR-NNN: <Title>

- **Status**: Accepted | Superseded by ADR-NNN
- **Date**: YYYY-MM
- **Related**: #issue, other records

## Context
What was the situation and the forces at play? (2-5 sentences)

## Decision
What we decided, stated as a rule someone can follow.

## Alternatives considered
What else was on the table and why it lost. (bullets)

## Consequences
What this makes easier, what it makes harder, what to watch. (bullets)
```

## Index

| Record | Title | Status |
|---|---|---|
| [ADR-001](ADR-001-surrealdb.md) | SurrealDB as the database | Accepted |
| [ADR-002](ADR-002-external-libraries.md) | Delegate platform/media support to focused external libraries | Accepted |
| [ADR-003](ADR-003-streamlit-to-nextjs.md) | Migrate the UI from Streamlit to Next.js | Accepted |
| [ADR-004](ADR-004-background-workers.md) | Long-running work runs on background workers | Accepted |
| [ADR-005](ADR-005-release-confidence-process.md) | Releases pass a risk-based confidence process, gated on the real image | Accepted |
| [ADR-006](ADR-006-migration-granularity.md) | Migration granularity follows merge granularity, not release granularity | Accepted |
| [ADR-007](ADR-007-optin-runtimes.md) | Heavy extraction runtimes (Docling, Crawl4AI local) are opt-in, installed at startup | Accepted |
| [ADR-008](ADR-008-notebook-scoped-search.md) | Notebook scope is an optional filter on the existing search functions | Accepted |
| [ADR-009](ADR-009-pbkdf2-credential-encryption.md) | PBKDF2 credential key derivation with versioned ciphertext | Accepted |
| [ADR-011](ADR-011-design-token-system.md) | Visual identity is a token contract in globals.css, reviewed through /dev/design | Accepted |
| [ADR-012](ADR-012-provider-endpoint-overrides.md) | Provider endpoint overrides are declared in the registry | Accepted |
| [ADR-013](ADR-013-objectmodel-get-error-contract.md) | ObjectModel.get raises NotFoundError only for a missing record | Accepted |
| [ADR-014](ADR-014-same-host-cors-without-password.md) | Same-host CORS default when no password is set | Accepted |
| [ADR-015](ADR-015-graph-streamed-chat-turns.md) | Chat turns stream from inside the graph, over an async bridge to the SQLite checkpointer | Accepted (checkpointer bridge superseded by ADR-021) |
| [ADR-016](ADR-016-citation-rendering-remark-plugin.md) | Citations render through one remark plugin, not per-surface string pre-processing | Accepted |
| [ADR-017](ADR-017-login-sessions.md) | Login sessions instead of the password as bearer token | Accepted |
| [ADR-018](ADR-018-safe-by-default-install.md) | Safe-by-default install: localhost ports and no saves under the example key | Accepted |
| [ADR-019](ADR-019-non-root-container.md) | The Docker image runs as an unprivileged user, dropping root in the entrypoint | Accepted |
| [ADR-020](ADR-020-privacy-ledger-and-local-only.md) | Model calls are recorded and local-only mode is enforced at the model factory | Accepted |
| [ADR-021](ADR-021-chat-history-in-surrealdb.md) | Chat history lives in SurrealDB, behind an async checkpointer | Accepted |
| [ADR-022](ADR-022-verified-citations.md) | Citations are verified against the passages the model was given, deterministically first | Accepted |
| [ADR-023](ADR-023-scheduler-loop-in-the-worker.md) | Recurring jobs: a small scheduler loop in the worker, driven by a `schedule` table | Accepted |
| [ADR-024](ADR-024-optional-login-username.md) | An optional username next to the shared password | Accepted |
| [ADR-025](ADR-025-login-stored-in-the-database.md) | The login stored in the database as a password hash, created with a one-time setup code | Accepted |
| [ADR-026](ADR-026-passkeys-as-second-step.md) | Passkeys as the second step of the stored login, each bound to the address it was registered at | Accepted |
| [ADR-027](ADR-027-what-a-stolen-session-cannot-do.md) | A stolen session cannot redirect saved keys, restore foreign database code or last more than 30 days | Accepted |
| [ADR-028](ADR-028-user-accounts-and-access-keys.md) | User accounts with roles (the stored login becomes the first admin), and per-user access keys for agents | Accepted |
| [ADR-029](ADR-029-notebook-permissions-and-share-links.md) | Notebook owners, shares and roles checked through one helper; read-only share links | Accepted |
| [ADR-030](ADR-030-audit-log-totp-sso-and-rate-limits.md) | Audit log, authenticator-app codes, OpenID Connect single sign-on, persistent lockout and API rate limits | Accepted |
| [ADR-031](ADR-031-chat-turn-pipeline.md) | One pipeline prepares each chat turn: fused chunk retrieval, answer settings, stored turn metadata, answers that outlive the page | Accepted |
| [ADR-032](ADR-032-notebook-knowledge-graph.md) | A knowledge graph per notebook in SurrealDB graph tables, built by a background command, used as a retrieval mode | Accepted |
| [ADR-033](ADR-033-studio-outputs-beyond-text.md) | Studio outputs beyond text: producers keyed by renderer, files beside the database, an image model type and a Docker code sandbox | Accepted |
| [ADR-034](ADR-034-studio-output-versions.md) | Every Studio output keeps its versions: revise, compare and restore | Accepted |
| [ADR-035](ADR-035-connectors-and-resync-in-place.md) | Connectors as per-notebook syncs with encrypted owner-supplied credentials; re-sync updates sources in place and flags stale citations | Accepted |
| [ADR-036](ADR-036-typed-chunks-for-tables-and-figures.md) | Tables and figures as typed chunks, searchable by chunk type | Accepted |
| [ADR-037](ADR-037-deep-and-scheduled-research.md) | Deep research as a background job with a fixed loop; scheduled research on the shared scheduler | Accepted |
| [ADR-038](ADR-038-agents-tools-permissions-mcp-plugins.md) | Agents use a tool registry with per-tool permission levels and approval pauses; MCP and plugins feed the same registry | Accepted |
| [ADR-039](ADR-039-webhooks-and-outbound-integrations.md) | Signed outgoing webhooks queued as worker jobs; email over SMTP and calendar over CalDAV/ICS | Accepted |
| [ADR-040](ADR-040-voice-and-mobile-capture.md) | Voice runs through the configured speech models, recordings upload in self-contained parts, the service worker caches the app shell only | Accepted |
| [ADR-041](ADR-041-apps-widgets-and-bots.md) | Apps, widgets and bots go through a small client API; only the chat widget is public | Accepted |
| [ADR-042](ADR-042-permissions-follow-the-request.md) | The caller travels with the request into tools and searches; a route-walking test guards every route | Accepted |
| [ADR-043](ADR-043-real-time-co-editing.md) | Notes are co-edited live with Yjs (browser) and pycrdt (API) over server-sent events and batched POSTs; presence is in-memory heartbeats | Accepted |
| [ADR-044](ADR-044-gallery-copies-and-folders.md) | Featured notebooks give every account viewer; gallery entries ride on share links and the public page is off by default; copies duplicate files; folders are nested collections | Accepted |
| [ADR-045](ADR-045-jobs-and-bots-act-as-a-user.md) | Scheduled jobs, webhooks and the Telegram bot act as a user: the job's creator, an admin for older jobs, a linked account for the bot | Accepted |
| [PDR-001](PDR-001-single-user-first.md) | Single-user first; don't preclude multi-user | Accepted |
| [PDR-002](PDR-002-provider-agnostic-core.md) | Provider-agnostic core by default | Accepted |
