import { ReactNode } from 'react'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { WORKER_WARNING_DISMISSED_KEY, WorkerHealthBanner } from './WorkerHealthBanner'
import { DetailedHealth, healthApi } from '@/lib/api/health'

vi.mock('@/lib/api/health', () => ({
  healthApi: { getDetailed: vi.fn() },
}))

// Keys plus interpolated values, so the queued count is visible in the output.
vi.mock('@/lib/hooks/use-translation', () => ({
  useTranslation: () => ({
    t: (key: string, options?: Record<string, unknown>) =>
      options ? `${key} ${JSON.stringify(options)}` : key,
  }),
}))

function health(overrides: Partial<DetailedHealth> = {}): DetailedHealth {
  return {
    status: 'ok',
    database: { status: 'online' },
    worker: {
      alive: true,
      last_seen: '2026-12-13T10:00:00Z',
      heartbeat_age_seconds: 3,
      stale_after_seconds: 60,
      hostname: 'host',
      pid: 42,
    },
    jobs: { queued: 0, running: 0, oldest_queued_age_seconds: null },
    worker_stalled: false,
    ...overrides,
  }
}

const stalled = health({
  status: 'degraded',
  worker: {
    alive: false,
    last_seen: null,
    heartbeat_age_seconds: null,
    stale_after_seconds: 60,
    hostname: null,
    pid: null,
  },
  jobs: { queued: 3, running: 0, oldest_queued_age_seconds: 240 },
  worker_stalled: true,
})

function renderBanner() {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
  )
  return { queryClient, ...render(<WorkerHealthBanner />, { wrapper }) }
}

describe('WorkerHealthBanner', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    window.sessionStorage.clear()
  })

  it('warns when jobs are queued and no worker is running', async () => {
    vi.mocked(healthApi.getDetailed).mockResolvedValue(stalled)
    renderBanner()

    expect(await screen.findByText('workerHealth.title')).toBeInTheDocument()
    expect(screen.getByRole('alert')).toHaveTextContent('workerHealth.description {"count":3}')
    expect(screen.getByText('workerHealth.howToFix')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: /workerHealth\.viewDocs/ })).toHaveAttribute(
      'href',
      expect.stringContaining('processing-issues.md')
    )
  })

  it('stays hidden while the worker is healthy', async () => {
    vi.mocked(healthApi.getDetailed).mockResolvedValue(health())
    renderBanner()

    await waitFor(() => expect(healthApi.getDetailed).toHaveBeenCalled())
    expect(screen.queryByText('workerHealth.title')).not.toBeInTheDocument()
  })

  it('stays hidden when no worker runs but nothing is waiting', async () => {
    vi.mocked(healthApi.getDetailed).mockResolvedValue(
      health({ status: 'degraded', worker: stalled.worker, worker_stalled: false })
    )
    renderBanner()

    await waitFor(() => expect(healthApi.getDetailed).toHaveBeenCalled())
    expect(screen.queryByText('workerHealth.title')).not.toBeInTheDocument()
  })

  it('stays hidden when the health check itself fails', async () => {
    vi.mocked(healthApi.getDetailed).mockRejectedValue(new Error('network'))
    renderBanner()

    await waitFor(() => expect(healthApi.getDetailed).toHaveBeenCalled())
    expect(screen.queryByText('workerHealth.title')).not.toBeInTheDocument()
  })

  it('can be dismissed, and stays dismissed on other pages of the same session', async () => {
    vi.mocked(healthApi.getDetailed).mockResolvedValue(stalled)
    const first = renderBanner()

    await screen.findByText('workerHealth.title')
    fireEvent.click(screen.getByRole('button', { name: 'workerHealth.dismiss' }))

    expect(screen.queryByText('workerHealth.title')).not.toBeInTheDocument()
    expect(window.sessionStorage.getItem(WORKER_WARNING_DISMISSED_KEY)).toBe('1')

    first.unmount()
    renderBanner()
    await waitFor(() => expect(healthApi.getDetailed).toHaveBeenCalledTimes(2))
    expect(screen.queryByText('workerHealth.title')).not.toBeInTheDocument()
  })

  it('comes back after the worker recovered and stalled again', async () => {
    vi.mocked(healthApi.getDetailed).mockResolvedValue(stalled)
    const { queryClient } = renderBanner()
    await screen.findByText('workerHealth.title')
    fireEvent.click(screen.getByRole('button', { name: 'workerHealth.dismiss' }))
    expect(screen.queryByText('workerHealth.title')).not.toBeInTheDocument()

    // The worker comes back: the dismissal ends.
    vi.mocked(healthApi.getDetailed).mockResolvedValue(health())
    await queryClient.invalidateQueries({ queryKey: ['health', 'detailed'] })
    await waitFor(() =>
      expect(window.sessionStorage.getItem(WORKER_WARNING_DISMISSED_KEY)).toBeNull()
    )

    vi.mocked(healthApi.getDetailed).mockResolvedValue(stalled)
    await queryClient.invalidateQueries({ queryKey: ['health', 'detailed'] })

    expect(await screen.findByText('workerHealth.title')).toBeInTheDocument()
  })
})
