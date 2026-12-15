import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { QUERY_KEYS } from '@/lib/api/query-client'
import { sharedLibraryApi, usageAnalyticsApi } from '@/lib/api/shared-library'
import { useToast } from '@/lib/hooks/use-toast'
import { useTranslation } from '@/lib/hooks/use-translation'
import type { LibraryKind, LibraryVisibility } from '@/lib/types/shared-library'
import { getApiErrorMessage } from '@/lib/utils/error-handler'

/** The list each kind of library item is shown from, refreshed after a change. */
export const LIBRARY_LIST_KEYS: Record<LibraryKind, readonly unknown[]> = {
  agents: ['agents', 'list'],
  transformations: ['transformations'],
  'artifact-types': ['artifact-types'],
  'episode-profiles': QUERY_KEYS.episodeProfiles,
  'speaker-profiles': QUERY_KEYS.speakerProfiles,
}

export const USAGE_QUERY_KEYS = {
  notebook: (notebookId: string, days: number) => ['usage-analytics', notebookId, days] as const,
  instance: (days: number) => ['usage-analytics', 'instance', days] as const,
}

export function useSetItemVisibility(kind: LibraryKind) {
  const queryClient = useQueryClient()
  const { toast } = useToast()
  const { t } = useTranslation()
  return useMutation({
    mutationFn: ({ id, visibility }: { id: string; visibility: LibraryVisibility }) =>
      sharedLibraryApi.setVisibility(kind, id, visibility),
    onSuccess: (sharing) => {
      queryClient.invalidateQueries({ queryKey: LIBRARY_LIST_KEYS[kind] })
      toast({
        title: t('common.success'),
        description:
          sharing.visibility === 'instance'
            ? t('collab.sharedLibrary.publishedToast')
            : t('collab.sharedLibrary.unpublishedToast'),
      })
    },
    onError: (error: unknown) => {
      toast({
        title: t('common.error'),
        description: getApiErrorMessage(error, (key) => t(key)),
        variant: 'destructive',
      })
    },
  })
}

export function useCopyItem(kind: LibraryKind) {
  const queryClient = useQueryClient()
  const { toast } = useToast()
  const { t } = useTranslation()
  return useMutation({
    mutationFn: (id: string) => sharedLibraryApi.copy(kind, id),
    onSuccess: (copy) => {
      queryClient.invalidateQueries({ queryKey: LIBRARY_LIST_KEYS[kind] })
      toast({
        title: t('common.success'),
        description: t('collab.sharedLibrary.copiedToast', { name: copy.name }),
      })
    },
    onError: (error: unknown) => {
      toast({
        title: t('common.error'),
        description: getApiErrorMessage(error, (key) => t(key)),
        variant: 'destructive',
      })
    },
  })
}

export function useNotebookUsage(notebookId: string, days: number, enabled = true) {
  return useQuery({
    queryKey: USAGE_QUERY_KEYS.notebook(notebookId, days),
    queryFn: () => usageAnalyticsApi.notebook(notebookId, days),
    enabled: enabled && !!notebookId,
  })
}

export function useInstanceActivity(days: number, enabled = true) {
  return useQuery({
    queryKey: USAGE_QUERY_KEYS.instance(days),
    queryFn: () => usageAnalyticsApi.instance(days),
    enabled,
  })
}
