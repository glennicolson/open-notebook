# Open Notebook for Obsidian

An Obsidian plugin for your self-hosted [Open Notebook](../../README.md) server. With it you can:

- send the current note, or a whole folder, to a notebook as text sources,
- ask your whole library or one notebook a question from a sidebar panel and get an answer with numbered citations,
- pull a notebook's notes and finished Studio outputs into your vault as Markdown.

It only talks to the server you configure. There is no telemetry and no third-party service.

## Install (manual)

The plugin is not listed in Obsidian's community-plugin directory. Listing it needs a submission by the project owner, so for now you install it by hand:

1. Build it (see [Development](#development)) or take `main.js`, `manifest.json` and `styles.css` from a release.
2. Create the folder `<your vault>/.obsidian/plugins/open-notebook/`.
3. Copy `main.js`, `manifest.json` and `styles.css` into that folder.
4. In Obsidian, open **Settings → Community plugins**, turn off Restricted mode if needed, click the reload button and enable **Open Notebook**.

## Settings

| Setting | What it does |
|---|---|
| Server URL | Your Open Notebook web app, e.g. `https://notebook.example.com` or `http://localhost:8502`. The bare API address (`http://localhost:5055`) works too. Trailing slashes and a trailing `/api` are removed. |
| Access key | Create one in Open Notebook under **Settings → Access keys** (it starts with `onk_`). It is saved in this plugin's `data.json` inside your vault's `.obsidian` folder and is never displayed again; type a new key to replace it, or use the bin button to forget it. If your server has no login, leave it empty. |
| Test connection | Calls `GET /api/clients/ping` and reports the result. |
| Default notebook | Loaded from the server. Preselected (listed first) in the notebook picker. |
| Folder for pulled notebooks | Where **Pull notebook into vault** writes. Default: `Open Notebook`. |

Because the access key is stored in `data.json`, do not sync or share the `.obsidian/plugins/open-notebook/` folder with people who should not have it.

## Commands

Open the command palette (Ctrl/Cmd+P) and type "Open Notebook".

| Command | What it does |
|---|---|
| **Send current note to notebook** | Sends the note body (frontmatter removed) as a text source titled with the note's name. A fuzzy picker asks for the notebook; the default notebook is preselected. Also in the file menu of a note: **Send note to Open Notebook**. |
| **Send folder of current note to notebook** | Sends every `.md` note in the folder of the active note, including sub-folders, one after another, with a progress notice. Also in the file explorer's folder menu: **Send folder to Open Notebook**. Folders with more than 200 notes are refused; empty notes are skipped. The run stops early if the key is rejected or the server can't be reached. |
| **Ask Open Notebook** | Opens the chat panel in the right sidebar (also the ribbon icon). Choose the scope (whole library or one notebook), type a question and press **Ask** or Ctrl/Cmd+Enter. Answers can take up to a few minutes; the panel shows elapsed time. |
| **Pull notebook into vault** | Writes the notebook's notes to `<folder>/<notebook>/Notes/` and its completed Studio outputs (Markdown export) to `<folder>/<notebook>/Studio/`. |

### Answers and citations

The server marks citations in the answer as `[source:…]` or `[note:…]`. The plugin turns each one into a numbered link such as `[1]` that opens the item in Open Notebook in your browser, and lists the numbered sources under the answer. Two buttons sit under the answer:

- **Copy answer as Markdown (with citations)**: the answer, numbered links and a **Sources** list as plain Markdown.
- **Insert into current note**: the same Markdown, inserted at the cursor of the note you last edited.

The numbers are written as `[\[1\]](https://…)` so Obsidian does not read `[[1]]` as a wiki link.

### Pulled files

Each pulled file starts with frontmatter like this:

```yaml
---
open_notebook_id: "note:abc123"
notebook: "Research"
title: "Reading list"
type: "note"
updated: "2026-12-15T10:00:00Z"
source_url: "https://notebook.example.com/notebooks/notebook%3Aabc"
---
```

File names come from the titles, with characters that are not allowed in file names or links removed. The plugin only overwrites a file in those folders when it carries the same `open_notebook_id`, so pulling again updates earlier pulls (and replaces local edits made to them). Any other file with the same name is left alone and the new file gets a ` (2)` suffix. When pulling finishes, a notice reports how many files were created, updated, unchanged or failed.

## Errors

- **401**: the access key is missing, invalid or revoked. Set a new one in settings.
- **429**: the server is rate limiting. The plugin waits and retries by itself when the server's `Retry-After` is 60 seconds or less; otherwise it tells you how long to wait.
- **Network errors**: the notice names the server URL it tried.

All HTTP goes through Obsidian's `requestUrl`, so CORS settings on the server do not matter.

## Development

```sh
npm install
npm run typecheck   # tsc --noEmit
npm test            # vitest: pure helpers in src/helpers.ts
npm run build       # type-check, then bundle main.ts into main.js (production)
npm run dev         # rebuild on change
```

For a quick test loop, symlink this folder to `<test vault>/.obsidian/plugins/open-notebook` and run `npm run dev`.

Layout:

- `main.ts`: plugin entry, commands, send and pull flows
- `src/api.ts`: HTTP client (Bearer auth, timeouts, 429 handling)
- `src/chat-view.ts`: sidebar chat view
- `src/settings.ts`: settings tab
- `src/notebook-modal.ts`: fuzzy notebook picker
- `src/pull.ts`: pull notebook into vault (never overwrites user files)
- `src/helpers.ts`: pure helpers with no `obsidian` import (citation links, file names, frontmatter, URLs, errors), covered by `tests/`
