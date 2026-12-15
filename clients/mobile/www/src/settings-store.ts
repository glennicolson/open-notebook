// Where the server URL and access key live.
//
// - The server URL is kept in @capacitor/preferences.
// - On iOS and Android the access key is NOT put in Preferences: it goes to the
//   native SharedConfig plugin (iOS: Keychain item shared with the share
//   extension through the App Group; Android: private SharedPreferences read by
//   ShareActivity). SharedConfig also gets a copy of the server URL, because the
//   share extension cannot read Capacitor's Preferences store.
// - In a desktop browser (development only) the key falls back to Preferences
//   (localStorage).

import { Capacitor, registerPlugin } from '@capacitor/core';
import { Preferences } from '@capacitor/preferences';

export interface SharedConfigPlugin {
  save(options: { serverUrl: string; accessKey: string }): Promise<void>;
  load(): Promise<{ serverUrl?: string; accessKey?: string }>;
  clear(): Promise<void>;
  /** Returns and clears a pending launch action, e.g. "settings" from the home-screen shortcut. */
  consumeLaunchAction(): Promise<{ action?: string }>;
}

export const SharedConfig = registerPlugin<SharedConfigPlugin>('SharedConfig');

export interface Settings {
  serverUrl: string;
  accessKey: string;
}

const SERVER_URL = 'serverUrl';
const ACCESS_KEY_WEB = 'accessKey';

const isNative = (): boolean => Capacitor.isNativePlatform();

export async function loadSettings(): Promise<Settings | null> {
  const { value: serverUrl } = await Preferences.get({ key: SERVER_URL });
  if (isNative()) {
    const shared = await SharedConfig.load().catch(() => ({}) as { serverUrl?: string; accessKey?: string });
    const url = serverUrl ?? shared.serverUrl;
    if (!url) return null;
    return { serverUrl: url, accessKey: shared.accessKey ?? '' };
  }
  if (!serverUrl) return null;
  const { value: key } = await Preferences.get({ key: ACCESS_KEY_WEB });
  return { serverUrl, accessKey: key ?? '' };
}

export async function saveSettings(settings: Settings): Promise<void> {
  await Preferences.set({ key: SERVER_URL, value: settings.serverUrl });
  if (isNative()) {
    await SharedConfig.save({ serverUrl: settings.serverUrl, accessKey: settings.accessKey });
  } else if (settings.accessKey) {
    await Preferences.set({ key: ACCESS_KEY_WEB, value: settings.accessKey });
  } else {
    await Preferences.remove({ key: ACCESS_KEY_WEB });
  }
}

export async function clearSettings(): Promise<void> {
  await Preferences.remove({ key: SERVER_URL });
  await Preferences.remove({ key: ACCESS_KEY_WEB });
  if (isNative()) await SharedConfig.clear();
}

export async function consumeLaunchAction(): Promise<string | undefined> {
  if (!isNative()) return undefined;
  try {
    return (await SharedConfig.consumeLaunchAction()).action;
  } catch {
    return undefined;
  }
}
