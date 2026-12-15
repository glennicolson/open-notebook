/**
 * Settings and small state kept in extension storage (storage.local only; nothing
 * is synced to a browser account). The access key is never logged or shown again.
 */
import { ApiError, type AskResponse, type Connection } from "./api";
import { ext } from "./ext";
import { permissionPatternFor } from "./url";

export interface StoredSettings {
  serverUrl: string;
  accessKey: string;
  lastNotebookId: string;
  lastNotebookName: string;
  /** "library" or a notebook id, for the side panel. */
  chatScope: string;
}

export interface HistoryEntry {
  id: string;
  at: string;
  question: string;
  scopeLabel: string;
  /** The server base the answer came from (citation links are built from it). */
  server: string;
  response?: AskResponse;
  error?: string;
}

export const HISTORY_LIMIT = 10;

const DEFAULTS: StoredSettings = {
  serverUrl: "",
  accessKey: "",
  lastNotebookId: "",
  lastNotebookName: "",
  chatScope: "library",
};

export async function getSettings(): Promise<StoredSettings> {
  const data = (await ext.storage.local.get({ ...DEFAULTS })) as Partial<StoredSettings>;
  return { ...DEFAULTS, ...data };
}

export async function setSettings(patch: Partial<StoredSettings>): Promise<void> {
  await ext.storage.local.set(patch);
}

export async function getConnection(): Promise<Connection> {
  const s = await getSettings();
  return { base: s.serverUrl, accessKey: s.accessKey };
}

/**
 * Connection for an API call, after checking that the server is configured and that
 * the browser granted the host permission for it. Throws ApiError("config") otherwise.
 */
export async function requireConnection(): Promise<Connection> {
  const conn = await getConnection();
  if (!conn.base) {
    throw new ApiError("config", "No server is configured yet. Open the extension options to set the server URL and access key.");
  }
  const pattern = permissionPatternFor(conn.base);
  const granted = pattern ? await ext.permissions.contains({ origins: [pattern] }).catch(() => false) : false;
  if (!granted) {
    throw new ApiError(
      "config",
      `The extension is not allowed to contact ${conn.base} yet. Open the extension options and click Save to grant access.`,
    );
  }
  return conn;
}

export async function getHistory(): Promise<HistoryEntry[]> {
  const data = (await ext.storage.local.get("history")) as { history?: HistoryEntry[] };
  return Array.isArray(data.history) ? data.history : [];
}

export async function pushHistory(entry: HistoryEntry): Promise<HistoryEntry[]> {
  const list = [...(await getHistory()), entry].slice(-HISTORY_LIMIT);
  await ext.storage.local.set({ history: list });
  return list;
}

export async function clearHistory(): Promise<void> {
  await ext.storage.local.set({ history: [] });
}

export function openOptions(): void {
  void ext.runtime.openOptionsPage();
}
