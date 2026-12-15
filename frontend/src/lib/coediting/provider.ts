// Keeps a Yjs document in step with a note's live session on the server
// (ADR-043): server-sent events down, batched POSTs up.
//
// Down: `sync` (the merged document and the cursors already there, once per
// connection), then `update` and `awareness` frames from the other editors.
// Up: this tab's document changes (merged into one Yjs update) and its own
// cursor, at most every `flushMs`.
//
// No edit is lost on a dropped connection: after every (re)connection the
// provider sends everything the server's copy lacks, computed from the state
// vector of the `sync` frame, before anything else.
import * as Y from 'yjs'
import {
  Awareness,
  applyAwarenessUpdate,
  encodeAwarenessUpdate,
  removeAwarenessStates,
} from 'y-protocols/awareness'

export type CollabStatus = 'connecting' | 'connected' | 'offline' | 'denied'

export interface CollabTransport {
  openStream(signal: AbortSignal): Promise<ReadableStream<Uint8Array>>
  push(body: { connection_id: string; update?: string; awareness?: string }): Promise<void>
  leave(connectionId: string): Promise<void> | void
}

interface ProviderOptions {
  flushMs?: number
  retryMs?: number
  maxRetryMs?: number
}

type Frame =
  | { type: 'sync'; connection_id: string; update: string; awareness: string | null }
  | { type: 'update'; update: string }
  | { type: 'awareness'; update: string }

export function toBase64(bytes: Uint8Array): string {
  let text = ''
  const chunk = 0x8000
  for (let i = 0; i < bytes.length; i += chunk) {
    text += String.fromCharCode(...bytes.subarray(i, i + chunk))
  }
  return btoa(text)
}

export function fromBase64(value: string): Uint8Array {
  const text = atob(value)
  const out = new Uint8Array(text.length)
  for (let i = 0; i < text.length; i++) out[i] = text.charCodeAt(i)
  return out
}

/** Split an SSE byte stream into the JSON payloads of its `data:` frames. */
export async function* readSseFrames(
  stream: ReadableStream<Uint8Array>
): AsyncGenerator<unknown> {
  const reader = stream.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  try {
    while (true) {
      const { value, done } = await reader.read()
      if (done) break
      buffer += decoder.decode(value, { stream: true })
      let end = buffer.indexOf('\n\n')
      while (end >= 0) {
        const block = buffer.slice(0, end)
        buffer = buffer.slice(end + 2)
        const data = block
          .split('\n')
          .filter((line) => line.startsWith('data:'))
          .map((line) => line.slice(5).trimStart())
          .join('\n')
        if (data) {
          try {
            yield JSON.parse(data)
          } catch {
            // A broken frame is skipped; the next sync repairs any gap.
          }
        }
        end = buffer.indexOf('\n\n')
      }
    }
  } finally {
    reader.releaseLock()
  }
}

const EMPTY_UPDATE_LENGTH = 2 // Y.encodeStateAsUpdate of nothing: [0, 0]

export class NoteCollabProvider {
  readonly doc: Y.Doc
  readonly awareness: Awareness
  status: CollabStatus = 'connecting'
  synced = false

  private transport: CollabTransport
  private flushMs: number
  private retryMs: number
  private maxRetryMs: number
  private connectionId: string | null = null
  private pending: Uint8Array[] = []
  private awarenessDirty = false
  private flushTimer: ReturnType<typeof setTimeout> | null = null
  private retryTimer: ReturnType<typeof setTimeout> | null = null
  private flushing = false
  private abort: AbortController | null = null
  private destroyed = false
  private failures = 0
  private listeners = new Set<(status: CollabStatus, synced: boolean) => void>()

  constructor(doc: Y.Doc, awareness: Awareness, transport: CollabTransport, options: ProviderOptions = {}) {
    this.doc = doc
    this.awareness = awareness
    this.transport = transport
    this.flushMs = options.flushMs ?? 250
    this.retryMs = options.retryMs ?? 1000
    this.maxRetryMs = options.maxRetryMs ?? 15000
    doc.on('update', this.onDocUpdate)
    awareness.on('update', this.onAwarenessUpdate)
  }

  onStatus(listener: (status: CollabStatus, synced: boolean) => void): () => void {
    this.listeners.add(listener)
    return () => this.listeners.delete(listener)
  }

  private setStatus(status: CollabStatus) {
    this.status = status
    for (const listener of this.listeners) listener(status, this.synced)
  }

  private onDocUpdate = (update: Uint8Array, origin: unknown) => {
    if (origin === this) return
    this.pending.push(update)
    this.scheduleFlush()
  }

  private onAwarenessUpdate = (
    change: { added: number[]; updated: number[]; removed: number[] },
    origin: unknown
  ) => {
    if (origin === this) return
    const mine = this.doc.clientID
    if ([...change.added, ...change.updated, ...change.removed].includes(mine)) {
      this.awarenessDirty = true
      this.scheduleFlush()
    }
  }

  connect(): void {
    if (this.destroyed) return
    void this.run()
  }

  private async run(): Promise<void> {
    this.abort = new AbortController()
    this.connectionId = null
    this.setStatus('connecting')
    try {
      const stream = await this.transport.openStream(this.abort.signal)
      for await (const frame of readSseFrames(stream)) {
        this.handle(frame as Frame)
      }
      this.reconnectLater()
    } catch (error) {
      if (this.destroyed) return
      const status = (error as { status?: number })?.status ?? 0
      if (status === 401 || status === 403 || status === 404) {
        this.setStatus('denied')
        return
      }
      this.reconnectLater()
    }
  }

  private reconnectLater() {
    if (this.destroyed) return
    this.connectionId = null
    this.setStatus('offline')
    const delay = Math.min(this.maxRetryMs, this.retryMs * 2 ** this.failures)
    this.failures += 1
    this.retryTimer = setTimeout(() => this.connect(), delay)
  }

  private handle(frame: Frame) {
    if (frame.type === 'sync') {
      const server = fromBase64(frame.update)
      Y.applyUpdate(this.doc, server, this)
      if (frame.awareness) {
        applyAwarenessUpdate(this.awareness, fromBase64(frame.awareness), this)
      }
      // Everything the server lacks (edits made while offline included)
      // goes first; it covers whatever was still waiting to be sent.
      const missing = Y.encodeStateAsUpdate(this.doc, Y.encodeStateVectorFromUpdate(server))
      this.pending = missing.length > EMPTY_UPDATE_LENGTH ? [missing] : []
      this.awarenessDirty = this.awareness.getLocalState() !== null
      this.connectionId = frame.connection_id
      this.failures = 0
      this.synced = true
      this.setStatus('connected')
      this.scheduleFlush(0)
    } else if (frame.type === 'update') {
      Y.applyUpdate(this.doc, fromBase64(frame.update), this)
    } else if (frame.type === 'awareness') {
      applyAwarenessUpdate(this.awareness, fromBase64(frame.update), this)
    }
  }

  private scheduleFlush(delay = this.flushMs) {
    if (this.flushTimer !== null || this.destroyed) return
    this.flushTimer = setTimeout(() => {
      this.flushTimer = null
      void this.flush()
    }, delay)
  }

  /** Send what is waiting now (also used by "Save" before saving the title). */
  async flush(): Promise<void> {
    if (this.flushing || !this.connectionId) return
    if (this.pending.length === 0 && !this.awarenessDirty) return
    this.flushing = true
    const updates = this.pending
    const sendAwareness = this.awarenessDirty
    this.pending = []
    this.awarenessDirty = false
    const body: { connection_id: string; update?: string; awareness?: string } = {
      connection_id: this.connectionId,
    }
    if (updates.length) body.update = toBase64(Y.mergeUpdates(updates))
    if (sendAwareness) {
      body.awareness = toBase64(encodeAwarenessUpdate(this.awareness, [this.doc.clientID]))
    }
    try {
      await this.transport.push(body)
    } catch (error) {
      // Keep the changes; a reconnection's sync resends them anyway.
      this.pending = [...updates, ...this.pending]
      this.awarenessDirty = this.awarenessDirty || sendAwareness
      const status = (error as { status?: number })?.status ?? 0
      if (status === 403 || status === 404) {
        this.abort?.abort()
        this.setStatus('denied')
      } else if (status === 400) {
        // The server no longer knows this connection: start over.
        this.abort?.abort()
      }
      this.flushing = false
      return
    }
    this.flushing = false
    if (this.pending.length || this.awarenessDirty) this.scheduleFlush()
  }

  destroy(): void {
    if (this.destroyed) return
    this.destroyed = true
    if (this.flushTimer !== null) clearTimeout(this.flushTimer)
    if (this.retryTimer !== null) clearTimeout(this.retryTimer)
    this.doc.off('update', this.onDocUpdate)
    this.awareness.off('update', this.onAwarenessUpdate)
    const connectionId = this.connectionId
    if (connectionId && this.pending.length) {
      // Last changes typed just before closing.
      void this.transport
        .push({ connection_id: connectionId, update: toBase64(Y.mergeUpdates(this.pending)) })
        .catch(() => undefined)
        .finally(() => this.transport.leave(connectionId))
    } else if (connectionId) {
      void this.transport.leave(connectionId)
    }
    removeAwarenessStates(this.awareness, [this.doc.clientID], 'local')
    this.abort?.abort()
    this.listeners.clear()
  }
}
