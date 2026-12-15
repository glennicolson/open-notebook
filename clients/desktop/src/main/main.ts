// Entry point of the Electron main process.

import {
  app,
  BrowserWindow,
  clipboard,
  dialog,
  globalShortcut,
  ipcMain,
  Notification,
  shell,
  type IpcMainInvokeEvent,
} from 'electron';
import path from 'node:path';

import { buildCaptureBody, classifyClipboard } from '../shared/capture';
import { OverlayChannels, SetupChannels } from '../shared/channels';
import { validateSaveInput } from '../shared/settings';
import type {
  AskInput,
  BridgeError,
  CaptureInput,
  OverlayState,
  Result,
  SaveSettingsInput,
  SaveSettingsResult,
  TestConnectionInput,
} from '../shared/types';
import { isSameOrigin, normalizeServerUrl, webUrl } from '../shared/url';
import * as api from './api';
import { MainWindow } from './mainWindow';
import { buildMenu } from './menu';
import { ActivityPoller } from './notifications';
import { Overlay } from './overlay';
import { installSecurityHandlers, openExternalSafe } from './security';
import { SettingsStore } from './settingsStore';
import { SetupWindow } from './setupWindow';

const APP_ID = 'com.example.opennotebook.desktop';
const iconPath = path.join(__dirname, '..', 'assets', 'icon.png');

if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  start();
}

function start(): void {
  let store: SettingsStore;
  const overlay = new Overlay();
  let mainWindow: MainWindow;
  let setup: SetupWindow;
  let poller: ActivityPoller;

  const connection = async (): Promise<api.Connection> => ({ serverUrl: store.get().serverUrl, accessKey: await store.accessKey() });
  const fail = (kind: BridgeError['kind'], message: string): Result<never> => ({ ok: false, error: { kind, message } });

  const openSettings = () => {
    overlay.hide();
    setup.show();
  };

  const showError = (message: string, detail?: string) => {
    const parent = mainWindow.window;
    const opts = { type: 'error' as const, message, detail };
    void (parent ? dialog.showMessageBox(parent, opts) : dialog.showMessageBox(opts));
  };

  const registerHotkey = (): string | null => overlay.registerHotkey(store.get().hotkey);

  const rebuildMenu = () =>
    buildMenu({
      openSettings,
      quickAsk: () => overlay.show('ask'),
      captureClipboard: () => overlay.show('capture'),
      openInBrowser: () => {
        const server = store.get().serverUrl;
        if (!server) return openSettings();
        const current = mainWindow.window?.webContents.getURL() ?? '';
        openExternalSafe(current && isSameOrigin(current, server) ? current : server);
      },
      checkConnection: () => void checkConnection(),
      reload: () => {
        const wc = BrowserWindow.getFocusedWindow()?.webContents ?? mainWindow.window?.webContents;
        wc?.reload();
      },
      goBack: () => {
        const h = mainWindow.window?.webContents.navigationHistory;
        if (h?.canGoBack()) h.goBack();
      },
      goForward: () => {
        const h = mainWindow.window?.webContents.navigationHistory;
        if (h?.canGoForward()) h.goForward();
      },
      goHome: () => {
        const server = store.get().serverUrl;
        if (server) mainWindow.open(server);
        else openSettings();
      },
      showSettingsFile: () => shell.showItemInFolder(store.file),
      about: () =>
        void dialog.showMessageBox({
          type: 'info',
          message: `${app.name} ${app.getVersion()}`,
          detail: `Desktop app for a self-hosted Open Notebook server.\nElectron ${process.versions.electron} · Chromium ${process.versions.chrome} · Node ${process.versions.node}`,
          icon: iconPath,
        }),
      hotkey: () => overlay.hotkey,
    });

  async function checkConnection(): Promise<void> {
    const conn = await connection();
    if (!conn.serverUrl) return openSettings();
    const r = await api.ping(conn);
    const parent = mainWindow.window;
    const opts = r.ok
      ? {
          type: 'info' as const,
          message: 'Connected to Open Notebook',
          detail: `${conn.serverUrl}\nAPI version ${r.data.api_version ?? 'unknown'}${conn.accessKey ? '' : '\nNo access key is set.'}`,
        }
      : { type: 'error' as const, message: 'Connection failed', detail: `${conn.serverUrl}\n\n${r.error.message}` };
    void (parent ? dialog.showMessageBox(parent, opts) : dialog.showMessageBox(opts));
  }

  // ---- IPC ------------------------------------------------------------------

  // Only the top frame of our own local pages may call these handlers.
  const fromOverlay = (e: IpcMainInvokeEvent) =>
    !!e.senderFrame && e.senderFrame.parent === null && overlay.isFrom(e.senderFrame.url);
  const fromSetup = (e: IpcMainInvokeEvent) =>
    !!e.senderFrame && e.senderFrame.parent === null && setup.isFrom(e.senderFrame.url);

  function handleOverlay<A extends unknown[], R>(channel: string, fn: (...args: A) => R | Promise<R>) {
    ipcMain.handle(channel, (e, ...args: unknown[]) => {
      if (!fromOverlay(e)) throw new Error('Unauthorised IPC sender');
      return fn(...(args as A));
    });
  }
  function handleSetup<A extends unknown[], R>(channel: string, fn: (...args: A) => R | Promise<R>) {
    ipcMain.handle(channel, (e, ...args: unknown[]) => {
      if (!fromSetup(e)) throw new Error('Unauthorised IPC sender');
      return fn(...(args as A));
    });
  }

  function registerIpc(): void {
    handleOverlay(OverlayChannels.getState, (): OverlayState => ({
      configured: store.configured,
      serverUrl: store.get().serverUrl,
      lastNotebookId: store.get().lastNotebookId ?? null,
    }));

    handleOverlay(OverlayChannels.listNotebooks, async () => api.listNotebooks(await connection()));

    handleOverlay(OverlayChannels.ask, async (input: AskInput) => {
      const question = typeof input?.question === 'string' ? input.question.trim() : '';
      if (!question) return fail('invalid', 'Type a question first.');
      if (question.length > 4000) return fail('invalid', 'The question is too long (4,000 characters at most).');
      const notebookId = typeof input.notebookId === 'string' && input.notebookId ? input.notebookId : null;
      store.setLastNotebook(notebookId);
      return api.ask(await connection(), question, notebookId);
    });

    handleOverlay(OverlayChannels.readClipboard, async () => {
      let text = '';
      try {
        text = await clipboard.readText();
      } catch {
        /* unreadable clipboard counts as empty */
      }
      return classifyClipboard(text);
    });

    handleOverlay(OverlayChannels.capture, async (input: CaptureInput) => {
      const built = buildCaptureBody(input);
      if (!built.ok) return fail('invalid', built.error);
      store.setLastNotebook(built.body.notebook_id);
      return api.capture(await connection(), built.body);
    });

    handleOverlay(OverlayChannels.openWebPath, (webPath: string) => {
      const server = store.get().serverUrl;
      const url = server ? webUrl(server, webPath) : null;
      if (!url) return false;
      if (store.get().citationTarget === 'window') {
        overlay.hide();
        mainWindow.open(url);
        return true;
      }
      return openExternalSafe(url);
    });

    handleOverlay(OverlayChannels.openExternal, (url: string) => (typeof url === 'string' ? openExternalSafe(url) : false));
    handleOverlay(OverlayChannels.openSettings, () => openSettings());
    handleOverlay(OverlayChannels.hide, () => overlay.hide());

    handleSetup(SetupChannels.getSettings, () => store.publicView());

    handleSetup(SetupChannels.testConnection, async (input: TestConnectionInput) => {
      const n = normalizeServerUrl(typeof input?.serverUrl === 'string' ? input.serverUrl : '');
      if (!n.ok) return fail('invalid', n.error);
      let key: string | null;
      if (typeof input.accessKey === 'string') key = input.accessKey.trim() || null;
      else {
        // Only send the saved key to the server it was saved for.
        const saved = store.get().serverUrl;
        key = saved && isSameOrigin(saved, n.url) ? await store.accessKey() : null;
      }
      return api.ping({ serverUrl: n.url, accessKey: key });
    });

    handleSetup(SetupChannels.save, async (input: SaveSettingsInput): Promise<Result<SaveSettingsResult>> => {
      const v = validateSaveInput(input);
      if (!v.ok) return fail('invalid', v.error);
      const before = store.get();
      let warnings: string[];
      try {
        warnings = await store.applySave(v.value);
      } catch (err) {
        return fail('config', `Could not write ${store.file}: ${(err as Error).message}`);
      }
      const after = store.get();

      if (after.hotkey !== before.hotkey || overlay.hotkey !== after.hotkey) {
        const hotkeyError = registerHotkey();
        if (hotkeyError) warnings.push(hotkeyError);
      }
      poller.restart();
      rebuildMenu();
      if (after.serverUrl !== before.serverUrl) {
        if (mainWindow.window) mainWindow.reloadServer();
        mainWindow.show(); // creates and loads the window on first setup
      }
      return { ok: true, data: { settings: await store.publicView(), warnings } };
    });

    handleSetup(SetupChannels.close, () => setup.close());
  }

  // ---- lifecycle --------------------------------------------------------------

  app.on('second-instance', () => {
    if (store?.configured) mainWindow.show();
    else setup?.show();
  });

  app.whenReady().then(() => {
    if (process.platform === 'win32') app.setAppUserModelId(APP_ID);

    store = new SettingsStore();
    store.load();

    mainWindow = new MainWindow({ store, openSettings, iconPath });
    setup = new SetupWindow(() => mainWindow.window);
    poller = new ActivityPoller({
      connection,
      serverUrl: () => store.get().serverUrl,
      enabled: () => store.get().notificationsEnabled,
      openInMain: (url) => mainWindow.open(url),
    });

    installSecurityHandlers(() => store.get().serverUrl, (url) => mainWindow.open(url));
    registerIpc();

    const hotkeyError = registerHotkey();
    rebuildMenu();

    if (store.configured) {
      mainWindow.show();
      poller.restart();
    } else {
      setup.show();
    }

    if (hotkeyError) {
      if (Notification.isSupported()) new Notification({ title: 'Open Notebook', body: hotkeyError }).show();
      else console.warn(`[hotkey] ${hotkeyError}`);
    }

    // Load the overlay page in the background so the first hotkey press is instant.
    setTimeout(() => overlay.warmUp(), 1500);

    app.on('activate', () => {
      if (store.configured) mainWindow.show();
      else setup.show();
    });
  }).catch((err: unknown) => {
    showError('Open Notebook failed to start', String(err));
  });

  // The hidden overlay window keeps "window-all-closed" from firing, so quit
  // explicitly on Windows/Linux once only the overlay is left. (A main window that
  // is still loading counts as open even though it is not visible yet.)
  app.on('browser-window-created', (_e, win) => {
    win.on('closed', () => {
      if (process.platform === 'darwin') return;
      const others = BrowserWindow.getAllWindows().filter((w) => !w.isDestroyed() && w !== overlay.window);
      if (others.length === 0) app.quit();
    });
  });

  app.on('window-all-closed', () => {
    if (process.platform !== 'darwin') app.quit();
  });

  app.on('will-quit', () => {
    poller?.stop();
    globalShortcut.unregisterAll();
  });
}
