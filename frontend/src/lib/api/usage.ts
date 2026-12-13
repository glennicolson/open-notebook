import apiClient from './client'
import { UsageEventsPage, UsageSummary } from '@/lib/types/usage'

export interface UsageEventsParams {
  start?: string
  end?: string
  kind?: string
  provider?: string
  feature?: string
  limit?: number
  offset?: number
}

export const usageApi = {
  summary: async (params: { start?: string; end?: string } = {}) => {
    const response = await apiClient.get<UsageSummary>('/usage/summary', { params })
    return response.data
  },

  events: async (params: UsageEventsParams = {}) => {
    const response = await apiClient.get<UsageEventsPage>('/usage/events', { params })
    return response.data
  },
}
