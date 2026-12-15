# ADR-039: Signed outgoing webhooks queued as worker jobs; email over SMTP and calendar over CalDAV/ICS

- **Status**: Accepted
- **Date**: 2026-12
- **Related**: [ADR-004](ADR-004-background-workers.md), [ADR-020](ADR-020-privacy-ledger-and-local-only.md), [ADR-027](ADR-027-what-a-stolen-session-cannot-do.md), [ADR-038](ADR-038-agents-tools-permissions-mcp-plugins.md)

## Context

People want Open Notebook to tell other tools when something happens (a source processed, a podcast ready, research finished), to send results by email, and to create calendar events. Each of these sends data out of the installation, to addresses a user typed, so each needs address checks, limits, a record in the privacy ledger, local-only enforcement, and secrets that never come back out of the API.

## Decision

**Webhooks** (`open_notebook/integrations/webhooks.py`, tables `webhook` and `webhook_delivery`, migration 54):

- **Emit is cheap and never fails the caller.** `emit_event(event, data)` creates one `webhook_delivery` row per enabled, subscribed webhook and submits a `deliver_webhook` command. Any error is logged, never raised: the event is a side effect of something that already happened. Emit points are small additive calls in the source creation route and `ingest_source` (`source.added`), `process_source` (`source.processed`), `Note.save` on create (`note.created`), artifact and podcast commands, briefings and research.
- **Payloads carry ids and titles, not content**, so a webhook is not a second channel for notebook text.
- **Signature**: `X-OpenNotebook-Signature: sha256=HMAC_SHA256(secret, "<timestamp>.<body>")` with `X-OpenNotebook-Timestamp`, `X-OpenNotebook-Event` and a stable `X-OpenNotebook-Delivery` id for de-duplication. The secret (`whsec_…`) is a service secret, shown once on create/rotate and rotated whenever the URL changes (ADR-027's "secrets do not follow a new address").
- **Delivery** runs in the worker with `max_attempts: 1` at the command level and its own backoff inside (0 s, 10 s, 60 s, 300 s), retrying only network errors, timeouts, `5xx`, `408` and `429`. Each attempt uses `safe_post` (URL re-validated, no redirects, 10 s, 64 KB read) and is appended to the delivery's `attempts`; the newest 200 deliveries per webhook are kept.
- **Addresses** must be public (`validate_public_url`) unless the operator sets `OPEN_NOTEBOOK_WEBHOOKS_ALLOW_PRIVATE=true`, because a webhook URL turns the server into a client of whatever it names.

**Email** is SMTP only (`open_notebook/integrations/email.py`): host/port/security/sender in `IntegrationSettings`, password as a service secret. Addresses are parsed and checked (no CR/LF), ≤ 20 recipients, subject and body capped, sent with `smtplib` in a thread. Gmail and Microsoft 365 work through SMTP with app passwords or a relay; their HTTP APIs need a per-installation OAuth app and are left out.

**Calendar**: `build_ics()` writes RFC 5545 events (escaped, folded, UTC) offered as a download with no setup; `caldav_create_event()` PUTs one event into a configured CalDAV collection with `If-None-Match: *` and basic auth. The CalDAV address may be private (a home Nextcloud), like model servers.

Every send, delivery and PUT goes through `enforce_destination` (local-only) and `record_event` (ledger). Changing the SMTP host or CalDAV address drops the stored password unless it is entered again.

## Alternatives considered

- **Delivering inline in the request that caused the event**: ties API latency to someone else's server and loses events on failure.
- **Retries via surreal-commands' retry config**: retries would not be visible per attempt and would re-run the whole command; the in-job loop records every attempt.
- **Full event payloads (note text, transcripts)**: convenient for automations, but a leak channel; receivers can fetch content through the authenticated API.
- **Gmail / Microsoft Graph APIs**: OAuth client registration per installation and token refresh storage for little gain over SMTP.

## Consequences

- No worker means webhook deliveries stay `pending` (the UI log shows it). The Test button sends inline and does not need the worker.
- `Note.save` does one extra query on create to look for subscribed webhooks.
- Tests: `tests/test_webhooks.py` (signature verification by a receiver, retries with a fake clock, private-address refusal, disabled hooks, local-only), `tests/test_email_calendar.py` (an in-process SMTP server, ICS output, CalDAV through `httpx.MockTransport`).
