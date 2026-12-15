// App-wide hardening: navigation and pop-up rules for every webContents, the
// permission handlers, and safe opening of external links.

import { app, session, shell, type WebContents } from 'electron';

import { isHttpUrl, isSameOrigin } from '../shared/url';

const ALLOWED_PERMISSIONS = new Set(['clipboard-sanitized-write', 'notifications']);

/** Opens an http(s) URL in the default browser; anything else is refused. */
export function openExternalSafe(url: string): boolean {
  if (!isHttpUrl(url)) return false;
  void shell.openExternal(url).catch(() => undefined);
  return true;
}

export function isLocalPage(url: string): boolean {
  return url.startsWith('file://');
}

/**
 * @param getServerUrl returns the configured server URL ('' when none)
 * @param openInMain loads a same-origin URL in the main window (used for pop-ups)
 */
export function installSecurityHandlers(getServerUrl: () => string, openInMain: (url: string) => void): void {
  const ses = session.defaultSession;

  ses.setPermissionRequestHandler((_wc, permission, callback, details) => {
    const server = getServerUrl();
    const requesting = details.requestingUrl ?? '';
    callback(!!server && ALLOWED_PERMISSIONS.has(permission) && isSameOrigin(requesting, server));
  });

  ses.setPermissionCheckHandler((_wc, permission, requestingOrigin) => {
    const server = getServerUrl();
    return !!server && ALLOWED_PERMISSIONS.has(permission) && isSameOrigin(requestingOrigin, server);
  });

  ses.setDevicePermissionHandler(() => false);

  app.on('web-contents-created', (_event, contents: WebContents) => {
    contents.on('will-attach-webview', (e) => e.preventDefault());

    contents.setWindowOpenHandler(({ url }) => {
      const server = getServerUrl();
      if (server && isSameOrigin(url, server) && !isLocalPage(contents.getURL())) {
        // Keep the web app in one window (and one login session).
        openInMain(url);
        return { action: 'deny' };
      }
      openExternalSafe(url);
      return { action: 'deny' };
    });

    contents.on('will-navigate', (e, url) => {
      const current = contents.getURL();
      if (isLocalPage(current)) {
        // Local pages (setup, overlay) never navigate; links go through IPC.
        e.preventDefault();
        return;
      }
      const server = getServerUrl();
      if (server && isSameOrigin(url, server)) return;
      e.preventDefault();
      openExternalSafe(url);
    });

    contents.on('will-redirect', (e, url) => {
      const server = getServerUrl();
      if (isLocalPage(contents.getURL())) return;
      if (server && !isSameOrigin(url, server)) {
        e.preventDefault();
        openExternalSafe(url);
      }
    });
  });
}
