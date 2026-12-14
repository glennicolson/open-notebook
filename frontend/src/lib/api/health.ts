import apiClient from './client'
import type { ApiResponse } from './schema'

/**
 * Response of GET /api/health/detailed (api/routers/health.py).
 * `worker_stalled`: jobs have been waiting and no worker is running.
 */
export type DetailedHealth = ApiResponse<'DetailedHealthResponse'>

export const healthApi = {
  getDetailed: async (): Promise<DetailedHealth> => {
    const response = await apiClient.get<DetailedHealth>('/health/detailed')
    return response.data
  },
}
