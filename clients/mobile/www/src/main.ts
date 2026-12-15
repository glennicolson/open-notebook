// The local shell: first-run setup, connection check, then hand the WebView
// over to the Open Notebook web app on the configured server.

import { CapacitorHttp } from '@capacitor/core';
import { pingServer, type HttpGet, type PingResult } from './api';
import { maskAccessKey, normalizeServerUrl } from './server-url';
import { clearSettings, consumeLaunchAction, loadSettings, saveSettings, type Settings } from './settings-store';

const httpGet: HttpGet = async (url, headers, timeoutMs) => {
  const res = await CapacitorHttp.request({
    url,
    method: 'GET',
    headers,
    connectTimeout: timeoutMs,
    readTimeout: timeoutMs,
    responseType: 'json',
  });
  return { status: res.status, data: res.data, headers: res.headers };
};

const $ = <T extends HTMLElement>(id: string): T => {
  const el = document.getElementById(id);
  if (!el) throw new Error(`Missing #${id}`);
  return el as T;
};

const panels = ['connecting', 'offline', 'setup'] as const;
type Panel = (typeof panels)[number];

function show(panel: Panel): void {
  for (const p of panels) $(p).hidden = p !== panel;
}

function hostOf(url: string): string {
  try {
    return new URL(url).host;
  } catch {
    return url;
  }
}

let saved: Settings | null = null;

function openServer(serverUrl: string): void {
  // The native navigation policy (SharedConfig plugin) lets the WebView load
  // the configured server's origin; everything else opens in the system browser.
  window.location.replace(`${serverUrl}/`);
}

function setResult(kind: 'ok' | 'error' | 'info', message: string): void {
  const el = $('result');
  el.hidden = false;
  el.className = `result ${kind}`;
  el.textContent = message;
}

function clearResult(): void {
  const el = $('result');
  el.hidden = true;
  el.textContent = '';
}

function setBusy(busy: boolean): void {
  for (const id of ['test', 'save', 'open-anyway']) ($(id) as HTMLButtonElement).disabled = busy;
}

function showSetup(): void {
  const form = $('setup') as HTMLFormElement;
  const urlInput = $<HTMLInputElement>('server-url');
  const keyInput = $<HTMLInputElement>('access-key');
  urlInput.value = saved?.serverUrl ?? '';
  keyInput.value = '';
  keyInput.placeholder = saved?.accessKey ? `Saved: ${maskAccessKey(saved.accessKey)} (leave empty to keep)` : 'onk_…';
  $('forget').hidden = !saved;
  $('back-to-server').hidden = !saved;
  $('open-anyway').hidden = true;
  clearResult();
  show('setup');
  form.scrollIntoView();
}

/** Read the form. The key field left empty keeps the saved key. */
function readForm(): { settings: Settings } | { error: string } {
  const check = normalizeServerUrl($<HTMLInputElement>('server-url').value);
  if (!check.ok) return { error: check.error };
  const typedKey = $<HTMLInputElement>('access-key').value.trim();
  const accessKey = typedKey || (saved && saved.serverUrl === check.url ? saved.accessKey : '') || '';
  if (typedKey && /\s/.test(typedKey)) return { error: 'The access key cannot contain spaces.' };
  return { settings: { serverUrl: check.url, accessKey } };
}

function describe(result: PingResult, hasKey: boolean): { kind: 'ok' | 'error'; message: string } {
  switch (result.kind) {
    case 'ok':
      return {
        kind: 'ok',
        message: hasKey
          ? 'Connected. The access key works.'
          : 'Connected. No access key set: the share sheet works only if the server has no login.',
      };
    default:
      return { kind: 'error', message: result.message };
  }
}

async function testConnection(): Promise<{ settings: Settings; result: PingResult } | null> {
  const form = readForm();
  if ('error' in form) {
    setResult('error', form.error);
    return null;
  }
  $<HTMLInputElement>('server-url').value = form.settings.serverUrl;
  setBusy(true);
  setResult('info', `Testing ${hostOf(form.settings.serverUrl)}…`);
  try {
    const result = await pingServer(httpGet, form.settings.serverUrl, form.settings.accessKey);
    const d = describe(result, !!form.settings.accessKey);
    setResult(d.kind, d.message);
    return { settings: form.settings, result };
  } finally {
    setBusy(false);
  }
}

async function saveAndOpen(force: boolean): Promise<void> {
  if (force) {
    const form = readForm();
    if ('error' in form) return setResult('error', form.error);
    await saveSettings(form.settings);
    openServer(form.settings.serverUrl);
    return;
  }
  const tested = await testConnection();
  if (!tested) return;
  if (tested.result.kind === 'ok') {
    await saveSettings(tested.settings);
    saved = tested.settings;
    setResult('ok', 'Saved. Opening Open Notebook…');
    openServer(tested.settings.serverUrl);
  } else {
    $('open-anyway').hidden = false;
  }
}

async function connect(settings: Settings): Promise<void> {
  $('connecting-host').textContent = hostOf(settings.serverUrl);
  show('connecting');
  // Any HTTP answer means the server is reachable: the web app handles its own
  // login, and a bad access key only matters to the share sheet.
  const result = await pingServer(httpGet, settings.serverUrl, settings.accessKey, 12_000);
  if (result.kind === 'unreachable') {
    $('offline-host').textContent = settings.serverUrl;
    $('offline-message').textContent = result.message;
    show('offline');
    return;
  }
  openServer(settings.serverUrl);
}

async function onAction(action: string): Promise<void> {
  switch (action) {
    case 'settings':
      return showSetup();
    case 'retry':
      if (saved) return connect(saved);
      return showSetup();
    case 'test':
      clearResult();
      $('open-anyway').hidden = true;
      await testConnection();
      return;
    case 'open-anyway':
      return saveAndOpen(true);
    case 'back':
      if (saved) openServer(saved.serverUrl);
      return;
    case 'forget':
      await clearSettings();
      saved = null;
      showSetup();
      setResult('info', 'Server settings removed from this device.');
      return;
  }
}

async function start(): Promise<void> {
  document.addEventListener('click', (event) => {
    const target = (event.target as HTMLElement | null)?.closest<HTMLElement>('[data-action]');
    if (!target) return;
    event.preventDefault();
    void onAction(target.dataset.action ?? '');
  });
  ($('setup') as HTMLFormElement).addEventListener('submit', (event) => {
    event.preventDefault();
    void saveAndOpen(false);
  });

  saved = await loadSettings().catch(() => null);
  const launchAction = await consumeLaunchAction();
  const wantsSettings = launchAction === 'settings' || /(^|[#&?])settings\b/.test(location.hash + location.search);

  if (!saved || wantsSettings) {
    showSetup();
    return;
  }
  await connect(saved);
}

void start();
