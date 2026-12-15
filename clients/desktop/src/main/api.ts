// HTTP client for the Open Notebook API. Runs only in the main process (Node fetch);
// the access key never reaches a renderer.

import { errorFromException, errorFromStatus, parseRetryAfter } from '../shared/errors';
import type {
  ActivityResponse,
  AskResponse,
  CaptureResponse,
  Notebook,
  PingResponse,
  Result,
} from '../shared/types';
import { apiUrl } from '../shared/url';
import type { CaptureBody } from '../shared/capture';

export const TIMEOUTS = {
  default: 15_000,
  ping: 10_000,
  ask: 180_000,
  capture: 60_000,
} as const;

export interface Connection {
  serverUrl: string;
  accessKey: string | null;
}

interface RequestOptions {
  method?: 'GET' | 'POST';
  query?: Record<string, string | undefined>;
  body?: unknown;
  timeoutMs?: number;
}

async function readDetail(res: Response): Promise<string | undefined> {
  try {
    const text = await res.text();
    try {
      const json = JSON.parse(text) as { detail?: unknown };
      if (typeof json.detail === 'string') return json.detail;
      if (json.detail !== undefined) return JSON.stringify(json.detail).slice(0, 300);
    } catch {
      /* not JSON */
    }
    return text ? text.slice(0, 200) : undefined;
  } catch {
    return undefined;
  }
}

export async function request<T>(conn: Connection, path: string, opts: RequestOptions = {}): Promise<Result<T>> {
  if (!conn.serverUrl) {
    return { ok: false, error: { kind: 'config', message: 'No server is configured yet. Open Settings to add one.' } };
  }
  const timeoutMs = opts.timeoutMs ?? TIMEOUTS.default;
  const headers: Record<string, string> = { Accept: 'application/json' };
  if (conn.accessKey) headers.Authorization = `Bearer ${conn.accessKey}`;
  if (opts.body !== undefined) headers['Content-Type'] = 'application/json';

  let res: Response;
  try {
    res = await fetch(apiUrl(conn.serverUrl, path, opts.query), {
      method: opts.method ?? 'GET',
      headers,
      body: opts.body !== undefined ? JSON.stringify(opts.body) : undefined,
      signal: AbortSignal.timeout(timeoutMs),
      // Never follow redirects: the Bearer key must only go to the configured server.
      redirect: 'manual',
      cache: 'no-store',
    });
  } catch (err) {
    return { ok: false, error: errorFromException(err, timeoutMs) };
  }

  if (res.status >= 300 && res.status < 400) {
    const location = res.headers.get('location');
    return {
      ok: false,
      error: {
        kind: 'http',
        status: res.status,
        message: `The server redirected the request${location ? ` to ${location.slice(0, 200)}` : ''}. Use the final address as the server URL (for example https:// instead of http://).`,
      },
    };
  }

  if (!res.ok) {
    const detail = await readDetail(res);
    return { ok: false, error: errorFromStatus(res.status, detail, parseRetryAfter(res.headers.get('retry-after'))) };
  }
  try {
    return { ok: true, data: (await res.json()) as T };
  } catch (err) {
    const e = errorFromException(err, timeoutMs);
    if (e.kind === 'timeout') return { ok: false, error: e };
    return {
      ok: false,
      error: { kind: 'bad_response', message: 'The server answered with something that is not JSON. Is the server URL pointing at Open Notebook?' },
    };
  }
}

export function ping(conn: Connection): Promise<Result<PingResponse>> {
  return request<PingResponse>(conn, '/api/clients/ping', { timeoutMs: TIMEOUTS.ping });
}

export async function listNotebooks(conn: Connection): Promise<Result<Notebook[]>> {
  const r = await request<unknown>(conn, '/api/notebooks', { query: { archived: 'false', order_by: 'updated desc' } });
  if (!r.ok) return r;
  if (!Array.isArray(r.data)) return { ok: false, error: { kind: 'bad_response', message: 'Unexpected notebook list from the server.' } };
  const notebooks = r.data
    .filter((n): n is Notebook => !!n && typeof n.id === 'string' && typeof n.name === 'string')
    .map((n) => ({ id: n.id, name: n.name, archived: n.archived, updated: n.updated }));
  return { ok: true, data: notebooks };
}

export async function ask(conn: Connection, question: string, notebookId: string | null): Promise<Result<AskResponse>> {
  const body: { question: string; notebook_ids?: string[] } = { question };
  if (notebookId) body.notebook_ids = [notebookId];
  const r = await request<AskResponse>(conn, '/api/clients/ask', { method: 'POST', body, timeoutMs: TIMEOUTS.ask });
  if (!r.ok) return r;
  if (!r.data || typeof r.data.answer !== 'string') {
    return { ok: false, error: { kind: 'bad_response', message: 'The server returned an unexpected answer format.' } };
  }
  return { ok: true, data: { ...r.data, citations: Array.isArray(r.data.citations) ? r.data.citations : [] } };
}

export function capture(conn: Connection, body: CaptureBody): Promise<Result<CaptureResponse>> {
  return request<CaptureResponse>(conn, '/api/clients/capture', { method: 'POST', body, timeoutMs: TIMEOUTS.capture });
}

export function activity(conn: Connection, since: string): Promise<Result<ActivityResponse>> {
  return request<ActivityResponse>(conn, '/api/clients/activity', { query: { since } });
}
