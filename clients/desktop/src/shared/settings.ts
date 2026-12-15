// Settings model and validation (pure; the file I/O and encryption live in
// src/main/settingsStore.ts).

import type { CitationTarget, SaveSettingsInput } from './types';
import { normalizeServerUrl } from './url';

export const DEFAULT_HOTKEY = 'CommandOrControl+Shift+Space';

export interface WindowBounds {
  x: number;
  y: number;
  width: number;
  height: number;
  maximized?: boolean;
}

/** How the access key is kept on disk. */
export type StoredKey = { encoding: 'safeStorage'; data: string } | { encoding: 'plain'; data: string };

export interface StoredSettings {
  version: 1;
  serverUrl: string;
  hotkey: string;
  notificationsEnabled: boolean;
  citationTarget: CitationTarget;
  accessKey?: StoredKey;
  windowBounds?: WindowBounds;
  lastNotebookId?: string;
}

export function defaultSettings(): StoredSettings {
  return {
    version: 1,
    serverUrl: '',
    hotkey: DEFAULT_HOTKEY,
    notificationsEnabled: true,
    citationTarget: 'browser',
  };
}

const MODIFIERS = new Set([
  'command', 'cmd', 'control', 'ctrl', 'commandorcontrol', 'cmdorctrl',
  'alt', 'option', 'altgr', 'shift', 'super', 'meta',
]);

const NAMED_KEYS = new Set([
  'plus', 'space', 'tab', 'capslock', 'numlock', 'scrolllock', 'backspace', 'delete', 'insert',
  'return', 'enter', 'up', 'down', 'left', 'right', 'home', 'end', 'pageup', 'pagedown',
  'escape', 'esc', 'volumeup', 'volumedown', 'volumemute', 'medianexttrack', 'mediaprevioustrack',
  'mediastop', 'mediaplaypause', 'printscreen',
  'num0', 'num1', 'num2', 'num3', 'num4', 'num5', 'num6', 'num7', 'num8', 'num9',
  'numdec', 'numadd', 'numsub', 'nummult', 'numdiv',
]);

/**
 * Validates an Electron accelerator string for a global shortcut. Requires at least
 * one modifier (a bare key would swallow normal typing system-wide) and exactly one key.
 * Returns an error message, or null when valid.
 */
export function validateHotkey(accelerator: string): string | null {
  const a = (accelerator ?? '').trim();
  if (!a) return 'Enter a shortcut, for example CommandOrControl+Shift+Space.';
  const parts = a.split('+').map((p) => p.trim());
  if (parts.some((p) => !p)) return 'The shortcut has an empty part (use "Plus" for the + key).';
  const mods = parts.slice(0, -1);
  const key = parts[parts.length - 1] ?? '';
  for (const m of mods) {
    if (!MODIFIERS.has(m.toLowerCase())) return `"${m}" is not a modifier (use Command, Control, CommandOrControl, Alt, Shift or Super).`;
  }
  if (new Set(mods.map((m) => m.toLowerCase())).size !== mods.length) return 'A modifier is repeated.';
  if (mods.length === 0) return 'Add at least one modifier such as CommandOrControl or Alt.';
  const k = key.toLowerCase();
  const ok =
    /^[a-z0-9]$/i.test(key) ||
    /^f([1-9]|1[0-9]|2[0-4])$/.test(k) ||
    NAMED_KEYS.has(k) ||
    /^[)!@#$%^&*(:;:+=<,_\->.?/~`{\][|\\}"']$/.test(key);
  if (!ok) return `"${key}" is not a key Electron recognises.`;
  if (MODIFIERS.has(k)) return 'The shortcut needs a key after the modifiers.';
  return null;
}

export interface KeyLike {
  key: string;
  code: string;
  metaKey: boolean;
  ctrlKey: boolean;
  altKey: boolean;
  shiftKey: boolean;
}

const CODE_KEYS: Record<string, string> = {
  Space: 'Space', Enter: 'Enter', Tab: 'Tab', Backspace: 'Backspace', Delete: 'Delete', Insert: 'Insert',
  ArrowUp: 'Up', ArrowDown: 'Down', ArrowLeft: 'Left', ArrowRight: 'Right', Home: 'Home', End: 'End',
  PageUp: 'PageUp', PageDown: 'PageDown', Minus: '-', Equal: '=', BracketLeft: '[', BracketRight: ']',
  Backslash: '\\', Semicolon: ';', Quote: "'", Comma: ',', Period: '.', Slash: '/', Backquote: '`',
};

/**
 * Builds an accelerator from a keydown event (for the "press a shortcut" field).
 * Returns null while only modifiers are held or when no modifier is held.
 */
export function acceleratorFromKey(e: KeyLike, isMac: boolean): string | null {
  let key: string | undefined;
  if (/^Key[A-Z]$/.test(e.code)) key = e.code.slice(3);
  else if (/^Digit[0-9]$/.test(e.code)) key = e.code.slice(5);
  else if (/^F([1-9]|1[0-9]|2[0-4])$/.test(e.code)) key = e.code;
  else key = CODE_KEYS[e.code];
  if (!key) return null;

  const mods: string[] = [];
  const primary = isMac ? e.metaKey : e.ctrlKey;
  if (primary) mods.push('CommandOrControl');
  if (isMac && e.ctrlKey) mods.push('Control');
  if (!isMac && e.metaKey) mods.push('Super');
  if (e.altKey) mods.push('Alt');
  if (e.shiftKey) mods.push('Shift');
  if (mods.length === 0) return null;
  return [...mods, key].join('+');
}

function isFiniteNumber(v: unknown): v is number {
  return typeof v === 'number' && Number.isFinite(v);
}

function parseBounds(raw: unknown): WindowBounds | undefined {
  if (!raw || typeof raw !== 'object') return undefined;
  const b = raw as Record<string, unknown>;
  if (![b.x, b.y, b.width, b.height].every(isFiniteNumber)) return undefined;
  const width = Math.round(b.width as number);
  const height = Math.round(b.height as number);
  if (width < 200 || height < 150 || width > 20000 || height > 20000) return undefined;
  return {
    x: Math.round(b.x as number),
    y: Math.round(b.y as number),
    width,
    height,
    maximized: b.maximized === true,
  };
}

function parseKey(raw: unknown): StoredKey | undefined {
  if (!raw || typeof raw !== 'object') return undefined;
  const k = raw as Record<string, unknown>;
  if (typeof k.data !== 'string' || !k.data) return undefined;
  if (k.encoding === 'safeStorage' || k.encoding === 'plain') return { encoding: k.encoding, data: k.data };
  return undefined;
}

/** Turns whatever is in settings.json into a valid settings object (bad fields fall back to defaults). */
export function parseStoredSettings(raw: unknown): StoredSettings {
  const s = defaultSettings();
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return s;
  const r = raw as Record<string, unknown>;

  if (typeof r.serverUrl === 'string') {
    const n = normalizeServerUrl(r.serverUrl);
    if (n.ok) s.serverUrl = n.url;
  }
  if (typeof r.hotkey === 'string' && validateHotkey(r.hotkey) === null) s.hotkey = r.hotkey.trim();
  if (typeof r.notificationsEnabled === 'boolean') s.notificationsEnabled = r.notificationsEnabled;
  if (r.citationTarget === 'browser' || r.citationTarget === 'window') s.citationTarget = r.citationTarget;
  const key = parseKey(r.accessKey);
  if (key) s.accessKey = key;
  const bounds = parseBounds(r.windowBounds);
  if (bounds) s.windowBounds = bounds;
  if (typeof r.lastNotebookId === 'string' && r.lastNotebookId.length < 300) s.lastNotebookId = r.lastNotebookId;
  return s;
}

export interface ValidatedSaveInput {
  serverUrl: string;
  hotkey: string;
  notificationsEnabled: boolean;
  citationTarget: CitationTarget;
  /** undefined = keep, null = remove, string = replace */
  accessKey: string | null | undefined;
}

export type ValidationResult = { ok: true; value: ValidatedSaveInput } | { ok: false; error: string };

/** Validates what the setup window submits. */
export function validateSaveInput(input: Partial<SaveSettingsInput> | null | undefined): ValidationResult {
  if (!input || typeof input !== 'object') return { ok: false, error: 'No settings were sent.' };
  const url = normalizeServerUrl(typeof input.serverUrl === 'string' ? input.serverUrl : '');
  if (!url.ok) return { ok: false, error: url.error };

  const hotkey = typeof input.hotkey === 'string' && input.hotkey.trim() ? input.hotkey.trim() : DEFAULT_HOTKEY;
  const hotkeyError = validateHotkey(hotkey);
  if (hotkeyError) return { ok: false, error: `Quick-ask shortcut: ${hotkeyError}` };

  let accessKey: string | null | undefined;
  if (input.accessKey === undefined) accessKey = undefined;
  else if (input.accessKey === null || input.accessKey.trim() === '') accessKey = null;
  else {
    accessKey = input.accessKey.trim();
    if (accessKey.length > 4096) return { ok: false, error: 'The access key is too long.' };
    if (/[\s\u0000-\u001f\u007f]/.test(accessKey)) return { ok: false, error: 'The access key must not contain spaces or control characters.' };
  }

  return {
    ok: true,
    value: {
      serverUrl: url.url,
      hotkey,
      notificationsEnabled: input.notificationsEnabled !== false,
      citationTarget: input.citationTarget === 'window' ? 'window' : 'browser',
      accessKey,
    },
  };
}
