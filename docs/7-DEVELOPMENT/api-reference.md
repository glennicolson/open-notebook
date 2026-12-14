# API Reference

Everything the UI does goes through the REST API, so anything you can do in the app you can also script.

**The live OpenAPI schema is the reference.** The running API serves it, generated from the code, so it is always current:

- Swagger UI: `http://localhost:5055/docs` (try requests in the browser)
- ReDoc: `http://localhost:5055/redoc`
- Raw schema: `http://localhost:5055/openapi.json` (for client generators)

This page covers what the schema doesn't tell you: the prefix, auth, async jobs, streaming and errors. It deliberately doesn't list every endpoint.

## Base URL and prefix

All application endpoints are under **`/api`** (every router is mounted with `prefix="/api"` in `api/main.py`). The API listens on port 5055.

- Direct: `http://localhost:5055/api/notebooks`
- Through the frontend: the Next.js server proxies `/api/*` to the API, so `http://localhost:3000/api/notebooks` (or port 8502 in the Docker image) works too.

Outside `/api`: `GET /health` returns `{"status": "healthy"}`, and `GET /` returns a short status message. `/health` is a liveness probe: no authentication, no database access.

`GET /api/health/detailed` (authenticated like the rest of the API) reports what `/health` doesn't:

```json
{
  "status": "ok",
  "database": {"status": "online"},
  "worker": {"alive": true, "last_seen": "2026-12-13T14:55:16Z", "heartbeat_age_seconds": 9, "stale_after_seconds": 60, "hostname": "host", "pid": 64041},
  "jobs": {"queued": 0, "running": 0, "oldest_queued_age_seconds": null},
  "worker_stalled": false
}
```

`status` is `down` when the database is unreachable, `degraded` when no worker heartbeat is newer than `stale_after_seconds`, otherwise `ok`. `worker_stalled` is true when jobs have waited at least 30 seconds and no worker is alive; the UI shows its warning banner on it. It always answers `200`; read the body.

## Authentication

If a login is set (a [stored login](../5-CONFIGURATION/security.md#the-stored-login), or `OPEN_NOTEBOOK_PASSWORD` / `OPEN_NOTEBOOK_PASSWORD_FILE`), every request needs:

```
Authorization: Bearer <session token>
```

Get a session token by logging in, and revoke it when done:

| Method | Path | Body | Response |
|---|---|---|---|
| `POST` | `/api/auth/login` | `{"password": "..."}` | `{"token", "token_type": "bearer", "expires_at", "expires_in"}` |
| `POST` | `/api/auth/logout` | none (send the token in the header) | `{"revoked": true}` |
| `POST` | `/api/auth/sessions/revoke-all` | none (send the token in the header) | `{"revoked": 3}`: ends every session, this one included |
| `GET` | `/api/auth/status` | | `{"auth_enabled", "username_required", "setup_available", "message"}` |
| `POST` | `/api/auth/setup` | `{"username", "password", "setup_code"}` | Creates the stored login (once; `409` when a login exists, `401` for a wrong code) and answers like `/login` |
| `GET` | `/api/auth/account` | | `{"source": "none" \| "environment" \| "database", "username", "can_change", "setup_available", "setup_code_path", "password_min_length"}` |
| `PUT` | `/api/auth/account` | `{"current_password", "new_username"?, "new_password"?}` | Changes the stored login, signs every session out and answers like `/login` |
| `POST` | `/api/auth/login/passkey` | `{"second_step_token", "credential"}` | Second step: the passkey's answer (WebAuthn assertion as JSON). Answers like `/login`; the token works once |
| `POST` | `/api/auth/login/recovery` | `{"second_step_token", "code"}` | Second step: a one-time recovery code. Answers like `/login` |
| `GET` | `/api/auth/passkeys` | | `{"available", "passkeys": [{"id", "name", "origin", "created", "last_used"}], "recovery_codes_left", "max_passkeys"}` |
| `POST` | `/api/auth/passkeys/options` | `{"current_password"}` | `{"registration_token", "options"}` for `navigator.credentials.create()`; the page's `Origin` becomes the passkey's address |
| `POST` | `/api/auth/passkeys` | `{"registration_token", "credential", "name"?}` | `{"passkey", "recovery_codes", "session"}`; codes and a new session only with the first passkey |
| `POST` | `/api/auth/passkeys/{id}/remove` | `{"current_password"}` | Removes it, signs every session out and answers like `/login` |
| `POST` | `/api/auth/recovery-codes` | `{"current_password"}` | `{"recovery_codes"}`: ten new codes, the old ones stop working |

When the stored login has passkeys ([ADR-026](decisions/ADR-026-passkeys-as-second-step.md)), `POST /api/auth/login` answers `200` with `"token": null` and `"second_step": {"token", "expires_in", "passkey_options", "passkey_origins"}`. `passkey_options` is `null` when no passkey belongs to the request's `Origin`. The passkey endpoints answer `409` for a login set in the configuration.

```bash
TOKEN=$(curl -s -X POST http://localhost:5055/api/auth/login \
  -H "Content-Type: application/json" \
  -d "{\"password\": \"$OPEN_NOTEBOOK_PASSWORD\"}" | python3 -c 'import json,sys; print(json.load(sys.stdin)["token"])')
curl http://localhost:5055/api/notebooks -H "Authorization: Bearer $TOKEN"
```

- Session tokens are random, stored server-side as a hash (`auth_session` table) and expire after `OPEN_NOTEBOOK_SESSION_TTL_HOURS` (default 168) without use. Changing the password invalidates all of them.
- **Deprecated:** the password itself is still accepted as the bearer token while `OPEN_NOTEBOOK_ALLOW_PASSWORD_BEARER` is `true` (the default for now), so the `-H "Authorization: Bearer $OPEN_NOTEBOOK_PASSWORD"` examples below keep working. New clients should log in instead.
- Wrong passwords (through either path) are counted per client address: after `OPEN_NOTEBOOK_LOGIN_MAX_ATTEMPTS` (default 5) the API answers `429` with a `Retry-After` header, and the wait doubles with every further failure.
- When `OPEN_NOTEBOOK_USERNAME` is set (`username_required` is `true`), the login body is `{"username": "...", "password": "..."}`, a wrong half answers `401` "Invalid username or password", and the password alone is never accepted as the bearer token.
- With a stored login the password is never accepted as the bearer token, whatever `OPEN_NOTEBOOK_ALLOW_PASSWORD_BEARER` says: only a hash of it exists on the server. Sign in and send the session token.
- If the API cannot reach the database to see whether a login exists, it answers `503` (`Login configuration unavailable`).
- If no login is set, auth is disabled and all requests pass; `POST /api/auth/login` then returns `400`.
- These paths never need auth: `/`, `/health`, `/docs`, `/redoc`, `/openapi.json`, `/api/auth/status`, `/api/auth/login`, `/api/config`. `OPTIONS` (CORS preflight) requests also pass.
- A missing, malformed or wrong header returns `401`. `503` means the session could not be checked because the database is unreachable.
- Non-ASCII passwords are supported; send them UTF-8 encoded.

This is a single shared password (`api/auth.py`, `api/auth_sessions.py`, `api/login_rate_limit.py`), not user accounts. See [security.md](security.md).

## Resource map

Use `/docs` for request and response shapes. This map shows where things are:

| Area | Paths |
|---|---|
| Notebooks | `/api/notebooks`, `/api/notebooks/{id}/sources/{source_id}` (link/unlink), `/api/recently-viewed` |
| Sources | `/api/sources` (multipart create with optional file upload), `/api/sources/json`, `/api/sources/{id}/status`, `/api/sources/{id}/retry`, `/api/sources/{id}/insights`, `/api/sources/{id}/download` |
| Notes, insights | `/api/notes`, `/api/insights/{id}`, `/api/insights/{id}/save-as-note` |
| Chat | `/api/chat/sessions`, `/api/chat/execute`, `/api/chat/execute/stream`, `/api/chat/context`; source chat under `/api/sources/{id}/chat/sessions` |
| Search and Ask | `/api/search`, `/api/search/ask` (streaming), `/api/search/ask/simple` |
| Transformations | `/api/transformations`, `/api/transformations/execute`, `/api/transformations/default-prompt` |
| Models and providers | `/api/models`, `/api/models/defaults`, `/api/models/sync`, `/api/models/auto-assign`, `/api/providers` |
| Credentials | `/api/credentials`, `/api/credentials/{id}/test`, `/api/credentials/{id}/discover`, `/api/credentials/{id}/register-models`, `/api/credentials/migrate-*`. `PUT /api/credentials/{id}` refuses (`400`) a new `base_url` or endpoint for a credential with a saved key unless `api_key` is sent too |
| Backup and restore | `/api/backup`, `/api/backup/{name}/download`, `/api/restore` (multipart; `current_password` is required while a login is set, see [Backup and restore](../5-CONFIGURATION/backup-restore.md#restore)) |
| Podcasts | `/api/podcasts/generate`, `/api/podcasts/episodes`, `/api/episode-profiles`, `/api/speaker-profiles` |
| Background jobs | `/api/commands/jobs`, `/api/commands/jobs/{job_id}` |
| Embeddings | `/api/embed`, `/api/embeddings/rebuild` |
| Settings and config | `/api/settings`, `/api/config`, `/api/capabilities`, `/api/languages`, `/api/auth/status` |

## Async operations

Source processing, embedding and podcast generation run on the background worker (see [architecture.md](architecture.md#background-jobs)). The endpoint that starts them returns right away with a record and/or a job id:

- Creating a source with `async_processing=true` (the UI does this) saves it, submits a `process_source` job and returns at once; poll `GET /api/sources/{id}/status` until it is `completed` or `failed`. Without it (the default), the request waits until processing finishes.
- `POST /api/podcasts/generate` returns a job id; poll `GET /api/podcasts/jobs/{job_id}` or list `GET /api/podcasts/episodes`.
- Any job: `GET /api/commands/jobs/{job_id}`.

If the worker isn't running, jobs stay queued.

## Notebook chat

A notebook chat turn takes two calls. The `context` that `/api/chat/execute` expects is the **output** of `/api/chat/context`, not the `context_config` sent to it. The web UI makes the same two calls (`frontend/src/lib/hooks/use-notebook-chat.ts`).

1. `POST /api/chat/context` with a `context_config` that maps each source and note id to `"insights"`, `"full content"` or `"not in"` (notes accept `"full content"` or `"not in"`; a note set to `"insights"` is left out). It returns `{"context": {"sources": [...], "notes": [...]}, "token_count": ..., "char_count": ...}`, where each item carries its id, title and the content selected for it.
2. `POST /api/chat/execute` with that returned `context` object as `context`.

```bash
CONTEXT=$(curl -s http://localhost:5055/api/chat/context \
  -H "Authorization: Bearer $OPEN_NOTEBOOK_PASSWORD" \
  -H "Content-Type: application/json" \
  -d '{"notebook_id": "notebook:...", "context_config": {"sources": {"source:...": "full content"}, "notes": {}}}' \
  | jq '.context')

curl http://localhost:5055/api/chat/execute \
  -H "Authorization: Bearer $OPEN_NOTEBOOK_PASSWORD" \
  -H "Content-Type: application/json" \
  -d "$(jq -n --argjson context "$CONTEXT" '{session_id: "chat_session:...", message: "Summarize this source", context: $context}')"
```

Sending the `context_config` itself to `/api/chat/execute` is accepted, but the model then sees only ids and status strings such as `"full content"`, not the source text. Create the session first with `POST /api/chat/sessions`.

To stream the answer instead of waiting for it, post the same body to `POST /api/chat/execute/stream` and read the events described under [Streaming](#streaming). It runs the same graph and checkpoints the same way: a completed turn leaves the same history as a buffered one. A turn that ends early differs: a stopped or timed-out turn keeps its partial answer, and keeps the question even if nothing had been produced yet; a failed turn keeps whatever streamed before the error and otherwise rolls the question back, like a failed buffered turn.

## Streaming

`POST /api/search/ask`, `POST /api/chat/execute/stream` and the source-chat message endpoint return Server-Sent Events (`text/event-stream`). Each event is a `data: {json}` line with a `type` field. For Ask, the types are `strategy`, `answer`, `final_answer`, `complete` and `error`. For a streamed notebook-chat turn they are `user_message`, `token`, `complete` and `error`:

- `user_message` echoes the question once it has been checkpointed. A client can treat it as the acknowledgement: a turn stopped before this event was never stored, and the question belongs back in the composer.
- `token` carries a piece of the answer. `thinking` markup is filtered out of these events.
- `complete` carries the cleaned, final answer, after it has been checkpointed.
- `error` ends the turn with a message. A partial answer streamed before it is kept when the settlement is written; if that write fails the error says so. Endpoint-authored errors also carry a `code` (`timeout`, `timeout_partial_kept`, `timeout_partial_lost`, `empty_reply`), and the extra sentence a `suffix_code` (`partial_lost`), for clients that translate their own text.

Cancelling the request (closing the connection) stops generation on the server and keeps the partial answer; a turn stopped before the first token keeps the question instead, unanswered. A turn is also capped at 15 minutes.

```bash
curl -N http://localhost:5055/api/search/ask \
  -H "Authorization: Bearer $OPEN_NOTEBOOK_PASSWORD" \
  -H "Content-Type: application/json" \
  -d '{"question": "What are the main findings?", "strategy_model": "model:...", "answer_model": "model:...", "final_answer_model": "model:..."}'
```

Check `/docs` for the exact request fields.

## Errors

Errors return JSON with a `detail` message. Domain errors map to status codes in `api/main.py`:

| Status | Meaning (exception) |
|---|---|
| 400 | Invalid input (`InvalidInputError`) |
| 401 | Missing or wrong password, or a provider rejected the API key (`AuthenticationError`) |
| 404 | Record not found (`NotFoundError`) |
| 413 | Request body over `OPEN_NOTEBOOK_MAX_UPLOAD_SIZE_MB` (default 100) |
| 415 | Unsupported file type (`UnsupportedTypeException`) |
| 422 | Request validation failed, or a model or provider isn't configured (`ConfigurationError`) |
| 429 | Provider rate limit (`RateLimitError`) |
| 502 | Provider unreachable or failed (`NetworkError`, `ExternalServiceError`) |
| 500 | Anything else, including database failures (`DatabaseOperationError`; see [ADR-013](decisions/ADR-013-objectmodel-get-error-contract.md)) |

## Credential encryption migration

After upgrading to 1.15 or later, existing stored API keys can be rewritten into the new encryption format with one call (there is no UI button):

```bash
curl -X POST http://localhost:5055/api/credentials/migrate-encryption \
  -H "Authorization: Bearer $OPEN_NOTEBOOK_PASSWORD"
```

It is idempotent and only rewrites a key it can decrypt. **Back up the database first:** versions before 1.15 can't read the new format. Details: [credentials.md](credentials.md#migration-paths) and [ADR-009](decisions/ADR-009-pbkdf2-credential-encryption.md).
