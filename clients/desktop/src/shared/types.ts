// Shapes of the Open Notebook client API (see the clients API contract) and of the
// IPC bridge between the local pages and the main process.

export interface PingResponse {
  ok: boolean;
  api_version?: string;
  server_time?: string;
}

export interface Notebook {
  id: string;
  name: string;
  description?: string;
  archived?: boolean;
  updated?: string;
}

export interface CitationNotebook {
  id: string;
  name: string;
}

export interface Citation {
  ref: string;
  kind: string;
  id: string;
  title?: string | null;
  notebooks?: CitationNotebook[];
  web_path?: string | null;
}

export interface AskResponse {
  answer: string;
  citations: Citation[];
  context_items?: number;
}

export interface CaptureResponse {
  source_id: string;
  notebook_id: string;
  status: string;
  web_path?: string;
}

export type ActivityKind = 'source' | 'podcast' | 'artifact';

export interface ActivityEvent {
  kind: ActivityKind | string;
  id: string;
  title?: string | null;
  status: 'completed' | 'failed' | string;
  finished_at?: string;
  web_path?: string | null;
}

export interface ActivityResponse {
  now: string;
  events: ActivityEvent[];
}

// ---- IPC ----------------------------------------------------------------

export type ErrorKind = 'config' | 'auth' | 'rate_limit' | 'timeout' | 'network' | 'http' | 'bad_response' | 'invalid';

export interface BridgeError {
  kind: ErrorKind;
  message: string;
  status?: number;
  retryAfterSeconds?: number;
}

export type Result<T> = { ok: true; data: T } | { ok: false; error: BridgeError };

export type CitationTarget = 'browser' | 'window';

export interface PublicSettings {
  serverUrl: string;
  hotkey: string;
  notificationsEnabled: boolean;
  citationTarget: CitationTarget;
  hasAccessKey: boolean;
  /** How the saved key is stored: encrypted with the OS keychain, plain text, or no key. */
  keyStorage: 'encrypted' | 'plain' | 'none';
  /** Whether a newly saved key would be encrypted. */
  encryptionAvailable: boolean;
  settingsPath: string;
}

export interface SaveSettingsInput {
  serverUrl: string;
  /** undefined = keep the saved key, '' or null = remove it, otherwise the new key. */
  accessKey?: string | null;
  hotkey: string;
  notificationsEnabled: boolean;
  citationTarget: CitationTarget;
}

export interface SaveSettingsResult {
  settings: PublicSettings;
  warnings: string[];
}

export interface TestConnectionInput {
  serverUrl: string;
  /** undefined = use the saved key; '' = no key; otherwise the typed key. */
  accessKey?: string;
}

export interface OverlayState {
  configured: boolean;
  serverUrl: string;
  lastNotebookId: string | null;
}

export type ClipboardKind = 'url' | 'text' | 'empty';

export interface ClipboardContent {
  kind: ClipboardKind;
  content: string;
  suggestedTitle: string;
  truncated: boolean;
}

export interface CaptureInput {
  notebookId: string;
  kind: 'url' | 'text';
  content: string;
  title: string;
}

export interface AskInput {
  question: string;
  notebookId: string | null;
}

export type OverlayMode = 'ask' | 'capture';

/** API exposed to the overlay page as `window.onOverlay`. */
export interface OverlayBridge {
  getState(): Promise<OverlayState>;
  listNotebooks(): Promise<Result<Notebook[]>>;
  ask(input: AskInput): Promise<Result<AskResponse>>;
  readClipboard(): Promise<ClipboardContent>;
  capture(input: CaptureInput): Promise<Result<CaptureResponse>>;
  openWebPath(webPath: string): Promise<boolean>;
  openExternal(url: string): Promise<boolean>;
  openSettings(): Promise<void>;
  hide(): Promise<void>;
  onShow(listener: (mode: OverlayMode) => void): () => void;
}

/** API exposed to the setup page as `window.onSetup`. */
export interface SetupBridge {
  getSettings(): Promise<PublicSettings>;
  testConnection(input: TestConnectionInput): Promise<Result<PingResponse>>;
  save(input: SaveSettingsInput): Promise<Result<SaveSettingsResult>>;
  close(): Promise<void>;
}
