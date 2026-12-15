// Talking to the Open Notebook API from the setup screen.
// Requests go through CapacitorHttp (native networking) so the server does
// not need to allow the app's origin in CORS.

import { apiUrl } from './server-url';

export interface HttpResponseLike {
  status: number;
  data: unknown;
  headers?: Record<string, string>;
}

export type HttpGet = (url: string, headers: Record<string, string>, timeoutMs: number) => Promise<HttpResponseLike>;

export type PingResult =
  | { kind: 'ok'; apiVersion?: string }
  | { kind: 'unauthorized'; message: string }
  | { kind: 'http-error'; status: number; message: string }
  | { kind: 'not-open-notebook'; message: string }
  | { kind: 'unreachable'; message: string };

export function authHeaders(accessKey: string | null | undefined): Record<string, string> {
  const headers: Record<string, string> = { Accept: 'application/json' };
  const key = (accessKey ?? '').trim();
  if (key) headers.Authorization = `Bearer ${key}`;
  return headers;
}

function parseBody(data: unknown): unknown {
  if (typeof data === 'string') {
    try {
      return JSON.parse(data);
    } catch {
      return data;
    }
  }
  return data;
}

function detail(data: unknown): string | undefined {
  const body = parseBody(data);
  if (body && typeof body === 'object' && 'detail' in body) {
    const d = (body as { detail: unknown }).detail;
    if (typeof d === 'string') return d;
  }
  return undefined;
}

function headerValue(headers: Record<string, string> | undefined, name: string): string | undefined {
  if (!headers) return undefined;
  const wanted = name.toLowerCase();
  for (const [k, v] of Object.entries(headers)) if (k.toLowerCase() === wanted) return v;
  return undefined;
}

/** Turn a ping response into a result the UI can show. */
export function interpretPing(res: HttpResponseLike): PingResult {
  const body = parseBody(res.data);
  if (res.status === 200) {
    if (body && typeof body === 'object' && (body as { ok?: unknown }).ok === true) {
      const v = (body as { api_version?: unknown }).api_version;
      return { kind: 'ok', apiVersion: typeof v === 'string' ? v : undefined };
    }
    return {
      kind: 'not-open-notebook',
      message: 'The server answered, but not like Open Notebook. Check the address (it should be the web app address).',
    };
  }
  if (res.status === 401 || res.status === 403) {
    return {
      kind: 'unauthorized',
      message: 'The server rejected the access key: it is missing, invalid or revoked. Create one in the web app under Settings > Access keys.',
    };
  }
  if (res.status === 404) {
    return {
      kind: 'not-open-notebook',
      message: 'This server has no client API (/api/clients/ping not found). Check the address or update Open Notebook.',
    };
  }
  if (res.status === 429) {
    const retry = headerValue(res.headers, 'Retry-After');
    return {
      kind: 'http-error',
      status: 429,
      message: `Too many requests${retry ? `; try again in ${retry} seconds` : '; try again shortly'}.`,
    };
  }
  return {
    kind: 'http-error',
    status: res.status,
    message: `The server returned HTTP ${res.status}${detail(res.data) ? `: ${detail(res.data)}` : ''}.`,
  };
}

/** GET /api/clients/ping. Never throws. */
export async function pingServer(
  get: HttpGet,
  serverUrl: string,
  accessKey: string | null | undefined,
  timeoutMs = 10_000,
): Promise<PingResult> {
  try {
    const res = await get(apiUrl(serverUrl, '/api/clients/ping'), authHeaders(accessKey), timeoutMs);
    return interpretPing(res);
  } catch (err) {
    const reason = err instanceof Error && err.message ? ` (${err.message})` : '';
    return { kind: 'unreachable', message: `Could not reach the server${reason}.` };
  }
}
