import type { OverlayBridge, SetupBridge } from '../shared/types';

declare global {
  interface Window {
    onOverlay: OverlayBridge;
    onSetup: SetupBridge;
  }
}

export {};
