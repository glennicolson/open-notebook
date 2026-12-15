import { beforeEach, describe, expect, it, vi } from 'vitest'

import apiClient from './client'
import { parseUserIds, telegramApi } from './telegram'
import { parseOrigins, widgetsApi } from './widgets'

vi.mock('./client', () => ({
  default: {
    get: vi.fn(async () => ({ data: 'got' })),
    post: vi.fn(async () => ({ data: 'posted' })),
    put: vi.fn(async () => ({ data: 'put' })),
    patch: vi.fn(async () => ({ data: 'patched' })),
    delete: vi.fn(async () => ({ data: 'deleted' })),
  },
}))

describe('widgets API module', () => {
  beforeEach(() => vi.clearAllMocks())

  it('encodes widget ids in the paths', async () => {
    await widgetsApi.rotate('widget:a/b')
    expect(apiClient.post).toHaveBeenCalledWith('/widgets/widget%3Aa%2Fb/rotate')

    await widgetsApi.update('widget:1', { name: 'Docs' })
    expect(apiClient.patch).toHaveBeenCalledWith('/widgets/widget%3A1', { name: 'Docs' })

    await widgetsApi.revoke('widget:1')
    expect(apiClient.delete).toHaveBeenCalledWith('/widgets/widget%3A1')
  })

  it('creates a widget with the given body', async () => {
    const body = {
      name: 'Docs',
      notebook_id: 'notebook:n1',
      allowed_origins: ['https://www.example.com'],
    }
    await expect(widgetsApi.create(body)).resolves.toBe('posted')
    expect(apiClient.post).toHaveBeenCalledWith('/widgets', body)
  })

  it('reads origins one per line, without blanks or duplicates', () => {
    expect(
      parseOrigins(' https://www.example.com/\n\nhttps://docs.example.com\nhttps://www.example.com ')
    ).toEqual(['https://www.example.com', 'https://docs.example.com'])
    expect(parseOrigins('  \n ')).toEqual([])
  })
})

describe('telegram API module', () => {
  beforeEach(() => vi.clearAllMocks())

  it('sends the token only to the token endpoint', async () => {
    await telegramApi.setToken('123456789:secret-token')
    expect(apiClient.put).toHaveBeenCalledWith('/telegram/token', { token: '123456789:secret-token' })

    await telegramApi.clearToken()
    expect(apiClient.delete).toHaveBeenCalledWith('/telegram/token')

    await telegramApi.test()
    expect(apiClient.post).toHaveBeenCalledWith('/telegram/test')
  })

  it('clears the default notebook with an empty id', async () => {
    await telegramApi.linkUser(11, 'user:ann')
    expect(apiClient.put).toHaveBeenCalledWith('/telegram/links/11', { user_id: 'user:ann' })

    await telegramApi.unlinkUser(11)
    expect(apiClient.delete).toHaveBeenCalledWith('/telegram/links/11')

    await telegramApi.updateSettings({ default_notebook_id: '' })
    expect(apiClient.put).toHaveBeenCalledWith('/telegram/settings', { default_notebook_id: '' })
  })

  it('reads user ids separated by commas, spaces or lines and drops the rest', () => {
    expect(parseUserIds('123, 456\n789 abc 123 -5 0')).toEqual([123, 456, 789])
    expect(parseUserIds('')).toEqual([])
  })
})
