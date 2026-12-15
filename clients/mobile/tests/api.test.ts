import { describe, expect, it } from 'vitest';
import { authHeaders, interpretPing, pingServer, type HttpGet } from '../www/src/api';

describe('authHeaders', () => {
  it('sends a bearer token only when a key is set', () => {
    expect(authHeaders('onk_x')).toEqual({ Accept: 'application/json', Authorization: 'Bearer onk_x' });
    expect(authHeaders('  ')).toEqual({ Accept: 'application/json' });
    expect(authHeaders(undefined)).toEqual({ Accept: 'application/json' });
  });
});

describe('interpretPing', () => {
  it('recognises a healthy server (object or JSON string body)', () => {
    expect(interpretPing({ status: 200, data: { ok: true, api_version: '1' } })).toEqual({ kind: 'ok', apiVersion: '1' });
    expect(interpretPing({ status: 200, data: '{"ok":true}' })).toEqual({ kind: 'ok', apiVersion: undefined });
  });

  it('flags something that is not Open Notebook', () => {
    expect(interpretPing({ status: 200, data: '<html></html>' }).kind).toBe('not-open-notebook');
    expect(interpretPing({ status: 404, data: { detail: 'Not Found' } }).kind).toBe('not-open-notebook');
  });

  it('explains 401 and 429', () => {
    expect(interpretPing({ status: 401, data: { detail: 'Invalid key' } }).kind).toBe('unauthorized');
    const r = interpretPing({ status: 429, data: {}, headers: { 'retry-after': '30' } });
    expect(r).toMatchObject({ kind: 'http-error', status: 429 });
    if (r.kind === 'http-error') expect(r.message).toContain('30 seconds');
  });

  it('includes the server detail for other errors', () => {
    const r = interpretPing({ status: 500, data: { detail: 'Database unavailable' } });
    expect(r.kind).toBe('http-error');
    if (r.kind === 'http-error') expect(r.message).toContain('Database unavailable');
  });
});

describe('pingServer', () => {
  it('calls /api/clients/ping with the key', async () => {
    const calls: Array<{ url: string; headers: Record<string, string> }> = [];
    const get: HttpGet = async (url, headers) => {
      calls.push({ url, headers });
      return { status: 200, data: { ok: true } };
    };
    await expect(pingServer(get, 'https://notebook.example.com', 'onk_k')).resolves.toMatchObject({ kind: 'ok' });
    expect(calls[0].url).toBe('https://notebook.example.com/api/clients/ping');
    expect(calls[0].headers.Authorization).toBe('Bearer onk_k');
  });

  it('reports network failures as unreachable without throwing', async () => {
    const get: HttpGet = async () => {
      throw new Error('timed out');
    };
    await expect(pingServer(get, 'https://notebook.example.com', '')).resolves.toMatchObject({ kind: 'unreachable' });
  });
});
