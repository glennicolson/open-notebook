# Open Notebook Desktop

A small Electron app for a self-hosted Open Notebook server. It shows the existing web
app in a native window and adds what a browser tab cannot: a global quick-ask overlay,
clipboard capture and desktop notifications when long jobs finish.

## Features

- **First-run setup**: server URL (for example `http://localhost:8502` or
  `https://notebook.example.com`; the API port `5055` also works) and an optional access
  key, with a **Test connection** button (`GET /api/clients/ping`).
- **Main window**: loads the web app from your server. Log in there as usual. The app
  remembers the window size and position.
- **Quick-access overlay**: press the global shortcut (default
  `CommandOrControl+Shift+Space`) to open a small floating window on the current display.
  - **Ask**: ask the whole library or one notebook (`POST /api/clients/ask`). The answer
    shows numbered citations `[1]`, `[2]`… that open the cited source or note. They open in
    your default browser, or in the app's main window if you pick that in Settings.
  - **Capture clipboard**: reads the clipboard, works out whether it holds a URL or text,
    and adds it to the notebook you choose, with an optional title
    (`POST /api/clients/capture`).
  - Press `Esc` to hide the overlay.
- **Notifications**: every 45 s the app checks `GET /api/clients/activity` and notifies
  you when a podcast, a source or a studio artifact finishes or fails. Clicking a
  notification opens the item in the main window. Jobs that finished before the app started
  are not announced. You can turn notifications off in Settings.
- **Native menu**: Reload, Home, Back/Forward, Zoom, Open in Browser, Settings…, Quick Ask,
  Capture Clipboard, Check Connection and a **Start at Login** checkbox (macOS and Windows;
  it uses `app.setLoginItemSettings`).
- **Single instance**: starting the app a second time focuses the running one.

No tray icon: on macOS the app stays in the Dock when its windows are closed, like other
Mac apps.

## Requirements

- Node.js 22.12 or later and npm (everything is installed locally in this folder).
- An Open Notebook server that has the `/api/clients/*` endpoints.

## Commands

```bash
npm install          # install dev dependencies (Electron, esbuild, TypeScript, vitest, electron-builder)
npm run dev          # build, then start the app with Electron (downloads the Electron binary on first run)
npm run build        # bundle main, preloads and renderers into dist/ with esbuild
npm run typecheck    # tsc --noEmit for main + preloads (Node) and the renderers (DOM)
npm test             # vitest unit tests for the pure logic in src/shared
npm run package      # unsigned app for the current OS in release/ (electron-builder --dir)
npm run icon         # regenerate assets/icon.png (drawn in code, no downloads)
```

`npm run package` on macOS produces `release/mac-arm64/Open Notebook.app` (or
`release/mac/` on Intel Macs). Windows and Linux produce an unpacked folder in `release/`.

## Settings

Settings live in `settings.json` in the app's user-data folder:

| OS      | Path                                                    |
| ------- | ------------------------------------------------------- |
| macOS   | `~/Library/Application Support/Open Notebook/settings.json` |
| Windows | `%APPDATA%\Open Notebook\settings.json`                 |
| Linux   | `~/.config/Open Notebook/settings.json`                 |

**Help › Show Settings File** opens the folder. The file is written with `0600`
permissions (readable only by your user account). Change settings with **Settings…**
(`Cmd+,` / `Ctrl+,`).

**Access key**: when the operating system offers secure storage (the macOS Keychain,
Windows DPAPI, or a Linux keyring through libsecret or KWallet), the key is encrypted with
Electron `safeStorage` and only the encrypted blob goes into `settings.json`. Otherwise
the key is stored in plain text in that file, and the Settings window warns you. The key
is never shown again after saving, and it is never sent to the web page or the overlay.

**Shortcut**: click the shortcut field and press the keys you want, or type an
[Electron accelerator](https://www.electronjs.org/docs/latest/api/accelerator) such as
`Alt+Space`. If another app already uses the shortcut, the app tells you and keeps
working. Quick Ask is still in the File menu.

## Security model

- **Remote web app (main window)**: `contextIsolation: true`, `sandbox: true`,
  `nodeIntegration: false`, `webviewTag: false`, and **no preload**, so the page has no
  bridge into the app.
- **Navigation**: the main window may only navigate within the server's origin. Links to
  other origins (`will-navigate`, `will-redirect`, `window.open`, `target=_blank`) open in
  the default browser, and only `http:`/`https:` URLs are ever passed to
  `shell.openExternal`. Same-origin pop-ups load in the main window. `<webview>` is
  blocked.
- **Permissions**: a session permission handler denies everything except
  `clipboard-sanitized-write` and `notifications`, and allows those two only for the
  server's origin. Device access (USB, HID, serial) is denied.
- **Local pages (setup and overlay)** are `file://` pages with a strict
  Content-Security-Policy (`default-src 'none'; script-src 'self'`). They run sandboxed
  with context isolation, and their preloads expose a minimal typed API through
  `contextBridge` instead of raw `ipcRenderer`. The main process only answers IPC from
  the top frame of the expected local page, and it validates every argument again.
- **Network**: all HTTP calls run in the main process (Node `fetch`) and send
  `Authorization: Bearer <access key>`. They have timeouts (180 s to ask, 60 s to
  capture, 10–15 s for the rest) and do not follow redirects, so the key only goes to
  the configured server. The setup window's connection test sends the saved key only to
  the server it was saved for. The app gives clear messages for 401 (key missing,
  invalid or revoked), 429 (it respects `Retry-After`), timeouts and network errors.
- **Rendering**: answers, titles and clipboard text are untrusted. They are parsed into
  plain data (`src/shared/citations.ts`) and rendered with `textContent` and DOM nodes,
  never with `innerHTML`. Citation links open only `${server}${web_path}` URLs that stay
  on the server's origin.
- The app sends no telemetry and contacts no host other than your server.

## Code layout

```text
src/main/        Electron main process: windows, menu, IPC, HTTP client, settings, notifications
src/preload/     contextBridge preloads for the overlay and setup pages
src/renderer/    overlay and setup page logic (DOM only)
src/shared/      pure logic shared by everything above and covered by the unit tests
static/          HTML and CSS for the local pages
scripts/         esbuild build script and the icon generator
test/            vitest unit tests
```

## Signing, notarisation and installers (not done)

The packaged app is **unsigned**: `mac.identity` is `null`, and electron-builder builds
only an unpacked `--dir` target. To build distributable installers (DMG, NSIS, AppImage),
the owner needs to:

- set a real `appId` in `package.json` (it is currently the placeholder
  `com.example.opennotebook.desktop`);
- sign and notarise the macOS app with an Apple Developer ID certificate and an
  Apple ID or API key;
- sign the Windows build with a code-signing certificate;
- consider turning on Electron fuses (for example `runAsNode: false` and
  `onlyLoadAppFromAsar: true`) once the app is signed.

On macOS, an unsigned app may make the Keychain ask for permission again after each
rebuild, when it reads the encrypted access key. Gatekeeper also blocks the first launch
of a downloaded unsigned app: right-click the app and choose **Open**.
