/*
 * Open Notebook service worker (ADR-040).
 *
 * It caches the app shell only: the offline page, icons, the manifest and
 * Next.js's hashed static files. It never caches an API response, a feed,
 * the runtime config, a page's data, or anything requested with an
 * Authorization header, so nothing private and no sign-in token is ever
 * written to the browser's cache by it. Pages themselves always come from
 * the network; when that fails, the offline page is shown.
 *
 * It also receives what is shared to the installed app (Web Share Target):
 * the shared title, text, link and files are kept in a cache only this
 * origin can read, then the Quick capture page picks them up and empties it.
 */

/* eslint-disable no-restricted-globals */
const VERSION = 'v1'
const SHELL_CACHE = 'on-shell-' + VERSION
const STATIC_CACHE = 'on-static-' + VERSION
const SHARE_CACHE = 'on-share-inbox'
const OFFLINE_URL = '/offline.html'
const SHELL_URLS = [
  OFFLINE_URL,
  '/manifest.webmanifest',
  '/icons/icon-192.png',
  '/icons/icon-512.png',
  '/icons/icon-maskable-512.png',
  '/icons/apple-touch-icon.png',
]
// Paths whose responses are never stored, whatever their headers say.
const NEVER_CACHE_PREFIXES = ['/api/', '/api', '/feeds/', '/config', '/_next/data/', '/share-target']
const MAX_STATIC_ENTRIES = 300

function pathOf(url) {
  return new URL(url).pathname
}

function isNeverCached(pathname) {
  return NEVER_CACHE_PREFIXES.some(function (prefix) {
    return pathname === prefix || pathname.indexOf(prefix.endsWith('/') ? prefix : prefix + '/') === 0
  })
}

/**
 * What to do with a request:
 * - "bypass": not ours to handle (another origin, a non-GET request)
 * - "share-target": something shared to the app
 * - "network-only": always from the network, never stored
 * - "navigate": a page; network, with the offline page as fallback
 * - "static": Next.js hashed assets; cache first
 * - "shell": the app shell files; cache first
 */
function classify(request, origin) {
  const url = new URL(request.url)
  if (url.origin !== origin) return 'bypass'
  if (request.method === 'POST' && url.pathname === '/share-target') return 'share-target'
  if (request.method !== 'GET') return 'bypass'
  if (isNeverCached(url.pathname)) return 'network-only'
  if (request.headers && request.headers.get && request.headers.get('authorization')) {
    return 'network-only'
  }
  // React Server Component payloads carry page data.
  if (url.searchParams.has('_rsc')) return 'network-only'
  if (request.headers && request.headers.get && request.headers.get('rsc')) return 'network-only'
  if (request.mode === 'navigate') return 'navigate'
  if (url.pathname.indexOf('/_next/static/') === 0) return 'static'
  if (SHELL_URLS.indexOf(url.pathname) !== -1) return 'shell'
  return 'network-only'
}

/** Last check before anything is written to a cache. */
function mayStore(request, response) {
  if (!response || !response.ok || response.status !== 200) return false
  if (response.type && response.type !== 'basic' && response.type !== 'default') return false
  if (request.method !== 'GET') return false
  if (isNeverCached(pathOf(request.url))) return false
  if (request.headers && request.headers.get && request.headers.get('authorization')) return false
  const cacheControl = (response.headers.get('cache-control') || '').toLowerCase()
  if (cacheControl.indexOf('no-store') !== -1 || cacheControl.indexOf('private') !== -1) return false
  if (response.headers.get('set-cookie')) return false
  return true
}

async function trimCache(cacheName, maxEntries) {
  const cache = await caches.open(cacheName)
  const keys = await cache.keys()
  for (let i = 0; i < keys.length - maxEntries; i++) {
    await cache.delete(keys[i])
  }
}

async function cacheFirst(request, cacheName) {
  const cache = await caches.open(cacheName)
  const cached = await cache.match(request)
  if (cached) return cached
  const response = await fetch(request)
  if (mayStore(request, response)) {
    await cache.put(request, response.clone())
    if (cacheName === STATIC_CACHE) await trimCache(STATIC_CACHE, MAX_STATIC_ENTRIES)
  }
  return response
}

async function networkWithOfflinePage(request) {
  try {
    return await fetch(request)
  } catch (error) {
    const cache = await caches.open(SHELL_CACHE)
    const offline = await cache.match(OFFLINE_URL)
    if (offline) return offline
    throw error
  }
}

async function receiveShare(request) {
  const form = await request.formData()
  const cache = await caches.open(SHARE_CACHE)
  // One share at a time: a new one replaces what was not picked up.
  const old = await cache.keys()
  await Promise.all(old.map(function (key) { return cache.delete(key) }))
  const files = form.getAll('files').filter(function (value) {
    return value && typeof value === 'object' && 'size' in value
  })
  const meta = {
    title: String(form.get('title') || ''),
    text: String(form.get('text') || ''),
    url: String(form.get('url') || ''),
    files: [],
    received: Date.now(),
  }
  for (let i = 0; i < files.length && i < 10; i++) {
    const file = files[i]
    const key = '/__share/file/' + i
    meta.files.push({ key: key, name: file.name || 'shared-file', type: file.type || '' })
    await cache.put(key, new Response(file, { headers: { 'Content-Type': file.type || 'application/octet-stream' } }))
  }
  await cache.put('/__share/meta', new Response(JSON.stringify(meta), {
    headers: { 'Content-Type': 'application/json' },
  }))
  return Response.redirect(new URL('/capture?shared=1', self.location.origin).href, 303)
}

function handleFetch(event) {
  const kind = classify(event.request, self.location.origin)
  switch (kind) {
    case 'share-target':
      event.respondWith(receiveShare(event.request))
      return kind
    case 'navigate':
      event.respondWith(networkWithOfflinePage(event.request))
      return kind
    case 'static':
      event.respondWith(cacheFirst(event.request, STATIC_CACHE))
      return kind
    case 'shell':
      event.respondWith(cacheFirst(event.request, SHELL_CACHE))
      return kind
    default:
      // "network-only" and "bypass": the browser fetches it as if there
      // were no service worker; nothing is stored.
      return kind
  }
}

self.addEventListener('install', function (event) {
  event.waitUntil(
    caches.open(SHELL_CACHE).then(function (cache) {
      return cache.addAll(SHELL_URLS)
    }).then(function () {
      return self.skipWaiting()
    }),
  )
})

self.addEventListener('activate', function (event) {
  event.waitUntil(
    caches.keys().then(function (names) {
      return Promise.all(names.filter(function (name) {
        return name.indexOf('on-') === 0 && name !== SHELL_CACHE && name !== STATIC_CACHE && name !== SHARE_CACHE
      }).map(function (name) { return caches.delete(name) }))
    }).then(function () {
      return self.clients.claim()
    }),
  )
})

self.addEventListener('fetch', handleFetch)

self.addEventListener('message', function (event) {
  if (event.data && event.data.type === 'SKIP_WAITING') self.skipWaiting()
})

// For the unit tests (src/lib/pwa/sw.test.ts); harmless in the browser.
self.__openNotebookSw = {
  classify: classify,
  mayStore: mayStore,
  handleFetch: handleFetch,
  receiveShare: receiveShare,
  SHELL_URLS: SHELL_URLS,
  SHARE_CACHE: SHARE_CACHE,
  SHELL_CACHE: SHELL_CACHE,
  STATIC_CACHE: STATIC_CACHE,
}
