import { ReactNode } from 'react'
import { act, renderHook } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { briefingApi, watchersApi } from '@/lib/api/living'
import { QUERY_KEYS } from '@/lib/api/query-client'
import { RUN_FOLLOW_UP_DELAYS_MS, useBriefingMutations, useWatcherMutations } from './use-living'

vi.mock('@/lib/api/living', () => ({
  briefingApi: { run: vi.fn() },
  watchersApi: { run: vi.fn() },
  discoveryApi: {},
  podcastFeedsApi: {},
}))

vi.mock('@/lib/hooks/use-translation', () => ({
  useTranslation: () => ({ t: (key: string) => key }),
}))

vi.mock('sonner', () => ({
  toast: { error: vi.fn(), success: vi.fn() },
}))

/**
 * "Run now" queues a job and returns. The briefing's note, and a feed's new
 * sources, are written by the worker afterwards, so one refresh at the moment
 * of the click finds nothing: the note said to "appear in the notes" only
 * showed up after a reload.
 */
describe('run now keeps looking until the job has had time to finish', () => {
  let queryClient: QueryClient
  let invalidated: string[]

  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
  )

  const settle = async (ms: number) => {
    await act(async () => {
      await vi.advanceTimersByTimeAsync(ms)
    })
  }

  beforeEach(() => {
    vi.useFakeTimers()
    queryClient = new QueryClient({ defaultOptions: { mutations: { retry: false } } })
    invalidated = []
    vi.spyOn(queryClient, 'invalidateQueries').mockImplementation(async (filters) => {
      invalidated.push(JSON.stringify(filters?.queryKey))
    })
    vi.mocked(briefingApi.run).mockResolvedValue({ command_id: 'command:1' })
    vi.mocked(watchersApi.run).mockResolvedValue({ command_id: 'command:2' })
  })

  afterEach(() => {
    vi.useRealTimers()
    vi.restoreAllMocks()
  })

  it('refreshes the notes again after a briefing run was queued', async () => {
    const notes = JSON.stringify(QUERY_KEYS.notes('notebook:1'))
    const { result } = renderHook(() => useBriefingMutations('notebook:1'), { wrapper })

    act(() => result.current.run.mutate())
    await settle(0)
    expect(invalidated.filter((key) => key === notes)).toHaveLength(1)

    // The worker writes the note a few seconds later.
    await settle(RUN_FOLLOW_UP_DELAYS_MS[0])
    expect(invalidated.filter((key) => key === notes)).toHaveLength(2)
    await settle(RUN_FOLLOW_UP_DELAYS_MS[RUN_FOLLOW_UP_DELAYS_MS.length - 1])
    expect(invalidated.filter((key) => key === notes)).toHaveLength(
      1 + RUN_FOLLOW_UP_DELAYS_MS.length
    )
    expect(invalidated).toContain(JSON.stringify(QUERY_KEYS.briefing('notebook:1')))
  })

  it('refreshes the sources again after a feed check was queued', async () => {
    const sources = JSON.stringify(['sources'])
    const { result } = renderHook(() => useWatcherMutations('notebook:1'), { wrapper })

    act(() => result.current.run.mutate('watcher:1'))
    await settle(0)
    expect(invalidated.filter((key) => key === sources)).toHaveLength(1)

    await settle(RUN_FOLLOW_UP_DELAYS_MS[RUN_FOLLOW_UP_DELAYS_MS.length - 1])
    expect(invalidated.filter((key) => key === sources)).toHaveLength(
      1 + RUN_FOLLOW_UP_DELAYS_MS.length
    )
    expect(invalidated).toContain(JSON.stringify(QUERY_KEYS.watchers('notebook:1')))
  })
})
