import apiClient from './client'

/** Response of GET /api/health/detailed (api/routers/health.py). */
export interface DetailedHealth {
  status: 'ok' | 'degraded' | 'down'
  database: { status: 'online' | 'offline' }
  worker: {
    alive: boolean
    last_seen: string | null
    heartbeat_age_seconds: number | null
    stale_after_seconds: number
    hostname: string | null
    pid: number | null
  }
  jobs: {
    queued: number
    running: number
    oldest_queued_age_seconds: number | null
  }
  /** Jobs have been waiting and no worker is running. */
  worker_stalled: boolean
}

export const healthApi = {
  getDetailed: async (): Promise<DetailedHealth> => {
    const response = await apiClient.get<DetailedHealth>('/health/detailed')
    return response.data
  },
}
