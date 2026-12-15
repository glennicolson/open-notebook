import { renderHook, waitFor } from '@testing-library/react'
import { describe, it, expect } from 'vitest'
import * as Y from 'yjs'
import { useNoteCoediting } from './use-note-coediting'
import { toBase64, type CollabTransport } from '@/lib/coediting/provider'

function transport(text: string, status = 0): CollabTransport {
  const server = new Y.Doc()
  server.getText('content').insert(0, text)
  return {
    openStream: async () => {
      if (status) throw Object.assign(new Error('refused'), { status })
      const frame = {
        type: 'sync',
        connection_id: 'c1',
        update: toBase64(Y.encodeStateAsUpdate(server)),
        awareness: null,
      }
      return new ReadableStream<Uint8Array>({
        start(c) {
          c.enqueue(new TextEncoder().encode(`data: ${JSON.stringify(frame)}\n\n`))
        },
      })
    },
    push: async () => undefined,
    leave: () => undefined,
  }
}

describe('useNoteCoediting', () => {
  it('joins the session and exposes the merged text', async () => {
    const t = transport('Shared text')
    const { result, unmount } = renderHook(() =>
      useNoteCoediting('note:n1', { name: 'You', transport: t })
    )
    await waitFor(() => expect(result.current?.synced).toBe(true))
    expect(result.current?.status).toBe('connected')
    expect(result.current?.text.toString()).toBe('Shared text')
    const user = result.current?.awareness.getLocalState()?.user as { color: string }
    expect(user.color).toMatch(/^var\(--chart-\d\)$/)
    unmount()
  })

  it('reports a refused session', async () => {
    const t = transport('', 403)
    const { result } = renderHook(() => useNoteCoediting('note:n1', { name: 'You', transport: t }))
    await waitFor(() => expect(result.current?.status).toBe('denied'))
  })

  it('does nothing while disabled', () => {
    const { result } = renderHook(() =>
      useNoteCoediting('note:n1', { name: 'You', enabled: false })
    )
    expect(result.current).toBeNull()
  })
})
