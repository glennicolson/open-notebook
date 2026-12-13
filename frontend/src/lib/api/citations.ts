import apiClient from './client'
import type {
  CitationSettings,
  CitationVerifyRequest,
  VerificationResult,
} from '@/lib/types/citations'

export const citationsApi = {
  verify: async (data: CitationVerifyRequest, signal?: AbortSignal) => {
    const response = await apiClient.post<VerificationResult>('/citations/verify', data, { signal })
    return response.data
  },

  /** Stored results for the given answers, in order; `null` where none exists. */
  lookup: async (sessionId: string, answers: string[]) => {
    const response = await apiClient.post<{ results: Array<VerificationResult | null> }>(
      '/citations/verifications/lookup',
      { session_id: sessionId, answers }
    )
    return response.data.results
  },

  getSettings: async () => {
    const response = await apiClient.get<CitationSettings>('/citations/settings')
    return response.data
  },

  updateSettings: async (data: Partial<CitationSettings>) => {
    const response = await apiClient.put<CitationSettings>('/citations/settings', data)
    return response.data
  },
}
