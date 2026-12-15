// The main window: shows the configured server's web app (which has its own login).
// No preload and no Node access for the remote page.

import { BrowserWindow, dialog, screen } from 'electron';
import path from 'node:path';

import type { WindowBounds } from '../shared/settings';
import { isSameOrigin } from '../shared/url';
import type { SettingsStore } from './settingsStore';

export interface MainWindowDeps {
  store: SettingsStore;
  openSettings: () => void;
  iconPath: string;
}

function visibleOnSomeDisplay(b: WindowBounds): boolean {
  return screen.getAllDisplays().some(({ workArea: a }) => {
    const overlapX = Math.min(b.x + b.width, a.x + a.width) - Math.max(b.x, a.x);
    const overlapY = Math.min(b.y + b.height, a.y + a.height) - Math.max(b.y, a.y);
    return overlapX >= 100 && overlapY >= 50;
  });
}

export class MainWindow {
  private win: BrowserWindow | null = null;
  private saveTimer: NodeJS.Timeout | null = null;
  private failDialogOpen = false;

  constructor(private readonly deps: MainWindowDeps) {}

  get window(): BrowserWindow | null {
    return this.win && !this.win.isDestroyed() ? this.win : null;
  }

  /** Creates the window if needed, shows and focuses it. */
  show(): BrowserWindow {
    const existing = this.window;
    if (existing) {
      if (existing.isMinimized()) existing.restore();
      existing.show();
      existing.focus();
      return existing;
    }
    const win = this.create();
    return win;
  }

  /** Loads `url` (must be on the server's origin) in the main window and focuses it. */
  open(url: string): void {
    const server = this.deps.store.get().serverUrl;
    if (!server || !isSameOrigin(url, server)) return;
    const win = this.show();
    void win.loadURL(url).catch(() => undefined);
  }

  reloadServer(): void {
    const server = this.deps.store.get().serverUrl;
    const win = this.window;
    if (win && server) void win.loadURL(server).catch(() => undefined);
  }

  private create(): BrowserWindow {
    const saved = this.deps.store.get().windowBounds;
    const useSaved = saved && visibleOnSomeDisplay(saved);

    const win = new BrowserWindow({
      width: useSaved ? saved.width : 1280,
      height: useSaved ? saved.height : 860,
      ...(useSaved ? { x: saved.x, y: saved.y } : {}),
      minWidth: 640,
      minHeight: 480,
      show: false,
      title: 'Open Notebook',
      icon: process.platform === 'darwin' ? undefined : this.deps.iconPath,
      backgroundColor: '#ffffff',
      webPreferences: {
        contextIsolation: true,
        sandbox: true,
        nodeIntegration: false,
        nodeIntegrationInSubFrames: false,
        webSecurity: true,
        allowRunningInsecureContent: false,
        webviewTag: false,
        spellcheck: true,
        // Deliberately no preload: the remote web app gets no bridge into the app.
      },
    });
    this.win = win;
    if (useSaved && saved.maximized) win.maximize();

    win.once('ready-to-show', () => win.show());
    win.on('resize', () => this.scheduleSaveBounds());
    win.on('move', () => this.scheduleSaveBounds());
    win.on('close', () => this.saveBounds());
    win.on('closed', () => {
      this.win = null;
    });

    win.webContents.on('did-fail-load', (_e, code, description, url, isMainFrame) => {
      if (!isMainFrame || code === -3 /* ABORTED, e.g. a redirect or a new navigation */) return;
      void this.showLoadError(description, url);
    });

    const server = this.deps.store.get().serverUrl;
    if (server) void win.loadURL(server).catch(() => undefined);
    else void win.loadFile(path.join(__dirname, 'renderer', 'blank.html')).catch(() => undefined);
    return win;
  }

  private async showLoadError(description: string, url: string): Promise<void> {
    const win = this.window;
    if (!win || this.failDialogOpen) return;
    if (!win.isVisible()) win.show();
    this.failDialogOpen = true;
    try {
      const { response } = await dialog.showMessageBox(win, {
        type: 'warning',
        message: 'Could not load Open Notebook',
        detail: `${url}\n\n${description}\n\nCheck that the server is running and that the server URL in Settings is right.`,
        buttons: ['Retry', 'Open Settings…', 'Close'],
        defaultId: 0,
        cancelId: 2,
      });
      if (response === 0) this.reloadServer();
      else if (response === 1) this.deps.openSettings();
    } finally {
      this.failDialogOpen = false;
    }
  }

  private scheduleSaveBounds(): void {
    if (this.saveTimer) clearTimeout(this.saveTimer);
    this.saveTimer = setTimeout(() => this.saveBounds(), 800);
  }

  private saveBounds(): void {
    if (this.saveTimer) {
      clearTimeout(this.saveTimer);
      this.saveTimer = null;
    }
    const win = this.window;
    if (!win || win.isMinimized() || win.isFullScreen()) return;
    const maximized = win.isMaximized();
    const b = maximized ? win.getNormalBounds() : win.getBounds();
    try {
      this.deps.store.setWindowBounds({ ...b, maximized });
    } catch {
      /* not fatal */
    }
  }
}
