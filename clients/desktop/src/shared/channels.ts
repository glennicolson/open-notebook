// IPC channel names. Overlay channels are only answered for the overlay page and
// setup channels only for the setup page (the main process checks the sender).

export const OverlayChannels = {
  getState: 'overlay:get-state',
  listNotebooks: 'overlay:list-notebooks',
  ask: 'overlay:ask',
  readClipboard: 'overlay:read-clipboard',
  capture: 'overlay:capture',
  openWebPath: 'overlay:open-web-path',
  openExternal: 'overlay:open-external',
  openSettings: 'overlay:open-settings',
  hide: 'overlay:hide',
  shown: 'overlay:shown',
} as const;

export const SetupChannels = {
  getSettings: 'setup:get-settings',
  testConnection: 'setup:test-connection',
  save: 'setup:save',
  close: 'setup:close',
} as const;
