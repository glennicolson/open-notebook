/**
 * Pure URL helpers (no browser APIs), unit-tested in test/url.test.ts.
 */

export interface NormalisedServer {
  /** Base URL every API path is appended to, e.g. "https://notebook.example.com". No trailing slash. */
  base: string;
  /** Plain origin, e.g. "http://localhost:8502". */
  origin: string;
  /**
   * Host permission match pattern for exactly this host, e.g. "http://localhost/*".
   * Ports are left out on purpose: Firefox rejects match patterns that contain a
   * port, and in Chrome a pattern without a port matches every port of that host.
   */
  pattern: string;
}

const LOCAL_HOST_RE = /^(localhost|127\.\d+\.\d+\.\d+|\[::1\]|\d+\.\d+\.\d+\.\d+|[^/:]+\.(localhost|local|test|lan|internal|home\.arpa))(:\d+)?(\/|$)/i;

/**
 * Turn whatever the user typed into a usable server base URL.
 *
 * - trims whitespace, adds a scheme when missing (http:// for localhost / IP / .local
 *   style hosts, https:// otherwise)
 * - only http and https are accepted
 * - drops user:password@, query string and fragment
 * - strips trailing slashes and a trailing "/api" (clients call `${base}/api/...`)
 *
 * Throws an Error with a user-readable message when the input is not usable.
 */
export function normaliseServerUrl(input: string): NormalisedServer {
  let raw = (input ?? "").trim();
  if (!raw) throw new Error("Enter the server URL, for example https://notebook.example.com");
  if (!/^[a-z][a-z0-9+.-]*:\/\//i.test(raw)) {
    raw = (LOCAL_HOST_RE.test(raw) ? "http://" : "https://") + raw;
  }
  let url: URL;
  try {
    url = new URL(raw);
  } catch {
    throw new Error(`"${input.trim()}" is not a valid URL`);
  }
  if (url.protocol !== "http:" && url.protocol !== "https:") {
    throw new Error("The server URL must start with http:// or https://");
  }
  if (!url.hostname) throw new Error("The server URL has no host name");
  url.username = "";
  url.password = "";
  url.search = "";
  url.hash = "";
  let path = url.pathname.replace(/\/+$/, "");
  path = path.replace(/\/api$/i, "");
  const origin = url.origin;
  return {
    base: origin + path,
    origin,
    pattern: `${url.protocol}//${url.hostname}/*`,
  };
}

/** Host permission pattern for an already-normalised base URL (or "" if it is not valid). */
export function permissionPatternFor(base: string | undefined | null): string {
  if (!base) return "";
  try {
    return normaliseServerUrl(base).pattern;
  } catch {
    return "";
  }
}

/** Join the server base with an API or web path ("/api/..." or "/sources/..."). */
export function joinUrl(base: string, path: string): string {
  const b = base.replace(/\/+$/, "");
  const p = path.startsWith("/") ? path : `/${path}`;
  return b + p;
}

/** Only real web pages can be captured as URL sources. */
export function isCapturableUrl(url: string | undefined | null): boolean {
  if (!url) return false;
  try {
    const u = new URL(url);
    return u.protocol === "http:" || u.protocol === "https:";
  } catch {
    return false;
  }
}

const TRACKING_PARAMS = new Set([
  "fbclid",
  "gclid",
  "dclid",
  "msclkid",
  "mc_cid",
  "mc_eid",
  "igshid",
  "yclid",
  "_hsenc",
  "_hsmi",
]);

/**
 * Clean a page URL before capturing it: drop the #fragment and common tracking
 * parameters (utm_*, fbclid, gclid, ...). Everything else is kept unchanged.
 * Returns the input unchanged if it cannot be parsed.
 */
export function cleanPageUrl(url: string): string {
  let u: URL;
  try {
    u = new URL(url);
  } catch {
    return url;
  }
  u.hash = "";
  const keys = [...u.searchParams.keys()];
  for (const key of keys) {
    const k = key.toLowerCase();
    if (k.startsWith("utm_") || TRACKING_PARAMS.has(k)) u.searchParams.delete(key);
  }
  // URL keeps a dangling "?" when all params are removed.
  return u.toString().replace(/\?$/, "");
}

/**
 * Build the web link for a citation / captured source. `webPath` comes from the API
 * (e.g. "/sources/source%3Aabc"); only relative paths are accepted so a response can
 * never send the user to another host.
 */
export function webLink(base: string, webPath: string | undefined | null): string | null {
  if (!webPath || typeof webPath !== "string") return null;
  if (!webPath.startsWith("/") || webPath.startsWith("//")) return null;
  return joinUrl(base, webPath);
}

/** Fallback web path for a source id when the API did not give one. */
export function sourceWebPath(id: string): string {
  return `/sources/${encodeURIComponent(id)}`;
}
