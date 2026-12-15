# Open Notebook browser extension

A Manifest V3 extension for **Chrome / Edge** (116+) and **Firefox** (128+) that connects the browser
to your self-hosted Open Notebook server.

## What it does

- **Toolbar popup**: save the current page (as a URL source) or the text you selected on it (as a
  text source, with the page URL and title) to a notebook you pick. The notebook you pick is
  remembered. Tracking parameters (`utm_*`, `fbclid`, `gclid`, ...) and `#fragments` are removed
  from page URLs before saving.
- **Context menu "Add to Open Notebook"** on pages, selections and links:
  - selection: saved as a text source (with page URL and title)
  - link: the link target is saved as a URL source
  - page: the page is saved as a URL source

  It uses the last notebook picked in the popup. The result shows as a notification (click it to
  open the new source in Open Notebook) and as a short badge on the toolbar button (✓ or !).
- **Chat panel** (Chrome/Edge side panel, Firefox sidebar): ask the whole library or one notebook.
  Answers are rendered from Markdown safely (no HTML from the server is ever interpreted), each
  `[source:...]` / `[note:...]` marker becomes a numbered link (`[1]`, `[2]`, ...) that opens the
  item in Open Notebook, and a numbered source list sits under every answer. The last 10 questions
  and answers are kept in the panel (stored locally in the extension; "Clear history" removes them).
  "Copy" copies an answer as plain text with its numbered sources. Ctrl+Enter (Cmd+Enter) sends.
- **Options page**: server URL, access key, "Test connection".

Server endpoints used: `GET /api/clients/ping`, `GET /api/notebooks`, `POST /api/clients/capture`
and `POST /api/clients/ask`. All requests send `Authorization: Bearer <access key>`, time out after
180 s (ask) or less (other calls), and turn failures into clear messages: invalid/revoked key (401),
rate limiting (429, with the `Retry-After` wait), server errors and "cannot reach the server".

## Build

Requires Node.js 18+ (nothing is installed globally).

```sh
npm install
npm run typecheck   # tsc --noEmit
npm test            # vitest: URL normalisation, citations, Markdown escaping, API errors, manifests
npm run build       # -> dist/chrome/ and dist/firefox/
npm run zip         # build, then dist/open-notebook-chrome.zip and dist/open-notebook-firefox.zip
```

The build bundles TypeScript with esbuild, generates one manifest per browser from
`src/manifest.ts` (Chrome: service worker + `side_panel`; Firefox: background script +
`sidebar_action` + `browser_specific_settings.gecko`), and draws the PNG icons in code
(`scripts/icons.mjs`), so there are no binary assets in the repository.

## Load it unpacked

**Chrome / Edge**

1. Run `npm run build`.
2. Open `chrome://extensions` (Edge: `edge://extensions`).
3. Turn on **Developer mode**.
4. Click **Load unpacked** and choose the `dist/chrome` folder.

**Firefox**

1. Run `npm run build`.
2. Open `about:debugging`, then **This Firefox**.
3. Click **Load Temporary Add-on...** and choose `dist/firefox/manifest.json`.

A temporary add-on is removed when Firefox restarts. Installing it permanently needs a signed build
from addons.mozilla.org (see below).

## Configure

The options page opens after installing (or right-click the toolbar button > Options).

1. **Server URL**: the address of your Open Notebook web app, for example
   `https://notebook.example.com` or `http://localhost:8502`. The API origin
   (`http://localhost:5055`) works too. A missing scheme is added (`http://` for localhost and IP
   addresses, `https://` otherwise); trailing slashes and a trailing `/api` are removed.
2. **Access key**: create one in Open Notebook under Settings > Access keys (`onk_...`). Leave it
   empty if your server has no login. After saving, the key is never shown again; the page only says
   that a key is saved. Leave the field empty when saving to keep the stored key; use "Remove key" to
   delete it.
3. Click **Save**. The browser asks to allow access to that server; accept. The extension then tests
   the connection (ping + notebook list). "Test connection" repeats the test at any time.

## Permissions

| Permission | Why |
|---|---|
| `storage` | Server URL, access key, last notebook and chat history, in `storage.local` (this browser only, never synced) |
| `contextMenus` | The "Add to Open Notebook" menu |
| `activeTab` | Read the current tab's URL/title and selection, only after you click the toolbar button or the menu |
| `scripting` | Run a one-line function in the current tab that returns the selected text (with line breaks). No content script is installed on any page |
| `notifications` | Show the result of a context-menu capture |
| `sidePanel` (Chrome/Edge only) | The chat side panel. Firefox uses `sidebar_action`, which needs no permission |
| optional host access | Declared as `optional_host_permissions: ["http://*/*", "https://*/*"]`, but **nothing is granted at install**. Saving the options requests access to exactly the configured server's host (e.g. `https://notebook.example.com/*`); access to the previously configured host is removed when you change servers |

Notes:

- The host permission is requested without a port (`http://localhost/*`, not
  `http://localhost:8502/*`) because Firefox does not accept ports in match patterns; it therefore
  covers every port of that one host.
- All network requests are made from the extension's own pages and background script, never from
  a content script. There is no telemetry and no other host is contacted.
- Citation and capture links only ever point at the configured server (absolute URLs returned by
  the server are ignored).

## Store publication

Not done. Publishing to the Chrome Web Store, Microsoft Edge Add-ons or addons.mozilla.org needs the
owner's own developer accounts (and, for Firefox, a final add-on ID in place of the placeholder
`open-notebook@example.org` in `src/manifest.ts`). `npm run zip` produces the upload packages.

## Limitations

- The chat panel uses the one-shot `POST /api/clients/ask` endpoint (no streaming); progress is
  shown as elapsed seconds and a Stop button cancels the request.
- The Markdown renderer is deliberately small: paragraphs, headings, lists (with nesting), quotes,
  code, tables, bold/italic, links and bare URLs. Images are shown as their alt text and never loaded.
- The context menu always uses the last notebook picked in the popup.
- On pages where browsers forbid script injection (browser settings pages, extension stores, some
  PDF viewers) the selection cannot be read; the context menu then falls back to the browser's
  selection text, and such pages cannot be saved as URL sources unless they are http(s).
- English only (`_locales/en`).

## Layout

```
src/manifest.ts          manifest generator (both browsers)
src/background.ts        context menu, notifications, badge
src/popup/               toolbar popup
src/sidepanel/           chat panel (Chrome side panel / Firefox sidebar)
src/options/             options page
src/lib/                 API client, URL helpers, citations, Markdown parser, DOM renderer, storage
static/_locales/en/      messages.json
scripts/build.mjs        esbuild bundling, manifests, icons
scripts/zip.mjs          zips dist/<browser> (fflate, no system zip)
test/                    vitest unit tests
```
