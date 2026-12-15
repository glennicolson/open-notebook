'use client'

import { useState, useCallback, useEffect, useRef } from 'react'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { getApiErrorMessage } from '@/lib/utils/error-handler'
import { useTranslation } from '@/lib/hooks/use-translation'
import { libraryChatApi } from '@/lib/api/library-chat'
import { ChatStreamError } from '@/lib/api/chat'
import {
  LibraryChatMessage,
  LibraryChatSessionWithMessages,
  LibraryScope,
  UpdateLibraryChatSessionRequest,
  WHOLE_LIBRARY_SCOPE,
} from '@/lib/types/library-chat'
import type { ChatTurnMeta, SendTurnExtras } from '@/lib/types/chat-turn'
import { readTurnStream, stopTurn } from '@/lib/chat/turn-stream'
import { useResumeBackgroundTurn } from '@/lib/chat/use-resume-turn'

export const LIBRARY_CHAT_KEYS = {
  all: ['library-chat'] as const,
  sessions: ['library-chat', 'sessions'] as const,
  session: (sessionId: string) => ['library-chat', 'sessions', sessionId] as const,
}

// How long to keep polling for the server to finish persisting a stopped turn.
const SETTLE_TIMEOUT_MS = 5000
const SETTLE_POLL_MS = 150

// Error codes the stream endpoint authors itself, mapped to their keys (the
// stream shares its frames, and so its codes, with notebook chat).
const STREAM_ERROR_KEYS: Record<string, string> = {
  timeout: 'chat.errors.timeout',
  timeout_partial_kept: 'chat.errors.timeout_partial_kept',
  timeout_partial_lost: 'chat.errors.timeout_partial_lost',
  empty_reply: 'chat.errors.empty_reply',
}

// Extra-sentence codes, appended to the main message.
const STREAM_SUFFIX_KEYS: Record<string, string> = {
  partial_lost: 'chat.errors.partial_lost',
}

const sleep = (ms: number) => new Promise(resolve => setTimeout(resolve, ms))

type ApiError = { response?: { data?: { detail?: string } }, message?: string }

const errorText = (err: unknown, t: (key: string) => string, fallbackKey: string) => {
  const error = err as ApiError
  return getApiErrorMessage(error.response?.data?.detail || error.message, t, fallbackKey)
}

/**
 * Chat across several notebooks. Mirrors `useNotebookChat`, with one
 * difference: no context is built client-side. The server retrieves it from
 * the session's scope for every message.
 */
export function useLibraryChat() {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const [currentSessionId, setCurrentSessionId] = useState<string | null>(null)
  const [messages, setMessages] = useState<LibraryChatMessage[]>([])
  const [isSending, setIsSending] = useState(false)
  // Same as isSending, but readable from the session effect without re-running it
  const sendingRef = useRef(false)
  // True for the whole lifetime of a streamed turn (until it has resynced), so
  // a refetch landing mid-stream cannot replace the messages and drop the
  // in-flight answer bubble.
  const streamingRef = useRef(false)
  // A failed refetch after a successful send can leave currentSession stale.
  // Keep the response messages for the effect pass that follows that send.
  const preserveMessagesAfterSendRef = useRef(false)
  // The in-flight turn's controller. Cleanup is scoped to it, so a send made
  // right after a Stop is not clobbered by the aborted turn's late cleanup.
  const abortControllerRef = useRef<AbortController | null>(null)
  // A deleted session must not be auto-selected again before the list refetches.
  const autoSelectRef = useRef(true)
  // Model picked before a session exists; applied when the first question opens one.
  const [pendingModelOverride, setPendingModelOverride] = useState<string | null>(null)

  const {
    data: sessions = [],
    isLoading: loadingSessions,
    refetch: refetchSessions
  } = useQuery({
    queryKey: LIBRARY_CHAT_KEYS.sessions,
    queryFn: () => libraryChatApi.listSessions(),
  })

  const {
    data: currentSession,
    refetch: refetchCurrentSession
  } = useQuery({
    queryKey: LIBRARY_CHAT_KEYS.session(currentSessionId!),
    queryFn: () => libraryChatApi.getSession(currentSessionId!),
    enabled: !!currentSessionId
  })

  // Update messages when the current session changes. Skipped while a send is
  // in flight or a stream is still rendering: the session can load mid-send
  // without the optimistic message, and would hide it until the reply arrives.
  useEffect(() => {
    if (preserveMessagesAfterSendRef.current && !sendingRef.current) {
      preserveMessagesAfterSendRef.current = false
      return
    }
    if (currentSession?.messages && !sendingRef.current && !streamingRef.current) {
      setMessages(currentSession.messages)
    }
  }, [currentSession, isSending])

  // Auto-select the most recent session once the list has loaded
  useEffect(() => {
    if (sessions.length > 0 && !currentSessionId && autoSelectRef.current) {
      setCurrentSessionId(sessions[0].id)
    }
  }, [sessions, currentSessionId])

  const createSessionMutation = useMutation({
    mutationFn: (data: { title?: string; scope: LibraryScope }) =>
      libraryChatApi.createSession(data),
    onSuccess: (newSession) => {
      queryClient.invalidateQueries({ queryKey: LIBRARY_CHAT_KEYS.sessions })
      setMessages([])
      setCurrentSessionId(newSession.id)
      toast.success(t('chat.sessionCreated'))
    },
    onError: (err: unknown) => {
      toast.error(errorText(err, (key) => t(key), 'apiErrors.failedToCreateSession'))
    }
  })

  const updateSessionMutation = useMutation({
    mutationFn: ({ sessionId, data }: {
      sessionId: string
      data: UpdateLibraryChatSessionRequest
    }) => libraryChatApi.updateSession(sessionId, data),
    onSuccess: (_, { sessionId }) => {
      queryClient.invalidateQueries({ queryKey: LIBRARY_CHAT_KEYS.sessions })
      queryClient.invalidateQueries({ queryKey: LIBRARY_CHAT_KEYS.session(sessionId) })
      toast.success(t('chat.sessionUpdated'))
    },
    onError: (err: unknown) => {
      toast.error(errorText(err, (key) => t(key), 'apiErrors.failedToUpdateSession'))
    }
  })

  const deleteSessionMutation = useMutation({
    mutationFn: (sessionId: string) => libraryChatApi.deleteSession(sessionId),
    onSuccess: (_, deletedId) => {
      queryClient.invalidateQueries({ queryKey: LIBRARY_CHAT_KEYS.sessions })
      queryClient.removeQueries({ queryKey: LIBRARY_CHAT_KEYS.session(deletedId) })
      if (currentSessionId === deletedId) {
        autoSelectRef.current = false
        setCurrentSessionId(null)
        setMessages([])
      }
      toast.success(t('chat.sessionDeleted'))
    },
    onError: (err: unknown) => {
      toast.error(errorText(err, (key) => t(key), 'apiErrors.failedToDeleteSession'))
    }
  })

  // Wait until a stopped turn has been persisted server-side. The endpoint
  // keeps the partial answer (or the question alone); refetching before its
  // cancellation handler has settled would show a thread without it.
  const waitForSettlement = useCallback(async (sessionId: string, minMessages: number) => {
    const deadline = Date.now() + SETTLE_TIMEOUT_MS
    let latest: LibraryChatSessionWithMessages | null = null

    while (Date.now() < deadline) {
      await sleep(SETTLE_POLL_MS)
      try {
        const session = await libraryChatApi.getSession(sessionId)
        latest = session
        if (session.messages.length >= minMessages) return latest
      } catch {
        return latest
      }
    }
    return latest
  }, [])

  // After an abort that beat the acknowledgement, look for the question in the
  // thread. If the server stored it, the turn is accepted after all and a retry
  // would duplicate it.
  const reconciledAbort = useCallback(async (sessionId: string, baseline: number, message: string) => {
    try {
      const session = await libraryChatApi.getSession(sessionId)
      const lastHuman = [...session.messages].reverse().find(m => m.type === 'human')
      if (session.messages.length > baseline && lastHuman?.content === message) {
        return session
      }
    } catch {
      // Treat an unreadable session as "not stored".
    }
    return null
  }, [])

  // Send message (SSE streaming; tokens render as they arrive). With
  // `replaceLastTurn` the last question and its answer are replaced.
  const sendMessage = useCallback(async (
    message: string,
    modelOverride?: string,
    extras?: SendTurnExtras
  ): Promise<boolean> => {
    // Mark sending before any await (including session creation) so the
    // composer and session list stay disabled for the whole send.
    sendingRef.current = true
    setIsSending(true)
    streamingRef.current = true

    const replacing = Boolean(extras?.replaceLastTurn && currentSessionId)
    const lastHumanIndex = messages.map(m => m.type).lastIndexOf('human')
    let baseline = replacing && lastHumanIndex >= 0 ? lastHumanIndex : messages.length
    let sessionId = currentSessionId
    let answer = ''
    let aiId = ''
    let aiStarted = false
    let meta: ChatTurnMeta = {}
    // Whether the server acknowledged the question (its `user_message` event is
    // emitted only after the question is checkpointed).
    let accepted = false
    let userMessage: LibraryChatMessage | null = null

    // A new turn cancels any previous one still in flight.
    abortControllerRef.current?.abort()
    const controller = new AbortController()
    abortControllerRef.current = controller
    const isActive = () => abortControllerRef.current === controller

    // The answer bubble is created on the first token so an empty bubble never
    // flashes; a refetch that dropped it is repaired instead of losing tokens.
    const bubble = (content: string): LibraryChatMessage => ({
      id: aiId,
      type: 'ai',
      content,
      timestamp: new Date().toISOString(),
      meta: { ...meta }
    })
    const renderAnswer = (content: string) => {
      answer = content
      if (!aiStarted) {
        aiStarted = true
        aiId = `ai-${Date.now()}`
        setMessages(prev => [...prev, bubble(content)])
        return
      }
      setMessages(prev => (
        prev.some(msg => msg.id === aiId)
          ? prev.map(msg => msg.id === aiId ? { ...msg, content, meta: { ...meta } } : msg)
          : [...prev, bubble(content)]
      ))
    }

    try {
      // The question can be sent before the session list, or the session
      // itself, has loaded. Wait for them: otherwise it opens a second
      // conversation beside the one already there, without its earlier turns.
      let session = currentSession
      if (!sessionId && autoSelectRef.current) {
        const recent = await queryClient
          .ensureQueryData({ queryKey: LIBRARY_CHAT_KEYS.sessions, queryFn: () => libraryChatApi.listSessions() })
          .then(list => list[0], () => undefined)
        if (recent) {
          sessionId = recent.id
          setCurrentSessionId(recent.id)
        }
      }
      if (sessionId && !session) {
        const id = sessionId
        session = await queryClient
          .ensureQueryData({ queryKey: LIBRARY_CHAT_KEYS.session(id), queryFn: () => libraryChatApi.getSession(id) })
          .catch(() => undefined)
        if (session?.messages) {
          const history = session.messages
          baseline = history.length
          setMessages(history)
        }
      }

      // With no session yet, the first question opens one over the whole library.
      if (!sessionId) {
        try {
          const defaultTitle = message.length > 30
            ? `${message.substring(0, 30)}...`
            : message
          const newSession = await libraryChatApi.createSession({
            title: defaultTitle,
            scope: WHOLE_LIBRARY_SCOPE,
            model_override: modelOverride ?? pendingModelOverride ?? undefined,
          })
          sessionId = newSession.id
          setCurrentSessionId(sessionId)
          setPendingModelOverride(null)
          queryClient.invalidateQueries({ queryKey: LIBRARY_CHAT_KEYS.sessions })
        } catch (err: unknown) {
          toast.error(errorText(err, (key) => t(key), 'apiErrors.failedToCreateSession'))
          return false
        }
      }

      // Add user message optimistically (replacing the last turn, if asked)
      const images = extras?.options?.images ?? []
      const pending: LibraryChatMessage = {
        id: `temp-${Date.now()}`,
        type: 'human',
        content: message,
        timestamp: new Date().toISOString(),
        meta: images.length ? { images: images.map(data_url => ({ data_url })) } : undefined
      }
      userMessage = pending
      setMessages(prev => [...prev.slice(0, baseline), pending])

      const body = await libraryChatApi.sendMessageStream({
        session_id: sessionId,
        message,
        model_override: modelOverride ?? (session?.model_override ?? undefined),
        options: extras?.options,
        replace_last_turn: replacing || undefined
      }, controller.signal)

      await readTurnStream(body, {
        onAccepted: () => { accepted = true },
        onRetrieval: (retrieved) => { meta = { ...meta, ...retrieved } },
        onThinking: (text) => {
          meta = { ...meta, thinking: (meta.thinking || '') + text }
          renderAnswer(answer)
        },
        onToken: (text) => renderAnswer(answer + text),
        // The server sends the cleaned text (thinking stripped) and has
        // persisted it — adopt it instead of the raw stream.
        onComplete: (content, stored) => {
          if (stored) meta = { ...meta, ...stored }
          if (content !== undefined) renderAnswer(content)
        },
      })

      // Pick up the persisted messages (server ids, cleaned content).
      await refetchCurrentSession()
      return true
    } catch (err: unknown) {
      const aborted = controller.signal.aborted
      const error = err as { status?: number, message?: string, code?: string, suffixCode?: string }

      if (aborted) {
        if (!accepted) {
          // The acknowledgement can have been in flight when the abort landed,
          // and the server may have stored the question already. Ask before
          // restoring it, or the retry leaves a duplicate turn behind.
          if (sessionId) {
            const reconciled = await reconciledAbort(sessionId, baseline, message)
            if (reconciled) {
              queryClient.setQueryData(LIBRARY_CHAT_KEYS.session(sessionId), reconciled)
              if (isActive()) setMessages(reconciled.messages)
              return true
            }
          }
          // Stopped before the server stored the question: drop the optimistic
          // copy and let the composer keep the typed text.
          if (userMessage) {
            const droppedId = userMessage.id
            setMessages(prev => prev.filter(msg => msg.id !== droppedId))
          }
          // A replaced turn was only hidden: bring it back.
          if (replacing) await refetchCurrentSession()
          return false
        }
        // Stop: the server persists the partial answer, so wait for the
        // cancellation handler to settle instead of racing it with a refetch.
        if (sessionId) {
          const settled = await waitForSettlement(
            sessionId,
            baseline + (aiStarted ? 2 : 1)
          )
          if (settled) {
            queryClient.setQueryData(LIBRARY_CHAT_KEYS.session(sessionId), settled)
            if (isActive()) {
              preserveMessagesAfterSendRef.current = true
              setMessages(settled.messages)
            }
          }
        }
        // The turn itself succeeded: the question was accepted and kept.
        return true
      }

      if (error instanceof ChatStreamError && error.status === 401) {
        // The axios interceptor does this for every other API call.
        if (typeof window !== 'undefined') {
          localStorage.removeItem('auth-storage')
          window.location.href = '/login'
        }
      } else {
        console.error('Error sending message:', error)
        // Endpoint-authored errors carry a code, so their text can be
        // translated; anything else is the backend's reason or the fallback.
        const key = error.code ? STREAM_ERROR_KEYS[error.code] : undefined
        let text = key ? t(key) : getApiErrorMessage(error.message, (k) => t(k), 'apiErrors.failedToSendMessage')
        const suffixKey = error.suffixCode ? STREAM_SUFFIX_KEYS[error.suffixCode] : undefined
        if (suffixKey) text = `${text} ${t(suffixKey)}`
        toast.error(text)
        // Remove the optimistic message on failure. A partial answer, if any,
        // is in the checkpoint and comes back with the refetch.
        setMessages(prev => prev.filter(msg => !msg.id.startsWith('temp-')))
      }
      await refetchCurrentSession()
      return false
    } finally {
      // Scoped to this turn: a send made after a Stop owns the state now.
      if (isActive()) {
        abortControllerRef.current = null
        streamingRef.current = false
        sendingRef.current = false
        setIsSending(false)
      }
    }
  }, [
    currentSessionId,
    currentSession,
    messages,
    pendingModelOverride,
    refetchCurrentSession,
    queryClient,
    waitForSettlement,
    reconciledAbort,
    t
  ])

  // Stop the in-flight answer. Generation is cancelled server-side and the
  // partial answer is kept; the aborted send resyncs once the server settles.
  // Answers finish in the background when the page is left, so Stop asks
  // the server explicitly before letting go of the stream.
  const stopStreaming = useCallback(() => {
    if (currentSessionId) void stopTurn(currentSessionId)
    abortControllerRef.current?.abort()
  }, [currentSessionId])

  // An answer still being generated (the page was left mid-answer).
  useResumeBackgroundTurn({
    session: currentSession,
    sendingRef,
    streamingRef,
    abortControllerRef,
    setIsSending,
    setMessages,
    refetch: refetchCurrentSession,
  })

  const switchSession = useCallback((sessionId: string) => {
    if (sessionId === currentSessionId) return
    // The previous thread's messages must not show under the new session
    // while it loads.
    setMessages([])
    setCurrentSessionId(sessionId)
  }, [currentSessionId])

  const createSession = useCallback((scope: LibraryScope, title?: string) => {
    return createSessionMutation.mutateAsync({ scope, title })
  }, [createSessionMutation])

  const updateSession = useCallback((sessionId: string, data: UpdateLibraryChatSessionRequest) => {
    return updateSessionMutation.mutate({ sessionId, data })
  }, [updateSessionMutation])

  const deleteSession = useCallback((sessionId: string) => {
    return deleteSessionMutation.mutate(sessionId)
  }, [deleteSessionMutation])

  // Handles both an existing session and the state before the first question
  const setModelOverride = useCallback((model: string | null) => {
    if (currentSessionId) {
      updateSessionMutation.mutate({
        sessionId: currentSessionId,
        data: { model_override: model }
      })
    } else {
      setPendingModelOverride(model)
    }
  }, [currentSessionId, updateSessionMutation])

  // Let go of the stream when the component unmounts. The answer itself
  // keeps generating on the server and is picked up on return.
  useEffect(() => {
    return () => {
      abortControllerRef.current?.abort()
    }
  }, [])

  return {
    // State
    sessions,
    currentSession: currentSession || sessions.find(s => s.id === currentSessionId),
    // Notebooks the scope resolves to (server-computed); null = whole library or not loaded.
    resolvedNotebookIds: currentSession?.notebook_ids ?? null,
    currentSessionId,
    messages,
    isSending,
    loadingSessions,
    isCreatingSession: createSessionMutation.isPending,
    pendingModelOverride,

    // Actions
    createSession,
    updateSession,
    deleteSession,
    switchSession,
    sendMessage,
    regenerate: (extras?: SendTurnExtras) => {
      const lastHuman = [...messages].reverse().find(m => m.type === 'human')
      if (!lastHuman) return Promise.resolve(false)
      const images = lastHuman.meta?.images
      return sendMessage(lastHuman.content, undefined, {
        ...extras,
        options: {
          ...extras?.options,
          images: Array.isArray(images) ? images.map(image => image.data_url) : undefined,
        },
        replaceLastTurn: true,
      })
    },
    stopStreaming,
    setModelOverride,
    refetchSessions
  }
}
