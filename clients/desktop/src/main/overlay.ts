// The quick-access overlay: a small frameless, always-on-top local page toggled by a
// global shortcut. All network calls it needs go through IPC to the main process.

import { BrowserWindow, globalShortcut, screen } from 'electron';
import path from 'node:path';
import { pathToFileURL } from 'node:url';

import { OverlayChannels } from '../shared/channels';
import type { OverlayMode } from '../shared/types';

const WIDTH = 560;
const HEIGHT = 420;

export const overlayHtml = () => path.join(__dirname, 'renderer', 'overlay.html');

/** True when `url` is the file:// URL of `filePath` (query/hash ignored). */
export function isLocalFile(url: string, filePath: string): boolean {
  try {
    const u = new URL(url);
    return u.protocol === 'file:' && decodeURIComponent(u.pathname) === decodeURIComponent(pathToFileURL(filePath).pathname);
  } catch {
    return false;
  }
}

export class Overlay {
  private win: BrowserWindow | null = null;
  private registered: string | null = null;
  private ready = false;
  private pendingMode: OverlayMode | null = null;

  get window(): BrowserWindow | null {
    return this.win && !this.win.isDestroyed() ? this.win : null;
  }

  private ensure(): BrowserWindow {
    const existing = this.window;
    if (existing) return existing;
    const win = new BrowserWindow({
      width: WIDTH,
      height: HEIGHT,
      show: false,
      frame: false,
      resizable: false,
      minimizable: false,
      maximizable: false,
      fullscreenable: false,
      skipTaskbar: true,
      alwaysOnTop: true,
      title: 'Open Notebook – Quick ask',
      backgroundColor: '#1d1f24',
      webPreferences: {
        preload: path.join(__dirname, 'preload-overlay.js'),
        contextIsolation: true,
        sandbox: true,
        nodeIntegration: false,
        webSecurity: true,
        webviewTag: false,
        spellcheck: true,
      },
    });
    win.setAlwaysOnTop(true, 'floating');
    if (process.platform === 'darwin') win.setVisibleOnAllWorkspaces(true, { visibleOnFullScreen: true });
    win.on('closed', () => {
      this.win = null;
      this.ready = false;
    });
    win.webContents.once('did-finish-load', () => {
      this.ready = true;
      if (this.pendingMode) {
        win.webContents.send(OverlayChannels.shown, this.pendingMode);
        this.pendingMode = null;
      }
    });
    void win.loadFile(overlayHtml()).catch(() => undefined);
    this.win = win;
    return win;
  }

  /** Preloads the page so the first toggle is instant. */
  warmUp(): void {
    this.ensure();
  }

  isFrom(url: string): boolean {
    try {
      return isLocalFile(url, overlayHtml());
    } catch {
      return false;
    }
  }

  show(mode: OverlayMode = 'ask'): void {
    const win = this.ensure();
    const display = screen.getDisplayNearestPoint(screen.getCursorScreenPoint());
    const { x, y, width, height } = display.workArea;
    win.setBounds({
      x: Math.round(x + (width - WIDTH) / 2),
      y: Math.round(y + (height - HEIGHT) / 3),
      width: WIDTH,
      height: HEIGHT,
    });
    win.show();
    win.focus();
    if (this.ready) win.webContents.send(OverlayChannels.shown, mode);
    else this.pendingMode = mode;
  }

  hide(): void {
    const win = this.window;
    if (win?.isVisible()) win.hide();
  }

  toggle(): void {
    const win = this.window;
    if (win?.isVisible() && win.isFocused()) this.hide();
    else this.show('ask');
  }

  /**
   * (Re)registers the global shortcut. Returns an error message when the OS or another
   * app refused it; the overlay then stays reachable from the menu.
   */
  registerHotkey(accelerator: string): string | null {
    if (this.registered) {
      try {
        globalShortcut.unregister(this.registered);
      } catch {
        /* ignore */
      }
      this.registered = null;
    }
    try {
      const ok = globalShortcut.register(accelerator, () => this.toggle());
      if (!ok) return `The shortcut ${accelerator} could not be registered (another app may be using it). Choose another one in Settings; Quick ask is still in the File menu.`;
      this.registered = accelerator;
      return null;
    } catch (err) {
      return `The shortcut ${accelerator} is not valid (${(err as Error).message}).`;
    }
  }

  get hotkey(): string | null {
    return this.registered;
  }
}
