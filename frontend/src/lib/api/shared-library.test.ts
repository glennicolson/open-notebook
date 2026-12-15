import { beforeEach, describe, expect, it, vi } from 'vitest'

import apiClient from './client'
import { sharedLibraryApi, usageAnalyticsApi } from './shared-library'

vi.mock('./client', () => ({
  default: {
    get: vi.fn(async () => ({ data: {} })),
    post: vi.fn(async () => ({ data: {} })),
    put: vi.fn(async () => ({ data: {} })),
  },
}))

const client = apiClient as unknown as Record<'get' | 'post' | 'put', ReturnType<typeof vi.fn>>

beforeEach(() => vi.clearAllMocks())

describe('sharedLibraryApi', () => {
  it('reads, publishes and copies an item, encoding its id', async () => {
    await sharedLibraryApi.sharing('agents', 'agent:a b')
    expect(client.get).toHaveBeenCalledWith('/shared-items/agents/agent%3Aa%20b')
    await sharedLibraryApi.setVisibility('transformations', 'transformation:x', 'instance')
    expect(client.put).toHaveBeenCalledWith('/shared-items/transformations/transformation%3Ax/visibility', {
      visibility: 'instance',
    })
    await sharedLibraryApi.copy('episode-profiles', 'episode_profile:p')
    expect(client.post).toHaveBeenCalledWith('/shared-items/episode-profiles/episode_profile%3Ap/copy')
  })
})

describe('usageAnalyticsApi', () => {
  it('asks for a notebook and for the instance over a number of days', async () => {
    await usageAnalyticsApi.notebook('notebook:n', 7)
    expect(client.get).toHaveBeenCalledWith('/notebooks/notebook%3An/usage-analytics', { params: { days: 7 } })
    await usageAnalyticsApi.instance(90)
    expect(client.get).toHaveBeenCalledWith('/admin/activity', { params: { days: 90 } })
  })
})
