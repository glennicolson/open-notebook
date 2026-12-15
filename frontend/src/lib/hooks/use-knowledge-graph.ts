import { useEffect, useRef } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { isBuildActive, knowledgeGraphApi } from '@/lib/api/knowledge-graph'
import { QUERY_KEYS } from '@/lib/api/query-client'
import { useTranslation } from '@/lib/hooks/use-translation'
import { getApiErrorMessage } from '@/lib/utils/error-handler'

/** Polling interval while a build is queued or running. */
export const KNOWLEDGE_GRAPH_POLL_MS = 3000

/**
 * The build status of a notebook's graph. Polls while a build is active and
 * refreshes the graph view once it finishes.
 */
export function useKnowledgeGraphStatus(notebookId: string, enabled = true) {
  const queryClient = useQueryClient()
  const query = useQuery({
    queryKey: QUERY_KEYS.knowledgeGraphStatus(notebookId),
    queryFn: () => knowledgeGraphApi.status(notebookId),
    enabled: enabled && !!notebookId,
    staleTime: 0,
    refetchInterval: (q) => (isBuildActive(q.state.data?.status) ? KNOWLEDGE_GRAPH_POLL_MS : false),
  })

  const status = query.data?.status
  const wasActive = useRef(false)
  useEffect(() => {
    const active = isBuildActive(status)
    if (wasActive.current && !active) {
      queryClient.invalidateQueries({ queryKey: QUERY_KEYS.knowledgeGraph(notebookId) })
    }
    wasActive.current = active
  }, [status, notebookId, queryClient])

  return query
}

export function useKnowledgeGraph(notebookId: string, limit = 200, enabled = true) {
  return useQuery({
    queryKey: [...QUERY_KEYS.knowledgeGraph(notebookId), 'view', limit],
    queryFn: () => knowledgeGraphApi.view(notebookId, limit),
    enabled: enabled && !!notebookId,
    staleTime: 30 * 1000,
  })
}

export function useBuildKnowledgeGraph(notebookId: string) {
  const queryClient = useQueryClient()
  const { t } = useTranslation()

  return useMutation({
    mutationFn: (rebuild: boolean) => knowledgeGraphApi.build(notebookId, rebuild),
    onSuccess: (status) => {
      queryClient.setQueryData(QUERY_KEYS.knowledgeGraphStatus(notebookId), status)
      toast.success(t('chatFeatures.graph.buildQueued'))
    },
    onError: (error: unknown) => {
      queryClient.invalidateQueries({ queryKey: QUERY_KEYS.knowledgeGraphStatus(notebookId) })
      toast.error(getApiErrorMessage(error, (key) => t(key), 'chatFeatures.graph.buildFailed'))
    },
  })
}

export function useDeleteKnowledgeGraph(notebookId: string) {
  const queryClient = useQueryClient()
  const { t } = useTranslation()

  return useMutation({
    mutationFn: () => knowledgeGraphApi.remove(notebookId),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: QUERY_KEYS.knowledgeGraph(notebookId) })
      toast.success(t('chatFeatures.graph.deleted'))
    },
    onError: (error: unknown) => {
      toast.error(getApiErrorMessage(error, (key) => t(key), 'chatFeatures.graph.deleteFailed'))
    },
  })
}
