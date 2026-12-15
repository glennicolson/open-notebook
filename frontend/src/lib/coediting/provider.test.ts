import { describe, expect, it, vi } from 'vitest'
import * as Y from 'yjs'
import { Awareness } from 'y-protocols/awareness'
import {
  NoteCollabProvider,
  fromBase64,
  readSseFrames,
  toBase64,
  type CollabTransport,
} from './provider'

const encoder = new TextEncoder()

/** A stand-in for the API's note hub: one Yjs document, relayed updates. */
class FakeHub {
  doc = new Y.Doc()
  connections = new Map<string, ReadableStreamDefaultController<Uint8Array>>()
  awareness: string[] = []
  pushes = 0
  refuse = 0
  private next = 0

  constructor(text = '') {
    if (text) this.doc.getText('content').insert(0, text)
  }

  send(id: string, frame: unknown) {
    this.connections.get(id)?.enqueue(encoder.encode(`data: ${JSON.stringify(frame)}\n\n`))
  }

  drop(id: string) {
    this.connections.get(id)?.close()
    this.connections.delete(id)
  }

  transport(): CollabTransport & { lastId: () => string | null } {
    let mine: string | null = null
    return {
      lastId: () => mine,
      openStream: async () => {
        if (this.refuse) throw Object.assign(new Error('no'), { status: this.refuse })
        const id = `c${++this.next}`
        mine = id
        return new ReadableStream<Uint8Array>({
          start: (controller) => {
            this.connections.set(id, controller)
            this.send(id, {
              type: 'sync',
              connection_id: id,
              update: toBase64(Y.encodeStateAsUpdate(this.doc)),
              awareness: null,
            })
          },
        })
      },
      push: async (body) => {
        this.pushes += 1
        if (!this.connections.has(body.connection_id)) {
          throw Object.assign(new Error('gone'), { status: 400 })
        }
        if (body.update) {
          Y.applyUpdate(this.doc, fromBase64(body.update))
          for (const id of this.connections.keys()) {
            if (id !== body.connection_id) this.send(id, { type: 'update', update: body.update })
          }
        }
        if (body.awareness) {
          this.awareness.push(body.awareness)
          for (const id of this.connections.keys()) {
            if (id !== body.connection_id) {
              this.send(id, { type: 'awareness', update: body.awareness })
            }
          }
        }
      },
      leave: vi.fn(),
    }
  }
}

function client(hub: FakeHub, options = {}) {
  const doc = new Y.Doc()
  const awareness = new Awareness(doc)
  const transport = hub.transport()
  const provider = new NoteCollabProvider(doc, awareness, transport, {
    flushMs: 0,
    retryMs: 5,
    ...options,
  })
  provider.connect()
  return { doc, awareness, provider, transport, text: doc.getText('content') }
}

describe('readSseFrames', () => {
  it('joins frames split across chunks and skips comments', async () => {
    const parts = ['data: {"a":', '1}\n\n: ping\n\ndata: {"b":2}\n', '\n']
    const stream = new ReadableStream<Uint8Array>({
      start(c) {
        for (const p of parts) c.enqueue(encoder.encode(p))
        c.close()
      },
    })
    const frames: unknown[] = []
    for await (const f of readSseFrames(stream)) frames.push(f)
    expect(frames).toEqual([{ a: 1 }, { b: 2 }])
  })
})

describe('base64', () => {
  it('round-trips bytes', () => {
    const bytes = new Uint8Array([0, 1, 2, 250, 255, 128])
    expect(Array.from(fromBase64(toBase64(bytes)))).toEqual(Array.from(bytes))
  })
})

describe('NoteCollabProvider', () => {
  it('starts from the merged document and converges with another editor', async () => {
    const hub = new FakeHub('Hello')
    const a = client(hub)
    const b = client(hub)
    await vi.waitFor(() => expect(a.provider.synced && b.provider.synced).toBe(true))
    expect(a.text.toString()).toBe('Hello')

    a.text.insert(0, 'Dear all. ')
    b.text.insert(b.text.length, ' World')

    await vi.waitFor(() => {
      expect(a.text.toString()).toBe('Dear all. Hello World')
      expect(b.text.toString()).toBe('Dear all. Hello World')
    })
    expect(hub.doc.getText('content').toString()).toBe('Dear all. Hello World')
    a.provider.destroy()
    b.provider.destroy()
  })

  it('keeps edits made while offline and sends them after reconnecting', async () => {
    const hub = new FakeHub('abc')
    const a = client(hub)
    await vi.waitFor(() => expect(a.provider.status).toBe('connected'))
    const statuses: string[] = []
    a.provider.onStatus((s) => statuses.push(s))

    hub.drop(a.transport.lastId()!)
    await vi.waitFor(() => expect(statuses).toContain('offline'))
    a.text.insert(3, 'def') // typed while the stream is down

    await vi.waitFor(() => expect(hub.doc.getText('content').toString()).toBe('abcdef'))
    expect(a.provider.status).toBe('connected')
    a.provider.destroy()
  })

  it('stops for good when the session is refused', async () => {
    const hub = new FakeHub()
    hub.refuse = 403
    const a = client(hub)
    await vi.waitFor(() => expect(a.provider.status).toBe('denied'))
    a.text.insert(0, 'x')
    await new Promise((r) => setTimeout(r, 20))
    expect(hub.pushes).toBe(0)
    a.provider.destroy()
  })

  it('relays this tab cursor and shows the other one', async () => {
    const hub = new FakeHub('text')
    const a = client(hub)
    const b = client(hub)
    await vi.waitFor(() => expect(a.provider.synced && b.provider.synced).toBe(true))
    a.awareness.setLocalStateField('user', { name: 'Alice', color: 'var(--chart-1)' })
    await vi.waitFor(() => {
      const seen = b.awareness.getStates().get(a.doc.clientID) as { user?: { name: string } }
      expect(seen?.user?.name).toBe('Alice')
    })
    a.provider.destroy()
    b.provider.destroy()
  })

  it('flushes the last changes and leaves on destroy', async () => {
    const hub = new FakeHub('x')
    const a = client(hub, { flushMs: 10_000 })
    await vi.waitFor(() => expect(a.provider.synced).toBe(true))
    a.text.insert(1, 'y')
    a.provider.destroy()
    await vi.waitFor(() => {
      expect(hub.doc.getText('content').toString()).toBe('xy')
      expect(a.transport.leave).toHaveBeenCalled()
    })
  })
})
