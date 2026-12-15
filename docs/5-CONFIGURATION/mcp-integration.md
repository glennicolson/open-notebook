# Model Context Protocol (MCP) Integration

The [Model Context Protocol](https://modelcontextprotocol.io) lets AI assistants such as Claude Desktop, Claude Code and Cursor use tools from other programs. Open Notebook has an MCP server built in, so an assistant can search your library, ask it questions with citations, read sources, add sources and notes, and start Studio artifacts.

There are two ways to connect:

| | Built-in server (`/mcp`) | External `open-notebook-mcp` |
|---|---|---|
| Install | Nothing: it is part of the API | `uvx open-notebook-mcp` on each computer |
| Sign-in | An access key (or session token) as bearer | The password as bearer (deprecated) |
| Works with a username or stored login | Yes | No |
| Tools | Focused set, listed below | Most of the REST API |

The built-in server is the recommended one. The external server keeps working as before; see [the end of this page](#the-external-open-notebook-mcp-server).

## The built-in server

The MCP endpoint is `/mcp` on the API, speaking the **Streamable HTTP** transport (stateless, JSON responses). It is reachable both on the API port and through the web app, which forwards `/mcp` like it forwards `/api`:

- `http://localhost:5055/mcp` (API directly)
- `http://localhost:8502/mcp` (through the web app, the usual Docker setup)
- `https://notebook.example.com/mcp` (behind your HTTPS reverse proxy)

**Apps & integrations → MCP & apps** in the web app shows the address for your install with ready-to-copy configuration.

### Signing in

When a login is set, every request to `/mcp` needs `Authorization: Bearer <token>`, checked by the same middleware as the rest of the API. Use a personal **access key** (`onk_…`, created under **Settings → Account → Access keys**) for the assistant, so you can revoke it without signing out anywhere else. The tools act as the key's user: they see only the notebooks that user can read, and a key limited to some notebooks sees only those. A key without the write scope can search and read but not add sources or notes. A session token from `POST /api/auth/login` works too, but it expires with the session (7 days by default). With no login set (local development only), no header is needed.

Never put your password in an MCP configuration file.

### Claude Code

```bash
claude mcp add --transport http open-notebook http://localhost:5055/mcp \
  --header "Authorization: Bearer YOUR_ACCESS_KEY"
```

Use `--scope user` to make it available in every project. Check it with `claude mcp list`.

### Claude Desktop

Claude Desktop starts local MCP servers from its configuration file, so connect through the small `mcp-remote` bridge (needs Node.js):

**macOS**: `~/Library/Application Support/Claude/claude_desktop_config.json`
**Windows**: `%APPDATA%\Claude\claude_desktop_config.json`

```json
{
  "mcpServers": {
    "open-notebook": {
      "command": "npx",
      "args": [
        "-y", "mcp-remote", "http://localhost:5055/mcp",
        "--header", "Authorization:${OPEN_NOTEBOOK_AUTH}"
      ],
      "env": { "OPEN_NOTEBOOK_AUTH": "Bearer YOUR_ACCESS_KEY" }
    }
  }
}
```

The header value is passed through an environment variable because some systems split arguments on spaces. Restart Claude Desktop afterwards.

### Cursor

In `~/.cursor/mcp.json` (all projects) or `.cursor/mcp.json` (one project):

```json
{
  "mcpServers": {
    "open-notebook": {
      "url": "http://localhost:5055/mcp",
      "headers": { "Authorization": "Bearer YOUR_ACCESS_KEY" }
    }
  }
}
```

### Other clients

Any client that speaks Streamable HTTP and can send a header works: point it at the `/mcp` address and set the `Authorization` header. VS Code's `.vscode/mcp.json` takes `{"servers": {"open-notebook": {"type": "http", "url": "…/mcp", "headers": {…}}}}`.

### Tools

| Tool | What it does | Changes data |
|---|---|---|
| `list_notebooks` | Notebooks with ids, descriptions and source counts (archived ones on request) | No |
| `search_notebooks` | Notebooks whose name or description matches | No |
| `search_library` | Text or vector search over sources and notes, optionally limited to notebooks | No |
| `ask_library` | One answer with citations from the whole library or chosen notebooks | No (uses your chat model) |
| `get_source` | A source's text (up to a length you choose), link, notebooks and insights | No |
| `add_source` | Adds a URL or a piece of text to a notebook; processing runs in the background | Yes |
| `create_note` | Writes a note into a notebook | Yes |
| `list_artifact_types` | The Studio artifact types you can generate | No |
| `list_artifacts` / `get_artifact` | A notebook's Studio artifacts, and one artifact's content | No |
| `create_artifact` | Starts generating a Studio artifact from a notebook's sources | Yes (background job) |
| `podcast_status` | Recent podcast episodes and their status | No |

Tools that only read are marked read-only to the client, so assistants that ask before acting only ask for the ones that change something. URLs passed to `add_source` go through the same address checks as the Add Source dialog. Local-only mode applies: when it is on, `ask_library` uses only local models or refuses.

### Example requests

- *"Search my notebooks for what I collected on coral bleaching and summarise it with sources."*
- *"Add https://example.com/paper to my Reef research notebook."*
- *"Save the plan we just agreed as a note in my Project notebook."*
- *"Make a study guide from my Biology notebook and tell me when it is ready."*

### Troubleshooting

- **401 Unauthorized**: the bearer is missing, mistyped, revoked or (for a session token) expired.
- **406 Not Acceptable**: the client did not send `Accept: application/json, text/event-stream`; use a client with Streamable HTTP support, or `mcp-remote`.
- **Behind a reverse proxy**: forward `/mcp` to the web app or the API like `/api`; no websockets or long-lived streams are needed, because the server answers each request with JSON.

## The external `open-notebook-mcp` server

The community server [Epochal-dev/open-notebook-mcp](https://github.com/Epochal-dev/open-notebook-mcp) ([PyPI](https://pypi.org/project/open-notebook-mcp)) runs on your computer with `uvx` and calls the REST API. It covers more of the API (create and delete notebooks, chat sessions, model settings) and keeps working with this release:

```json
{
  "mcpServers": {
    "open-notebook": {
      "command": "uvx",
      "args": ["open-notebook-mcp"],
      "env": {
        "OPEN_NOTEBOOK_URL": "http://localhost:5055",
        "OPEN_NOTEBOOK_PASSWORD": "onk_your_access_key_here"
      }
    }
  }
}
```

It sends `OPEN_NOTEBOOK_PASSWORD` as the bearer token, so put an access key there: the API accepts it whatever kind of login you use, and it is limited the same way as on the built-in server. A plain password works only for a login configured with `OPEN_NOTEBOOK_PASSWORD` alone and only while `OPEN_NOTEBOOK_ALLOW_PASSWORD_BEARER` is `true` (see [Security](security.md#how-the-api-checks-it)).

## Related

- [Apps and integrations](../3-USER-GUIDE/apps-and-integrations.md): the browser extension, Obsidian, Emacs, desktop and mobile apps, the chat widget and the Telegram bot
- [Security](security.md#apps-widgets-and-bots)
