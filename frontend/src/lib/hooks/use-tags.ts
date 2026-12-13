import { useMemo } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { tagsApi } from '@/lib/api/organization'
import { useTranslation } from '@/lib/hooks/use-translation'
import { getApiErrorMessage } from '@/lib/utils/error-handler'
import { TaggableType } from '@/lib/types/organization'

export const TAG_KEYS = {
  all: ['tags'] as const,
  list: ['tags', 'list'] as const,
  assignments: (type?: TaggableType) => ['tags', 'assignments', type ?? 'all'] as const,
}

const NO_TAGS: string[] = []

export function useTags() {
  return useQuery({
    queryKey: TAG_KEYS.list,
    queryFn: () => tagsApi.list(),
  })
}

/**
 * Tag names for every item of one kind, in a single request. Cards and rows
 * read their own tags out of this map, so a list of N items costs one query.
 */
export function useTagAssignments(type?: TaggableType) {
  return useQuery({
    queryKey: TAG_KEYS.assignments(type),
    queryFn: () => tagsApi.assignments(type),
  })
}

/** One item's tag names, read from the shared assignments map. */
export function useItemTags(itemId: string, type: TaggableType): string[] {
  const { data } = useTagAssignments(type)
  return useMemo(() => data?.[itemId] ?? NO_TAGS, [data, itemId])
}

export function useSetItemTags() {
  const queryClient = useQueryClient()
  const { t } = useTranslation()

  return useMutation({
    mutationFn: ({ itemId, tags }: { itemId: string; tags: string[] }) =>
      tagsApi.setForItem(itemId, tags),
    onSuccess: () => {
      // Broad on purpose: the tag list (counts) and every assignments map.
      queryClient.invalidateQueries({ queryKey: TAG_KEYS.all })
      toast.success(t('organization.tagsSaved'))
    },
    onError: (error: unknown) => {
      toast.error(getApiErrorMessage(error, (key) => t(key), 'organization.tagsSaveFailed'))
    },
  })
}

/** Normalizes a typed tag the way the server stores it (trimmed, lower-case). */
export function normalizeTagName(name: string): string {
  return name.trim().toLowerCase()
}
