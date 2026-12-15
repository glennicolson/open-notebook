/**
 * What was shared to the installed app, as left by the service worker
 * (public/sw.js) in the `on-share-inbox` cache, or passed in the address by
 * the /share-target fallback route.
 */
export const SHARE_CACHE = 'on-share-inbox'

export interface SharedItem {
  title: string
  text: string
  url: string
  files: File[]
  /** Files were shared but could not be kept (no service worker). */
  filesDropped: boolean
}

const URL_IN_TEXT = /https?:\/\/[^\s<>"']+/i

/**
 * Android apps often put the link in `text` and leave `url` empty; move it
 * across so it can be added as a link source.
 */
export function normaliseShare(item: SharedItem): SharedItem {
  if (item.url) return item
  const match = item.text.match(URL_IN_TEXT)
  if (!match) return item
  const url = match[0].replace(/[).,;]+$/, '')
  const text = item.text.replace(match[0], '').trim()
  return { ...item, url, text }
}

export function shareFromParams(params: URLSearchParams): SharedItem | null {
  const item: SharedItem = {
    title: params.get('title') ?? '',
    text: params.get('text') ?? '',
    url: params.get('url') ?? '',
    files: [],
    filesDropped: params.get('files_dropped') === '1',
  }
  if (!item.title && !item.text && !item.url && !item.filesDropped) return null
  return normaliseShare(item)
}

export async function readShareInbox(cacheStorage: CacheStorage | undefined = globalThis.caches): Promise<SharedItem | null> {
  if (!cacheStorage) return null
  try {
    if (!(await cacheStorage.has(SHARE_CACHE))) return null
    const cache = await cacheStorage.open(SHARE_CACHE)
    const metaResponse = await cache.match('/__share/meta')
    if (!metaResponse) return null
    const meta = (await metaResponse.json()) as {
      title?: string
      text?: string
      url?: string
      files?: { key: string; name: string; type: string }[]
    }
    const files: File[] = []
    for (const entry of meta.files ?? []) {
      const response = await cache.match(entry.key)
      if (!response) continue
      const blob = await response.blob()
      files.push(new File([blob], entry.name, { type: entry.type || blob.type }))
    }
    return normaliseShare({
      title: meta.title ?? '',
      text: meta.text ?? '',
      url: meta.url ?? '',
      files,
      filesDropped: false,
    })
  } catch {
    return null
  }
}

/** Forget the shared item once it has been saved (or dismissed). */
export async function clearShareInbox(cacheStorage: CacheStorage | undefined = globalThis.caches): Promise<void> {
  try {
    await cacheStorage?.delete(SHARE_CACHE)
  } catch {
    // nothing to clear
  }
}
