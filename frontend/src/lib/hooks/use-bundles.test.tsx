import { ReactNode } from 'react'
import { act, renderHook, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { bundlesApi } from '@/lib/api/bundles'
import { useImportBundle } from './use-bundles'
import { useTestTelegram } from './use-telegram'
import { telegramApi } from '@/lib/api/telegram'

const toast = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn() }))

vi.mock('sonner', () => ({ toast }))

vi.mock('@/lib/api/bundles', () => ({
  bundlesApi: { import: vi.fn() },
}))

vi.mock('@/lib/api/telegram', () => ({
  telegramApi: { test: vi.fn() },
}))

describe('client feature hooks', () => {
  let queryClient: QueryClient
  let invalidated: string[]

  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
  )

  beforeEach(() => {
    vi.clearAllMocks()
    queryClient = new QueryClient({ defaultOptions: { mutations: { retry: false } } })
    invalidated = []
    vi.spyOn(queryClient, 'invalidateQueries').mockImplementation(async (filters) => {
      invalidated.push(JSON.stringify(filters?.queryKey))
    })
  })

  it('refreshes every page an import can change', async () => {
    vi.mocked(bundlesApi.import).mockResolvedValue([
      { kind: 'transformations', name: 'a', status: 'created', id: 'x', new_name: null, error: null },
      { kind: 'transformations', name: 'b', status: 'skipped', id: null, new_name: null, error: null },
    ])
    const { result } = renderHook(() => useImportBundle(), { wrapper })

    await act(async () => {
      result.current.mutate({ bundle: {}, onConflict: 'skip' })
    })
    await waitFor(() => expect(result.current.isSuccess).toBe(true))

    expect(bundlesApi.import).toHaveBeenCalledWith({}, 'skip', undefined)
    expect(invalidated).toEqual(
      expect.arrayContaining([
        '["bundles","catalog"]',
        '["transformations"]',
        '["artifact-types"]',
        '["podcasts","speaker-profiles"]',
        '["podcasts","episode-profiles"]',
      ])
    )
    expect(toast.success).toHaveBeenCalledWith('common.success', {
      description: 'clients.library.importDone',
    })
  })

  it('shows the server message when the token test fails', async () => {
    vi.mocked(telegramApi.test).mockRejectedValue({
      response: { data: { detail: 'Unauthorized: bot token rejected' } },
    })
    const { result } = renderHook(() => useTestTelegram(), { wrapper })

    await act(async () => {
      result.current.mutate()
    })
    await waitFor(() => expect(result.current.isError).toBe(true))

    expect(toast.error).toHaveBeenCalledWith('common.error', {
      description: 'Unauthorized: bot token rejected',
    })
  })
})
