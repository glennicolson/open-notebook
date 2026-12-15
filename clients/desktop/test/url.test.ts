import { describe, expect, it } from 'vitest';

import { apiUrl, isInsecureRemote, isSameOrigin, normalizeServerUrl, webUrl } from '../src/shared/url';

describe('normalizeServerUrl', () => {
  it.each([
    ['http://localhost:8502', 'http://localhost:8502'],
    ['http://localhost:8502/', 'http://localhost:8502'],
    ['  https://notebook.example.com///  ', 'https://notebook.example.com'],
    ['localhost:3000', 'http://localhost:3000'],
    ['127.0.0.1:5055', 'http://127.0.0.1:5055'],
    ['notebook.example.com', 'https://notebook.example.com'],
    ['https://notebook.example.com/sub/path/?x=1#frag', 'https://notebook.example.com/sub/path'],
    ['HTTPS://Notebook.Example.com', 'https://notebook.example.com'],
    ['http://192.0.2.10:8502', 'http://192.0.2.10:8502'],
  ])('%s -> %s', (input, expected) => {
    expect(normalizeServerUrl(input)).toEqual({ ok: true, url: expected });
  });

  it.each(['', '   ', 'ftp://notebook.example.com', 'javascript:alert(1)', 'file:///etc/passwd', 'http://', 'mailto:a@b'])(
    'rejects %j',
    (input) => {
      expect(normalizeServerUrl(input).ok).toBe(false);
    },
  );

  it('rejects credentials in the URL', () => {
    const r = normalizeServerUrl('https://user:pw@notebook.example.com');
    expect(r.ok).toBe(false);
  });
});

describe('origin helpers', () => {
  it('compares origins', () => {
    expect(isSameOrigin('http://localhost:8502/notebooks', 'http://localhost:8502')).toBe(true);
    expect(isSameOrigin('http://localhost:8503', 'http://localhost:8502')).toBe(false);
    expect(isSameOrigin('https://notebook.example.com', 'http://notebook.example.com')).toBe(false);
    expect(isSameOrigin('file:///x', 'file:///x')).toBe(false);
  });

  it('flags plain http to non-loopback hosts', () => {
    expect(isInsecureRemote('http://192.0.2.10:8502')).toBe(true);
    expect(isInsecureRemote('http://localhost:8502')).toBe(false);
    expect(isInsecureRemote('https://notebook.example.com')).toBe(false);
  });

  it('builds API URLs with encoded query strings', () => {
    expect(apiUrl('http://localhost:8502/', '/api/notebooks', { archived: 'false', order_by: 'updated desc' })).toBe(
      'http://localhost:8502/api/notebooks?archived=false&order_by=updated%20desc',
    );
    expect(apiUrl('https://notebook.example.com/base', 'api/clients/ping')).toBe(
      'https://notebook.example.com/base/api/clients/ping',
    );
    expect(apiUrl('http://localhost:8502', '/api/x', { a: undefined })).toBe('http://localhost:8502/api/x');
  });
});

describe('webUrl', () => {
  const server = 'https://notebook.example.com';
  it('prefixes server-relative paths', () => {
    expect(webUrl(server, '/sources/source%3Aabc123')).toBe('https://notebook.example.com/sources/source%3Aabc123');
    expect(webUrl('http://localhost:8502', '/notebooks/notebook%3Aabc')).toBe('http://localhost:8502/notebooks/notebook%3Aabc');
  });
  it('refuses paths that would leave the server origin', () => {
    expect(webUrl(server, '//evil.example/x')).toBeNull();
    expect(webUrl(server, 'https://evil.example/x')).toBeNull();
    expect(webUrl(server, '/\\evil.example')).toBeNull();
    expect(webUrl(server, '@evil.example')).toBeNull();
    expect(webUrl(server, '')).toBeNull();
  });
});
