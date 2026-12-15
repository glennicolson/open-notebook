# Backend Rules (api/ + open_notebook/ + commands/ + prompts/)

Normative rules for working on the Python backend. Architecture and design rationale live in [docs/7-DEVELOPMENT/](../docs/7-DEVELOPMENT/index.md) — this file is only what you must know before changing code. Project-wide rules are in the root [AGENTS.md](../AGENTS.md).

## Commands

- Run API: `make api` (runs `run_api.py`: uvicorn with reload on 127.0.0.1:5055; Swagger at http://localhost:5055/docs)
- Background jobs need the worker: `make worker-start` (`surreal-commands-worker --import-modules commands`)
- Tests: `uv run pytest tests/`
- Lint/format/typecheck: `uv run ruff check . --fix`, `uv run ruff format .` and `uv run python -m mypy .` (CI runs `ruff format --check`)

## API layer (`api/`)

- Routers (`api/routers/`) call domain models and `repo_*` functions directly. Logic goes in an `api/*_service.py` module only when it's shared or orchestrates jobs (`command_service`, `credentials_service`, `podcast_service`). New routers are registered in `api/main.py` with `prefix="/api"`.
- Provider metadata (env vars, modalities, test models, discovery URLs, docs links) lives in the registry: `open_notebook/ai/provider_registry.py` `PROVIDERS`. `TEST_MODELS`, `PROVIDER_ENV_CONFIG`, `PROVIDER_MODALITIES` and `OPENAI_COMPAT_PROVIDERS` are derived from it, and `GET /api/providers` exposes it. Adding a provider takes the registry entry **plus four hand-maintained copies**: the `SupportedProvider` Literal (`api/models.py`), `PROVIDER_CONFIG` (`open_notebook/ai/key_provider.py`), `env_var_map` in `get_provider_availability()` (`api/routers/models.py`) and `PROVIDER_DISCOVERY_FUNCTIONS` (`open_notebook/ai/model_discovery.py`). Tests catch a missing Literal or discovery entry, not the other two. Follow the [Add an AI provider](../docs/7-DEVELOPMENT/change-playbooks.md#playbook-add-an-ai-provider) playbook. The frontend consumes `GET /api/providers` at runtime (`useProviders()`), so a simple API-key provider needs no frontend edit; the registry declaration order is the display order.
- NEVER return API key values from any endpoint — metadata only. A saved key must not follow a new address unless it is entered again (`_require_key_for_new_address` in `api/routers/credentials.py`, [ADR-027](../docs/7-DEVELOPMENT/decisions/ADR-027-what-a-stolen-session-cannot-do.md)).
- `api/local_preset.py` (`OPEN_NOTEBOOK_LOCAL_PRESET=ollama`, started from the lifespan) creates a credential, models and defaults on first run. It must stay add-only and idempotent, and must never raise into startup.
- Every user-supplied URL field must go through `validate_url()` (`open_notebook/utils/url_validation.py`, async) for SSRF protection. Private IPs/localhost are intentionally allowed (self-hosted Ollama, LM Studio). A link someone else chose (feed entry, search result) is not the user's request: `require_public_link()` and `ingest_source(..., public_only=True)` keep it, and the fetch, on public addresses ([security.md](../docs/7-DEVELOPMENT/security.md#code-review-security-checklist)).
- Errors: raise typed exceptions from `open_notebook.exceptions` — global handlers map them to HTTP status codes (`NotFoundError`→404, `InvalidInputError`→400, `AuthenticationError`→401, `UnsupportedTypeException`→415, `RateLimitError`→429, `ConfigurationError`→422, `NetworkError`/`ExternalServiceError`→502, other `OpenNotebookError`→500). Don't raise bare `HTTPException` for domain errors. A router's catch-all `except Exception` (sanitized 500) must come after `except OpenNotebookError: raise` so typed errors reach the handlers (`tests/test_typed_exceptions_reach_handlers.py`).
- Requests over `OPEN_NOTEBOOK_MAX_UPLOAD_SIZE_MB` (default 100) are rejected by `MaxBodySizeMiddleware` before auth/routing.
- CORS is open by default (`CORS_ORIGINS`). When `CORS_ORIGINS` is unset and no password is set, the default admits only localhost and same-host origins (`api/cors.py`, [ADR-014](../docs/7-DEVELOPMENT/decisions/ADR-014-same-host-cors-without-password.md)); an explicit `CORS_ORIGINS`, including `*`, overrides this. `allow_credentials` flips to `True` only when origins are explicit. Rate limits: the failed-login lockout (`api/login_rate_limit.py`, kept in `auth_lockout`), a per-session and per-key token bucket and a per-address limit on share links (`api/api_rate_limit.py`, [ADR-030](../docs/7-DEVELOPMENT/decisions/ADR-030-audit-log-totp-sso-and-rate-limits.md)).
- Auth (`api/auth.py`): the UI logs in through `POST /api/auth/login` and sends a session token (`api/auth_sessions.py`, hash stored in `auth_session`, [ADR-017](../docs/7-DEVELOPMENT/decisions/ADR-017-login-sessions.md)). The raw password as bearer is a deprecated path behind `OPEN_NOTEBOOK_ALLOW_PASSWORD_BEARER`; don't add new uses of it. `OPEN_NOTEBOOK_USERNAME` adds an optional username to the same shared login and closes the password-bearer path ([ADR-024](../docs/7-DEVELOPMENT/decisions/ADR-024-optional-login-username.md)); it is not an account. Which login is in force (accounts in the `user` table with scrypt hashes, configured in the environment, or none) is decided per request by `get_login_config()` in `api/auth_login.py` ([ADR-025](../docs/7-DEVELOPMENT/decisions/ADR-025-login-stored-in-the-database.md)): never read `OPEN_NOTEBOOK_PASSWORD` directly to ask whether auth is on, never store or log a password, and when the answer cannot be had (database down) refuse the request. An account may have passkeys or an authenticator app (`api/totp.py`) as a second step (`api/auth_passkeys.py`, tables `auth_passkey` / `auth_recovery_code` / `auth_challenge`, [ADR-026](../docs/7-DEVELOPMENT/decisions/ADR-026-passkeys-as-second-step.md)): `/login` then answers `second_step` instead of a session. Verify a passkey against the origin stored with it, never against a request header, and make every change to passkeys or recovery codes ask for the current password. Restore asks for it too (`confirm_current_password`), and a restored database must define exactly what the migrations define (`_check_restored_definitions` in `open_notebook/backup/service.py`): a new migration needs nothing extra, but schema created outside migrations would make every restore fail.
- **Accounts and permissions** ([ADR-028](../docs/7-DEVELOPMENT/decisions/ADR-028-user-accounts-and-access-keys.md), [ADR-029](../docs/7-DEVELOPMENT/decisions/ADR-029-notebook-permissions-and-share-links.md)). The auth middleware puts a `Principal` (`api/principal.py`: open, environment admin, user session or access key) on the request. Every route that reads or changes a notebook, or anything in one, takes `principal: Principal = Depends(get_principal)` and checks it with `api/permissions.py`, never by hand:
  - `await require_notebook_role(principal, notebook_id, "viewer" | "editor" | "owner")`, or the `notebook_access(role)` dependency for a `{notebook_id}` path. No access raises `NotFoundError` (404, the notebook looks absent); too little raises `PermissionDeniedError` (403).
  - Items: `require_source_role`, `require_note_role`, `require_chat_session`, `require_artifact_role`, `require_episode_role` (and `notebook_of_*` / `notebooks_of_*`) resolve an item to its notebooks first. A source or note in several notebooks is readable through any of them and deletable only with editor on all.
  - Lists, search, ask and library chat: filter with `accessible_notebook_ids(principal)` / `scope_notebook_ids(principal, requested)` (`None` means everything, for admins).
  - New records: `await set_owner(record_id, principal)`; personal records (chats, memory, presets, recordings, runs) store `created_by = acting_user_id(principal)`. Usage is filtered to the caller's own calls unless admin.
  - Instance-wide things (settings, models, credentials, transformations, profiles, jobs, privacy, backup and restore, connectors, MCP servers, plugins, webhooks, e-mail/calendar settings, the Telegram bot): `Depends(require_admin)`; account-changing routes also `require_interactive` (no access keys).
  - Access keys cannot reach the paths in `KEY_FORBIDDEN_PATTERNS` (`api/auth.py`). A new route that manages accounts, keys, credentials or sharing belongs there; a new read-only POST belongs in `READ_ONLY_POSTS`.
  - Record security-relevant changes with `await audit.record("<area>.<what>", ...)` (`api/audit.py`); never put a secret in `detail`.
  - Background work that acts for someone (scheduled jobs, webhooks, the Telegram bot) stores `created_by` and runs inside `run_as(...)` / `run_job(...)` from `api/run_as.py` ([ADR-045](../docs/7-DEVELOPMENT/decisions/ADR-045-jobs-and-bots-act-as-a-user.md)).
  - Tests: `tests/accounts_db.py` gives an embedded database with the real auth middleware (`accounts_app`, `sign_in`, `bearer`).
  - Code called outside a route signature (MCP tools, agent tools, library searches) is checked as the request's caller through a context variable ([ADR-042](../docs/7-DEVELOPMENT/decisions/ADR-042-permissions-follow-the-request.md)): pass `caller(None)`, never a hand-made principal; searches are cut by `open_notebook/access.py`. Public or link-only code runs under `use_principal(link_principal(notebook_id))`.
  - `tests/test_route_permissions.py` walks every route: a new route fails it until it depends on the caller or `require_admin`, or is listed there as public or signed-in-only with a reason.

## AI / model provisioning (`open_notebook/ai/`)

- All LLM calls in graph nodes go through `provision_langchain_model()` — never instantiate provider clients directly. It auto-upgrades to `large_context_model` above 105,000 tokens (hard-coded threshold).
- Missing/unconfigured model → raise `ConfigurationError` (not `ValueError`) so the API returns 422.
- Credential-linked models are preferred; `provision_provider_keys()` is the env-var fallback and **mutates `os.environ`** — be aware in tests.
- `DefaultModels.get_instance()` intentionally bypasses the singleton cache (fresh DB fetch each call).

## Graphs (`open_notebook/graphs/`)

- Nodes are `async def`, all of them. Both chat graphs checkpoint through `SurrealCheckpointSaver` (`open_notebook/utils/checkpointing.py`, [ADR-021](../docs/7-DEVELOPMENT/decisions/ADR-021-chat-history-in-surrealdb.md)), which is async-only: use `graph.ainvoke` / `astream` / `aget_state` / `aupdate_state`. The sync calls (`get_state`, `invoke`, `update_state`) raise `NotImplementedError`.
- Every node wraps LLM calls with `classify_error()`:
  ```python
  except Exception as e:
      exc_class, message = classify_error(e)
      raise exc_class(message) from e
  ```
- Strip extended-thinking output with `clean_thinking_content()` before using model responses.
- Chat checkpoints live in SurrealDB (`chat_checkpoint`, `chat_checkpoint_write`); the newest 10 per thread are kept. `LANGGRAPH_CHECKPOINT_FILE` in `open_notebook/config.py` now only names the legacy SQLite file that `import_legacy_chat_history()` imports once at API startup and renames to `*.migrated`.

## Domain (`open_notebook/domain/`)

- `Source.save()` does **NOT** auto-embed — call `source.vectorize()` explicitly (fire-and-forget, returns a command id). `Note.save()` DOES auto-submit `embed_note`.
- `ObjectModel.get()` is polymorphic via ID prefix — the subclass must be imported first or resolution fails. It raises `NotFoundError` **only** for a missing record and `DatabaseOperationError` for any other DB failure ([ADR-013](../docs/7-DEVELOPMENT/decisions/ADR-013-objectmodel-get-error-contract.md)) — so jobs can treat not-found as permanent and DB errors as retryable.
- `RecordModel` subclasses are singletons — call `clear_instance()` in tests.
- Relationship strings passed to `relate()` must match the schema (`reference`, `artifact`, `refers_to`).

## Database (`open_notebook/database/`)

- New migration = new file `open_notebook/database/migrations/N.surrealql` (+ `N_down.surrealql`) **and** an edit to `AsyncMigrationManager` — migrations are hard-coded, not auto-discovered. They run automatically on API startup.
- No connection pooling — each `repo_*` call opens/closes a connection.
- Transaction-conflict `RuntimeError`s are retriable and logged at DEBUG (don't "fix" the missing stack trace).
- Bind values as `$params`, never f-string user input into SurrealQL ([security.md](../docs/7-DEVELOPMENT/security.md#database-queries-surrealql-injection)); see the [SurrealQL docs](https://surrealdb.com/docs/surrealql) for syntax.

## Background commands (`commands/`)

- Commands are `@command("<name>", app="open_notebook", retry={...})` functions and must be imported from `commands/__init__.py` (the worker loads `--import-modules commands`).
- Retry config uses a blocklist: exceptions in `stop_on` (`ValueError`, `ConfigurationError`, `NotFoundError`, … — check the command's list) fail the job permanently (no retry, job marked `failed`); any other exception auto-retries. Note the embed commands catch `ValueError` internally and return `success=False` (see the comment in `commands/embedding_commands.py`).
- Submission is fire-and-forget via `submit_command()`; commands must be idempotent-ish under retry.
- Importing `commands` inside the worker process starts the heartbeat thread (`open_notebook/utils/worker_heartbeat.py`); `GET /api/health/detailed` depends on it. Keep that import side effect limited to the worker (`heartbeat_enabled()`).
- Podcast generation uses `max_attempts: 1` on purpose (prevents duplicate episodes); retry is the explicit `POST /api/podcasts/episodes/{id}/retry` endpoint.

## Prompts (`prompts/`)

- Template path syntax: `Prompter(prompt_template="ask/entry")` → `prompts/ask/entry.jinja` (forward slashes, no extension).
- Data is passed as `data=dict`; dict keys must match template variable names exactly.
- With a `PydanticOutputParser`, Prompter auto-injects `format_instructions` — the template must contain `{{ format_instructions }}` or the parser is silently ignored.
- No template inheritance/composition; templates are flat by design.
- Templates are cached — restart the app after editing.

## Environment knobs to know

| Variable | Meaning |
|---|---|
| `OPEN_NOTEBOOK_ENCRYPTION_KEY` (or `_FILE`) | Required for credential storage; any string, no default. Saving is refused (`ConfigurationError`) while it is the public placeholder `change-me-to-a-secret-string`; reading still works ([ADR-018](../docs/7-DEVELOPMENT/decisions/ADR-018-safe-by-default-install.md)) |
| `OPEN_NOTEBOOK_CHUNK_SIZE` / `_CHUNK_OVERLAP` | Token-based (default 400 / 15%); restart required |
| `OPEN_NOTEBOOK_MAX_UPLOAD_SIZE_MB` | Upload cap (default 100) |
| `CORS_ORIGINS` | Restrict before production |

## Deep dives

[architecture](../docs/7-DEVELOPMENT/architecture.md) · [code standards](../docs/7-DEVELOPMENT/code-standards.md) · [credentials](../docs/7-DEVELOPMENT/credentials.md) · [content processing](../docs/7-DEVELOPMENT/content-processing.md) · [podcasts](../docs/7-DEVELOPMENT/podcasts.md) · [prompts](../docs/7-DEVELOPMENT/prompts.md) · [change playbooks](../docs/7-DEVELOPMENT/change-playbooks.md) · [testing](../docs/7-DEVELOPMENT/testing.md)
