// Native application menu.

import { app, Menu, type MenuItemConstructorOptions } from 'electron';

export interface MenuActions {
  openSettings: () => void;
  quickAsk: () => void;
  captureClipboard: () => void;
  openInBrowser: () => void;
  checkConnection: () => void;
  reload: () => void;
  goBack: () => void;
  goForward: () => void;
  goHome: () => void;
  showSettingsFile: () => void;
  about: () => void;
  hotkey: () => string | null;
}

export function loginItemSupported(): boolean {
  return process.platform === 'darwin' || process.platform === 'win32';
}

function startAtLoginItem(rebuild: () => void): MenuItemConstructorOptions {
  const supported = loginItemSupported();
  return {
    label: 'Start at Login',
    type: 'checkbox',
    enabled: supported,
    checked: supported ? app.getLoginItemSettings().openAtLogin : false,
    click: (item) => {
      app.setLoginItemSettings({ openAtLogin: item.checked });
      rebuild();
    },
  };
}

export function buildMenu(a: MenuActions): void {
  const isMac = process.platform === 'darwin';
  const rebuild = () => buildMenu(a);
  const hotkey = a.hotkey();

  const settingsItem: MenuItemConstructorOptions = {
    label: 'Settings…',
    accelerator: 'CommandOrControl+,',
    click: a.openSettings,
  };

  const template: MenuItemConstructorOptions[] = [];

  if (isMac) {
    template.push({
      label: app.name,
      submenu: [
        { label: `About ${app.name}`, click: a.about },
        { type: 'separator' },
        settingsItem,
        startAtLoginItem(rebuild),
        { type: 'separator' },
        { role: 'services' },
        { type: 'separator' },
        { role: 'hide' },
        { role: 'hideOthers' },
        { role: 'unhide' },
        { type: 'separator' },
        { role: 'quit' },
      ],
    });
  }

  template.push({
    label: 'File',
    submenu: [
      {
        // The global shortcut is registered separately; this only shows it as a hint.
        label: hotkey ? `Quick Ask… (${hotkey.replace('CommandOrControl', isMac ? 'Cmd' : 'Ctrl')})` : 'Quick Ask…',
        click: a.quickAsk,
      },
      { label: 'Capture Clipboard…', click: a.captureClipboard },
      { type: 'separator' },
      { label: 'Open in Browser', accelerator: 'CommandOrControl+Shift+O', click: a.openInBrowser },
      { label: 'Check Connection', click: a.checkConnection },
      ...(isMac
        ? ([{ type: 'separator' }, { role: 'close' }] as MenuItemConstructorOptions[])
        : ([
            { type: 'separator' },
            settingsItem,
            startAtLoginItem(rebuild),
            { type: 'separator' },
            { role: 'quit' },
          ] as MenuItemConstructorOptions[])),
    ],
  });

  template.push({ role: 'editMenu' });

  template.push({
    label: 'View',
    submenu: [
      { label: 'Reload', accelerator: 'CommandOrControl+R', click: a.reload },
      { label: 'Home', accelerator: 'CommandOrControl+Shift+H', click: a.goHome },
      { label: 'Back', accelerator: isMac ? 'Command+[' : 'Alt+Left', click: a.goBack },
      { label: 'Forward', accelerator: isMac ? 'Command+]' : 'Alt+Right', click: a.goForward },
      { type: 'separator' },
      { role: 'resetZoom' },
      { role: 'zoomIn' },
      { role: 'zoomOut' },
      { type: 'separator' },
      { role: 'togglefullscreen' },
      { type: 'separator' },
      { role: 'toggleDevTools' },
    ],
  });

  template.push({ role: 'windowMenu' });

  template.push({
    role: 'help',
    submenu: [
      { label: 'Show Settings File', click: a.showSettingsFile },
      ...(isMac ? [] : ([{ label: `About ${app.name}`, click: a.about }] as MenuItemConstructorOptions[])),
    ],
  });

  Menu.setApplicationMenu(Menu.buildFromTemplate(template));
}
