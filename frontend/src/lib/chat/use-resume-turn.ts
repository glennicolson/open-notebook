'use client'

import { useEffect, useRef, type Dispatch, type MutableRefObject, type SetStateAction } from 'react'

import { openResumeStream, readTurnStream } from '@/lib/chat/turn-stream'
import type { ChatTurnMeta } from '@/lib/types/chat-turn'

interface TurnMessage {
  id: string
  type: 'human' | 'ai'
  content: string
  timestamp?: string
  meta?: ChatTurnMeta | null
}

interface ResumeParams<M extends TurnMessage> {
  /** The loaded session; `generating` says an answer is still being written. */
  session: { id: string; generating?: boolean } | undefined
  sendingRef: MutableRefObject<boolean>
  streamingRef: MutableRefObject<boolean>
  abortControllerRef: MutableRefObject<AbortController | null>
  setIsSending: (sending: boolean) => void
  setMessages: Dispatch<SetStateAction<M[]>>
  refetch: () => Promise<unknown>
}

/**
 * Follow an answer that kept generating after the page was left (ADR-031):
 * replay what was written so far, follow the rest, then load the stored turn.
 * The chat counts as sending meanwhile, so Stop works and the composer waits.
 */
export function useResumeBackgroundTurn<M extends TurnMessage>({
  session,
  sendingRef,
  streamingRef,
  abortControllerRef,
  setIsSending,
  setMessages,
  refetch,
}: ResumeParams<M>) {
  const resumingRef = useRef<string | null>(null)
  const sessionId = session?.id
  const generating = Boolean(session?.generating)

  useEffect(() => {
    if (!sessionId || !generating) return
    if (sendingRef.current || resumingRef.current === sessionId) return
    resumingRef.current = sessionId
    const controller = new AbortController()
    abortControllerRef.current = controller
    sendingRef.current = true
    streamingRef.current = true
    setIsSending(true)

    const aiId = `ai-resume-${Date.now()}`
    let answer = ''
    let meta: ChatTurnMeta = {}
    const render = () =>
      setMessages(prev => {
        const bubble = { id: aiId, type: 'ai', content: answer, meta: { ...meta } } as M
        return prev.some(m => m.id === aiId)
          ? prev.map(m => (m.id === aiId ? bubble : m))
          : [...prev, bubble]
      })

    const follow = async () => {
      try {
        const body = await openResumeStream(sessionId, controller.signal)
        if (!body) return
        await readTurnStream(body, {
          onRetrieval: retrieved => { meta = { ...meta, ...retrieved } },
          onThinking: text => {
            meta = { ...meta, thinking: (meta.thinking || '') + text }
            render()
          },
          onToken: text => {
            answer += text
            render()
          },
          onComplete: (content, stored) => {
            if (stored) meta = { ...meta, ...stored }
            if (content !== undefined) answer = content
            render()
          },
        })
      } catch (error) {
        if (!controller.signal.aborted) console.error('Error following the answer:', error)
      } finally {
        if (abortControllerRef.current === controller) {
          abortControllerRef.current = null
          streamingRef.current = false
          sendingRef.current = false
          setIsSending(false)
        }
        resumingRef.current = null
        if (!controller.signal.aborted) await refetch()
      }
    }
    void follow()
  }, [sessionId, generating, sendingRef, streamingRef, abortControllerRef, setIsSending, setMessages, refetch])
}
