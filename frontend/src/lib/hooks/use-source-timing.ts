import { useQuery } from '@tanstack/react-query'

import { sourceMediaApi } from '@/lib/api/source-media'

/**
 * Timed transcript of a source and, given a highlighted range, the second it
 * starts at. Keyed under `['sources', …]` so the broad source invalidation
 * refreshes it too.
 */
export function useSourceTiming(
  sourceId: string,
  range: { start: number; end: number } | null | undefined,
  enabled = true
) {
  return useQuery({
    queryKey: ['sources', sourceId, 'timing', range?.start ?? null, range?.end ?? null],
    queryFn: () => sourceMediaApi.getTiming(sourceId, range),
    enabled: enabled && !!sourceId,
    staleTime: 5 * 60 * 1000,
  })
}
