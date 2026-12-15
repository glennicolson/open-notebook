import { beforeEach, describe, expect, it, vi } from 'vitest'

import apiClient from './client'
import { bundleFilename, bundleItemKey, bundlesApi, parseBundle } from './bundles'

vi.mock('./client', () => ({
  default: {
    get: vi.fn(async () => ({ data: {} })),
    post: vi.fn(async () => ({ data: [] })),
  },
}))

describe('bundles API module', () => {
  beforeEach(() => vi.clearAllMocks())

  it('wraps the bundle for preview and import', async () => {
    const bundle = { format: 'open-notebook-bundle', version: 1, items: {} }
    await bundlesApi.preview(bundle)
    expect(apiClient.post).toHaveBeenCalledWith('/bundles/preview', { bundle })

    await bundlesApi.import(bundle, 'rename', ['transformations:summary'])
    expect(apiClient.post).toHaveBeenCalledWith('/bundles/import', {
      bundle,
      on_conflict: 'rename',
      selected: ['transformations:summary'],
    })
  })

  it('imports everything when no items are picked', async () => {
    await bundlesApi.import({}, 'skip')
    expect(apiClient.post).toHaveBeenCalledWith('/bundles/import', {
      bundle: {},
      on_conflict: 'skip',
      selected: null,
    })
  })

  it('names items and files the way the server expects', () => {
    expect(bundleItemKey({ kind: 'artifact_types', name: 'faq' })).toBe('artifact_types:faq')
    expect(bundleFilename('My Research: Prompts!')).toBe('my-research-prompts.json')
    expect(bundleFilename('  ')).toBe('prompt-library.json')
  })

  it('accepts only a JSON object as a bundle', () => {
    expect(parseBundle('{"format": "x"}')).toEqual({ format: 'x' })
    expect(parseBundle('[1, 2]')).toBeNull()
    expect(parseBundle('not json')).toBeNull()
    expect(parseBundle('null')).toBeNull()
  })
})
