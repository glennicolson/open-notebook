import { describe, expect, it, vi, beforeEach } from 'vitest'
import { act, renderHook, waitFor } from '@testing-library/react'

import { citationsApi } from '@/lib/api/citations'
import type { VerificationResult } from '@/lib/types/citations'
import { resetVerificationEnabledCache, useAnswerVerifications } from './use-citation-verification'

vi.mock('@/lib/api/citations', () => ({
  citationsApi: {
    verify: vi.fn(),
    lookup: vi.fn(),
    getSettings: vi.fn(),
    updateSettings: vi.fn(),
  },
}))

const api = vi.mocked(citationsApi)
const result = (supported: number) => ({ summary: { supported } }) as unknown as VerificationResult
const settings = (enabled: boolean) => ({
  enabled, use_embeddings: true, flag_uncited: true, llm_entailment: false, entailment_model: null,
})

type Props = { sessionId: string | null; messages: Array<{ type: string; content: string }>; streaming: boolean }

const mount = (initial: Props) =>
  renderHook(
    ({ sessionId, messages, streaming }: Props) =>
      useAnswerVerifications({ sessionId, notebookId: 'notebook:n' }, messages, streaming),
    { initialProps: initial }
  )

describe('useAnswerVerifications', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    resetVerificationEnabledCache()
    api.getSettings.mockResolvedValue(settings(true))
    api.lookup.mockResolvedValue([])
    api.verify.mockResolvedValue(result(1))
  })

  it('looks up stored results for a loaded session and never re-verifies old answers', async () => {
    api.lookup.mockResolvedValue([result(3), null])
    const messages = [
      { type: 'human', content: 'q' },
      { type: 'ai', content: 'First answer [source:a]. ' },
      { type: 'ai', content: 'Second answer.' },
    ]
    const { result: hook, rerender } = mount({ sessionId: 'chat_session:s', messages, streaming: false })

    await waitFor(() => expect(hook.current('First answer [source:a].')).toEqual(result(3)))
    expect(api.lookup).toHaveBeenCalledWith('chat_session:s', ['First answer [source:a].', 'Second answer.'])
    expect(hook.current('Second answer.')).toBeUndefined()
    expect(api.verify).not.toHaveBeenCalled()

    rerender({ sessionId: 'chat_session:s', messages: [...messages], streaming: false })
    expect(api.lookup).toHaveBeenCalledTimes(1)
  })

  it('verifies the answer that just finished streaming, and survives the message list being replaced', async () => {
    let finish: (value: VerificationResult) => void = () => undefined
    api.verify.mockReturnValue(new Promise(resolve => { finish = resolve }))
    const before = [{ type: 'human', content: 'q' }]
    const { result: hook, rerender } = mount({ sessionId: 'chat_session:s', messages: before, streaming: false })
    await waitFor(() => expect(api.getSettings).toHaveBeenCalled())

    rerender({ sessionId: 'chat_session:s', messages: [...before, { type: 'ai', content: 'Partial' }], streaming: true })
    expect(api.verify).not.toHaveBeenCalled()

    const done = [...before, { type: 'ai', content: 'Final answer [note:n].' }]
    rerender({ sessionId: 'chat_session:s', messages: done, streaming: false })
    await waitFor(() => expect(api.verify).toHaveBeenCalledTimes(1))
    expect(api.verify).toHaveBeenCalledWith(
      expect.objectContaining({ answer: 'Final answer [note:n].', session_id: 'chat_session:s', notebook_id: 'notebook:n' })
    )

    // The chat refetches the session and hands over new message objects.
    rerender({ sessionId: 'chat_session:s', messages: done.map(message => ({ ...message })), streaming: false })
    await act(async () => finish(result(1)))
    expect(hook.current('Final answer [note:n].')).toEqual(result(1))
    expect(api.verify).toHaveBeenCalledTimes(1)
  })

  it('drops results when the session changes', async () => {
    api.lookup.mockResolvedValue([result(2)])
    const messages = [{ type: 'ai', content: 'Answer.' }]
    const { result: hook, rerender } = mount({ sessionId: 'chat_session:a', messages, streaming: false })
    await waitFor(() => expect(hook.current('Answer.')).toBeDefined())

    api.lookup.mockResolvedValue([null])
    rerender({ sessionId: 'chat_session:b', messages, streaming: false })
    expect(hook.current('Answer.')).toBeUndefined()
    await waitFor(() => expect(api.lookup).toHaveBeenLastCalledWith('chat_session:b', ['Answer.']))
  })

  it('does nothing when verification is switched off, without a scope, or when the API fails', async () => {
    api.getSettings.mockResolvedValue(settings(false))
    const messages = [{ type: 'ai', content: 'Answer.' }]
    const off = mount({ sessionId: 'chat_session:s', messages, streaming: false })
    await waitFor(() => expect(api.getSettings).toHaveBeenCalled())
    expect(api.lookup).not.toHaveBeenCalled()
    off.unmount()

    resetVerificationEnabledCache()
    api.getSettings.mockRejectedValue(new Error('offline'))
    const failing = mount({ sessionId: 'chat_session:s', messages, streaming: false })
    await waitFor(() => expect(api.getSettings).toHaveBeenCalledTimes(2))
    expect(failing.result.current('Answer.')).toBeUndefined()

    const unscoped = renderHook(() => useAnswerVerifications(undefined, messages, false))
    expect(unscoped.result.current('Answer.')).toBeUndefined()
    expect(api.lookup).not.toHaveBeenCalled()
  })
})
