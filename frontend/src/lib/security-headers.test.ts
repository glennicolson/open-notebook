import { describe, expect, it } from 'vitest'

import { SECURITY_HEADERS } from './security-headers'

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

  it('has no script policy that would block the inline scripts the app streams', () => {
    expect(header('Content-Security-Policy')).not.toMatch(/script-src|default-src/)
  })
})
