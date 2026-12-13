import { beforeEach, describe, expect, it, vi } from 'vitest'

import apiClient from './client'
import { briefingApi, discoveryApi, podcastFeedsApi, watchersApi } from './living'

vi.mock('./client', () => ({
  default: {
    get: vi.fn(async () => ({ data: 'got' })),
    post: vi.fn(async () => ({ data: 'posted' })),
    put: vi.fn(async () => ({ data: 'put' })),
    delete: vi.fn(async () => ({ data: null })),
  },
}))

describe('living API module', () => {
  beforeEach(() => vi.clearAllMocks())

  it('creates the all-episodes feed with a null notebook', async () => {
    await podcastFeedsApi.create()
    expect(apiClient.post).toHaveBeenCalledWith('/podcasts/feeds', { notebook_id: null })
  })

  it('encodes record ids in feed, watcher and run paths', async () => {
    await podcastFeedsApi.rotate('podcast_feed:a/b')
    expect(apiClient.post).toHaveBeenCalledWith('/podcasts/feeds/podcast_feed%3Aa%2Fb/rotate')

    await watchersApi.pause('watcher:1')
    expect(apiClient.post).toHaveBeenCalledWith('/watchers/watcher%3A1/pause')

    await watchersApi.remove('watcher:1')
    expect(apiClient.delete).toHaveBeenCalledWith('/watchers/watcher%3A1')

    await discoveryApi.getRun('discovery_run:9')
    expect(apiClient.get).toHaveBeenCalledWith('/discovery/runs/discovery_run%3A9')
  })

  it('scopes watchers and briefings to the notebook', async () => {
    await watchersApi.list('notebook:n1')
    expect(apiClient.get).toHaveBeenCalledWith('/notebooks/notebook%3An1/watchers')

    await briefingApi.update('notebook:n1', { enabled: true })
    expect(apiClient.put).toHaveBeenCalledWith('/notebooks/notebook%3An1/briefing', { enabled: true })

    await briefingApi.run('notebook:n1')
    expect(apiClient.post).toHaveBeenCalledWith('/notebooks/notebook%3An1/briefing/run')
  })

  it('sends only the chosen URLs and the report flag when adding candidates', async () => {
    await discoveryApi.addCandidates('discovery_run:9', ['https://a.example/1'], true)
    expect(apiClient.post).toHaveBeenCalledWith('/discovery/runs/discovery_run%3A9/add', {
      urls: ['https://a.example/1'],
      write_report: true,
    })
  })
})
