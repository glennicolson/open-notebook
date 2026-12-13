import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { usageApi } from '@/lib/api/usage'
import { rangeStart } from '@/lib/utils/usage-format'

export const USAGE_QUERY_KEYS = {
  all: ['usage'] as const,
  summary: (days: number) => ['usage', 'summary', days] as const,
  events: (days: number, limit: number, offset: number) =>
    ['usage', 'events', days, limit, offset] as const,
}

/** Model-call totals for the last `days` UTC days, today included. */
export function useUsageSummary(days: number) {
  return useQuery({
    queryKey: USAGE_QUERY_KEYS.summary(days),
    queryFn: () => usageApi.summary({ start: rangeStart(days) }),
  })
}

/** One page of recorded model calls, newest first. */
export function useUsageEvents(days: number, limit: number, offset: number) {
  return useQuery({
    queryKey: USAGE_QUERY_KEYS.events(days, limit, offset),
    queryFn: () => usageApi.events({ start: rangeStart(days), limit, offset }),
    placeholderData: keepPreviousData,
  })
}
