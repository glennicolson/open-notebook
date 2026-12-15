/**
 * Response headers sent with every page (wired up in next.config.ts).
 *
 * They tell the browser to refuse being framed by another site, not to guess
 * content types, and not to offer powerful features nobody uses here.
 *
 * The script policy is not here: it needs a fresh nonce per page, so the
 * proxy (src/proxy.ts) sends the full policy, `pageContentSecurityPolicy`,
 * with every page. These static headers still cover what the proxy skips
 * (static files, images, the API rewrite).
 *
 * Deliberately left out:
 * - A stricter `Referrer-Policy` (`no-referrer`, `same-origin`): the YouTube
 *   player on a source page refuses to play without the page's origin.
 * - Features the YouTube frame asks for (autoplay, fullscreen, ...): a
 *   top-level `()` would switch them off inside the frame too.
 *
 * The microphone is allowed for this site's own pages only (`(self)`), for
 * dictation, voice mode and the recorder (ADR-040); never for frames from
 * other sites. The camera stays off: taking a photo in Quick capture uses
 * a file input with `capture`, which the policy does not govern.
 */
/** The policy every response carries, pages or not. */
export const BASE_CONTENT_SECURITY_POLICY =
  "frame-ancestors 'none'; base-uri 'self'; object-src 'none'; form-action 'self'"

/**
 * The policy of a page: the base policy plus scripts only with this
 * response's nonce. Next.js puts the nonce on its own scripts (it reads it
 * from this header on the request), and `'strict-dynamic'` lets those load
 * the chunks they need. An injected <script> has no nonce and does not run.
 * React needs `eval` for its debugging aids in development only.
 */
export function pageContentSecurityPolicy(nonce: string, dev = false): string {
  return `${BASE_CONTENT_SECURITY_POLICY}; script-src 'self' 'nonce-${nonce}' 'strict-dynamic'${dev ? " 'unsafe-eval'" : ''}`
}

/** A fresh, unguessable nonce (128 random bits, base64). */
export function newNonce(): string {
  const bytes = new Uint8Array(16)
  crypto.getRandomValues(bytes)
  let binary = ''
  for (const byte of bytes) binary += String.fromCharCode(byte)
  return btoa(binary)
}

export const SECURITY_HEADERS: ReadonlyArray<{ key: string; value: string }> = [
  {
    key: 'Content-Security-Policy',
    value: BASE_CONTENT_SECURITY_POLICY,
  },
  // For browsers that predate frame-ancestors.
  { key: 'X-Frame-Options', value: 'DENY' },
  { key: 'X-Content-Type-Options', value: 'nosniff' },
  { key: 'Referrer-Policy', value: 'strict-origin-when-cross-origin' },
  {
    key: 'Permissions-Policy',
    value: 'camera=(), microphone=(self), geolocation=(), payment=(), usb=()',
  },
]

/** The nonce in a policy built by `pageContentSecurityPolicy`, if any. */
export function nonceFromPolicy(policy: string | null | undefined): string | undefined {
  return policy?.match(/'nonce-([A-Za-z0-9+/=_-]+)'/)?.[1]
}
