import { beforeEach, describe, expect, it } from 'vitest'

import { consumeRedirectAfterLogin } from './auth-redirect'

describe('consumeRedirectAfterLogin', () => {
  beforeEach(() => {
    window.sessionStorage.clear()
  })

  it('returns the stored page once, then the notebook list', () => {
    window.sessionStorage.setItem('redirectAfterLogin', '/notebooks/notebook%3Aabc?tab=studio')

    expect(consumeRedirectAfterLogin()).toBe('/notebooks/notebook%3Aabc?tab=studio')
    expect(consumeRedirectAfterLogin()).toBe('/notebooks')
  })

  it('falls back to the notebook list when nothing is stored', () => {
    expect(consumeRedirectAfterLogin()).toBe('/notebooks')
  })

  it.each(['https://evil.example/x', '//evil.example/x', '/\\evil.example', '/login', 'notebooks'])(
    'ignores %s',
    (stored) => {
      window.sessionStorage.setItem('redirectAfterLogin', stored)

      expect(consumeRedirectAfterLogin()).toBe('/notebooks')
    }
  )
})
