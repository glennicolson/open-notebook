'use client'

import { useCallback, useEffect, useRef, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'

import { agentsApi } from '@/lib/api/agents'
import { ChatStreamError } from '@/lib/api/chat'
import { applyEvent, EMPTY_CHAT, parseSseBuffer, stateFromRun, type ChatState } from '@/lib/agents/stream'
import { AGENT_QUERY_KEYS, useAgentRun } from '@/lib/hooks/use-agents'

/**
 * One agent conversation: the stored events of the run, plus the events of
 * the turn being streamed. A turn is a new message or the decisions on the
 * pending approvals.
 */
export function useAgentChat(runId: string | null) {
  const queryClient = useQueryClient()
  const { data: run, isLoading } = useAgentRun(runId)
  // The live copy belongs to one run; it is ignored once another run is shown.
  const [liveEntry, setLiveEntry] = useState<{ runId: string; state: ChatState } | null>(null)
  const [streaming, setStreaming] = useState(false)
  const abortRef = useRef<AbortController | null>(null)

  // Another conversation (or unmount): stop the running stream.
  useEffect(() => () => abortRef.current?.abort(), [runId])

  const live = liveEntry && liveEntry.runId === runId ? liveEntry.state : null
  const state = live ?? (run ? stateFromRun(run) : EMPTY_CHAT)

  const send = useCallback(
    async (body: { message?: string; decisions?: Record<string, boolean> }) => {
      if (!runId || streaming) return
      const setLive = (value: ChatState) => setLiveEntry({ runId, state: value })
      const controller = new AbortController()
      abortRef.current = controller
      setStreaming(true)
      let current: ChatState = { ...state, status: 'running' }
      setLive(current)
      try {
        const stream = await agentsApi.streamTurn(runId, body, controller.signal)
        const reader = stream.getReader()
        const decoder = new TextDecoder()
        let buffer = ''
        for (;;) {
          const { value, done } = await reader.read()
          if (done) break
          buffer += decoder.decode(value, { stream: true })
          const parsed = parseSseBuffer(buffer)
          buffer = parsed.rest
          if (parsed.events.length) {
            current = parsed.events.reduce(applyEvent, current)
            setLive(current)
          }
        }
        const tail = parseSseBuffer(buffer + '\n')
        if (tail.events.length) setLive(tail.events.reduce(applyEvent, current))
      } catch (error) {
        if ((error as Error)?.name !== 'AbortError') {
          const message =
            error instanceof ChatStreamError && error.message ? error.message : String(error)
          setLive(applyEvent(current, { type: 'error', message }))
        }
      } finally {
        setStreaming(false)
        abortRef.current = null
        await queryClient.invalidateQueries({ queryKey: AGENT_QUERY_KEYS.run(runId) })
        queryClient.invalidateQueries({ queryKey: AGENT_QUERY_KEYS.allRuns })
        // The stored run now holds every event; show it instead of the
        // live copy (unless the stream failed before the server saved).
        setLiveEntry((entry) => (entry?.state.status === 'error' ? entry : null))
      }
    },
    [runId, streaming, state, queryClient]
  )

  const stop = useCallback(() => abortRef.current?.abort(), [])

  return { run, state, isLoading, streaming, send, stop }
}
