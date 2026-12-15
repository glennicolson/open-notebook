/**
 * Options page: server URL + access key, host permission for exactly that server,
 * and a connection test (GET /api/clients/ping, then the notebook list to prove the
 * key works).
 */
import { listNotebooks, ping } from "../lib/api";
import { applyI18n, ext, t } from "../lib/ext";
import { getSettings, requireConnection, setSettings } from "../lib/settings";
import { $, setStatus } from "../lib/ui";
import { normaliseServerUrl, permissionPatternFor, type NormalisedServer } from "../lib/url";

const form = $<HTMLFormElement>("form");
const serverInput = $<HTMLInputElement>("server");
const keyInput = $<HTMLInputElement>("key");
const keyState = $("key-state");
const statusEl = $("status");
const grantedEl = $("granted");
const removeKeyBtn = $<HTMLButtonElement>("remove-key");

async function refreshState(): Promise<void> {
  const s = await getSettings();
  serverInput.value = s.serverUrl;
  keyInput.value = "";
  keyState.textContent = s.accessKey
    ? t("accessKeySaved", "An access key is saved (hidden).")
    : t("accessKeyNone", "No access key saved.");
  removeKeyBtn.hidden = !s.accessKey;
  const pattern = permissionPatternFor(s.serverUrl);
  if (pattern) {
    const granted = await ext.permissions.contains({ origins: [pattern] }).catch(() => false);
    grantedEl.textContent = granted
      ? `Access granted to ${pattern} (all ports of this host).`
      : `Access to ${pattern} is not granted yet: click Save.`;
  } else {
    grantedEl.textContent = "No server access granted.";
  }
}

function onSubmit(e: SubmitEvent): void {
  e.preventDefault();
  let server: NormalisedServer;
  try {
    server = normaliseServerUrl(serverInput.value);
  } catch (err) {
    setStatus(statusEl, "error", (err as Error).message);
    return;
  }
  const key = keyInput.value.trim();
  if (/\s/.test(key)) {
    setStatus(statusEl, "error", "The access key must not contain spaces.");
    return;
  }
  // permissions.request() must run synchronously inside the click/submit handler:
  // Firefox (and Chrome) only show the prompt during a user gesture.
  const request = ext.permissions.request({ origins: [server.pattern] });
  void finishSave(server, key, request);
}

async function finishSave(server: NormalisedServer, key: string, request: Promise<boolean>): Promise<void> {
  let granted = false;
  try {
    granted = await request;
  } catch (err) {
    setStatus(statusEl, "error", `Could not request access: ${(err as Error).message}`);
    return;
  }
  if (!granted) {
    setStatus(statusEl, "error", t("permissionDenied", "Access to the server was not granted, so the extension cannot contact it."));
    return;
  }

  const old = await getSettings();
  const oldPattern = permissionPatternFor(old.serverUrl);
  if (oldPattern && oldPattern !== server.pattern) {
    // Drop access to the previous server so the extension only ever reaches one host.
    await ext.permissions.remove({ origins: [oldPattern] }).catch(() => false);
  }

  const patch: Parameters<typeof setSettings>[0] = { serverUrl: server.base };
  if (key) patch.accessKey = key;
  if (old.serverUrl !== server.base) {
    patch.lastNotebookId = "";
    patch.lastNotebookName = "";
    patch.chatScope = "library";
  }
  await setSettings(patch);
  keyInput.value = "";
  await refreshState();
  setStatus(statusEl, "ok", "Saved. Testing the connection…");
  await testConnection();
}

function typedBase(): string | null {
  try {
    return normaliseServerUrl(serverInput.value).base;
  } catch {
    return null;
  }
}

async function testConnection(): Promise<void> {
  const saved = await getSettings();
  if (serverInput.value.trim() && typedBase() !== saved.serverUrl) {
    setStatus(statusEl, "info", "Save the new server URL first, then test.");
    return;
  }
  setStatus(statusEl, "info", "Testing…");
  try {
    const conn = await requireConnection();
    const res = await ping(conn);
    if (!res || res.ok !== true) throw new Error("The server did not answer like an Open Notebook server.");
    const notebooks = await listNotebooks(conn);
    setStatus(
      statusEl,
      "ok",
      `Connected to ${conn.base} (API version ${res.api_version ?? "?"}). ${notebooks.length} notebook${notebooks.length === 1 ? "" : "s"} available.`,
    );
  } catch (err) {
    setStatus(statusEl, "error", (err as Error).message);
  }
}

async function removeKey(): Promise<void> {
  await setSettings({ accessKey: "" });
  await refreshState();
  setStatus(statusEl, "ok", "The access key was removed from this browser.");
}

function init(): void {
  applyI18n();
  form.addEventListener("submit", onSubmit);
  $("test").addEventListener("click", () => void testConnection());
  removeKeyBtn.addEventListener("click", () => void removeKey());
  void refreshState();
}

init();
