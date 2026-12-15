# ADR-041: Apps, widgets and bots go through a small client API; only the chat widget is public

- **Status:** Accepted
- **Date:** 2026-12-15

## Context

Open Notebook was only usable from its web app (plus a community MCP server that sends the password as bearer). This release adds a built-in MCP server, five apps (browser extension, Obsidian plugin, Emacs package, Electron desktop app, Capacitor mobile app), an embeddable chat widget, a Telegram bot, and export/import of prompts and podcast profiles as shareable bundles.

Questions to settle:

1. How do the apps talk to the server without each re-implementing chat sessions, citation parsing and source creation?
2. Where does the MCP server live, and how does it authenticate?
3. How can a website's visitors chat with one notebook without the login, safely?
4. How does a Telegram bot run without opening a port, and where is its token kept?
5. What goes in a bundle, so that it can be shared without leaking anything about the install?

## Decision

**A small client API (`api/routers/clients.py`, `open_notebook/clients/`).** Four endpoints made for apps: `GET /api/clients/ping`, `POST /api/clients/ask` (one stateless answer, no chat session or checkpoint, with citations resolved to titles, notebooks and web paths), `POST /api/clients/capture` (URL or text into a notebook through `ingest_source`), `GET /api/clients/activity` (sources, episodes and artifacts finished since a time, for notifications). One answer helper, `answer_question()`, builds the same retrieval context as Library Chat (`build_library_context`) and uses the chat system prompt, so the MCP server, the widget and the bot answer the same way. Apps also use the existing notebook, note and artifact endpoints. Apps live in top-level `clients/<name>/` folders with their own toolchains; none is published by the project.

**The MCP server is in the API process**, at `/mcp`, built on the official `mcp` SDK (`FastMCP`) with the Streamable HTTP transport in stateless, JSON-response mode: a fresh session manager per request, so no lifespan task, no sticky sessions and nothing to proxy but plain POSTs. It is a Starlette route behind `PasswordAuthMiddleware`, so it accepts exactly the bearers the API accepts (session tokens now, access keys when they land) and needs no auth code of its own. Tools are thin wrappers over the routers and domain functions; read-only tools carry `readOnlyHint`. The external `open-notebook-mcp` package keeps working unchanged.

**The chat widget is the only unauthenticated surface**, and it is opt-in per widget (migration 56, table `client_widget`):

- A widget is bound to one notebook and can only answer: the public chat endpoint calls `answer_question()` with that notebook and returns the answer with numbered citations and titles only (no record ids, no links).
- It authenticates with a random `onw_` key (SHA-256 stored, shown once) **and** the request's `Origin`, which must be in the widget's list of exact origins. Every failure gives the same 401 message.
- Three exact paths are added to the middleware's `excluded_paths`; nothing else is opened. `WidgetCORSMiddleware`, outermost, answers CORS for those paths only with the calling origin and never with credentials; the global CORS policy is untouched.
- Limits: per-widget answers per minute and per day, and a per-visitor-address limit, with typed `RateLimitError` → 429 + `Retry-After`. The minute windows are an in-memory sliding window per process (same trade-off as the login lockout); the daily count and the usage counters are stored on the widget record.
- The script `/widget.js` is static vanilla JS rendering into a closed shadow root with `textContent` only, so nothing from the server is interpreted as HTML on the host page.

**The Telegram bot is a long-polling process** (`python -m api.telegram_bot`, `make telegram-bot`), off by default. Its settings are one record (`telegram_settings:bot`, migration 56); the token is encrypted with the credential encryption (`encrypt_value`) and never returned. Only allow-listed Telegram user ids get answers or may add content. The offset is stored and advanced before an update is handled, so a crash cannot loop on one bad message. The process idles while the bot is disabled or local-only mode is on. Polling instead of a webhook means no public address, no inbound port and no webhook secret to manage.

**Bundles are JSON** (`{"format": "open-notebook-bundle", "version": 1, ...}`) with one list per kind: transformations, artifact types, speaker profiles, episode profiles. Models travel as hints (provider, name, type) and are matched by name on import; ids, credentials and keys never leave. Import is validated per item, previewable, and on name conflicts skips, replaces or renames; built-in artifact types are not exported and cannot be replaced, and imported transformations never apply by default. Kinds are registered in a small registry. Custom agents were added that way after the agents feature merged (kind `agents`: the `agent` object of `open_notebook.agents.store.export_agent`, with a model hint instead of the model id and without notebook scopes).

## Consequences

- Apps depend on four stable endpoints (`api_version` "1" in ping), not on chat-session internals.
- The MCP server shares the API's auth, CORS, body limit and error handling, and is reachable through the web app's `/mcp` rewrite. Stateless mode means no server-initiated notifications or resumable streams; none of the tools needs them.
- A widget key is public by nature (it sits in a web page). Origin checks stop other websites' pages, not scripts that forge headers; the per-widget limits are the real bound on cost. This is documented in [security.md](../../5-CONFIGURATION/security.md#apps-widgets-and-bots). The minute limits are per process and reset on restart.
- The bot needs its own process (like the worker); deployments that want it add `make telegram-bot` or an equivalent supervisor entry.
- Migration 56 adds `client_widget` and `telegram_settings`; deleting a notebook deletes its widgets (table event).
- Store distribution of the apps (Chrome Web Store, Firefox Add-ons, Obsidian community plugins, MELPA, App Store, Play Store) needs developer accounts and signing identities the project owner holds; the apps ship as source with build instructions.
