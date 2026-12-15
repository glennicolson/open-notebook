// Reads and writes `userData/settings.json` (mode 0600). The access key is encrypted
// with Electron safeStorage (OS keychain / DPAPI / libsecret) when available.

import { app, safeStorage } from 'electron';
import fs from 'node:fs';
import path from 'node:path';

import {
  defaultSettings,
  parseStoredSettings,
  type StoredKey,
  type StoredSettings,
  type ValidatedSaveInput,
  type WindowBounds,
} from '../shared/settings';
import type { PublicSettings } from '../shared/types';

// Electron 45 deprecates the synchronous safeStorage calls in favour of async ones;
// use the async API when present and fall back to the sync one on older runtimes.
type SafeStorageCompat = typeof safeStorage & {
  isAsyncEncryptionAvailable?: () => Promise<boolean>;
  encryptStringAsync?: (plain: string) => Promise<Buffer>;
  decryptStringAsync?: (encrypted: Buffer) => Promise<{ result: string; shouldReEncrypt: boolean }>;
};
const ss = safeStorage as SafeStorageCompat;

/** True when safeStorage gives real encryption (on Linux "basic_text" is only obfuscation). */
export async function strongEncryptionAvailable(): Promise<boolean> {
  try {
    const available = ss.isAsyncEncryptionAvailable ? await ss.isAsyncEncryptionAvailable() : ss.isEncryptionAvailable();
    if (!available) return false;
    if (process.platform === 'linux') {
      const backend = ss.getSelectedStorageBackend?.();
      if (backend === 'basic_text' || backend === 'unknown') return false;
    }
    return true;
  } catch {
    return false;
  }
}

async function encrypt(plain: string): Promise<Buffer> {
  return ss.encryptStringAsync ? ss.encryptStringAsync(plain) : ss.encryptString(plain);
}

async function decrypt(data: Buffer): Promise<{ result: string; shouldReEncrypt: boolean }> {
  if (ss.decryptStringAsync) return ss.decryptStringAsync(data);
  return { result: ss.decryptString(data), shouldReEncrypt: false };
}

export class SettingsStore {
  readonly file: string;
  private data: StoredSettings = defaultSettings();
  private keyCache: string | null | undefined;
  private warnedPlain = false;

  constructor(dir = app.getPath('userData')) {
    this.file = path.join(dir, 'settings.json');
  }

  load(): void {
    try {
      const text = fs.readFileSync(this.file, 'utf8');
      this.data = parseStoredSettings(JSON.parse(text));
      // Tighten permissions on files written by older versions or copied by hand.
      if (process.platform !== 'win32') fs.chmodSync(this.file, 0o600);
    } catch (err) {
      const code = (err as NodeJS.ErrnoException).code;
      if (code !== 'ENOENT') console.warn(`[settings] could not read ${this.file}; using defaults.`);
      this.data = defaultSettings();
    }
    this.keyCache = undefined;
  }

  get(): Readonly<StoredSettings> {
    return this.data;
  }

  get configured(): boolean {
    return !!this.data.serverUrl;
  }

  /** Decrypts the access key (cached). Never log the return value. */
  async accessKey(): Promise<string | null> {
    if (this.keyCache !== undefined) return this.keyCache;
    const k = this.data.accessKey;
    let value: string | null = null;
    if (k?.encoding === 'plain') value = k.data;
    else if (k?.encoding === 'safeStorage') {
      try {
        const { result, shouldReEncrypt } = await decrypt(Buffer.from(k.data, 'base64'));
        value = result;
        if (shouldReEncrypt) {
          this.data = { ...this.data, accessKey: await this.encodeKey(result) };
          this.write();
        }
      } catch {
        console.warn('[settings] the saved access key could not be decrypted; enter it again in Settings.');
        value = null;
      }
    }
    this.keyCache = value;
    return value;
  }

  async publicView(): Promise<PublicSettings> {
    const k = this.data.accessKey;
    return {
      serverUrl: this.data.serverUrl,
      hotkey: this.data.hotkey,
      notificationsEnabled: this.data.notificationsEnabled,
      citationTarget: this.data.citationTarget,
      hasAccessKey: !!k,
      keyStorage: !k ? 'none' : k.encoding === 'safeStorage' ? 'encrypted' : 'plain',
      encryptionAvailable: await strongEncryptionAvailable(),
      settingsPath: this.file,
    };
  }

  /** Applies validated input from the setup window. Returns warnings to show the user. */
  async applySave(input: ValidatedSaveInput): Promise<string[]> {
    const warnings: string[] = [];
    const next: StoredSettings = {
      ...this.data,
      serverUrl: input.serverUrl,
      hotkey: input.hotkey,
      notificationsEnabled: input.notificationsEnabled,
      citationTarget: input.citationTarget,
    };
    if (input.accessKey === null) delete next.accessKey;
    else if (typeof input.accessKey === 'string') {
      next.accessKey = await this.encodeKey(input.accessKey);
      if (next.accessKey.encoding === 'plain') {
        warnings.push(
          'Secure storage (OS keychain) is not available, so the access key is saved unencrypted in settings.json (readable only by your user account).',
        );
      }
    }
    this.data = next;
    this.keyCache = undefined;
    this.write();
    return warnings;
  }

  setWindowBounds(bounds: WindowBounds): void {
    this.data = { ...this.data, windowBounds: bounds };
    this.write();
  }

  setLastNotebook(id: string | null): void {
    if ((this.data.lastNotebookId ?? null) === id) return;
    const next = { ...this.data };
    if (id) next.lastNotebookId = id;
    else delete next.lastNotebookId;
    this.data = next;
    this.write();
  }

  private async encodeKey(key: string): Promise<StoredKey> {
    if (await strongEncryptionAvailable()) {
      return { encoding: 'safeStorage', data: (await encrypt(key)).toString('base64') };
    }
    if (!this.warnedPlain) {
      console.warn('[settings] safeStorage encryption is unavailable; the access key is stored in plain text (file mode 0600).');
      this.warnedPlain = true;
    }
    return { encoding: 'plain', data: key };
  }

  /** Atomic write with 0600 permissions. */
  private write(): void {
    fs.mkdirSync(path.dirname(this.file), { recursive: true });
    const tmp = `${this.file}.${process.pid}.tmp`;
    fs.writeFileSync(tmp, `${JSON.stringify(this.data, null, 2)}\n`, { encoding: 'utf8', mode: 0o600 });
    if (process.platform !== 'win32') fs.chmodSync(tmp, 0o600);
    fs.renameSync(tmp, this.file);
  }
}
