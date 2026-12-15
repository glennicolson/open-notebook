// Preload for the local overlay page only. Exposes a minimal, typed API; no raw
// ipcRenderer, no Node.

import { contextBridge, ipcRenderer, type IpcRendererEvent } from 'electron';

import { OverlayChannels as C } from '../shared/channels';
import type { OverlayBridge, OverlayMode } from '../shared/types';

const bridge: OverlayBridge = {
  getState: () => ipcRenderer.invoke(C.getState),
  listNotebooks: () => ipcRenderer.invoke(C.listNotebooks),
  ask: (input) => ipcRenderer.invoke(C.ask, { question: String(input.question), notebookId: input.notebookId ?? null }),
  readClipboard: () => ipcRenderer.invoke(C.readClipboard),
  capture: (input) =>
    ipcRenderer.invoke(C.capture, {
      notebookId: String(input.notebookId),
      kind: input.kind === 'url' ? 'url' : 'text',
      content: String(input.content),
      title: String(input.title ?? ''),
    }),
  openWebPath: (webPath) => ipcRenderer.invoke(C.openWebPath, String(webPath)),
  openExternal: (url) => ipcRenderer.invoke(C.openExternal, String(url)),
  openSettings: () => ipcRenderer.invoke(C.openSettings),
  hide: () => ipcRenderer.invoke(C.hide),
  onShow: (listener) => {
    const handler = (_e: IpcRendererEvent, mode: OverlayMode) => listener(mode === 'capture' ? 'capture' : 'ask');
    ipcRenderer.on(C.shown, handler);
    return () => ipcRenderer.removeListener(C.shown, handler);
  },
};

contextBridge.exposeInMainWorld('onOverlay', bridge);
