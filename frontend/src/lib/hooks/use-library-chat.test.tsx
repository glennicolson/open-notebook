import { ReactNode } from 'react'
import { act, renderHook, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { toast } from 'sonner'
import { useLibraryChat } from './use-library-chat'
import { libraryChatApi } from '@/lib/api/library-chat'
import { WHOLE_LIBRARY_SCOPE } from '@/lib/types/library-chat'

vi.mock('@/lib/api/library-chat', () => ({
  libraryChatApi: {
    listSessions: vi.fn(),
    getSession: vi.fn(),
    createSession: vi.fn(),
    updateSession: vi.fn(),
    deleteSession: vi.fn(),
    sendMessageStream: vi.fn(),
  },
}))

vi.mock('sonner', () => ({
  toast: { error: vi.fn(), success: vi.fn() },
}))

function wrapper({ children }: { children: ReactNode }) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  })
  return <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
}

/** SSE body that already holds `events` and is closed. */
function sseStream(events: Array<Record<string, unknown>>) {
  const text = events.map(event => `data: ${JSON.stringify(event)}\n\n`).join('')
  return new ReadableStream<Uint8Array>({
    start(controller) {
      controller.enqueue(new TextEncoder().encode(text))
      controller.close()
    },
  })
}

/** SSE body the test pushes events into. */
function openStream() {
  let controller!: ReadableStreamDefaultController<Uint8Array>
  const stream = new ReadableStream<Uint8Array>({
    start(c) {
      controller = c
    },
  })
  return {
    stream,
    send: (event: Record<string, unknown>) =>
      controller.enqueue(new TextEncoder().encode(`data: ${JSON.stringify(event)}\n\n`)),
    close: () => controller.close(),
  }
}

const session = {
  id: 'library_chat_session:1',
  title: 'Across notebooks',
  scope: { kind: 'tag' as const, notebook_ids: [], tag: 'physics', collection_id: null },
  created: '2026-01-01T00:00:00',
  updated: '2026-01-01T00:00:00',
}
const loaded = { ...session, messages: [], notebook_ids: ['notebook:1', 'notebook:2'] }

describe('useLibraryChat', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    vi.spyOn(console, 'error').mockImplementation(() => {})
  })

  it('selects the most recent session and exposes the notebooks its scope resolves to', async () => {
    vi.mocked(libraryChatApi.listSessions).mockResolvedValue([session])
    vi.mocked(libraryChatApi.getSession).mockResolvedValue(loaded)

    const { result } = renderHook(() => useLibraryChat(), { wrapper })

    await waitFor(() => expect(result.current.currentSessionId).toBe(session.id))
    await waitFor(() =>
      expect(result.current.resolvedNotebookIds).toEqual(['notebook:1', 'notebook:2'])
    )
    expect(result.current.currentSession?.scope.tag).toBe('physics')
  })

  it('continues the latest session when sending before the list has loaded', async () => {
    const history = [{ id: 'm1', type: 'human' as const, content: 'first question' }]
    let listResolve!: (value: Awaited<ReturnType<typeof libraryChatApi.listSessions>>) => void
    vi.mocked(libraryChatApi.listSessions).mockReturnValue(new Promise(resolve => { listResolve = resolve }))
    vi.mocked(libraryChatApi.getSession).mockResolvedValue({ ...loaded, messages: history })
    const stream = openStream()
    vi.mocked(libraryChatApi.sendMessageStream).mockResolvedValue(stream.stream)

    const { result } = renderHook(() => useLibraryChat(), { wrapper })

    let sending!: Promise<boolean>
    act(() => {
      sending = result.current.sendMessage('second question')
    })
    await act(async () => {
      listResolve([session])
    })
    await waitFor(() => expect(libraryChatApi.sendMessageStream).toHaveBeenCalled())

    expect(libraryChatApi.createSession).not.toHaveBeenCalled()
    expect(result.current.currentSessionId).toBe(session.id)
    expect(result.current.messages.map(message => message.content)).toEqual([
      'first question', 'second question',
    ])

    await act(async () => {
      stream.close()
      await sending
    })
  })

  // The server builds the context from the session's scope, so the request
  // carries the question and nothing else.
  it('streams the answer and sends no context', async () => {
    vi.mocked(libraryChatApi.listSessions).mockResolvedValue([session])
    vi.mocked(libraryChatApi.getSession).mockResolvedValue(loaded)
    const stream = openStream()
    vi.mocked(libraryChatApi.sendMessageStream).mockResolvedValue(stream.stream)

    const { result } = renderHook(() => useLibraryChat(), { wrapper })
    await waitFor(() => expect(result.current.currentSessionId).toBe(session.id))
    await waitFor(() => expect(libraryChatApi.getSession).toHaveBeenCalled())

    let sending!: Promise<boolean>
    act(() => {
      sending = result.current.sendMessage('What do they agree on?')
    })
    await waitFor(() => expect(libraryChatApi.sendMessageStream).toHaveBeenCalled())

    const [request] = vi.mocked(libraryChatApi.sendMessageStream).mock.calls[0]
    expect(request).toEqual({
      session_id: session.id,
      message: 'What do they agree on?',
      model_override: undefined,
    })
    expect(result.current.isSending).toBe(true)

    await act(async () => {
      stream.send({ type: 'user_message', content: 'What do they agree on?' })
      stream.send({ type: 'token', content: 'Both ' })
    })
    await waitFor(() =>
      expect(result.current.messages.map(message => message.content)).toEqual([
        'What do they agree on?',
        'Both ',
      ])
    )

    vi.mocked(libraryChatApi.getSession).mockResolvedValue({
      ...loaded,
      messages: [
        { id: 'm1', type: 'human', content: 'What do they agree on?' },
        { id: 'm2', type: 'ai', content: 'Both say so [source:1].' },
      ],
    })
    await act(async () => {
      stream.send({ type: 'token', content: 'say so [source:1].' })
      stream.send({ type: 'complete', content: 'Both say so [source:1].' })
      stream.close()
      expect(await sending).toBe(true)
    })

    expect(result.current.isSending).toBe(false)
    await waitFor(() =>
      expect(result.current.messages.map(message => message.content)).toEqual([
        'What do they agree on?',
        'Both say so [source:1].',
      ])
    )
  })

  it('opens a whole-library session for the first question', async () => {
    vi.mocked(libraryChatApi.listSessions).mockResolvedValue([])
    vi.mocked(libraryChatApi.createSession).mockResolvedValue({ ...session, scope: WHOLE_LIBRARY_SCOPE })
    vi.mocked(libraryChatApi.getSession).mockResolvedValue({
      ...loaded,
      scope: WHOLE_LIBRARY_SCOPE,
      notebook_ids: null,
    })
    vi.mocked(libraryChatApi.sendMessageStream).mockResolvedValue(
      sseStream([{ type: 'token', content: 'hi' }, { type: 'complete', content: 'hi' }])
    )

    const { result } = renderHook(() => useLibraryChat(), { wrapper })
    await waitFor(() => expect(libraryChatApi.listSessions).toHaveBeenCalled())

    await act(async () => {
      expect(await result.current.sendMessage('hello')).toBe(true)
    })

    expect(libraryChatApi.createSession).toHaveBeenCalledWith({
      title: 'hello',
      scope: WHOLE_LIBRARY_SCOPE,
      model_override: undefined,
    })
    expect(vi.mocked(libraryChatApi.sendMessageStream).mock.calls[0][0]).toMatchObject({
      session_id: session.id,
      message: 'hello',
    })
  })

  it('creates a session with the chosen scope', async () => {
    vi.mocked(libraryChatApi.listSessions).mockResolvedValue([])
    vi.mocked(libraryChatApi.createSession).mockResolvedValue(session)
    vi.mocked(libraryChatApi.getSession).mockResolvedValue(loaded)

    const { result } = renderHook(() => useLibraryChat(), { wrapper })
    await waitFor(() => expect(libraryChatApi.listSessions).toHaveBeenCalled())

    await act(async () => {
      await result.current.createSession(session.scope, 'Across notebooks')
    })

    expect(libraryChatApi.createSession).toHaveBeenCalledWith({
      scope: session.scope,
      title: 'Across notebooks',
    })
    await waitFor(() => expect(result.current.currentSessionId).toBe(session.id))
    expect(toast.success).toHaveBeenCalledWith('chat.sessionCreated')
  })

  it('resolves to false and drops the question when sending fails', async () => {
    vi.mocked(libraryChatApi.listSessions).mockResolvedValue([session])
    vi.mocked(libraryChatApi.getSession).mockResolvedValue(loaded)
    vi.mocked(libraryChatApi.sendMessageStream).mockRejectedValue(new Error('Network Error'))

    const { result } = renderHook(() => useLibraryChat(), { wrapper })
    await waitFor(() => expect(result.current.currentSessionId).toBe(session.id))

    let sent: boolean | undefined
    await act(async () => {
      sent = await result.current.sendMessage('hello')
    })

    expect(sent).toBe(false)
    expect(toast.error).toHaveBeenCalled()
    expect(result.current.messages).toEqual([])
    expect(result.current.isSending).toBe(false)
  })

  it('aborts the request when the answer is stopped', async () => {
    vi.mocked(libraryChatApi.listSessions).mockResolvedValue([session])
    vi.mocked(libraryChatApi.getSession).mockResolvedValue(loaded)
    let signal: AbortSignal | undefined
    vi.mocked(libraryChatApi.sendMessageStream).mockImplementation((_data, requestSignal) => {
      signal = requestSignal
      return new Promise((_resolve, reject) => {
        requestSignal?.addEventListener('abort', () =>
          reject(new DOMException('The operation was aborted.', 'AbortError'))
        )
      })
    })

    const { result } = renderHook(() => useLibraryChat(), { wrapper })
    await waitFor(() => expect(result.current.currentSessionId).toBe(session.id))

    let sending!: Promise<boolean>
    act(() => {
      sending = result.current.sendMessage('hello')
    })
    await waitFor(() => expect(libraryChatApi.sendMessageStream).toHaveBeenCalled())

    await act(async () => {
      result.current.stopStreaming()
      await sending
    })

    expect(signal?.aborted).toBe(true)
    expect(result.current.isSending).toBe(false)
  })
})
