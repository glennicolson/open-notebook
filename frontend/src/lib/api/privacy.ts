import apiClient from './client'
import {
  LedgerFilters,
  PrivacySettingsUpdate,
  PrivacyStatus,
  PrivacySummary,
  UsageEventsPage,
} from '@/lib/types/usage'

export const privacyApi = {
  status: async () => {
    const response = await apiClient.get<PrivacyStatus>('/privacy/status')
    return response.data
  },

  updateSettings: async (data: PrivacySettingsUpdate) => {
    const response = await apiClient.put<PrivacyStatus>('/privacy/settings', data)
    return response.data
  },

  summary: async (days: number) => {
    const response = await apiClient.get<PrivacySummary>('/privacy/summary', {
      params: { days },
    })
    return response.data
  },

  ledger: async (filters: LedgerFilters) => {
    const params: Record<string, string | number> = {
      destination: filters.destination,
      limit: filters.limit,
      offset: filters.offset,
    }
    if (filters.provider) params.provider = filters.provider
    if (filters.start) params.start = filters.start
    if (filters.end) params.end = filters.end
    const response = await apiClient.get<UsageEventsPage>('/privacy/ledger', { params })
    return response.data
  },
}
