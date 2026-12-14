# ADR-025: The login stored in the database as a password hash

- **Status**: Accepted
- **Date**: 2026-12
- **Related**: [ADR-017](ADR-017-login-sessions.md), [ADR-024](ADR-024-optional-login-username.md), [ADR-018](ADR-018-safe-by-default-install.md), [PDR-001](PDR-001-single-user-first.md)

## Context

The login was configuration: `OPEN_NOTEBOOK_PASSWORD`, optionally with `OPEN_NOTEBOOK_USERNAME` ([ADR-024](ADR-024-optional-login-username.md)). The password therefore sat in plain text in `.env` or a compose file, was visible to anything that could read the process environment, could only be changed by editing a file and restarting, and tempted people to reuse a password they could remember. [ADR-017](ADR-017-login-sessions.md) had already taken the password out of the browser; it was still at rest on the server.

## Decision

**The login normally lives in the database, as a username and a salted hash of the password.** One record, `auth_login:main` (migration 41). Still one shared login: this adds no user table and no ownership ([PDR-001](PDR-001-single-user-first.md)).

- **Hash**: scrypt from the Python standard library (N=2^16, r=8, p=1, 16-byte salt), stored as `scrypt$N$r$p$salt$hash` so the cost can be raised later. No new dependency. Verification runs in a thread; bounds on the stored parameters keep a tampered record from turning a login attempt into a memory bomb.
- **Which login is in force is decided per request** by `get_login_config()` (`api/auth_login.py`): a configured password if there is one, otherwise the stored login, otherwise none (authentication off, as before). The database answer is cached for 15 seconds. **If the database cannot answer, the request is refused with 503.** Not knowing is never treated as "no login".
- **The configured password wins over the stored login.** An operator who sets it explicitly gets what they set, it stays a way back in, and deployments that inject secrets keep working. The API log says when a stored login is being ignored.
- **Creating the login needs a one-time setup code**, which the API writes to `login-setup-code` in the data folder (mode 600) when it starts without a login. Until a login exists the instance is open, so whoever creates the login takes the instance. The code proves access to the server's files. `POST /api/auth/setup` is refused once a login exists, wrong codes count toward the login lockout, and the file is deleted when a login is created.
- **Changing it** (`PUT /api/auth/account`) asks for the current password again, so a browser left signed in cannot be used to take the login. `scripts/login.py set` creates or resets it without the old password: whoever can run it can already write the database.
- **Sessions** are keyed with the stored hash and the username ([ADR-017](ADR-017-login-sessions.md) keyed them with the password). Every password change has a new salt, so every change signs everyone out; the rows are deleted as well. The key does not let anyone sign in: a session is found by the hash of a 256-bit token only the browser holds.
- **The password is never a bearer token** with a stored login. The server has nothing to compare it with, and the path was already deprecated.
- **Restore keeps the installation's login.** A backup contains the `auth_login` record (the hash). `restore_backup` puts the current login back after the import, so an old backup cannot revert a password or switch the login off; an installation without a login takes the backup's. While a restore started through the API replaces the database, `hold_login()` keeps the previous answer in force.

## Alternatives considered

- **"Setup only from this machine" (loopback check)**: what was first intended, and friendlier than a code. It cannot be told from the request. Behind the bundled Next.js proxy, or any reverse proxy on the same host, every visitor's connection comes from `127.0.0.1`, and the forwarding headers that would say otherwise are written by the client or by whichever proxy happens to be in front. A check that can fail open in the default Docker layout is worse than none.
- **First visitor creates the login, no proof**: common in self-hosted software. Rejected because [ADR-018](ADR-018-safe-by-default-install.md) already assumes some installs are reachable before they are configured.
- **Require a login on every install** (no open mode): a larger product change with an upgrade path to design; not needed to remove the plain-text password. The Settings card warns while there is no login.
- **Argon2id or bcrypt**: Argon2id is the usual first choice, but needs a compiled dependency. scrypt at these parameters is an accepted alternative and ships with Python. The format prefix leaves the door open.
- **Stored login wins over the configured password**: then removing a forgotten stored login would be the only way back in, and a configured password would silently do nothing.
- **Leave `auth_login` out of backups**: a backup would no longer hold the hash, but a restore onto a new machine would come back unprotected. The hash is salted and slow; the record stays in.

## Consequences

- The password no longer has to exist at rest anywhere. A copy of the database, of a backup or of `.env` does not contain it. An offline guessing attack on a stolen hash remains possible, as with any password hash: the minimum length is 10 and the docs recommend a passphrase.
- Every authenticated request now depends on a cached database read, and a database outage answers 503 on all routes that need auth, including ones that previously served without touching the database.
- A change made by another process (the terminal command, a second API worker) takes up to 15 seconds to reach a running API. `hold_login()` covers only the process doing a restore; the documentation recommends stopping the API for a restore run from the command line.
- Clients that only know how to send the password as a bearer token, including the current MCP server, need the configured password. That path stays supported.
- The default CORS policy ([ADR-014](ADR-014-same-host-cors-without-password.md)) still looks only at the configured password, so an instance with a stored login and no `CORS_ORIGINS` keeps the stricter localhost-and-same-host default.
