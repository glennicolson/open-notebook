# ADR-018: Safe-by-default install: localhost ports and no saves under the example key

- **Status**: Accepted
- **Date**: 2026-12
- **Related**: [PDR-001](PDR-001-single-user-first.md), [ADR-009](ADR-009-pbkdf2-credential-encryption.md), [ADR-014](ADR-014-same-host-cors-without-password.md), [ADR-017](ADR-017-login-sessions.md)

## Context

A user who followed the quick start without reading the warnings ended up with two problems at once:

- The shipped `docker-compose.yml` published the UI (8502) and API (5055) on every network interface, and authentication is off until a password is set. On a shared network, or on a VPS, the app and the provider keys stored in it were open to anyone who could reach the machine.
- The same file falls back to `OPEN_NOTEBOOK_ENCRYPTION_KEY=change-me-to-a-secret-string` when no key is set. That string is in the public repository, so provider keys "encrypted" under it are readable by anyone who obtains the database. The only protection was a startup log line and a dismissible banner.

[ADR-014](ADR-014-same-host-cors-without-password.md) considered binding the ports to `127.0.0.1` and left it out, because that decision was about web pages in the user's own browser. The network exposure remained.

## Decision

**The default install is reachable from the local machine only, and nothing new is stored under the public example key.**

- `docker-compose.yml` and the compose files under `examples/` publish ports 8502 and 5055 as `"${OPEN_NOTEBOOK_BIND_ADDRESS:-127.0.0.1}:<port>:<port>"`. Exposing the app is one deliberate line in `.env` (`OPEN_NOTEBOOK_BIND_ADDRESS=0.0.0.0` or one interface address), documented next to the instruction to set a password first.
- `Credential.save()` calls `require_private_encryption_key()` (`open_notebook/utils/encryption.py`), which raises `ConfigurationError` (HTTP 422) while the configured key equals the placeholder. The credential routers and the two migrations that create credentials check before doing any work. The message says how to generate and set a key; the UI maps it to a translated string (`credentialSafety.placeholderKeyRefused`) and the existing banner states that saving is disabled.
- **Reading is unchanged.** `decrypt_value`, credential listing, model provisioning and the encryption-scheme migration keep working under the placeholder, so an install that already stored keys under it keeps running after an upgrade. Its operator sees the refusal only when adding or editing a credential.
- The compose file keeps the placeholder fallback instead of failing to start: an existing install with no `.env` must still be able to read what it stored.

## Alternatives considered

- **Refuse to start with the placeholder key**: clearer, but bricks every existing install that never set a key, before its owner can read the credentials they need to re-create.
- **Generate a key automatically on first start and persist it in the data volume**: no step for the user, but the key would sit next to the database it protects, so a copy of the data folder carries both. `scripts/install.sh` generates a key into `.env` instead, which is the same convenience without that coupling.
- **Keep all-interface ports and require a password to start**: protects the network case but forces a password on the single-user laptop install that [PDR-001](PDR-001-single-user-first.md) is built around.
- **Guard only in the API routers**: misses other writers (env migration, the local preset bootstrap, future code). The model-level check covers every path.

## Consequences

- **Breaking for LAN and server installs that replace their compose file**: the app stops answering from other machines until `OPEN_NOTEBOOK_BIND_ADDRESS` is set. Existing compose files are not changed by an image upgrade. The install guide carries an upgrade note.
- **Breaking for installs still on the placeholder key**: adding or editing a credential answers 422 until a key is set; after setting one, credentials stored under the placeholder show **Decryption Error** and must be re-created. There is still no key-rotation command.
- Saving a credential with no secret (an Ollama base URL) is refused under the placeholder too. One rule is easier to explain than "only when an API key is present", and such a credential usually gains a key later.
- `docker run` and hand-written compose files are outside this default; the single-container guide's example binds to `127.0.0.1` explicitly.
