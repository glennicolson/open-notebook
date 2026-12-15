# ADR-038: Agents use a tool registry with per-tool permission levels and approval pauses; MCP and plugins feed the same registry

- **Status**: Accepted
- **Date**: 2026-12
- **Related**: [ADR-020](ADR-020-privacy-ledger-and-local-only.md), [ADR-021](ADR-021-chat-history-in-surrealdb.md), [ADR-027](ADR-027-what-a-stolen-session-cannot-do.md), [ADR-037](ADR-037-deep-and-scheduled-research.md)

## Context

Users want an agent mode: a chat whose model can search the library and the web, write notes, start Studio artifacts, send email, create calendar events and call third-party tools (MCP servers, custom code). The model decides what to call, and its input includes text from web pages and other services that may try to steer it (prompt injection). Risky actions must therefore be gated by the person, not by the model.

## Decision

**One registry of `AgentTool`s** (`open_notebook/agents/tools.py`): name, label, description, a Pydantic argument model or JSON schema, an async `run(ctx, args)`, and a **risk class**: `read`, `write`, `send` or `external`. Built-in tools, enabled MCP server tools (`mcp__<server>__<tool>`) and plugin tools (`plugin_<plugin>__<tool>`) all appear there.

**Per-tool permission levels** in `AgentSettings` (`open_notebook:agent_settings`): `always`, `ask` or `never`; the default follows the risk (`read` → always, everything else → ask). Tools set to `never`, unavailable on this server, or outside a custom agent's allowed list are **not offered to the model**; if it calls one anyway it gets a refusal.

**The loop is a LangGraph graph without a checkpointer** (`open_notebook/agents/runner.py`): `START → model | tools`, `model → tools | END`, `tools → model | END`. The conversation (`agent_run`, migration 53) stores its LangChain messages (`messages_to_dict`) and a display log of events itself. A call whose tool is at level `ask` is not run: an `agent_approval` row is written, the turn ends with status `awaiting_approval`, and the UI shows an approval card. The decision starts the next turn at `tools` with the decisions; approved calls run, declined ones get a refusal message the model sees. A new message is refused while approvals are pending. The last step of a turn is invoked without tools, so every turn ends in an answer (step limit 8, ≤ 20 per custom agent). One `asyncio.Lock` per conversation prevents two turns at once.

Tool output from outside (web, search, MCP) is wrapped in `<untrusted_content source=…>` and the system prompt (`prompts/agents/system.jinja`) says to treat it as data. That is defence in depth; the approval gate is the control.

**Streaming** reuses the chat SSE helpers: `POST /api/agents/runs/{id}/stream` runs the turn in a task and streams its events; the turn finishes even if the client disconnects, because the result is stored. A non-streaming `/turn` endpoint serves tests and scripts.

**Custom agents** (`agent`): instructions, model, allowed tools, notebook scope, step limit; exported as `{"format": "open-notebook-agent", "version": 1, "agent": {…}}` without notebook ids. **Flows** (`agent_flow`): an ordered list of prompt or tool steps with plain `{{input}}`/`{{last}}`/`{{stepN}}` substitution (no template engine, nothing evaluated); steps whose tool is at `ask` must be listed in `approved_steps` before the flow runs at all.

**MCP client** with the official `mcp` SDK (`open_notebook/mcp_client/`): servers in `mcp_server` with transport `http` (streamable HTTP), `sse` or `stdio`. HTTP/SSE addresses go through `validate_url()` (private addresses allowed, like model servers), with redirects off and local-only request hooks; header values are service secrets dropped when the address changes. `stdio` starts a program and is refused unless the operator allow-lists the executable name in `OPEN_NOTEBOOK_MCP_STDIO_COMMANDS`; it gets the SDK's minimal environment plus its own secrets. Listed tools start disabled; the person enables each one. A session is opened per call (listing: 30 s, call: 60 s).

**Plugins** (`open_notebook/agents/plugins.py`): a module with `register(api)`, found as an entry point (`open_notebook.plugins`) or a file in `OPEN_NOTEBOOK_PLUGINS_DIR`, loaded only when listed in `OPEN_NOTEBOOK_PLUGINS`. `api.add_tool(…, risk=…)` and `api.register_analysis_runner(…)` (the hook behind **Run data analysis**, also used by the outputs sandbox).

**Browse** (`open_notebook/agents/browse.py`): Playwright Chromium as an optional extra, off by default. A route handler aborts every request that is not GET/HEAD or not to a public host; downloads and service workers are off; 20 s per page, 10 pages per turn.

## Alternatives considered

- **LangGraph `interrupt()` with a checkpointer**: the chat checkpointer (ADR-021) keeps 10 checkpoints per thread and resuming needs the same graph object state; storing messages ourselves made approvals a plain database row the API, UI and tests can read, and keeps the agent graph independent of chat storage.
- **Prebuilt `create_react_agent`**: no place to pause per tool before execution without a checkpointer, and no control over which tools are offered per run.
- **Letting the model ask for confirmation in text**: the model can be talked out of asking; the gate has to be outside it.
- **Plugins auto-discovered from a folder**: any file dropped there would run with the API's rights. Explicit listing by the operator makes loading a decision.
- **MCP stdio without an allow-list**: equivalent to remote code execution for anyone holding a session.

## Consequences

- Agent mode needs a model with tool calling; models without it fail with a clear `ConfigurationError`.
- Approvals are per call. "Always allow" in Settings is the way to stop being asked; it is a deliberate, global choice per tool.
- A plugin or allow-listed stdio program is trusted code. Documented in [security.md](../../5-CONFIGURATION/security.md#agents-tools-and-outgoing-requests) and [plugins.md](../plugins.md).
- `created_by` is stored on agents, runs, flows and servers as a plain string for the accounts work to fill in; nothing is filtered by it yet.
- Tests: `tests/test_agents.py` (scripted model: read tools run, ask pauses, approve/decline, never, step limit, export/import, flows), `tests/test_mcp_client.py` (in-memory FastMCP server), `tests/test_plugins_browse.py`, `tests/test_agents_api.py`.
