/**
 * Response headers sent with every page (wired up in next.config.ts).
 *
 * They tell the browser to refuse being framed by another site, not to guess
 * content types, and not to offer powerful features nobody uses here.
 *
 * Deliberately left out:
 * - `script-src`: the App Router streams inline scripts, so a script policy
 *   needs a per-request nonce, which prerendered pages cannot carry.
 * - A stricter `Referrer-Policy` (`no-referrer`, `same-origin`): the YouTube
 *   player on a source page refuses to play without the page's origin.
 * - Features the YouTube frame asks for (autoplay, fullscreen, ...): a
 *   top-level `()` would switch them off inside the frame too.
 */
export const SECURITY_HEADERS: ReadonlyArray<{ key: string; value: string }> = [
  {
    key: 'Content-Security-Policy',
    value: "frame-ancestors 'none'; base-uri 'self'; object-src 'none'; form-action 'self'",
  },
  // For browsers that predate frame-ancestors.
  { key: 'X-Frame-Options', value: 'DENY' },
  { key: 'X-Content-Type-Options', value: 'nosniff' },
  { key: 'Referrer-Policy', value: 'strict-origin-when-cross-origin' },
  {
    key: 'Permissions-Policy',
    value: 'camera=(), microphone=(), geolocation=(), payment=(), usb=()',
  },
]
