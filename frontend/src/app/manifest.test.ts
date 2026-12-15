import { describe, expect, it } from 'vitest'

import manifest from './manifest'

describe('web app manifest', () => {
  const m = manifest()

  it('is installable: standalone, with 192 and 512 icons and a maskable one', () => {
    expect(m.display).toBe('standalone')
    expect(m.start_url).toBe('/notebooks')
    const sizes = (m.icons ?? []).map((icon) => icon.sizes)
    expect(sizes).toContain('192x192')
    expect(sizes).toContain('512x512')
    expect((m.icons ?? []).some((icon) => icon.purpose === 'maskable')).toBe(true)
  })

  it('receives shared links, text and files at /share-target', () => {
    expect(m.share_target?.action).toBe('/share-target')
    expect(m.share_target?.method).toBe('POST')
    expect(m.share_target?.enctype).toBe('multipart/form-data')
    const params = m.share_target?.params as unknown as {
      url: string
      files: { name: string; accept: string[] }[]
    }
    expect(params.url).toBe('url')
    expect(params.files[0].name).toBe('files')
    expect(params.files[0].accept).toContain('image/*')
  })
})
