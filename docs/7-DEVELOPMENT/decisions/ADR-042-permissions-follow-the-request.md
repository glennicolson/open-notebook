# ADR-042: Permissions follow the request into every feature

- **Status**: Accepted
- **Date**: 2026-12
- **Related**: [ADR-020](ADR-020-privacy-ledger-and-local-only.md), [ADR-028](ADR-028-user-accounts-and-access-keys.md), [ADR-029](ADR-029-notebook-permissions-and-share-links.md), [ADR-038](ADR-038-agents-tools-permissions-mcp-plugins.md), [ADR-041](ADR-041-apps-widgets-and-bots.md)

## Context

Accounts and notebook permissions (ADR-028, ADR-029) were built alongside features that read notebooks in many ways: agent tools, the built-in MCP server, the client API, deep research, voice, widgets and share links. Many of these call router functions or library searches directly, outside FastAPI's dependency injection, so a check written only in a route signature would not reach them.

## Decision

- **The caller travels with the request.** The auth middleware puts the `Principal` in a context variable (`api/principal.py`: `set_principal`, `use_principal`, `current_principal`). `api.permissions.caller()` falls back to it, so a router function called directly by an MCP tool or an agent tool is checked as the request's caller. Code with no request (tests, the worker) acts as before.
- **Library searches are cut to readable notebooks** in one place: `open_notebook/access.py` asks the API's resolver which notebooks the current caller can read, and `text_search`, `vector_search` and the chunk searches restrict to them. Ask, Library Chat, deep research, the client API and MCP tools inherit this.
- **Links read one notebook.** A share link or a chat widget key runs the code behind it as a *link principal*: a viewer of that one notebook, read-only, that sees no chat sessions.
- **Personal data** carries `created_by` (or `owner`): chats, memory, presets, recordings, research runs, agent conversations, custom agents. Agents and flows without an author (made by the configured login or before accounts) stay shared. Usage events record the account (migration 57), so the Usage page shows people their own calls.
- **Instance-wide things are admin-only**, and the integrations that hold secrets are also out of reach for access keys (`KEY_FORBIDDEN_PATTERNS`).
- **Local-only mode turns web search off everywhere.** A SearXNG on the local network still forwards the question to public search engines, so the earlier exception for it outside chat is gone.
- **A route-walking test is the guard.** `tests/test_route_permissions.py` fails for any route that is neither in an explicit public or signed-in list, admin-only, nor depends on the caller, and calls every route that names notebook data as people who must not reach it.

## Consequences

- New routes must take `Depends(get_principal)` or `Depends(require_admin)`, or be listed with a reason; the guard test says so.
- Code that runs outside a request and must act for someone (scheduled jobs) has to open `use_principal(...)` itself.
- Deep research and agents in local-only mode work from the library alone.
