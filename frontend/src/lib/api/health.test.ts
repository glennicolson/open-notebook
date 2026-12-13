import { beforeEach, describe, expect, it, vi } from 'vitest'
import apiClient from './client'
import { healthApi } from './health'

vi.mock('./client', () => ({ default: { get: vi.fn() } }))

describe('healthApi', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('reads GET /health/detailed through the shared API client', async () => {
    const body = { status: 'ok', worker_stalled: false }
    vi.mocked(apiClient.get).mockResolvedValue({ data: body })

    await expect(healthApi.getDetailed()).resolves.toBe(body)
    expect(apiClient.get).toHaveBeenCalledWith('/health/detailed')
  })
})
