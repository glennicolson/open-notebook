import { describe, expect, it } from 'vitest'

import { clearShareInbox, normaliseShare, readShareInbox, shareFromParams, SHARE_CACHE } from './share-inbox'

function fakeCaches(entries: Record<string, Response>) {
  const stores = new Map<string, Map<string, Response>>([[SHARE_CACHE, new Map(Object.entries(entries))]])
  return {
    has: async (name: string) => stores.has(name),
    open: async (name: string) => ({
      match: async (key: string) => stores.get(name)?.get(key)?.clone(),
    }),
    delete: async (name: string) => stores.delete(name),
  } as unknown as CacheStorage
}

describe('share inbox', () => {
  it('moves a link found in the text into the url', () => {
    const item = normaliseShare({
      title: '',
      text: 'Look at this https://example.org/post?id=1.',
      url: '',
      files: [],
      filesDropped: false,
    })
    expect(item.url).toBe('https://example.org/post?id=1')
    expect(item.text).toBe('Look at this')
  })

  it('reads the fallback route parameters', () => {
    const item = shareFromParams(new URLSearchParams('title=T&url=https%3A%2F%2Fexample.org&files_dropped=1'))
    expect(item).toMatchObject({ title: 'T', url: 'https://example.org', filesDropped: true })
    expect(shareFromParams(new URLSearchParams(''))).toBeNull()
  })

  it('reads what the service worker kept, files included, then clears it', async () => {
    const caches = fakeCaches({
      '/__share/meta': new Response(
        JSON.stringify({
          title: 'Photo',
          text: '',
          url: '',
          files: [{ key: '/__share/file/0', name: 'board.jpg', type: 'image/jpeg' }],
        }),
      ),
      '/__share/file/0': new Response('jpeg-bytes'),
    })
    const item = await readShareInbox(caches)
    expect(item?.title).toBe('Photo')
    expect(item?.files).toHaveLength(1)
    expect(item?.files[0].name).toBe('board.jpg')
    expect(item?.files[0].type).toBe('image/jpeg')
    await clearShareInbox(caches)
    expect(await readShareInbox(caches)).toBeNull()
  })

  it('returns null when the browser has no cache storage', async () => {
    expect(await readShareInbox(undefined)).toBeNull()
  })
})
