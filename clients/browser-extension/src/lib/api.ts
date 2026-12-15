/**
 * Open Notebook client API calls. Pure: takes the settings and an optional fetch
 * implementation, so it runs in the background worker, extension pages and tests.
 * Never called from content scripts.
 */
import { joinUrl } from "./url";

export const DEFAULT_TIMEOUT_MS = 180_000;
export const QUESTION_MAX = 4000;
export const TEXT_MAX = 2_000_000;

export interface Connection {
  /** Normalised server base URL (no trailing slash). */
  base: string;
  /** Access key ("onk_..."); may be empty when the server has no login. */
  accessKey: string;
}

export type ApiErrorKind =
  | "config"
  | "auth"
  | "forbidden"
  | "not_found"
  | "rate_limited"
  | "validation"
  | "server"
  | "http"
  | "network"
  | "timeout"
  | "aborted"
  | "bad_response";

export class ApiError extends Error {
  constructor(
    public readonly kind: ApiErrorKind,
    message: string,
    public readonly status?: number,
    public readonly retryAfterSeconds?: number,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

export interface Notebook {
  id: string;
  name: string;
  description?: string;
  archived?: boolean;
  source_count?: number;
  note_count?: number;
  updated?: string;
}

export interface Citation {
  ref: string;
  kind?: string;
  id?: string;
  title?: string;
  notebooks?: { id: string; name: string }[];
  web_path?: string;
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

export interface PingResponse {
  ok: boolean;
  api_version?: string;
  server_time?: string;
}

export type CaptureBody =
  | { notebook_id: string; url: string; title?: string }
  | { notebook_id: string; text: string; title?: string; page_url?: string };

/**
 * Parse a Retry-After header (seconds or an HTTP date) into whole seconds.
 * Returns undefined when absent or unparsable.
 */
export function parseRetryAfter(value: string | null | undefined, now: number = Date.now()): number | undefined {
  if (!value) return undefined;
  const v = value.trim();
  if (/^\d+$/.test(v)) return Number(v);
  const date = Date.parse(v);
  if (Number.isNaN(date)) return undefined;
  return Math.max(0, Math.ceil((date - now) / 1000));
}

/** Pull `detail` out of a FastAPI error body (string, or a validation error list). */
export function extractDetail(body: unknown): string | undefined {
  if (!body || typeof body !== "object") return undefined;
  const detail = (body as { detail?: unknown }).detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    const parts = detail
      .map((d) => (d && typeof d === "object" && typeof (d as { msg?: unknown }).msg === "string" ? (d as { msg: string }).msg : ""))
      .filter(Boolean);
    if (parts.length) return parts.join("; ");
  }
  return undefined;
}

/** Map an HTTP error response to a user-readable ApiError. */
export function httpError(status: number, detail: string | undefined, retryAfterSeconds?: number): ApiError {
  const suffix = detail ? ` (${detail})` : "";
  switch (status) {
    case 401:
      return new ApiError(
        "auth",
        "The server rejected the access key: it is missing, invalid or has been revoked. Check it in the extension options.",
        status,
      );
    case 403:
      return new ApiError("forbidden", `Access denied by the server${suffix}.`, status);
    case 404:
      return new ApiError("not_found", `Not found on the server${suffix}. Is the server URL right and up to date?`, status);
    case 413:
      return new ApiError("validation", `That is too large for the server${suffix}.`, status);
    case 400:
    case 422:
      return new ApiError("validation", `The server could not accept the request${suffix}.`, status);
    case 429: {
      const wait = retryAfterSeconds !== undefined ? ` Try again in ${formatSeconds(retryAfterSeconds)}.` : " Try again shortly.";
      return new ApiError("rate_limited", `Too many requests: the server asked to slow down.${wait}`, status, retryAfterSeconds);
    }
    default:
      if (status >= 500) {
        return new ApiError("server", `The server had a problem (HTTP ${status})${suffix}.`, status);
      }
      return new ApiError("http", `Request failed (HTTP ${status})${suffix}.`, status);
  }
}

export function formatSeconds(s: number): string {
  if (s < 90) return `${s} s`;
  const m = Math.round(s / 60);
  return `${m} min`;
}

export interface RequestOptions {
  method?: "GET" | "POST";
  body?: unknown;
  timeoutMs?: number;
  signal?: AbortSignal;
  fetchImpl?: typeof fetch;
}

/** Perform one JSON request against `${base}${path}` with auth, timeout and error mapping. */
export async function apiRequest<T>(conn: Connection, path: string, opts: RequestOptions = {}): Promise<T> {
  if (!conn.base) {
    throw new ApiError("config", "No server is configured. Open the extension options and set the server URL.");
  }
  const fetchImpl = opts.fetchImpl ?? globalThis.fetch.bind(globalThis);
  const timeoutMs = opts.timeoutMs ?? DEFAULT_TIMEOUT_MS;
  const controller = new AbortController();
  let timedOut = false;
  const timer = setTimeout(() => {
    timedOut = true;
    controller.abort();
  }, timeoutMs);
  const onOuterAbort = () => controller.abort();
  if (opts.signal) {
    if (opts.signal.aborted) controller.abort();
    else opts.signal.addEventListener("abort", onOuterAbort, { once: true });
  }

  const headers: Record<string, string> = { Accept: "application/json" };
  if (conn.accessKey) headers.Authorization = `Bearer ${conn.accessKey}`;
  if (opts.body !== undefined) headers["Content-Type"] = "application/json";

  let res: Response;
  try {
    res = await fetchImpl(joinUrl(conn.base, path), {
      method: opts.method ?? "GET",
      headers,
      body: opts.body !== undefined ? JSON.stringify(opts.body) : undefined,
      signal: controller.signal,
      credentials: "omit",
      cache: "no-store",
    });
  } catch (err) {
    if (timedOut) {
      throw new ApiError("timeout", `No response from the server after ${formatSeconds(Math.round(timeoutMs / 1000))}.`);
    }
    if (controller.signal.aborted) throw new ApiError("aborted", "Cancelled.");
    void err;
    throw new ApiError(
      "network",
      `Cannot reach the server at ${conn.base}. Check that it is running, the URL is right and you are online.`,
    );
  } finally {
    clearTimeout(timer);
    opts.signal?.removeEventListener("abort", onOuterAbort);
  }

  let parsed: unknown = undefined;
  const text = await res.text().catch(() => "");
  if (text) {
    try {
      parsed = JSON.parse(text);
    } catch {
      parsed = undefined;
    }
  }
  if (!res.ok) {
    throw httpError(res.status, extractDetail(parsed), parseRetryAfter(res.headers.get("Retry-After")));
  }
  if (parsed === undefined) {
    throw new ApiError(
      "bad_response",
      "The server answered with something that is not JSON. Is the server URL pointing at Open Notebook?",
      res.status,
    );
  }
  return parsed as T;
}

export function ping(conn: Connection, opts: RequestOptions = {}): Promise<PingResponse> {
  return apiRequest<PingResponse>(conn, "/api/clients/ping", { timeoutMs: 20_000, ...opts });
}

export async function listNotebooks(conn: Connection, opts: RequestOptions = {}): Promise<Notebook[]> {
  const data = await apiRequest<unknown>(conn, "/api/notebooks?archived=false&order_by=updated%20desc", {
    timeoutMs: 30_000,
    ...opts,
  });
  if (!Array.isArray(data)) throw new ApiError("bad_response", "Unexpected notebook list from the server.");
  return data.filter(
    (n): n is Notebook => !!n && typeof n === "object" && typeof (n as Notebook).id === "string",
  );
}

export function validateQuestion(question: string): string {
  const q = question.trim();
  if (!q) throw new ApiError("validation", "Type a question first.");
  if (q.length > QUESTION_MAX) {
    throw new ApiError("validation", `The question is too long (${q.length} characters, the limit is ${QUESTION_MAX}).`);
  }
  return q;
}

export async function ask(
  conn: Connection,
  question: string,
  notebookIds: string[],
  opts: RequestOptions = {},
): Promise<AskResponse> {
  const body: { question: string; notebook_ids?: string[] } = { question: validateQuestion(question) };
  if (notebookIds.length) body.notebook_ids = notebookIds;
  const data = await apiRequest<AskResponse>(conn, "/api/clients/ask", { method: "POST", body, ...opts });
  if (!data || typeof data.answer !== "string") {
    throw new ApiError("bad_response", "Unexpected answer format from the server.");
  }
  return { ...data, citations: Array.isArray(data.citations) ? data.citations : [] };
}

export function capture(conn: Connection, body: CaptureBody, opts: RequestOptions = {}): Promise<CaptureResponse> {
  if (!body.notebook_id) throw new ApiError("validation", "Choose a notebook first.");
  if ("text" in body) {
    if (!body.text.trim()) throw new ApiError("validation", "There is no selected text to save.");
    if (body.text.length > TEXT_MAX) {
      throw new ApiError("validation", `The text is too long (limit ${TEXT_MAX.toLocaleString("en")} characters).`);
    }
  }
  return apiRequest<CaptureResponse>(conn, "/api/clients/capture", { method: "POST", body, timeoutMs: 60_000, ...opts });
}

/** Build the capture body for a selection, with a readable title. */
export function selectionCaptureBody(
  notebookId: string,
  text: string,
  pageUrl: string | undefined,
  pageTitle: string | undefined,
): CaptureBody {
  const body: CaptureBody = { notebook_id: notebookId, text };
  const titleBase = (pageTitle ?? "").trim() || (pageUrl ?? "").trim();
  if (titleBase) body.title = truncate(`Selection: ${titleBase}`, 200);
  if (pageUrl) body.page_url = pageUrl;
  return body;
}

export function truncate(s: string, max: number): string {
  return s.length <= max ? s : `${s.slice(0, max - 1).trimEnd()}…`;
}
