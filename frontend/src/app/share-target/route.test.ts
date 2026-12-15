import { describe, expect, it } from 'vitest'

import { GET, POST } from './route'

describe('share target fallback', () => {
  it('passes the shared title, text and link to Quick capture', async () => {
    const form = new FormData()
    form.append('title', 'A page')
    form.append('text', 'Worth reading')
    form.append('url', 'https://example.org/a')
    const response = await POST(
      new Request('https://notebook.example.test/share-target', { method: 'POST', body: form }),
    )
    expect(response.status).toBe(303)
    const location = new URL(response.headers.get('location')!)
    expect(location.pathname).toBe('/capture')
    expect(location.searchParams.get('title')).toBe('A page')
    expect(location.searchParams.get('text')).toBe('Worth reading')
    expect(location.searchParams.get('url')).toBe('https://example.org/a')
  })

  it('sends a plain visit to Quick capture', () => {
    const response = GET(new Request('https://notebook.example.test/share-target'))
    expect(new URL(response.headers.get('location')!).pathname).toBe('/capture')
  })
})
