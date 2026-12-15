// Preload for the local setup (settings) page only.

import { contextBridge, ipcRenderer } from 'electron';

import { SetupChannels as C } from '../shared/channels';
import type { SetupBridge } from '../shared/types';

const bridge: SetupBridge = {
  getSettings: () => ipcRenderer.invoke(C.getSettings),
  testConnection: (input) =>
    ipcRenderer.invoke(C.testConnection, {
      serverUrl: String(input.serverUrl),
      ...(typeof input.accessKey === 'string' ? { accessKey: input.accessKey } : {}),
    }),
  save: (input) =>
    ipcRenderer.invoke(C.save, {
      serverUrl: String(input.serverUrl),
      ...(input.accessKey === undefined ? {} : { accessKey: input.accessKey === null ? null : String(input.accessKey) }),
      hotkey: String(input.hotkey),
      notificationsEnabled: input.notificationsEnabled === true,
      citationTarget: input.citationTarget === 'window' ? 'window' : 'browser',
    }),
  close: () => ipcRenderer.invoke(C.close),
};

contextBridge.exposeInMainWorld('onSetup', bridge);
