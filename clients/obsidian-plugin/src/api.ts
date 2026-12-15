import { requestUrl } from "obsidian";
import type { RequestUrlParam, RequestUrlResponse } from "obsidian";
import {
  describeHttpError,
  describeNetworkError,
  extractErrorDetail,
  joinUrl,
  normalizeServerUrl,
  parseRetryAfter,
} from "./helpers";
import type { Citation } from "./helpers";

export interface Notebook {
  id: string;
  name: string;
  description?: string;
  archived?: boolean;
  created?: string;
  updated?: string;
  source_count?: number;
  note_count?: number;
}

export interface PingResponse {
  ok: boolean;
  api_version?: string;
  server_time?: string;
}

export interface AskResponse {
  answer: string;
  citations: Citation[];
  context_items?: number;
}

export interface CaptureRequest {
  notebook_id: string;
  url?: string;
  text?: string;
  title?: string;
  page_url?: string;
}

export interface CaptureResponse {
  source_id: string;
  notebook_id: string;
  status: string;
  web_path?: string;
}

export interface NoteItem {
  id: string;
  title?: string | null;
  content?: string | null;
  note_type?: string;
  created?: string;
  updated?: string;
}

export interface ArtifactItem {
  id: string;
  title?: string | null;
  type_title?: string | null;
  status: string;
  output_format?: string;
  export_formats?: string[];
  updated?: string;
}

export interface ConnectionSettings {
  serverUrl: string;
  accessKey: string;
}

/** Error with a user-facing message. `status` is 0 for network/timeout/config errors. */
export class OpenNotebookError extends Error {
  status: number;
  retryAfter: number | null;

  constructor(message: string, status = 0, retryAfter: number | null = null) {
    super(message);
    this.name = "OpenNotebookError";
    this.status = status;
    this.retryAfter = retryAfter;
  }
}

export function errorMessage(err: unknown): string {
  if (err instanceof Error) return err.message;
  return String(err);
}

const DEFAULT_TIMEOUT_MS = 30_000;
const ASK_TIMEOUT_MS = 200_000;
const MAX_429_RETRIES = 2;
const MAX_AUTO_WAIT_S = 60;

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => window.setTimeout(resolve, ms));
}

function withTimeout<T>(promise: Promise<T>, ms: number): Promise<T> {
  return new Promise<T>((resolve, reject) => {
    const timer = window.setTimeout(() => {
      reject(new OpenNotebookError(`Open Notebook did not answer within ${Math.round(ms / 1000)} s.`));
    }, ms);
    promise.then(
      (v) => {
        window.clearTimeout(timer);
        resolve(v);
      },
      (e: unknown) => {
        window.clearTimeout(timer);
        reject(e);
      },
    );
  });
}

function header(res: RequestUrlResponse, name: string): string | null {
  const headers = res.headers ?? {};
  const wanted = name.toLowerCase();
  for (const [k, v] of Object.entries(headers)) {
    if (k.toLowerCase() === wanted) return v;
  }
  return null;
}

function safeText(res: RequestUrlResponse): string {
  try {
    return res.text;
  } catch {
    return "";
  }
}

interface RequestOptions {
  body?: unknown;
  timeoutMs?: number;
  raw?: boolean;
}

/** Thin client for the Open Notebook client API. Uses Obsidian's requestUrl (no CORS). */
export class OpenNotebookClient {
  constructor(private readonly getSettings: () => ConnectionSettings) {}

  get serverUrl(): string {
    return normalizeServerUrl(this.getSettings().serverUrl);
  }

  private async request<T>(method: string, path: string, opts: RequestOptions = {}): Promise<T> {
    const { accessKey } = this.getSettings();
    const server = this.serverUrl;
    if (!server) {
      throw new OpenNotebookError("Set the Open Notebook server URL in the plugin settings first.");
    }
    const headers: Record<string, string> = {
      Accept: opts.raw ? "text/markdown, text/plain, */*" : "application/json",
    };
    if (accessKey) headers.Authorization = `Bearer ${accessKey}`;
    const params: RequestUrlParam = { url: joinUrl(server, path), method, headers, throw: false };
    if (opts.body !== undefined) {
      params.body = JSON.stringify(opts.body);
      params.contentType = "application/json";
    }

    for (let attempt = 0; ; attempt++) {
      let res: RequestUrlResponse;
      try {
        res = await withTimeout(Promise.resolve(requestUrl(params)), opts.timeoutMs ?? DEFAULT_TIMEOUT_MS);
      } catch (err) {
        if (err instanceof OpenNotebookError) throw err;
        throw new OpenNotebookError(describeNetworkError(server, err));
      }

      if (res.status >= 200 && res.status < 300) {
        const text = safeText(res);
        if (opts.raw) return text as unknown as T;
        if (!text) return null as unknown as T;
        try {
          return JSON.parse(text) as T;
        } catch {
          throw new OpenNotebookError(
            `The server at ${server} did not return JSON. Check that the URL points at Open Notebook.`,
            res.status,
          );
        }
      }

      const retryAfter = parseRetryAfter(header(res, "retry-after"));
      if (res.status === 429 && attempt < MAX_429_RETRIES && retryAfter !== null && retryAfter <= MAX_AUTO_WAIT_S) {
        await sleep(Math.max(1, retryAfter) * 1000);
        continue;
      }
      throw new OpenNotebookError(
        describeHttpError(res.status, extractErrorDetail(safeText(res)), retryAfter),
        res.status,
        retryAfter,
      );
    }
  }

  ping(): Promise<PingResponse> {
    return this.request<PingResponse>("GET", "/api/clients/ping", { timeoutMs: 15_000 });
  }

  async listNotebooks(): Promise<Notebook[]> {
    const list = await this.request<Notebook[]>("GET", "/api/notebooks?archived=false&order_by=updated%20desc");
    return Array.isArray(list) ? list : [];
  }

  capture(body: CaptureRequest): Promise<CaptureResponse> {
    return this.request<CaptureResponse>("POST", "/api/clients/capture", { body, timeoutMs: 60_000 });
  }

  ask(question: string, notebookIds: string[]): Promise<AskResponse> {
    const body: { question: string; notebook_ids?: string[] } = { question };
    if (notebookIds.length) body.notebook_ids = notebookIds;
    return this.request<AskResponse>("POST", "/api/clients/ask", { body, timeoutMs: ASK_TIMEOUT_MS });
  }

  async listNotes(notebookId: string): Promise<NoteItem[]> {
    const list = await this.request<NoteItem[]>("GET", `/api/notes?notebook_id=${encodeURIComponent(notebookId)}`);
    return Array.isArray(list) ? list : [];
  }

  async listArtifacts(notebookId: string): Promise<ArtifactItem[]> {
    const list = await this.request<ArtifactItem[]>(
      "GET",
      `/api/artifacts?notebook_id=${encodeURIComponent(notebookId)}`,
    );
    return Array.isArray(list) ? list : [];
  }

  exportArtifactMarkdown(artifactId: string): Promise<string> {
    return this.request<string>("GET", `/api/artifacts/${encodeURIComponent(artifactId)}/export?format=markdown`, {
      raw: true,
      timeoutMs: 60_000,
    });
  }
}
