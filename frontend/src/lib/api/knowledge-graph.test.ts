import { beforeEach, describe, expect, it, vi } from 'vitest'

import apiClient from './client'
import { isBuildActive, knowledgeGraphApi } from './knowledge-graph'

vi.mock('./client', () => ({
  default: {
    get: vi.fn(async () => ({ data: 'got' })),
    post: vi.fn(async () => ({ data: 'posted' })),
    delete: vi.fn(async () => ({ data: { deleted: true } })),
  },
}))

describe('knowledge graph API module', () => {
  beforeEach(() => vi.clearAllMocks())

  it('encodes the notebook id in every path', async () => {
    await knowledgeGraphApi.status('notebook:a/b')
    expect(apiClient.get).toHaveBeenCalledWith('/notebooks/notebook%3Aa%2Fb/knowledge-graph/status')

    await knowledgeGraphApi.view('notebook:n1', 50)
    expect(apiClient.get).toHaveBeenCalledWith('/notebooks/notebook%3An1/knowledge-graph', {
      params: { limit: 50 },
    })

    expect(await knowledgeGraphApi.remove('notebook:n1')).toEqual({ deleted: true })
    expect(apiClient.delete).toHaveBeenCalledWith('/notebooks/notebook%3An1/knowledge-graph')
  })

  it('sends the rebuild flag when building', async () => {
    await knowledgeGraphApi.build('notebook:n1')
    expect(apiClient.post).toHaveBeenCalledWith('/notebooks/notebook%3An1/knowledge-graph/build', {
      rebuild: false,
    })
    await knowledgeGraphApi.build('notebook:n1', true)
    expect(apiClient.post).toHaveBeenLastCalledWith(
      '/notebooks/notebook%3An1/knowledge-graph/build',
      { rebuild: true }
    )
  })

  it('treats queued and running builds as active', () => {
    expect(isBuildActive('queued')).toBe(true)
    expect(isBuildActive('running')).toBe(true)
    expect(isBuildActive('completed')).toBe(false)
    expect(isBuildActive(undefined)).toBe(false)
  })
})
