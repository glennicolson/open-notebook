import { describe, expect, it } from 'vitest';

import {
  acceleratorFromKey,
  DEFAULT_HOTKEY,
  defaultSettings,
  parseStoredSettings,
  validateHotkey,
  validateSaveInput,
} from '../src/shared/settings';

describe('validateHotkey', () => {
  it.each([DEFAULT_HOTKEY, 'Alt+Space', 'CmdOrCtrl+Shift+K', 'Control+Alt+F12', 'Super+Plus', 'Command+Shift+/'])('accepts %s', (a) => {
    expect(validateHotkey(a)).toBeNull();
  });

  it.each(['', 'Space', 'K', 'Shift+', 'Ctrl+Shift', 'Hyper+K', 'Ctrl+Ctrl+K', 'Ctrl+Banana', 'Ctrl++'])('rejects %j', (a) => {
    expect(validateHotkey(a)).not.toBeNull();
  });
});

describe('acceleratorFromKey', () => {
  const key = (code: string, mods: Partial<{ metaKey: boolean; ctrlKey: boolean; altKey: boolean; shiftKey: boolean }>) => ({
    key: '',
    code,
    metaKey: false,
    ctrlKey: false,
    altKey: false,
    shiftKey: false,
    ...mods,
  });

  it('maps Cmd on macOS and Ctrl elsewhere to CommandOrControl', () => {
    expect(acceleratorFromKey(key('Space', { metaKey: true, shiftKey: true }), true)).toBe('CommandOrControl+Shift+Space');
    expect(acceleratorFromKey(key('KeyK', { ctrlKey: true, altKey: true }), false)).toBe('CommandOrControl+Alt+K');
    expect(acceleratorFromKey(key('Digit1', { ctrlKey: true }), true)).toBe('Control+1');
  });

  it('needs a modifier and a real key', () => {
    expect(acceleratorFromKey(key('KeyK', {}), true)).toBeNull();
    expect(acceleratorFromKey(key('ShiftLeft', { shiftKey: true }), true)).toBeNull();
  });
});

describe('parseStoredSettings', () => {
  it('returns defaults for junk', () => {
    expect(parseStoredSettings(null)).toEqual(defaultSettings());
    expect(parseStoredSettings('x')).toEqual(defaultSettings());
    expect(parseStoredSettings([])).toEqual(defaultSettings());
  });

  it('keeps valid fields and drops invalid ones', () => {
    const s = parseStoredSettings({
      serverUrl: 'http://localhost:8502/',
      hotkey: 'NotAKey',
      notificationsEnabled: false,
      citationTarget: 'window',
      accessKey: { encoding: 'safeStorage', data: 'YWJj' },
      windowBounds: { x: 10, y: 20, width: 1000, height: 700, maximized: true },
      lastNotebookId: 'notebook:abc',
      extra: 'ignored',
    });
    expect(s).toEqual({
      version: 1,
      serverUrl: 'http://localhost:8502',
      hotkey: DEFAULT_HOTKEY,
      notificationsEnabled: false,
      citationTarget: 'window',
      accessKey: { encoding: 'safeStorage', data: 'YWJj' },
      windowBounds: { x: 10, y: 20, width: 1000, height: 700, maximized: true },
      lastNotebookId: 'notebook:abc',
    });
  });

  it('rejects bad keys, bounds and URLs', () => {
    const s = parseStoredSettings({
      serverUrl: 'javascript:alert(1)',
      accessKey: { encoding: 'rot13', data: 'x' },
      windowBounds: { x: 0, y: 0, width: 10, height: 10 },
    });
    expect(s.serverUrl).toBe('');
    expect(s.accessKey).toBeUndefined();
    expect(s.windowBounds).toBeUndefined();
  });
});

describe('validateSaveInput', () => {
  const base = { serverUrl: 'localhost:8502', hotkey: DEFAULT_HOTKEY, notificationsEnabled: true, citationTarget: 'browser' as const };

  it('normalises the URL and keeps the key when none is sent', () => {
    const r = validateSaveInput(base);
    expect(r).toEqual({
      ok: true,
      value: { serverUrl: 'http://localhost:8502', hotkey: DEFAULT_HOTKEY, notificationsEnabled: true, citationTarget: 'browser', accessKey: undefined },
    });
  });

  it('distinguishes keep, remove and replace for the access key', () => {
    const removed = validateSaveInput({ ...base, accessKey: null });
    const blank = validateSaveInput({ ...base, accessKey: '  ' });
    const replaced = validateSaveInput({ ...base, accessKey: ' onk_test123 ' });
    expect(removed.ok && removed.value.accessKey).toBeNull();
    expect(blank.ok && blank.value.accessKey).toBeNull();
    expect(replaced.ok && replaced.value.accessKey).toBe('onk_test123');
  });

  it('rejects invalid input', () => {
    expect(validateSaveInput({ ...base, serverUrl: 'ftp://x.example' }).ok).toBe(false);
    expect(validateSaveInput({ ...base, hotkey: 'K' }).ok).toBe(false);
    expect(validateSaveInput({ ...base, accessKey: 'has space' }).ok).toBe(false);
    expect(validateSaveInput(null).ok).toBe(false);
  });

  it('falls back to the default hotkey when empty', () => {
    const r = validateSaveInput({ ...base, hotkey: '' });
    expect(r.ok && r.value.hotkey).toBe(DEFAULT_HOTKEY);
  });
});
