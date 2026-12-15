// Server URL validation for the setup screen.
//
// The same rules are mirrored in the native share code (SharedStore.swift and
// ShareActivity.java only read what this code saved, so they do not re-validate).

export type ServerUrlResult =
  | { ok: true; url: string }
  | { ok: false; error: string };

const SCHEME_RE = /^[a-z][a-z0-9+.-]*:\/\//i;

const LOCAL_SUFFIXES = ['.localhost', '.local', '.lan', '.home.arpa', '.internal'];

function parseIPv4(host: string): number[] | null {
  const parts = host.split('.');
  if (parts.length !== 4) return null;
  const nums: number[] = [];
  for (const part of parts) {
    if (!/^\d{1,3}$/.test(part)) return null;
    const n = Number(part);
    if (n > 255) return null;
    nums.push(n);
  }
  return nums;
}

/**
 * True for addresses that are only reachable on this device or a private
 * network: loopback, RFC 1918, link-local, CGNAT (used by VPN overlays such as
 * Tailscale), IPv6 ULA/link-local, `localhost`, single-label names and the
 * usual private DNS suffixes. Plain http is allowed only for these.
 */
export function isLocalHostname(hostname: string): boolean {
  let host = hostname.trim().toLowerCase();
  if (host.startsWith('[') && host.endsWith(']')) host = host.slice(1, -1);
  if (host.endsWith('.')) host = host.slice(0, -1);
  if (!host) return false;

  if (host === 'localhost') return true;
  if (LOCAL_SUFFIXES.some((suffix) => host.endsWith(suffix))) return true;

  const v4 = parseIPv4(host);
  if (v4) {
    const [a, b] = v4;
    return (
      a === 127 ||
      a === 10 ||
      (a === 172 && b >= 16 && b <= 31) ||
      (a === 192 && b === 168) ||
      (a === 169 && b === 254) ||
      (a === 100 && b >= 64 && b <= 127)
    );
  }

  if (host.includes(':')) {
    // IPv6 literal
    if (host === '::1') return true;
    if (/^f[cd][0-9a-f]{0,2}:/.test(host)) return true; // fc00::/7 unique local
    if (/^fe[89ab][0-9a-f]?:/.test(host)) return true; // fe80::/10 link-local
    return false;
  }

  // Single-label names (e.g. "nas") only resolve on a local network.
  return !host.includes('.');
}

/**
 * Normalise what the user typed into a server URL: adds https:// when no
 * scheme is given, strips trailing slashes, and rejects anything that is not
 * an http(s) origin (with an optional sub-path). Plain http is only accepted
 * for local addresses.
 */
export function normalizeServerUrl(input: string): ServerUrlResult {
  const raw = input.trim();
  if (!raw) return { ok: false, error: 'Enter the address of your Open Notebook server.' };
  if (/\s/.test(raw)) return { ok: false, error: 'The address cannot contain spaces.' };

  const withScheme = SCHEME_RE.test(raw) ? raw : `https://${raw}`;
  let parsed: URL;
  try {
    parsed = new URL(withScheme);
  } catch {
    return { ok: false, error: 'That does not look like a valid address.' };
  }

  if (parsed.protocol !== 'https:' && parsed.protocol !== 'http:') {
    return { ok: false, error: 'The address must start with https:// (or http:// for a local server).' };
  }
  if (!parsed.hostname) return { ok: false, error: 'The address has no host name.' };
  if (parsed.username || parsed.password) {
    return { ok: false, error: 'Do not put a user name or password in the address; use the access key field.' };
  }
  if (parsed.search || parsed.hash || withScheme.includes('#') || /\?/.test(withScheme)) {
    return { ok: false, error: 'Remove the ?query or #fragment from the address.' };
  }
  if (parsed.protocol === 'http:' && !isLocalHostname(parsed.hostname)) {
    return {
      ok: false,
      error:
        'Use https:// for servers on the internet. Plain http:// is only allowed for local addresses (localhost or a private network).',
    };
  }

  const path = parsed.pathname.replace(/\/+$/, '');
  return { ok: true, url: `${parsed.protocol}//${parsed.host}${path}` };
}

/** Join the server URL and an API path (which must start with a slash). */
export function apiUrl(serverUrl: string, path: string): string {
  return `${serverUrl.replace(/\/+$/, '')}${path.startsWith('/') ? path : `/${path}`}`;
}

/** Show a saved access key without revealing it. */
export function maskAccessKey(key: string | null | undefined): string {
  if (!key) return 'not set';
  if (key.length <= 8) return '••••••••';
  return `${key.slice(0, 4)}••••••••${key.slice(-2)}`;
}
