import { describe, expect, it, vi } from 'vitest'

import { ChatStreamError } from '@/lib/api/chat'
import { readTurnStream } from './turn-stream'

function streamOf(chunks: string[]): ReadableStream<Uint8Array> {
  const encoder = new TextEncoder()
  return new ReadableStream({
    start(controller) {
      for (const chunk of chunks) controller.enqueue(encoder.encode(chunk))
      controller.close()
    },
  })
}

const frame = (payload: object) => `data: ${JSON.stringify(payload)}\n\n`

describe('readTurnStream', () => {
  it('hands each event to its handler, across chunk boundaries', async () => {
    const handlers = {
      onAccepted: vi.fn(),
      onRetrieval: vi.fn(),
      onThinking: vi.fn(),
      onToken: vi.fn(),
      onComplete: vi.fn(),
    }
    const text =
      frame({ type: 'user_message', content: 'q' }) +
      frame({ type: 'retrieval', meta: { retrieval: { mode: 'hybrid', steps: [], low_relevance: true } } }) +
      frame({ type: 'thinking', content: 'hmm' }) +
      frame({ type: 'token', content: 'Hel' }) +
      frame({ type: 'token', content: 'lo' }) +
      frame({ type: 'complete', content: 'Hello', meta: { thinking: 'hmm' } })
    // Split mid-line to exercise the buffer.
    await readTurnStream(streamOf([text.slice(0, 50), text.slice(50, 51), text.slice(51)]), handlers)

    expect(handlers.onAccepted).toHaveBeenCalledOnce()
    expect(handlers.onRetrieval.mock.calls[0][0].retrieval.low_relevance).toBe(true)
    expect(handlers.onThinking).toHaveBeenCalledWith('hmm')
    expect(handlers.onToken.mock.calls.map(c => c[0])).toEqual(['Hel', 'lo'])
    expect(handlers.onComplete).toHaveBeenCalledWith('Hello', { thinking: 'hmm' })
  })

  it('throws the endpoint error with its code', async () => {
    const body = streamOf([frame({ type: 'error', message: 'boom', code: 'timeout' })])
    await expect(readTurnStream(body, {})).rejects.toMatchObject({
      name: 'ChatStreamError',
      code: 'timeout',
    })
    expect(ChatStreamError).toBeDefined()
  })

  it('skips keepalives and broken lines', async () => {
    const onToken = vi.fn()
    await readTurnStream(streamOf([': keepalive\n\n', 'data: {nope\n\n', frame({ type: 'token', content: 'x' })]), { onToken })
    expect(onToken).toHaveBeenCalledWith('x')
  })
})
