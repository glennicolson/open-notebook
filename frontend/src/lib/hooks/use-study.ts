import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { studyApi } from '@/lib/api/study'
import { useToast } from '@/lib/hooks/use-toast'
import { useTranslation } from '@/lib/hooks/use-translation'
import type { Rating, StudyCard } from '@/lib/types/study'
import { saveBlobResponse } from '@/lib/utils/download'
import { getApiErrorMessage } from '@/lib/utils/error-handler'

export const STUDY_QUERY_KEYS = {
  all: ['study'] as const,
  summary: ['study', 'summary'] as const,
  stats: (notebookId?: string) => ['study', 'stats', notebookId ?? 'all'] as const,
  cards: (notebookId?: string) => ['study', 'cards', notebookId ?? 'all'] as const,
  attempts: (artifactId: string) => ['study', 'quiz-attempts', artifactId] as const,
}

// Deliberately outside the `study` prefix: a review invalidates everything
// under it, and the session must keep the queue it is walking through.
export const studyQueueKey = (notebookId?: string) => ['study-queue', notebookId ?? 'all'] as const

function useErrorToast() {
  const { toast } = useToast()
  const { t } = useTranslation()
  return (error: unknown) =>
    toast({
      title: t('common.error'),
      description: getApiErrorMessage(error, key => t(key)),
      variant: 'destructive',
    })
}

export function useStudySummary() {
  return useQuery({ queryKey: STUDY_QUERY_KEYS.summary, queryFn: () => studyApi.summary(), staleTime: 30_000 })
}

export function useStudyStats(notebookId?: string) {
  return useQuery({ queryKey: STUDY_QUERY_KEYS.stats(notebookId), queryFn: () => studyApi.stats(notebookId) })
}

export function useStudyCards(notebookId?: string, enabled = true) {
  return useQuery({
    queryKey: STUDY_QUERY_KEYS.cards(notebookId),
    queryFn: () => studyApi.cards({ notebook_id: notebookId }),
    enabled,
  })
}

export function useCreateCard() {
  const queryClient = useQueryClient()
  const onError = useErrorToast()
  return useMutation({
    mutationFn: (data: { notebook_id: string; front: string; back: string }) => studyApi.createCard(data),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: STUDY_QUERY_KEYS.all }),
    onError,
  })
}

export function useUpdateCard() {
  const queryClient = useQueryClient()
  const onError = useErrorToast()
  return useMutation({
    mutationFn: ({ id, data }: { id: string; data: Partial<Pick<StudyCard, 'front' | 'back' | 'tags' | 'suspended'>> }) =>
      studyApi.updateCard(id, data),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: STUDY_QUERY_KEYS.all }),
    onError,
  })
}

export function useDeleteCard() {
  const queryClient = useQueryClient()
  const onError = useErrorToast()
  return useMutation({
    mutationFn: (id: string) => studyApi.deleteCard(id),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: STUDY_QUERY_KEYS.all }),
    onError,
  })
}

/** The cards to study now. Fetched once per round; the session asks for the next round itself. */
export function useStudyQueue(notebookId?: string) {
  return useQuery({
    queryKey: studyQueueKey(notebookId),
    queryFn: () => studyApi.queue(notebookId),
    staleTime: Infinity,
    gcTime: 0,
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
  })
}

export function useReviewCard() {
  const queryClient = useQueryClient()
  const onError = useErrorToast()
  return useMutation({
    mutationFn: ({ id, rating }: { id: string; rating: Rating }) => studyApi.review(id, rating),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: STUDY_QUERY_KEYS.all }),
    onError,
  })
}

export function useExportCards() {
  const onError = useErrorToast()
  return useMutation({
    mutationFn: async ({ notebookId, format }: { notebookId: string; format: 'apkg' | 'csv' }) => {
      saveBlobResponse(await studyApi.exportCards(notebookId, format), `flashcards.${format}`)
    },
    onError,
  })
}

export function useQuizAttempts(artifactId: string) {
  return useQuery({
    queryKey: STUDY_QUERY_KEYS.attempts(artifactId),
    queryFn: () => studyApi.quizAttempts(artifactId),
    enabled: !!artifactId,
  })
}

export function useSubmitQuiz(artifactId: string) {
  const queryClient = useQueryClient()
  const onError = useErrorToast()
  return useMutation({
    mutationFn: (answers: Array<{ index: number; response: string }>) => studyApi.submitQuiz(artifactId, answers),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: STUDY_QUERY_KEYS.attempts(artifactId) }),
    onError,
  })
}
