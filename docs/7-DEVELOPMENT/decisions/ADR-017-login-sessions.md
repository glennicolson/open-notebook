# ADR-017: Login sessions instead of the password as bearer token

- **Status**: Accepted
- **Date**: 2026-12
- **Related**: [PDR-001](PDR-001-single-user-first.md), [ADR-014](ADR-014-same-host-cors-without-password.md)

## Context

Authentication was a middleware that compared `Authorization: Bearer <password>` with `OPEN_NOTEBOOK_PASSWORD` on every request. The web UI therefore kept the password itself in `localStorage` and sent it with every call. Anything that could read that storage (a browser extension, an XSS bug, someone at the keyboard) got the password, which never expires and is often reused elsewhere. There was also no limit on guesses: the middleware answered as fast as an attacker could ask.

The project stays single-user with one shared password ([PDR-001](PDR-001-single-user-first.md)); accounts and roles are out of scope.

## Decision

**The password is exchanged for a session token at `POST /api/auth/login`, and the UI stores and sends only that token.**

- The token is random (`ons_` + 256 bits) and stored server-side in the `auth_session` table (migration 30) as `HMAC-SHA256(key=password, message=token)`. Nothing that lets someone sign in is stored, sessions survive an API restart, and changing the password invalidates every session without a separate step.
- Expiry is sliding: 7 days without use by default (`OPEN_NOTEBOOK_SESSION_TTL_HOURS`). `POST /api/auth/logout` revokes the session.
- A validated session is cached in the API process for 30 seconds, because the repository layer opens a new database connection per query and auth runs on every request. Logout clears the cache in the process that served it.
- Wrong passwords are counted per client address, in memory (`api/login_rate_limit.py`): 5 failures lock that address out for 30 seconds (`429` + `Retry-After`), doubling on every further failure up to 15 minutes.
- **Compatibility:** the raw password is still accepted as the bearer token while `OPEN_NOTEBOOK_ALLOW_PASSWORD_BEARER` is true. The default is true for now so existing scripts and the MCP server keep working; it is documented as deprecated and guesses through it share the same lockout.
- With no password set, nothing changes: authentication is off.

## Alternatives considered

- **HttpOnly session cookie**: keeps the token away from page scripts, but the default UI calls the API cross-origin (port 8502 → 5055), which would need credentialed CORS and CSRF protection on every install. Too large a change for the first step; the token store and endpoints here would be reused by it.
- **Signed stateless tokens (JWT)**: no table, but no revocation on logout without one, and the signing key would be yet another secret or derived from the password.
- **In-memory sessions**: simplest, but every API restart (each upgrade, each `docker compose up -d`) would sign everyone out.
- **Storing a plain SHA-256 of the token**: enough to hide the token, but sessions would outlive a password change.
- **Drop the password bearer immediately**: breaks every existing API script and MCP setup on upgrade.

## Consequences

- The password leaves the browser. A browser that logged in before this change drops the stored password on first load (persisted-state version bump) and asks for one more login.
- `auth_session` adds one small write per active session every 30 seconds at most.
- With several API processes, a logout reaches the others within 30 seconds, and the lockout counters are per process.
- Behind the bundled Next.js proxy all browsers share one address, so a lockout applies to all new logins. `OPEN_NOTEBOOK_TRUST_FORWARDED_FOR` exists for operators whose reverse proxy sets the header; it is off by default because the header is client-controlled otherwise.
- The token is still readable by scripts on the page. Moving it to an HttpOnly cookie is the follow-up.
- `OPEN_NOTEBOOK_ALLOW_PASSWORD_BEARER` should default to false in a later release.
