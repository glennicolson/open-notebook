// Maps HTTP status codes / fetch failures to the user-facing errors the overlay,
// the setup window and the menu show.

import type { BridgeError } from './types';

export function parseRetryAfter(value: string | null | undefined, now = Date.now()): number | undefined {
  if (!value) return undefined;
  const secs = Number(value.trim());
  if (Number.isFinite(secs) && secs >= 0) return Math.ceil(secs);
  const date = Date.parse(value);
  if (!Number.isNaN(date)) return Math.max(0, Math.ceil((date - now) / 1000));
  return undefined;
}

export function errorFromStatus(status: number, detail?: string, retryAfter?: number): BridgeError {
  const d = detail ? ` (${detail.slice(0, 300)})` : '';
  if (status === 401) {
    return {
      kind: 'auth',
      status,
      message: 'The server rejected the access key: it is missing, invalid or revoked. Update it in Settings.',
    };
  }
  if (status === 403) return { kind: 'auth', status, message: `Access denied by the server${d}.` };
  if (status === 429) {
    return {
      kind: 'rate_limit',
      status,
      retryAfterSeconds: retryAfter,
      message: `The server is rate limiting requests; try again ${retryAfter !== undefined ? `in ${retryAfter} s` : 'shortly'}.`,
    };
  }
  if (status === 404) return { kind: 'http', status, message: `Not found on the server${d}. Is the server URL right and up to date?` };
  if (status >= 500) return { kind: 'http', status, message: `The server had an error (HTTP ${status})${d}.` };
  return { kind: 'http', status, message: `Request failed (HTTP ${status})${d}.` };
}

export function errorFromException(err: unknown, timeoutMs: number): BridgeError {
  const e = err as { name?: string; message?: string; cause?: { code?: string; message?: string } } | undefined;
  if (e?.name === 'TimeoutError' || e?.name === 'AbortError') {
    return { kind: 'timeout', message: `The server did not answer within ${Math.round(timeoutMs / 1000)} s.` };
  }
  const code = e?.cause?.code ?? '';
  const why = code || e?.cause?.message || e?.message || 'unknown error';
  if (/CERT|SSL|TLS/i.test(why)) {
    return { kind: 'network', message: `Secure connection failed (${why}). Check the server's HTTPS certificate.` };
  }
  return { kind: 'network', message: `Could not reach the server (${why}). Check the URL and that the server is running.` };
}
