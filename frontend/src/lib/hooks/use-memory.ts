import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { memoryApi, MemorySettingsUpdate, MemoryUpdate } from '@/lib/api/memory'
import { useToast } from '@/lib/hooks/use-toast'
import { useTranslation } from '@/lib/hooks/use-translation'
import { getApiErrorMessage } from '@/lib/utils/error-handler'

export const MEMORY_QUERY_KEYS = {
  all: ['memory'] as const,
  settings: ['memory', 'settings'] as const,
  list: (q: string) => ['memory', 'list', q] as const,
}

function useErrorToast() {
  const { toast } = useToast()
  const { t } = useTranslation()
  return (error: unknown) =>
    toast({
      title: t('common.error'),
      description: getApiErrorMessage(error, (key) => t(key), 'common.error'),
      variant: 'destructive',
    })
}

export function useMemorySettings() {
  return useQuery({
    queryKey: MEMORY_QUERY_KEYS.settings,
    queryFn: () => memoryApi.getSettings(),
  })
}

export function useUpdateMemorySettings() {
  const queryClient = useQueryClient()
  const onError = useErrorToast()
  return useMutation({
    mutationFn: (data: MemorySettingsUpdate) => memoryApi.updateSettings(data),
    onSuccess: (settings) => {
      queryClient.setQueryData(MEMORY_QUERY_KEYS.settings, settings)
    },
    onError,
  })
}

/** Stored memories, newest first; `q` filters by text. */
export function useMemories(q = '') {
  return useQuery({
    queryKey: MEMORY_QUERY_KEYS.list(q),
    queryFn: () => memoryApi.list(q || undefined),
    placeholderData: keepPreviousData,
  })
}

export function useCreateMemory() {
  const queryClient = useQueryClient()
  const { toast } = useToast()
  const { t } = useTranslation()
  const onError = useErrorToast()
  return useMutation({
    mutationFn: (content: string) => memoryApi.create(content),
    onSuccess: (result) => {
      queryClient.invalidateQueries({ queryKey: MEMORY_QUERY_KEYS.all })
      toast({
        title: result.duplicate
          ? t('chatFeatures.memory.duplicate')
          : t('chatFeatures.memory.saved'),
      })
    },
    onError,
  })
}

export function useUpdateMemory() {
  const queryClient = useQueryClient()
  const onError = useErrorToast()
  return useMutation({
    mutationFn: ({ id, data }: { id: string; data: MemoryUpdate }) => memoryApi.update(id, data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: MEMORY_QUERY_KEYS.all })
    },
    onError,
  })
}

export function useDeleteMemory() {
  const queryClient = useQueryClient()
  const { toast } = useToast()
  const { t } = useTranslation()
  const onError = useErrorToast()
  return useMutation({
    mutationFn: (id: string) => memoryApi.remove(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: MEMORY_QUERY_KEYS.all })
      toast({ title: t('chatFeatures.memory.deleted') })
    },
    onError,
  })
}

export function useDeleteAllMemories() {
  const queryClient = useQueryClient()
  const { toast } = useToast()
  const { t } = useTranslation()
  const onError = useErrorToast()
  return useMutation({
    mutationFn: () => memoryApi.removeAll(),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: MEMORY_QUERY_KEYS.all })
      toast({ title: t('chatFeatures.memory.allDeleted') })
    },
    onError,
  })
}
