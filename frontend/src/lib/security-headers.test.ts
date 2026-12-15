import { describe, expect, it } from 'vitest'

import { newNonce, nonceFromPolicy, pageContentSecurityPolicy, SECURITY_HEADERS } from './security-headers'

const header = (name: string) =>
  SECURITY_HEADERS.find((h) => h.key.toLowerCase() === name.toLowerCase())?.value

describe('SECURITY_HEADERS', () => {
  it('refuses to be framed by another site', () => {
    expect(header('Content-Security-Policy')).toContain("frame-ancestors 'none'")
    expect(header('X-Frame-Options')).toBe('DENY')
  })

  it('stops the browser guessing content types', () => {
    expect(header('X-Content-Type-Options')).toBe('nosniff')
  })

  it('keeps a referrer policy the YouTube player accepts', () => {
    // no-referrer / same-origin make the embedded player refuse to play.
    expect(header('Referrer-Policy')).toBe('strict-origin-when-cross-origin')
  })

  it('does not switch off features the YouTube frame asks for', () => {
    const policy = header('Permissions-Policy') ?? ''
    for (const feature of ['autoplay', 'fullscreen', 'encrypted-media', 'picture-in-picture', 'clipboard-write']) {
      expect(policy).not.toContain(`${feature}=`)
    }
    expect(policy).toContain('camera=()')
    // Only this site's own pages may use the microphone (voice input).
    expect(policy).toContain('microphone=(self)')
    expect(policy).toContain('geolocation=()')
  })

  it('leaves the script policy to the per-page nonce policy', () => {
    // Static files and the API rewrite have no nonce; pages get theirs from the proxy.
    expect(header('Content-Security-Policy')).not.toMatch(/script-src|default-src/)
  })
})

describe('pageContentSecurityPolicy', () => {
  it('lets scripts run only with the nonce, and keeps the base policy', () => {
    const policy = pageContentSecurityPolicy('abc123==')
    expect(policy).toContain("script-src 'self' 'nonce-abc123==' 'strict-dynamic'")
    expect(policy).toContain("frame-ancestors 'none'")
    expect(policy).not.toContain('unsafe-eval')
    expect(policy).not.toContain('unsafe-inline')
  })

  it('allows eval only in development', () => {
    expect(pageContentSecurityPolicy('n', true)).toContain("'unsafe-eval'")
  })

  it('reads the nonce back from the policy', () => {
    expect(nonceFromPolicy(pageContentSecurityPolicy('Zm9vYmFy+/=='))).toBe('Zm9vYmFy+/==')
    expect(nonceFromPolicy(null)).toBeUndefined()
  })

  it('makes a different nonce every time', () => {
    const a = newNonce()
    expect(a).toMatch(/^[A-Za-z0-9+/]{22}==$/)
    expect(newNonce()).not.toBe(a)
  })
})
