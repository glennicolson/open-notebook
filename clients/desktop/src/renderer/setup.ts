// Setup / settings page. The saved access key never comes back from the main
// process; the page only learns whether one exists and how it is stored.

import { acceleratorFromKey, DEFAULT_HOTKEY, validateHotkey } from '../shared/settings';
import type { PublicSettings, SaveSettingsInput } from '../shared/types';
import { isInsecureRemote, normalizeServerUrl } from '../shared/url';
import { byId, isMac, setStatus } from './dom';

const bridge = window.onSetup;

const el = {
  form: byId<HTMLFormElement>('form'),
  intro: byId('intro'),
  server: byId<HTMLInputElement>('server'),
  key: byId<HTMLInputElement>('key'),
  keyHelp: byId('key-help'),
  removeKeyRow: byId('remove-key-row'),
  removeKey: byId<HTMLInputElement>('remove-key'),
  keyWarning: byId('key-warning'),
  httpWarning: byId('http-warning'),
  test: byId<HTMLButtonElement>('test'),
  testStatus: byId('test-status'),
  hotkey: byId<HTMLInputElement>('hotkey'),
  hotkeyReset: byId<HTMLButtonElement>('hotkey-reset'),
  citationTarget: byId<HTMLSelectElement>('citation-target'),
  notify: byId<HTMLInputElement>('notify'),
  saveStatus: byId('save-status'),
  save: byId<HTMLButtonElement>('save'),
  close: byId<HTMLButtonElement>('close'),
  settingsPath: byId('settings-path'),
};

let current: PublicSettings | null = null;

function render(s: PublicSettings): void {
  current = s;
  el.server.value = s.serverUrl;
  el.key.value = '';
  el.removeKey.checked = false;
  el.removeKeyRow.hidden = !s.hasAccessKey;
  el.key.placeholder = s.hasAccessKey ? 'Saved – leave empty to keep it' : 'onk_…';
  el.keyHelp.textContent = s.hasAccessKey
    ? s.keyStorage === 'encrypted'
      ? 'A key is saved, encrypted with the system keychain.'
      : 'A key is saved in plain text in the settings file (readable only by your user account).'
    : 'Create one in the web app under Settings › Access keys.';
  el.hotkey.value = s.hotkey;
  el.citationTarget.value = s.citationTarget;
  el.notify.checked = s.notificationsEnabled;
  el.intro.textContent = s.serverUrl
    ? 'Change how the app connects to your Open Notebook server.'
    : 'Welcome! Connect the app to your Open Notebook server to get started.';
  el.settingsPath.textContent = `Settings file: ${s.settingsPath}`;
  updateWarnings();
}

function updateWarnings(): void {
  const s = current;
  const typedKey = el.key.value.trim().length > 0;
  if (s && typedKey && !s.encryptionAvailable) {
    setStatus(
      el.keyWarning,
      'Secure storage (system keychain) is not available: the key will be saved unencrypted in the settings file, readable only by your user account.',
      'warn',
    );
  } else setStatus(el.keyWarning, '', 'warn');

  const n = normalizeServerUrl(el.server.value);
  if (n.ok && isInsecureRemote(n.url)) {
    setStatus(el.httpWarning, 'This server uses plain http on the network: the access key and your data travel unencrypted. Prefer https.', 'warn');
  } else setStatus(el.httpWarning, '', 'warn');
}

function keyForTest(): string | undefined {
  if (el.removeKey.checked) return '';
  const typed = el.key.value.trim();
  return typed ? typed : undefined; // undefined = use the saved key (main process decides)
}

async function testConnection(): Promise<void> {
  const n = normalizeServerUrl(el.server.value);
  if (!n.ok) {
    setStatus(el.testStatus, n.error, 'error');
    return;
  }
  el.server.value = n.url;
  el.test.disabled = true;
  setStatus(el.testStatus, 'Testing…', 'info');
  const key = keyForTest();
  const r = await bridge.testConnection({ serverUrl: n.url, ...(key === undefined ? {} : { accessKey: key }) });
  el.test.disabled = false;
  if (r.ok) {
    setStatus(el.testStatus, `Connected (API version ${r.data.api_version ?? 'unknown'}).`, 'ok');
  } else {
    setStatus(el.testStatus, r.error.message, 'error');
  }
}

async function save(): Promise<void> {
  const n = normalizeServerUrl(el.server.value);
  if (!n.ok) {
    setStatus(el.saveStatus, n.error, 'error');
    el.server.focus();
    return;
  }
  const hotkey = el.hotkey.value.trim() || DEFAULT_HOTKEY;
  const hotkeyError = validateHotkey(hotkey);
  if (hotkeyError) {
    setStatus(el.saveStatus, `Shortcut: ${hotkeyError}`, 'error');
    el.hotkey.focus();
    return;
  }
  const wasConfigured = !!current?.serverUrl;
  const input: SaveSettingsInput = {
    serverUrl: n.url,
    hotkey,
    notificationsEnabled: el.notify.checked,
    citationTarget: el.citationTarget.value === 'window' ? 'window' : 'browser',
  };
  const typed = el.key.value.trim();
  if (el.removeKey.checked) input.accessKey = null;
  else if (typed) input.accessKey = typed;

  el.save.disabled = true;
  const r = await bridge.save(input);
  el.save.disabled = false;
  if (!r.ok) {
    setStatus(el.saveStatus, r.error.message, 'error');
    return;
  }
  render(r.data.settings);
  if (r.data.warnings.length) {
    setStatus(el.saveStatus, `Saved, with warnings:\n• ${r.data.warnings.join('\n• ')}`, 'warn');
  } else if (!wasConfigured) {
    void bridge.close();
  } else {
    setStatus(el.saveStatus, 'Saved.', 'ok');
  }
}

el.form.addEventListener('submit', (e) => {
  e.preventDefault();
  void save();
});
el.test.addEventListener('click', () => void testConnection());
el.close.addEventListener('click', () => void bridge.close());
el.server.addEventListener('input', updateWarnings);
el.key.addEventListener('input', () => {
  if (el.key.value) el.removeKey.checked = false;
  updateWarnings();
});
el.removeKey.addEventListener('change', () => {
  if (el.removeKey.checked) el.key.value = '';
  updateWarnings();
});
el.hotkeyReset.addEventListener('click', () => {
  el.hotkey.value = DEFAULT_HOTKEY;
});
el.hotkey.addEventListener('keydown', (e) => {
  if (!(e.metaKey || e.ctrlKey || e.altKey)) return; // plain typing edits the text
  const accel = acceleratorFromKey(e, isMac);
  if (accel) {
    e.preventDefault();
    el.hotkey.value = accel;
  }
});
document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape' && current?.serverUrl) void bridge.close();
});
document.addEventListener('dragover', (e) => e.preventDefault());
document.addEventListener('drop', (e) => e.preventDefault());

void bridge.getSettings().then(render);
