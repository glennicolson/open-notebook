'use client'

import { useCallback, useEffect, useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { citationsApi } from '@/lib/api/citations'
import { useToast } from '@/lib/hooks/use-toast'
import { useTranslation } from '@/lib/hooks/use-translation'
import type {
  CitationSettings,
  CitationVerifyRequest,
  VerificationResult,
} from '@/lib/types/citations'
import { getApiErrorMessage } from '@/lib/utils/error-handler'

export const CITATION_QUERY_KEYS = {
  settings: ['citations', 'settings'] as const,
}

export function useCitationSettings() {
  return useQuery({
    queryKey: CITATION_QUERY_KEYS.settings,
    queryFn: () => citationsApi.getSettings(),
  })
}

export function useUpdateCitationSettings() {
  const queryClient = useQueryClient()
  const { toast } = useToast()
  const { t } = useTranslation()
  return useMutation({
    mutationFn: (data: Partial<CitationSettings>) => citationsApi.updateSettings(data),
    onSuccess: settings => {
      queryClient.setQueryData(CITATION_QUERY_KEYS.settings, settings)
      enabledPromise = null
    },
    onError: (error: unknown) => {
      toast({
        title: t('common.error'),
        description: getApiErrorMessage(error, key => t(key)),
        variant: 'destructive',
      })
    },
  })
}

// Whether verification is switched on, asked once per page load. Kept outside
// react-query so the chat components that use the hook below work without a
// QueryClientProvider (they are rendered that way in isolation).
let enabledPromise: Promise<boolean> | null = null

function verificationEnabled(): Promise<boolean> {
  enabledPromise ??= citationsApi
    .getSettings()
    .then(settings => settings.enabled !== false)
    .catch(() => {
      enabledPromise = null
      return false
    })
  return enabledPromise
}

/** Test hook: forget the cached setting. */
export function resetVerificationEnabledCache(): void {
  enabledPromise = null
}

/** What an answer was generated from: tells the verifier which passages to check against. */
export interface VerificationScope {
  sessionId?: string | null
  notebookId?: string
  contextConfig?: CitationVerifyRequest['context_config']
  sourceId?: string
}

interface AnswerMessage {
  type: string
  content: string
}

const answerKey = (content: string) => content.trim()

/**
 * Verification results for the AI answers of a chat, keyed by answer text.
 *
 * Runs alongside the chat and never blocks it: stored results are looked up
 * when a session loads, and an answer generated in this visit is verified once
 * its stream ends. Failures are silent, because an answer without a
 * verification mark is still a correct rendering of the answer.
 */
export function useAnswerVerifications(
  scope: VerificationScope | undefined,
  messages: AnswerMessage[],
  isStreaming: boolean
): (content: string) => VerificationResult | undefined {
  const active = !!scope
  const sessionId = scope?.sessionId ?? null

  const [enabled, setEnabled] = useState(false)
  // Results belong to one session; a stale session's map is simply not read.
  const [results, setResults] = useState<{ sessionId: string | null; map: Record<string, VerificationResult> }>({
    sessionId,
    map: {},
  })
  const requested = useRef(new Set<string>())
  const wasStreaming = useRef(false)
  const streamedHere = useRef(false)
  const generation = useRef(0)
  const scopeRef = useRef(scope)
  useEffect(() => {
    scopeRef.current = scope
  }, [scope])

  useEffect(() => {
    if (!active) return
    let cancelled = false
    verificationEnabled().then(value => {
      if (!cancelled) setEnabled(value)
    })
    return () => {
      cancelled = true
    }
  }, [active])

  // A different session is a different set of answers.
  useEffect(() => {
    generation.current++
    requested.current = new Set()
    streamedHere.current = false
  }, [sessionId])

  useEffect(() => {
    if (wasStreaming.current && !isStreaming) streamedHere.current = true
    wasStreaming.current = isStreaming
    if (!enabled || isStreaming) return

    const answers = messages.filter(message => message.type === 'ai' && message.content.trim())
    const pending = answers.map(message => answerKey(message.content)).filter(key => !requested.current.has(key))
    if (pending.length === 0) return

    // Results only count for the session they were requested in. Not tied to
    // this effect's lifetime: the message list is replaced right after a
    // stream ends, and the request must survive that.
    const token = generation.current
    const store = (key: string, result: VerificationResult | null | undefined) => {
      if (result && generation.current === token) {
        setResults(previous => ({
          sessionId,
          map: previous.sessionId === sessionId ? { ...previous.map, [key]: result } : { [key]: result },
        }))
      }
    }

    // An answer generated in this visit is verified now; older answers only
    // show a result if one was stored when they were generated.
    const latest = streamedHere.current ? answerKey(answers[answers.length - 1].content) : null
    const lookups = pending.filter(key => key !== latest)
    pending.forEach(key => requested.current.add(key))

    if (latest && pending.includes(latest)) {
      const current = scopeRef.current
      citationsApi
        .verify({
          answer: latest,
          session_id: current?.sessionId ?? undefined,
          notebook_id: current?.notebookId,
          context_config: current?.contextConfig,
          source_id: current?.sourceId,
        })
        .then(result => store(latest, result))
        .catch(() => undefined)
    }
    if (lookups.length > 0 && sessionId) {
      citationsApi
        .lookup(sessionId, lookups)
        .then(found => found.forEach((result, index) => store(lookups[index], result)))
        .catch(() => undefined)
    }
  }, [enabled, isStreaming, messages, sessionId])

  return useCallback(
    (content: string) => (results.sessionId === sessionId ? results.map[answerKey(content)] : undefined),
    [results, sessionId]
  )
}
