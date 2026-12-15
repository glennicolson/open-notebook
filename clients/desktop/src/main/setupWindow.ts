// The small settings window (shown on first run and from "Settings…").

import { BrowserWindow } from 'electron';
import path from 'node:path';

import { isLocalFile } from './overlay';

export const setupHtml = () => path.join(__dirname, 'renderer', 'setup.html');

export class SetupWindow {
  private win: BrowserWindow | null = null;

  constructor(private readonly getParent: () => BrowserWindow | null) {}

  get window(): BrowserWindow | null {
    return this.win && !this.win.isDestroyed() ? this.win : null;
  }

  isFrom(url: string): boolean {
    return isLocalFile(url, setupHtml());
  }

  show(): void {
    const existing = this.window;
    if (existing) {
      existing.show();
      existing.focus();
      return;
    }
    const parent = this.getParent();
    const win = new BrowserWindow({
      width: 540,
      height: 640,
      minWidth: 460,
      minHeight: 520,
      show: false,
      title: 'Open Notebook – Settings',
      resizable: true,
      minimizable: false,
      maximizable: false,
      fullscreenable: false,
      ...(parent && parent.isVisible() ? { parent } : {}),
      webPreferences: {
        preload: path.join(__dirname, 'preload-setup.js'),
        contextIsolation: true,
        sandbox: true,
        nodeIntegration: false,
        webSecurity: true,
        webviewTag: false,
      },
    });
    win.setMenuBarVisibility(false);
    win.once('ready-to-show', () => win.show());
    win.on('closed', () => {
      this.win = null;
    });
    void win.loadFile(setupHtml()).catch(() => undefined);
    this.win = win;
  }

  close(): void {
    this.window?.close();
  }
}
