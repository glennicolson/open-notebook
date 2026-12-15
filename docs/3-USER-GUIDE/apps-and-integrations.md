# Apps and Integrations

Open Notebook can be used from outside the web app: from AI assistants, your browser, your notes app, your editor, a desktop or phone app, a chat bubble on a website, and Telegram. You can also share your own prompts and podcast profiles with other Open Notebook installs.

Everything here talks to your own server. Nothing is sent to a third-party service except what you configure (Telegram, for the bot).

## Access keys

The apps sign in with `Authorization: Bearer <key>`. Create a separate **access key** (`onk_…`) for each app, so you can revoke one without touching the others. Until access keys are available in your version, a session token from signing in works too, but it expires with the session.

## AI assistants (MCP)

Claude Desktop, Claude Code, Cursor and other MCP clients can search your library, ask it questions with citations, read sources, add sources and notes, and start Studio artifacts through the server built into the API at `/mcp`. Setup for each assistant: [MCP Integration](../5-CONFIGURATION/mcp-integration.md). **Apps & integrations → MCP & apps** shows the address and configuration for your install.

## Apps in the `clients/` folder

Each app lives in its own folder of the repository, with a README covering building, installing and its limits. None is published to a store yet: you build and install it yourself.

| App | Folder | What it does |
|---|---|---|
| Browser extension (Chrome, Edge, Firefox) | `clients/browser-extension/` | Save the page, a link or the selected text to a notebook; ask your library in a side panel with numbered sources |
| Obsidian plugin | `clients/obsidian-plugin/` | Ask from a sidebar panel with numbered citations, send the current note or a folder as sources, pull a notebook's notes and finished Studio outputs into the vault |
| Emacs package | `clients/emacs/open-notebook.el` | Ask into an answer buffer or insert the answer at point with citations, send the region or buffer as a source, add a web page |
| Desktop app (macOS, Windows, Linux) | `clients/desktop/` | The web app in its own window, a global shortcut for a quick ask / capture-the-clipboard overlay, and notifications when sources, episodes and artifacts finish |
| Mobile app (iOS, Android) | `clients/mobile/` | The web app on your phone, with the share sheet to send links and text to a notebook |

They use a small set of endpoints made for them: `GET /api/clients/ping` (check the server and key), `POST /api/clients/ask` (one answer with citations), `POST /api/clients/capture` (add a URL or text to a notebook) and `GET /api/clients/activity` (sources, episodes and artifacts that finished since a time, for notifications).

## Chat widget for a website

A chat widget puts a chat bubble on a website you run, answering visitors' questions from **one notebook**, with numbered sources (titles only).

1. **Apps & integrations → Chat widgets → New widget.** Choose the notebook, give the widget a name and title, and list the websites allowed to show it, one origin per line (for example `https://docs.example.com`). Set the limits: answers per minute for the whole widget (default 10) and per day (default 500).
2. Copy the **widget key** and the **embed snippet**. The key is shown only once; if you lose it, **Rotate key** makes a new one and stops the old one.
3. Paste the snippet into the website's pages, before `</body>`:

   ```html
   <script src="https://notebook.example.com/widget.js"
           data-widget-key="onw_…" async></script>
   ```

   Optional attributes: `data-title`, `data-color` (a CSS colour), `data-position` (`right` or `left`).

What a widget can and cannot do:

- It answers questions from its notebook only, and changes nothing: no notes, no sources, no chat history saved on the server. The conversation lives in the visitor's browser tab.
- It works only on the origins you listed. The key is visible in the page source, so the origin list and the limits are what protect it: a copied key does not work from another website's pages.
- Each visitor gets at most 6 answers a minute, on top of the widget's own limits. When a limit is reached, the visitor is asked to try again later.
- The widget list shows how many answers each widget has given in total and today, and when it was last used. **Revoke** deletes the widget at once; deleting the notebook deletes its widgets.
- Every answer is a call to your chat model, paid by you. Keep the daily limit at what you are ready to pay for.

Your server must be reachable from the visitors' browsers (a public HTTPS address) for a widget on a public website to work. See [Security](../5-CONFIGURATION/security.md#apps-widgets-and-bots) before you turn one on.

## Telegram bot

A Telegram bot answers your questions from your library with sources, and lets you add links, files and voice notes to a notebook from your phone. It is off until you turn it on.

1. In Telegram, talk to **@BotFather**, send `/newbot` and copy the bot token it gives you.
2. **Apps & integrations → Telegram bot**: paste the token and **Save** (it is encrypted with your encryption key and never shown again), then **Test** to check it.
3. Send any message to your bot. It replies with your Telegram user id. Add that id to **Allowed users**, choose the **default notebook** for things you send, choose whether questions are answered from the whole library or from that notebook, and turn the bot **on**.
4. Start the bot process next to the API, with access to the same database and encryption key:

   ```bash
   make telegram-bot            # or: uv run python -m api.telegram_bot
   ```

   In the Docker image, set `OPEN_NOTEBOOK_TELEGRAM_BOT=true` on the container instead and restart it: supervisord then runs this process next to the API (it is off by default).

   It polls Telegram (no public address or webhook needed) and idles while the bot is off or local-only mode is on.

What you can send:

| Message | What happens |
|---|---|
| A question | Answered from your library or notebook, with numbered sources |
| A link | Added to the default notebook as a source |
| A file or a voice note | Saved and added as a source (up to 20 MB, Telegram's limit); voice notes are transcribed by your speech-to-text model |
| `/notebooks`, `/use 2` | Lists notebooks; picks the notebook for what you send next |
| `/add <text or link>`, `/ask <question>` | Adds or asks explicitly |

Only allowed users are answered; anyone else is told their own user id and nothing more. Messages and files you send pass through Telegram's servers.

**Which account the bot acts as.** Once Open Notebook has [user accounts](../5-CONFIGURATION/security.md), an admin links each allowed Telegram id to an account under **Account for each Telegram user** on the same card. The bot then answers that Telegram user as that account: `/notebooks` lists only the notebooks the account can read, questions are answered only from them, and adding a link or file needs edit rights on the notebook (the new source belongs to that account). An allowed id that is not linked yet is told so politely and nothing else happens; a linked account that is disabled or deleted is refused the same way. Removing an id from **Allowed users** also removes its link. Without accounts (no login, or only the single configured login) the bot works as before, for the whole instance. See [ADR-045](../7-DEVELOPMENT/decisions/ADR-045-jobs-and-bots-act-as-a-user.md).

## Prompt library: share prompts and profiles

**Create → Prompt library** exports and imports **bundles**: JSON files holding your custom transformations, Studio artifact types, podcast speaker and episode profiles, and custom [agents](agents.md).

- **Export**: tick what to include, give the bundle a name and description, and download it. Models are written as hints (provider and model name), never as ids or keys, so a bundle carries no secret and no link to your install.
- **Import**: choose a bundle file. The preview lists each item as new, already present (by name) or invalid. Choose what to do with items already present (skip, replace, or import under a new name), untick anything you don't want, and import. Models are matched by provider and name; when no model matches, the item is imported without one and your default model is used.
- An agent travels with its instructions, allowed tools and step limit, in the same form as **Export** on the Agents page; the notebooks it was limited to stay behind (replacing an agent keeps its notebooks on this install). Check its allowed tools after importing: tool permissions in **Settings → Agent tools** still decide what runs without asking.
- Imported transformations are never applied to new sources by default; turn that on yourself after reading the prompt. Built-in artifact types are not exported and cannot be replaced.
- Read a bundle from someone else before importing it: its prompts are sent to your models when you use them.

A bundle can hold up to 200 items of each kind and must be under 2 MB.

## Related

- [MCP Integration](../5-CONFIGURATION/mcp-integration.md)
- [Security → Apps, widgets and bots](../5-CONFIGURATION/security.md#apps-widgets-and-bots)
- [Transformations](transformations.md) · [Studio and Artifacts](studio-artifacts.md) · [Creating Podcasts](creating-podcasts.md)
