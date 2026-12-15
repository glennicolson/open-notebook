// Pure URL helpers shared by the main process, the renderers and the tests.

export type NormalizeResult = { ok: true; url: string } | { ok: false; error: string };

const LOOPBACK_HOSTS = new Set(['localhost', '127.0.0.1', '[::1]', '::1']);

export function isLoopbackHost(hostname: string): boolean {
  const h = hostname.toLowerCase();
  return LOOPBACK_HOSTS.has(h) || h.endsWith('.localhost') || /^127\.\d+\.\d+\.\d+$/.test(h);
}

/**
 * Normalise what the user typed as "server URL":
 * - trims whitespace, adds a scheme when missing (http for loopback, https otherwise),
 * - accepts only http/https, rejects embedded credentials,
 * - drops query/hash and trailing slashes (a sub-path deployment keeps its path).
 */
export function normalizeServerUrl(input: string): NormalizeResult {
  const raw = (input ?? '').trim();
  if (!raw) return { ok: false, error: 'Enter the server URL, for example http://localhost:8502.' };

  let candidate = raw;
  if (!/^[a-z][a-z0-9+.-]*:\/\//i.test(candidate)) {
    if (/^[a-z][a-z0-9+.-]*:/i.test(candidate) && !/^[^:/]+:\d+/.test(candidate)) {
      return { ok: false, error: 'Only http:// and https:// server URLs are supported.' };
    }
    const host = candidate.split(/[/:]/)[0] ?? '';
    candidate = `${isLoopbackHost(host) ? 'http' : 'https'}://${candidate}`;
  }

  let parsed: URL;
  try {
    parsed = new URL(candidate);
  } catch {
    return { ok: false, error: 'That does not look like a valid URL.' };
  }
  if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') {
    return { ok: false, error: 'Only http:// and https:// server URLs are supported.' };
  }
  if (!parsed.hostname) return { ok: false, error: 'The URL has no host name.' };
  if (parsed.username || parsed.password) {
    return { ok: false, error: 'Do not put a user name or password in the URL; use the access key field.' };
  }

  const path = parsed.pathname.replace(/\/+$/, '');
  return { ok: true, url: `${parsed.origin}${path}` };
}

/** True when the server is reached over plain http on a non-loopback host. */
export function isInsecureRemote(serverUrl: string): boolean {
  try {
    const u = new URL(serverUrl);
    return u.protocol === 'http:' && !isLoopbackHost(u.hostname);
  } catch {
    return false;
  }
}

export function originOf(url: string): string | null {
  try {
    const u = new URL(url);
    if (u.protocol !== 'http:' && u.protocol !== 'https:') return null;
    return u.origin;
  } catch {
    return null;
  }
}

export function isSameOrigin(a: string, b: string): boolean {
  const oa = originOf(a);
  return oa !== null && oa === originOf(b);
}

export function isHttpUrl(url: string): boolean {
  return originOf(url) !== null;
}

/** Joins the server URL with an API path such as `/api/clients/ping`. */
export function apiUrl(serverUrl: string, path: string, query?: Record<string, string | undefined>): string {
  const base = serverUrl.replace(/\/+$/, '');
  const p = path.startsWith('/') ? path : `/${path}`;
  const qs = query
    ? Object.entries(query)
        .filter((e): e is [string, string] => typeof e[1] === 'string')
        .map(([k, v]) => `${encodeURIComponent(k)}=${encodeURIComponent(v)}`)
        .join('&')
    : '';
  return `${base}${p}${qs ? `?${qs}` : ''}`;
}

/**
 * Builds `${server}${webPath}` for a server-provided `web_path` and makes sure the
 * result stays on the server's origin (a hostile `//evil.example` path is refused).
 */
export function webUrl(serverUrl: string, webPath: string): string | null {
  if (typeof webPath !== 'string' || !webPath.startsWith('/') || webPath.startsWith('//')) return null;
  if (/[\s\\]/.test(webPath)) return null;
  const joined = `${serverUrl.replace(/\/+$/, '')}${webPath}`;
  try {
    const u = new URL(joined);
    if (!isSameOrigin(u.href, serverUrl)) return null;
    return u.href;
  } catch {
    return null;
  }
}
