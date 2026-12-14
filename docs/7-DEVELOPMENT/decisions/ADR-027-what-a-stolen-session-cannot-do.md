# ADR-027: What a stolen session cannot do

- **Status**: Accepted
- **Date**: 2026-12
- **Related**: [ADR-017](ADR-017-login-sessions.md), [ADR-025](ADR-025-login-stored-in-the-database.md), [ADR-026](ADR-026-passkeys-as-second-step.md)

## Context

A security review in December 2026 asked what someone holding only a session token (copied from a browser profile, or from a device left signed in) could do beyond using the app. Changing the login and the passkeys already needed the current password ([ADR-025](ADR-025-login-stored-in-the-database.md), [ADR-026](ADR-026-passkeys-as-second-step.md)). Three gaps remained:

1. **Saved provider keys could be sent elsewhere.** `PUT /api/credentials/{id}` with only a new `base_url` kept the stored key, so the next model call or connection test delivered it to whatever server the address named. Confirmed on a test install.
2. **Restore ran the uploader's database code.** A backup is a SurrealQL script imported as the database root user. Besides records it carries definitions (events, functions, field expressions, users), and the manifest checksums are written by whoever made the archive. A planted `DEFINE EVENT ... ON auth_login` would run when restore puts the login back, getting around the password rule above.
3. **Sessions never had to end.** Each use slid the expiry forward by 7 days, with no upper limit.

## Decision

- **A new address needs the key again.** Updating a credential that has a saved key to a new, non-empty `base_url` or endpoint is refused (`400`) unless `api_key` is sent in the same request. Clearing the address (back to the provider default) and credentials without a key are unaffected. The form says so and keeps Save disabled until the key is typed.
- **Restore asks for the current password** while a login is set (`current_password`; wrong answers count toward the login lockout and answer `400`, not `401`, because the session is fine and the page signs out on a `401`).
- **A restored database must define exactly what this version defines.** After the import and the migrations, its code-bearing definitions are compared with those of a throwaway database (`restore_check_<random>` in the same namespace, removed afterwards) on which this version's migrations were run: database functions, params, analyzers, access methods and users; each table's definition, events and fields. Any addition or change is refused and the previous database is put back (the existing rollback path). Tables the app writes without defining (the job queue, the migration log) are allowed only while schemaless: no fields, no events, no view. Comparing the definitions SurrealDB reports, rather than scanning the script's text, cannot be fooled by formatting or string tricks, and a backup made by Open Notebook passes by construction: it reaches the same definitions through the same migrations.
- **Sessions have an absolute limit**: 30 days after sign-in (`OPEN_NOTEBOOK_SESSION_MAX_DAYS`), never shorter than the sliding lifetime. `POST /api/auth/sessions/revoke-all` and Settings → **Sign out everywhere** end every session.

## Consequences

- Restoring costs one more short step (migrations on an empty database, about a second).
- A backup edited by hand to add database code no longer restores. That is the point; there was no supported use for it.
- A stolen session can still read and change notebooks and use the stored credentials through the app for at most 30 days. Tying sessions to a device, or a session list in the UI, would narrow that further.

## Alternatives considered

- **Refusing `DEFINE EVENT`/`FUNCTION` statements in uploaded scripts**: the app's own migrations define events and functions, and field `VALUE` expressions carry code too; a text filter would either break real backups or miss things.
- **Importing as a database-scoped user**: limits what the script can reach outside the database, but code inside it would still run against the login.
- **Signing backups with a key of the installation**: stops foreign archives, but also moving to another machine, the main use of a backup.
