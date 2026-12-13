import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { privacyApi } from '@/lib/api/privacy'
import { useToast } from '@/lib/hooks/use-toast'
import { useTranslation } from '@/lib/hooks/use-translation'
import { getApiErrorMessage } from '@/lib/utils/error-handler'
import { LedgerFilters, PrivacySettingsUpdate } from '@/lib/types/usage'

export const PRIVACY_QUERY_KEYS = {
  all: ['privacy'] as const,
  status: ['privacy', 'status'] as const,
  summary: (days: number) => ['privacy', 'summary', days] as const,
  ledger: (filters: LedgerFilters) => ['privacy', 'ledger', filters] as const,
}

/**
 * Local-only mode and recording state. Read by the indicator in the sidebar
 * on every page, so it is cached for a minute; changing the setting here
 * updates the cache at once.
 */
export function usePrivacyStatus() {
  return useQuery({
    queryKey: PRIVACY_QUERY_KEYS.status,
    queryFn: () => privacyApi.status(),
    staleTime: 60 * 1000,
  })
}

export function useUpdatePrivacySettings() {
  const queryClient = useQueryClient()
  const { toast } = useToast()
  const { t } = useTranslation()

  return useMutation({
    mutationFn: (data: PrivacySettingsUpdate) => privacyApi.updateSettings(data),
    onSuccess: (status) => {
      queryClient.setQueryData(PRIVACY_QUERY_KEYS.status, status)
      queryClient.invalidateQueries({ queryKey: PRIVACY_QUERY_KEYS.all })
      toast({
        title: t('common.success'),
        description: t('common.saveSuccess'),
      })
    },
    onError: (error: unknown) => {
      toast({
        title: t('common.error'),
        description: getApiErrorMessage(error, (key) => t(key), 'common.error'),
        variant: 'destructive',
      })
    },
  })
}

/** Requests and bytes per destination host over the last `days` days. */
export function usePrivacySummary(days: number) {
  return useQuery({
    queryKey: PRIVACY_QUERY_KEYS.summary(days),
    queryFn: () => privacyApi.summary(days),
  })
}

/** One page of the egress ledger, newest first. */
export function usePrivacyLedger(filters: LedgerFilters) {
  return useQuery({
    queryKey: PRIVACY_QUERY_KEYS.ledger(filters),
    queryFn: () => privacyApi.ledger(filters),
    placeholderData: keepPreviousData,
  })
}
