import { describe, expect, it } from 'vitest';
import { apiUrl, isLocalHostname, maskAccessKey, normalizeServerUrl } from '../www/src/server-url';

describe('normalizeServerUrl', () => {
  it('accepts https and strips trailing slashes', () => {
    expect(normalizeServerUrl('https://notebook.example.com/')).toEqual({ ok: true, url: 'https://notebook.example.com' });
    expect(normalizeServerUrl('  https://notebook.example.com///  ')).toEqual({
      ok: true,
      url: 'https://notebook.example.com',
    });
  });

  it('adds https:// when no scheme is given', () => {
    expect(normalizeServerUrl('notebook.example.com')).toEqual({ ok: true, url: 'https://notebook.example.com' });
    expect(normalizeServerUrl('notebook.example.com:8443/nb/')).toEqual({
      ok: true,
      url: 'https://notebook.example.com:8443/nb',
    });
  });

  it('treats "localhost:8502" as a host, not a scheme', () => {
    expect(normalizeServerUrl('localhost:8502')).toEqual({ ok: true, url: 'https://localhost:8502' });
  });

  it('keeps ports and sub-paths, lower-cases the host', () => {
    expect(normalizeServerUrl('HTTPS://Notebook.Example.com:8443/Open/')).toEqual({
      ok: true,
      url: 'https://notebook.example.com:8443/Open',
    });
  });

  it('allows http only for local addresses', () => {
    for (const url of [
      'http://localhost:8502',
      'http://127.0.0.1:5055',
      'http://10.0.2.2:8502',
      'http://172.16.0.5',
      'http://10.0.0.10:3000',
      'http://100.100.1.1',
      'http://[::1]:8502',
      'http://[fd00::5]',
      'http://nas',
      'http://nas.local:8502',
      'http://notebook.home.arpa',
      'http://box.lan',
    ]) {
      expect(normalizeServerUrl(url), url).toMatchObject({ ok: true });
    }
    for (const url of ['http://notebook.example.com', 'http://192.0.2.10:8502', 'http://8.8.8.8', 'http://172.32.0.1']) {
      const r = normalizeServerUrl(url);
      expect(r.ok, url).toBe(false);
      if (!r.ok) expect(r.error).toMatch(/https/);
    }
  });

  it('rejects empty, malformed and non-http input', () => {
    expect(normalizeServerUrl('').ok).toBe(false);
    expect(normalizeServerUrl('   ').ok).toBe(false);
    expect(normalizeServerUrl('https://').ok).toBe(false);
    expect(normalizeServerUrl('ftp://notebook.example.com').ok).toBe(false);
    expect(normalizeServerUrl('javascript:alert(1)').ok).toBe(false);
    expect(normalizeServerUrl('https://note book.example.com').ok).toBe(false);
  });

  it('rejects credentials, queries and fragments', () => {
    expect(normalizeServerUrl('https://user:pw@notebook.example.com').ok).toBe(false);
    expect(normalizeServerUrl('https://notebook.example.com/?x=1').ok).toBe(false);
    expect(normalizeServerUrl('https://notebook.example.com/#top').ok).toBe(false);
  });
});

describe('isLocalHostname', () => {
  it('recognises loopback and private ranges', () => {
    expect(isLocalHostname('localhost')).toBe(true);
    expect(isLocalHostname('app.localhost')).toBe(true);
    expect(isLocalHostname('127.0.0.1')).toBe(true);
    expect(isLocalHostname('169.254.1.1')).toBe(true);
    expect(isLocalHostname('[::1]')).toBe(true);
    expect(isLocalHostname('fe80::1')).toBe(true);
  });

  it('rejects public names and addresses', () => {
    expect(isLocalHostname('notebook.example.com')).toBe(false);
    expect(isLocalHostname('192.0.2.10')).toBe(false);
    expect(isLocalHostname('100.128.0.1')).toBe(false);
    expect(isLocalHostname('2001:db8::1')).toBe(false);
    expect(isLocalHostname('localhost.example.com')).toBe(false);
    expect(isLocalHostname('')).toBe(false);
  });
});

describe('apiUrl and maskAccessKey', () => {
  it('joins paths', () => {
    expect(apiUrl('https://notebook.example.com', '/api/clients/ping')).toBe(
      'https://notebook.example.com/api/clients/ping',
    );
    expect(apiUrl('https://notebook.example.com/nb/', 'api/notebooks')).toBe('https://notebook.example.com/nb/api/notebooks');
  });

  it('never shows the whole key', () => {
    expect(maskAccessKey('')).toBe('not set');
    expect(maskAccessKey('short')).not.toContain('short');
    const masked = maskAccessKey('onk_abcdefghijklmnopqrstuvwxyz');
    expect(masked).not.toContain('abcdefghijklmnopqrstuvwx');
    expect(masked.startsWith('onk_')).toBe(true);
  });
});
