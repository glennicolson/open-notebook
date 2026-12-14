# ADR-024: An optional username next to the shared password

- **Status**: Accepted
- **Date**: 2026-12
- **Related**: [ADR-017](ADR-017-login-sessions.md), [PDR-001](PDR-001-single-user-first.md)

## Context

The login asks for one shared password ([ADR-017](ADR-017-login-sessions.md)). Operators who put an instance on a network asked for the familiar username-and-password form: it gives an attacker a second value to guess, and password managers file and fill it properly. Accounts per person are a different, much larger feature that the project has planned separately ([PDR-001](PDR-001-single-user-first.md)).

## Decision

**`OPEN_NOTEBOOK_USERNAME` is an optional second half of the same shared login.** Unset, nothing changes.

- `POST /api/auth/login` takes `{"username", "password"}`. Both are compared in constant time and always both, and a wrong half answers `401` "Invalid username or password" either way. Failures count toward the existing lockout.
- The username is compared after Unicode NFKC normalisation, trimming and case folding. It is typed on phones and filled by password managers; case-sensitivity there only produces support requests.
- `GET /api/auth/status`, which is public, gains `username_required`. It never returns the username.
- Sessions are hashed with the password alone when there is no username, so sessions issued before this change stay valid, and with `normalised username + NUL + password` when there is one. Adding, changing or removing the username therefore signs everyone out, like a password change.
- **The deprecated password-as-bearer path is closed whenever a username is set**, even with `OPEN_NOTEBOOK_ALLOW_PASSWORD_BEARER=true`. It would let any client skip the username, which would make the setting decorative.
- A username without a password does nothing; the API logs a warning at startup.

## Alternatives considered

- **Real accounts (a user table, per-user data)**: what "username" usually implies, but every table and query would need an owner. Out of scope here; this ADR deliberately adds no user record, so it does not get in the way of that design.
- **HTTP Basic for scripts when a username is set**: would keep one-step authentication for `curl`, but adds a second credential-bearing scheme to maintain while the password bearer is already deprecated. Scripts sign in and use the token.
- **Keep the password bearer and document the gap**: simplest, and wrong: the username would protect only the web form.
- **Case-sensitive username**: marginally more entropy, for a value that is not the secret.

## Consequences

- An instance with a username cannot be used by clients that only know how to send the password as a bearer token, including the current MCP server. The docs say so; those operators leave the username unset.
- The login page shows a second field only when the server asks for it, so password-only instances look as before.
- The username is configuration, not a secret store entry: it appears in `.env` or a Docker secret next to the password.
