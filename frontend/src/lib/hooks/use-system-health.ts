import { useQuery } from '@tanstack/react-query'
import { healthApi } from '@/lib/api/health'

export const SYSTEM_HEALTH_QUERY_KEY = ['health', 'detailed'] as const

// The worker writes a heartbeat every 15 seconds and counts as stopped after
// 60; polling twice a minute notices a change soon enough without noise.
export const SYSTEM_HEALTH_REFETCH_MS = 30_000

/**
 * Database, worker and job-queue status. Polls while the tab is visible.
 * Errors are left to the caller: a failed health check must not raise a toast.
 */
export function useSystemHealth() {
  return useQuery({
    queryKey: SYSTEM_HEALTH_QUERY_KEY,
    queryFn: () => healthApi.getDetailed(),
    refetchInterval: SYSTEM_HEALTH_REFETCH_MS,
    staleTime: SYSTEM_HEALTH_REFETCH_MS / 2,
    retry: false,
  })
}
