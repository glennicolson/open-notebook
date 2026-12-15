# Agents, Tools and Flows

**Agents** is a chat in which the model can use tools: search your library, read a source, search the web, read a page, write a note, start a Studio artifact, draft or send an email, make a calendar event, and call tools of MCP servers you connect. Before a tool that writes, sends or reaches another service runs, the chat shows an **approval card** and waits for you.

It needs a chat model that supports tool calling (most current OpenAI, Anthropic, Google, Mistral and Groq models; for local models, one served with tool calling enabled). Choose it in **Settings → Agent tools → Default model**, per custom agent, or leave it empty to use the default **Tools** model, then the chat model.

---

## Chat with an agent

1. Open **Agents** in the sidebar.
2. Optionally choose a notebook (tools that search or write then work in it; without one, library search covers everything and writing tools ask for a notebook) and a custom agent.
3. Type a message. The answer streams in, with each tool call shown as a collapsible step: what was called with which arguments, and what came back.

**From a notebook's chat**: click **Agent** under the message box. The chat column switches to the general agent with that notebook: its latest agent conversation opens (pick another from the list, or start a **New conversation**), and **Back to chat** returns to the regular chat. The regular chat's length, style, web and image options are not shown there: the agent has its own tools, including web search and **Run data analysis**, whose charts appear in the conversation.

Conversations are kept. Reopen one from the list to continue it; if you closed the page while the agent was working, what it did is shown when you come back.

### Approval cards

When the model wants to run a tool whose permission is **Ask each time**, the turn stops and a card shows what it wants to do, for example "Send 'Weekly summary' to team@example.org". **Approve** runs it and the agent continues; **Decline** tells the model you said no, and it answers without it. A new message can only be sent once every pending card is decided.

### Tools and their permissions

**Settings → Agent tools** lists every tool with a permission:

- **Always allow**: runs without asking.
- **Ask each time**: shows an approval card first.
- **Never**: not offered to the model at all.

The default follows what a tool can do:

| Built-in tool | Does | Default |
|---------------|------|---------|
| Search library, Read source | Read your own sources and notes | Always allow |
| Draft email, Calendar file (ICS) | Show a draft or a downloadable `.ics` file in the chat; nothing is sent | Always allow |
| Create note, Create Studio artifact | Write into a notebook | Ask |
| Send email | Sends through your SMTP server | Ask |
| Web search, Read web page, Browse | Contact other services | Ask |
| Add to calendar (CalDAV) | Creates an event in your calendar server | Ask |
| Run data analysis | Runs Python the model writes in the [code sandbox](../5-CONFIGURATION/security.md#code-run-sandbox-data-analysis), on a small table it passes; charts it draws appear in the chat. Needs **Settings → Studio outputs → Run AI-written code** and the sandbox image | Ask |
| MCP server tools, plugin tools | Whatever the server or plugin does | Ask (plugins may declare a read-only tool) |

A tool that cannot run on this server (code sandbox turned off, browsing turned off) is shown as **Unavailable** with the reason, and is not offered to the model.

What tools produce shows up in the chat: a note the agent saved is a link that opens it in its notebook, a Studio artifact it started links to the notebook, and charts from **Run data analysis** are shown as images. Only one analysis runs at a time; while another is running, the tool reports that the sandbox is busy and the model can try again later.

A conversation stops after a number of steps (8 by default, up to 20 per custom agent); the last step answers without tools.

### What the agent will not do

Results from web pages, search services and MCP servers are marked as untrusted content. The model is told to treat them as information only, and never to follow instructions found in them. Whatever the model decides, a tool set to **Ask** still needs your approval and a tool set to **Never** cannot run.

---

## Custom agents

**Agents → Custom agents** saves an agent with a name, instructions (added to the system prompt), a model, the tools it may use (empty means all allowed tools), the notebooks it is limited to, and a step limit.

**Export** downloads the agent as a JSON file to share. **Import** reads such a file; the notebooks it was limited to are not carried over (they mean nothing in another installation), and a model id unknown here is dropped.

---

## Flows

A **flow** is a saved sequence of steps without writing code, in **Agents → Flows**. Each step is either:

- a **Prompt**: one model call with the text you write, or
- a **Tool**: one tool call with the arguments you fill in.

In any text you can use `{{input}}` (what you type when running the flow), `{{last}}` (the previous step's output) and `{{step1}}`, `{{step2}}`, … (a given step's output). For example: Web search for `{{input}}` → Prompt "Summarise these results in five bullet points: `{{last}}`" → Send email with body `{{step2}}`.

**Run** asks for the input, optionally a notebook and whether to save the final output as a note. If a step uses a tool set to **Ask**, the run first lists those steps and runs only after you approve them. A tool set to **Never** cannot be used in a flow.

---

## MCP servers

[MCP](https://modelcontextprotocol.io) servers add tools from other programs and services. In **Settings → MCP servers**, add one:

- **HTTP** (streamable HTTP) or **SSE**: the server's address, plus any headers it needs (for example `Authorization: Bearer …`). Header values are stored encrypted and never shown again. To remove one saved header, click its bin icon (the arrow undoes it) and save. Changing the address removes every stored header you do not enter again in the same save.
- **Local program (stdio)**: a program on the server, started for each call with the arguments you give and any environment variables you add. Off unless the operator allows programs by name in `OPEN_NOTEBOOK_MCP_STDIO_COMMANDS` (for example `npx,uvx`); see [Security](../5-CONFIGURATION/security.md#agents-tools-and-outgoing-requests).

Then click **Refresh tools**. The server's tools are listed, all off; tick the ones agents may use. They appear in **Agent tools** as `Server name: tool` with the permission **Ask** until you change it.

This is Open Notebook as an MCP *client*. To let other assistants use Open Notebook as an MCP *server*, see [MCP Integration](../5-CONFIGURATION/mcp-integration.md).

---

## Browse (headless browser)

The **Browse** tool opens a page in a headless Chromium, for pages that only show their content with JavaScript, and can take a screenshot (shown in the chat). It is off by default.

To turn it on, the server needs the browser installed (from source: `uv sync --extra browse` then `uv run playwright install chromium`), then switch on **Allow browsing** in **Settings → Agent tools**.

It only reads: forms are never submitted (every request other than GET or HEAD is blocked), downloads are refused, only public addresses can be opened and every request the page makes to this machine or your network is blocked. A page gets 20 seconds to load, and one conversation turn can open at most 10 pages.

---

## Email and calendar

With [email set up](../5-CONFIGURATION/email-and-calendar.md), the agent can **Send email** (after your approval unless you set it to always allow). **Draft email** only shows a draft in the chat with a copy button.

For events, **Calendar file (ICS)** puts a download button in the chat that any calendar app can import, without any setup. **Add to calendar (CalDAV)** creates the event directly in a CalDAV calendar (Nextcloud, Fastmail, iCloud with an app password, Radicale and others) set up in **Settings → Email and calendar**.
