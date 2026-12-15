# ADR-030: Audit log, authenticator apps, single sign-on and rate limits

- **Status**: Accepted
- **Date**: 2026-12
- **Related**: [ADR-026](ADR-026-passkeys-as-second-step.md), [ADR-027](ADR-027-what-a-stolen-session-cannot-do.md), [ADR-028](ADR-028-user-accounts-and-access-keys.md), [ADR-029](ADR-029-notebook-permissions-and-share-links.md)

## Context

Accounts (ADR-028) bring the questions a shared instance asks: who did what, a second step for people without a passkey device, signing in with an organisation's identity provider, and limits that a restart does not reset.

## Decision

- **Audit log**: an append-only `audit_event` table (migration 45) of sign-ins and failures, sign-outs, password and second-step changes, user and role changes, sharing, share links, access keys (made, first use each day, revoked), credential changes, backups and restores, the privacy switch, settings and single sign-on changes. Each row says when, what, the outcome, who (account, name, and whether through a session or which key), the target and the client address, and never a password, token, key or code. Writing never raises: an outage of the log does not lock anyone out. The API only adds rows; the one deletion is the retention purge (default 365 days, 7 to 3650, set by admins). Admins read it in Settings with filters and export CSV (cells a spreadsheet would run as formulas are defused).
- **Authenticator app (TOTP, RFC 6238)** per account, as a second step next to passkeys: 30-second steps, six digits, SHA-1 (what every app supports), one step of drift either way, and each code works once (the last used step is stored). The secret is encrypted with `OPEN_NOTEBOOK_ENCRYPTION_KEY` like provider keys, so it needs a private key. Setting it up asks for the password, shows a QR code and the secret, and switches on only after a correct code. It shares the account's recovery codes; the first second step creates them and signs the account out everywhere else, as for passkeys.
- **Single sign-on (OpenID Connect)**, off unless an admin sets it up: issuer, client id, client secret (encrypted), allowed domains or addresses, and whether unknown people get an account (viewer by default, or editor). The authorization-code flow with PKCE (S256), `state` and `nonce`, all three kept in a one-use `auth_challenge` row that lives ten minutes; the ID token is verified against the provider's published keys (signature, issuer, audience, expiry, nonce). A sign-in maps to the account linked to the provider's subject, else to the one account with the same verified e-mail (which is then linked), else creates one when allowed. Single sign-on replaces the password only: an account with a passkey or app still answers that step.
- **Rate limits**: the failed-login lockout is written through to `auth_lockout` (keyed by a hash of the client address, wall-clock times), so a restart does not reset it. Every authenticated caller (session or access key) also has a token-bucket limit, 600 requests a minute with bursts of 120 by default (`OPEN_NOTEBOOK_API_RATE_LIMIT`, `OPEN_NOTEBOOK_API_RATE_BURST`, 0 switches it off), answered with 429 and `Retry-After`. Without a login nothing is limited.
- **A script policy**: the frontend sends `Content-Security-Policy` with `script-src 'self' 'nonce-<per request>' 'strict-dynamic'` from its proxy, so injected inline script does not run.

## Consequences

- The API limit is per process and in memory; several API processes each count separately.
- An identity provider that does not mark e-mail addresses verified can only sign in accounts already linked to it.
- The audit log grows with use; the retention purge runs at most once an hour.
