/**
 * The shipped service worker (public/sw.js), run in a sandbox with fake
 * caches and fetch. The rule that matters most: nothing from the API, and
 * nothing sent with an Authorization header, is ever stored.
 */
import fs from 'node:fs'
import path from 'node:path'
import vm from 'node:vm'
import { File as NodeFile } from 'node:buffer'

import { beforeEach, describe, expect, it, vi } from 'vitest'

const ORIGIN = 'https://notebook.example.test'
const source = fs.readFileSync(path.resolve(__dirname, '../../../public/sw.js'), 'utf-8')

class FakeCache {
  store = new Map<string, Response>()
  put = vi.fn(async (request: Request | string, response: Response) => {
    this.store.set(typeof request === 'string' ? request : request.url, response)
  })
  async match(request: Request | string) {
    const key = typeof request === 'string' ? request : request.url
    return this.store.get(key) ?? this.store.get(new URL(key, ORIGIN).pathname)
  }
  async keys() {
    return [...this.store.keys()].map((key) => new Request(new URL(key, ORIGIN)))
  }
  async delete(request: Request | string) {
    const key = typeof request === 'string' ? request : request.url
    return this.store.delete(key) || this.store.delete(new URL(key).pathname)
  }
  async addAll(urls: string[]) {
    urls.forEach((url) => this.store.set(url, new Response('shell')))
  }
}

interface SwApi {
  classify: (request: Request, origin: string) => string
  mayStore: (request: Request, response: Response) => boolean
  handleFetch: (event: { request: Request; respondWith: (p: Promise<Response>) => void }) => string
  SHARE_CACHE: string
}

function loadWorker(fetchImpl: (request: Request) => Promise<Response>) {
  const caches = new Map<string, FakeCache>()
  const listeners: Record<string, (event: unknown) => void> = {}
  const self: Record<string, unknown> = {
    location: { origin: ORIGIN },
    addEventListener: (type: string, fn: (event: unknown) => void) => {
      listeners[type] = fn
    },
    skipWaiting: vi.fn(),
    clients: { claim: vi.fn() },
  }
  const cachesApi = {
    open: async (name: string) => {
      if (!caches.has(name)) caches.set(name, new FakeCache())
      return caches.get(name)!
    },
    keys: async () => [...caches.keys()],
    delete: async (name: string) => caches.delete(name),
  }
  const context = vm.createContext({
    self,
    caches: cachesApi,
    fetch: vi.fn(fetchImpl),
    URL,
    Request,
    Response,
    Promise,
    JSON,
    Date,
    String,
  })
  vm.runInContext(source, context)
  return {
    api: self.__openNotebookSw as SwApi,
    caches,
    listeners,
    fetch: context.fetch as ReturnType<typeof vi.fn>,
  }
}

function event(request: Request) {
  let responded: Promise<Response> | null = null
  return {
    request,
    respondWith: (p: Promise<Response>) => {
      responded = p
    },
    get responded() {
      return responded
    },
  }
}

const get = (pathOrUrl: string, init: RequestInit & { mode?: string } = {}) => {
  const { mode, ...rest } = init
  const request = new Request(new URL(pathOrUrl, ORIGIN), rest)
  if (mode) Object.defineProperty(request, 'mode', { value: mode })
  return request
}

describe('service worker caching rules', () => {
  let worker: ReturnType<typeof loadWorker>

  beforeEach(() => {
    worker = loadWorker(async () => new Response('fresh', { status: 200 }))
  })

  it.each([
    '/api/notebooks',
    '/api/auth/login',
    '/api/voice/speak',
    '/api',
    '/feeds/abc/feed.xml',
    '/config',
    '/_next/data/build/page.json',
  ])('never caches %s', async (url) => {
    const request = get(url)
    expect(worker.api.classify(request, ORIGIN)).toBe('network-only')
    const e = event(request)
    worker.api.handleFetch(e)
    // Not intercepted at all: the browser fetches it directly.
    expect(e.responded).toBeNull()
    expect(worker.api.mayStore(request, new Response('x'))).toBe(false)
  })

  it('never caches a request that carries an Authorization header', () => {
    const request = get('/_next/static/chunk.js', { headers: { Authorization: 'Bearer secret' } })
    expect(worker.api.classify(request, ORIGIN)).toBe('network-only')
    expect(worker.api.mayStore(request, new Response('x'))).toBe(false)
  })

  it('never caches page data (RSC) or other origins', () => {
    expect(worker.api.classify(get('/notebooks?_rsc=1a2b'), ORIGIN)).toBe('network-only')
    expect(worker.api.classify(get('/notebooks', { headers: { RSC: '1' } }), ORIGIN)).toBe('network-only')
    expect(
      worker.api.classify(new Request('https://api.example.test/api/notebooks'), ORIGIN),
    ).toBe('bypass')
    expect(
      worker.api.classify(new Request(new URL('/api/sources', ORIGIN), { method: 'POST' }), ORIGIN),
    ).toBe('bypass')
  })

  it('refuses responses marked no-store or private, and errors', () => {
    const request = get('/_next/static/app.js')
    expect(worker.api.mayStore(request, new Response('x', { headers: { 'Cache-Control': 'no-store' } }))).toBe(false)
    expect(worker.api.mayStore(request, new Response('x', { headers: { 'Cache-Control': 'private, max-age=60' } }))).toBe(false)
    expect(worker.api.mayStore(request, new Response('x', { status: 404 }))).toBe(false)
    expect(worker.api.mayStore(request, new Response('x'))).toBe(true)
  })

  it('caches hashed static files after the first fetch', async () => {
    const request = get('/_next/static/chunks/app.js')
    expect(worker.api.classify(request, ORIGIN)).toBe('static')
    const first = event(request)
    worker.api.handleFetch(first)
    await first.responded
    const second = event(get('/_next/static/chunks/app.js'))
    worker.api.handleFetch(second)
    await second.responded
    expect(worker.fetch).toHaveBeenCalledTimes(1)
    const stored = [...worker.caches.values()].flatMap((cache) => [...cache.store.keys()])
    expect(stored).toEqual([`${ORIGIN}/_next/static/chunks/app.js`])
  })

  it('serves pages from the network and the offline page when it is down', async () => {
    const offline = loadWorker(async () => {
      throw new TypeError('network down')
    })
    // Install puts the shell in its cache.
    let installed: Promise<unknown> | null = null
    offline.listeners.install({ waitUntil: (p: Promise<unknown>) => (installed = p) })
    await installed
    const request = get('/notebooks/abc', { mode: 'navigate' })
    expect(offline.api.classify(request, ORIGIN)).toBe('navigate')
    const e = event(request)
    offline.api.handleFetch(e)
    const response = await e.responded!
    expect(await response.text()).toBe('shell')
    // Pages are never written to a cache.
    const stored = [...offline.caches.values()].flatMap((cache) => cache.put.mock.calls)
    expect(stored).toEqual([])
  })

  it('keeps what is shared to the app and sends it to Quick capture', async () => {
    // jsdom's FormData and Node's Request do not mix, so the request is a
    // stand-in with the parts the worker reads.
    const fields: Record<string, unknown[]> = {
      title: ['An article'],
      url: ['https://example.org/post'],
      files: [new NodeFile(['photo-bytes'], 'photo.jpg', { type: 'image/jpeg' })],
    }
    const request = {
      url: `${ORIGIN}/share-target`,
      method: 'POST',
      headers: new Headers(),
      formData: async () => ({
        get: (name: string) => fields[name]?.[0] ?? null,
        getAll: (name: string) => fields[name] ?? [],
      }),
    } as unknown as Request
    expect(worker.api.classify(request, ORIGIN)).toBe('share-target')
    const e = event(request)
    worker.api.handleFetch(e)
    const response = await e.responded!
    expect(response.status).toBe(303)
    expect(response.headers.get('location')).toContain('/capture?shared=1')
    const inbox = worker.caches.get(worker.api.SHARE_CACHE)!
    const meta = await (await inbox.match('/__share/meta'))!.json()
    expect(meta.title).toBe('An article')
    expect(meta.url).toBe('https://example.org/post')
    expect(meta.files).toEqual([{ key: '/__share/file/0', name: 'photo.jpg', type: 'image/jpeg' }])
  })
})
