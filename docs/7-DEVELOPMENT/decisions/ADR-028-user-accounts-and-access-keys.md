# ADR-028: User accounts with roles, and access keys

- **Status**: Accepted
- **Date**: 2026-12
- **Related**: [PDR-001](PDR-001-single-user-first.md), [ADR-017](ADR-017-login-sessions.md), [ADR-024](ADR-024-optional-login-username.md), [ADR-025](ADR-025-login-stored-in-the-database.md), [ADR-026](ADR-026-passkeys-as-second-step.md), [ADR-027](ADR-027-what-a-stolen-session-cannot-do.md), [ADR-029](ADR-029-notebook-permissions-and-share-links.md), [ADR-030](ADR-030-audit-log-totp-sso-and-rate-limits.md)

## Context

Open Notebook had one shared login. PDR-001 put single-user first but asked not to preclude multi-user. Two needs now made one login too little: several people sharing an instance without seeing each other's notebooks, and agents (the `open-notebook-mcp` server) that stopped working when the login moved into the database, because that login has no password the API could compare a bearer value with (ADR-025).

## Decision

- **Accounts.** A `user` table (migration 43): username (unique, compared case-insensitively), display name, e-mail, scrypt password hash (the same hashing as ADR-025), role `admin` / `editor` / `viewer`, a disabled flag, created and last-login times. There must always be one enabled admin.
- **The existing login becomes the first admin.** Migration 43 creates `user:admin` from `auth_login:main` with the same hash and moves its passkeys and recovery codes to it, so signing in is unchanged. The down migration turns the first admin back into `auth_login:main`. `OPEN_NOTEBOOK_PASSWORD` keeps working and is one admin with no account row; it still takes precedence.
- **Everything about sign-in is per user**: sessions carry the user, "sign out everywhere" ends that user's sessions, an admin can sign a user out, and passkeys, recovery codes and the lockout work as before for each account (ADR-017/024/025/026/027). Changing a password, disabling an account or resetting it ends that account's sessions.
- **New users get a one-time setup code**, not a password from the admin: valid for 7 days, stored as a hash, used at `/setup-account` to choose a password. A password reset is a new setup code; the old password stops working at once.
- **A request carries a `Principal`** (api/principal.py), set by the auth middleware: open (no login, an admin), the environment login (an admin), a user session, or an access key. Routers check it, never the raw token.
- **Access keys** for agents and scripts: `onk_` followed by 256 random bits, shown once, stored under its SHA-256 (the row id) with the last four characters as a hint. Each has a name, scopes (`read`, `write`, `admin`), an optional list of notebooks, an optional expiry and a last-used time (written at most once a minute). A key is accepted as `Authorization: Bearer onk_...` wherever a session token is. It can never do more than its account: scopes beyond the role are refused when it is made, and each use intersects them with the account's current role, so demoting or disabling the account limits or stops its keys. A key without `write` is a viewer everywhere; it may still send the read-only POSTs (search, ask, the chat context preview).
- **What a key can never reach**, whatever its scopes: `/api/auth` (login, passkeys, the app, sessions, single sign-on), `/api/users`, `/api/access-keys`, `/api/credentials`, `/api/backup` and `/api/restore`, sharing and share links. Making a key asks for the current password again, so a stolen session cannot mint a key that outlives it.
- **The MCP server works with a key**: `open-notebook-mcp` sends its configured password as a bearer token, so putting an access key in `OPEN_NOTEBOOK_PASSWORD` makes it work with any login, stored or configured.

## Consequences

- PDR-001's "don't preclude multi-user" is now multi-user; one person running the app alone sees no difference except the Account and Users pages.
- The session secret of database accounts is a constant: what ends a session is deleting its row, which every password change, disable and sign-out does.
- Restoring a backup keeps the accounts of the installation (users, passkeys, recovery codes, sessions, access keys, single sign-on settings, share links and the audit log); data owned by users who do not exist here goes to the first admin.
- `scripts/login.py` manages accounts from the terminal: `set` creates an admin or resets one's password, `passkeys-off --username` removes one account's second step, `remove` deletes every account.
