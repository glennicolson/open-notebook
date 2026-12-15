# Plugins: custom agent tools in Python

A plugin adds tools ("skills") that agents, flows and agent chat can call. It is a Python module with a `register(api)` function, loaded by the API and the worker at the first use of the tool list. Design: [ADR-038](decisions/ADR-038-agents-tools-permissions-mcp-plugins.md).

> Plugins run inside the API and worker processes with their full rights: database access, the environment, the network. Load only code you trust.

## Loading

Nothing is loaded unless the operator lists it:

```bash
OPEN_NOTEBOOK_PLUGINS=reading_time,acme_crm     # names, comma-separated
OPEN_NOTEBOOK_PLUGINS_DIR=/srv/open-notebook/plugins   # optional folder
```

Each listed name is looked up, in order, as

1. an installed **entry point** in the group `open_notebook.plugins`, or
2. a file `<name>.py` or a package `<name>/__init__.py` in `OPEN_NOTEBOOK_PLUGINS_DIR`.

Only listed names are imported from the folder; other files there are ignored. A name must be a Python identifier. **Settings → Agent tools → Plugins** (and `GET /api/agents/plugins`) shows each listed plugin, where it was found, its tools, and the error if it failed to load. Restart the API and worker after changing plugins.

To ship a plugin as a package, declare the entry point in its `pyproject.toml`:

```toml
[project.entry-points."open_notebook.plugins"]
acme_crm = "acme_open_notebook:register"
```

The entry point may name the `register` function itself or a module that has one.

## The interface

```python
from pydantic import BaseModel, Field

class LookupArgs(BaseModel):
    company: str = Field(..., description="Company name")

async def lookup(ctx, args):
    # ctx.notebook_id / ctx.notebook_ids: the notebooks of the conversation
    # ctx.run_id: the agent conversation, or None in flows
    # ctx.attachments: append dicts to show something in the chat
    # args: validated by LookupArgs, as a dict
    return f"No record for {args['company']}"

def register(api):
    api.add_tool(
        "lookup",                       # becomes plugin_<plugin>__lookup
        "Look up a company in the CRM.",  # what the model reads
        LookupArgs,                     # a Pydantic model: the JSON schema the model sees
        lookup,                         # async (ctx, args) -> str (or anything str()-able)
        risk="external",                # read | write | send | external (default external)
        label="CRM lookup",             # shown in Settings and on approval cards
    )
```

- **`risk`** sets the default permission: `read` runs without asking; `write`, `send` and `external` ask with an approval card. The person can change the level of every tool in **Settings → Agent tools**. Declare the honest risk: a tool that changes or sends anything is not `read`.
- **Output** is capped at 12,000 characters. If it contains text from outside (a web page, another service), wrap it with `open_notebook.agents.tools.untrusted(source, text)` so the model treats it as data.
- **Errors**: raise `open_notebook.exceptions.InvalidInputError` (bad input) or `ExternalServiceError` (the other service failed). The message is shown to the model and in the chat. A tool has 120 seconds.
- **Outgoing requests**: use `open_notebook.utils.safe_http.safe_get` / `safe_post` (URL checks, size cap, no unchecked redirects) and, for links someone else chose, `open_notebook.ingest.require_public_link`. Requests made that way respect local-only mode when you call `open_notebook.observability.local_only.enforce_destination` first, like the built-in tools do.
- **`api.register_analysis_runner(runner)`** provides the sandbox behind the built-in **Run data analysis** tool: `async runner(ctx, args) -> str`, where `args` has `task` (what to compute), optional `code` (Python the model wrote) and optional `data` (CSV or JSON). Without a plugin runner, the tool uses the Studio code sandbox (`open_notebook.sandbox.agent_analysis.agent_analysis_runner`), and is shown as unavailable while **Settings → Studio outputs → Run AI-written code** is off. A registered runner replaces it.
- `api.sdk_version` is `1`. A future incompatible change will raise it.

A complete example is [`examples/plugins/reading_time.py`](../../examples/plugins/reading_time.py). Tests for the loader: `tests/test_plugins_browse.py`.
