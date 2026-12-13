import { describe, it, expect, vi, beforeEach } from 'vitest'
import { fireEvent, render, screen, within } from '@testing-library/react'

import { UsageDashboard } from './UsageDashboard'
import { useUsageEvents, useUsageSummary } from '@/lib/hooks/use-usage'
import { usePrivacyStatus } from '@/lib/hooks/use-privacy'
import { useUsagePricingStore } from '@/lib/stores/usage-pricing-store'

// useTranslation is mocked globally (t returns the key).

vi.mock('@/lib/hooks/use-usage', () => ({
  useUsageSummary: vi.fn(),
  useUsageEvents: vi.fn(),
}))

vi.mock('@/lib/hooks/use-privacy', () => ({
  usePrivacyStatus: vi.fn(),
}))

const totals = {
  calls: 12,
  input_tokens: 3_000_000,
  output_tokens: 1_000_000,
  errors: 2,
  estimated_calls: 4,
  avg_latency_ms: 1500,
}

const summary = {
  start: '2026-03-01T00:00:00+00:00',
  end: '2026-03-31T00:00:00+00:00',
  totals,
  by_day: [],
  by_model: [
    { ...totals, calls: 8, input_tokens: 2_000_000, output_tokens: 1_000_000, estimated_calls: 0, provider: 'openai', model: 'gpt-x', kind: 'llm' },
    { ...totals, calls: 4, input_tokens: 1_000_000, output_tokens: 0, provider: 'ollama', model: 'nomic-embed-text', kind: 'embedding' },
  ],
  by_feature: [
    { ...totals, calls: 8, feature: 'chat' },
    { ...totals, calls: 4, feature: 'embedding' },
  ],
}

const event = {
  id: 'usage_event:1',
  created: '2026-03-02T10:00:00+00:00',
  kind: 'llm',
  feature: 'chat',
  provider: 'openai',
  model: 'gpt-x',
  input_tokens: 100,
  output_tokens: 20,
  tokens_estimated: false,
  latency_ms: 420,
  success: false,
  blocked: false,
  error_class: 'TimeoutError',
  dest_host: 'api.openai.com',
  dest_is_local: false,
  egress: true,
  chars_sent: 10,
  bytes_sent: 10,
  content_hash: null,
  notebook_id: null,
  source_id: null,
  note_id: null,
}

const asQuery = (value: unknown) => value as never

function mockData({
  summaryData = summary as unknown,
  eventsData = { events: [event], total: 45, limit: 20, offset: 0 } as unknown,
  recording = true,
  isError = false,
} = {}) {
  vi.mocked(useUsageSummary).mockReturnValue(
    asQuery({ data: summaryData, isLoading: false, isError }),
  )
  vi.mocked(useUsageEvents).mockReturnValue(asQuery({ data: eventsData }))
  vi.mocked(usePrivacyStatus).mockReturnValue(
    asQuery({ data: { recording_enabled: recording } }),
  )
}

describe('UsageDashboard', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    localStorage.clear()
    useUsagePricingStore.setState({ prices: {}, hasHydrated: true })
  })

  it('shows totals, the per-model table and the per-feature table', () => {
    mockData()
    render(<UsageDashboard />)

    expect(screen.getByText('12')).toBeDefined()
    expect(screen.getByText('3,000,000')).toBeDefined()
    // The average latency: the total, and once per model row.
    expect(screen.getAllByText('1.5 s')).toHaveLength(3)
    expect(screen.getByText('nomic-embed-text')).toBeDefined()
    expect(screen.getByText('usage.kindEmbedding')).toBeDefined()
    expect(screen.getByText('usage.byFeature')).toBeDefined()
    // Estimated token counts are explained when there are any.
    expect(screen.getByText('usage.estimatedNote')).toBeDefined()
  })

  it('shows no cost until a price is entered, and none is built in', () => {
    mockData()
    render(<UsageDashboard />)

    for (const cell of screen.getAllByTestId('model-cost')) {
      expect(cell.textContent).toBe('—')
    }
    for (const input of screen.getAllByRole('textbox')) {
      expect((input as HTMLInputElement).value).toBe('')
    }
  })

  it('estimates the cost from the price the user types', () => {
    mockData()
    render(<UsageDashboard />)

    const input = screen.getByLabelText('usage.priceInput: openai / gpt-x')
    fireEvent.change(input, { target: { value: '2' } })
    fireEvent.blur(input)
    const output = screen.getByLabelText('usage.priceOutput: openai / gpt-x')
    fireEvent.change(output, { target: { value: '8' } })
    fireEvent.blur(output)

    // 2M input x 2 + 1M output x 8 = 12 for the model, and for the total.
    const [openaiCost, ollamaCost] = screen.getAllByTestId('model-cost')
    expect(openaiCost.textContent).toBe('12.00')
    expect(ollamaCost.textContent).toBe('—')
    expect(screen.getAllByText('12.00')).toHaveLength(2)
    expect(useUsagePricingStore.getState().prices).toEqual({
      'openai/gpt-x': { input: 2, output: 8 },
    })
  })

  it('ignores stored prices until the store has hydrated', () => {
    mockData()
    useUsagePricingStore.setState({
      prices: { 'openai/gpt-x': { input: 2, output: 8 } },
      hasHydrated: false,
    })
    render(<UsageDashboard />)
    expect(screen.getAllByTestId('model-cost')[0].textContent).toBe('—')
  })

  it('requests the selected period and goes back to the first page', () => {
    mockData()
    render(<UsageDashboard />)
    expect(vi.mocked(useUsageSummary)).toHaveBeenLastCalledWith(30)

    fireEvent.click(screen.getByRole('button', { name: 'usage.next' }))
    expect(vi.mocked(useUsageEvents)).toHaveBeenLastCalledWith(30, 20, 20)

    const period = screen.getByRole('group', { name: 'usage.range' })
    fireEvent.click(within(period).getAllByRole('button')[0])
    expect(vi.mocked(useUsageSummary)).toHaveBeenLastCalledWith(7)
    expect(vi.mocked(useUsageEvents)).toHaveBeenLastCalledWith(7, 20, 0)
  })

  it('lists recent calls with their outcome', () => {
    mockData()
    render(<UsageDashboard />)
    const badge = screen.getByText('usage.statusError')
    expect(badge.getAttribute('title')).toBe('TimeoutError')
    expect(screen.getByText('420 ms')).toBeDefined()
  })

  it('says so when nothing was recorded', () => {
    mockData({
      summaryData: {
        ...summary,
        totals: { ...totals, calls: 0, input_tokens: 0, output_tokens: 0, errors: 0, estimated_calls: 0 },
        by_model: [],
        by_feature: [],
      },
      eventsData: { events: [], total: 0, limit: 20, offset: 0 },
    })
    render(<UsageDashboard />)
    expect(screen.getByText('usage.empty')).toBeDefined()
    expect(screen.queryByText('usage.recentCalls')).toBeNull()
  })

  it('warns when recording is turned off', () => {
    mockData({ recording: false })
    render(<UsageDashboard />)
    expect(screen.getByRole('status').textContent).toBe('usage.recordingOff')
  })

  it('reports a load failure', () => {
    mockData({ summaryData: undefined, eventsData: undefined, isError: true })
    render(<UsageDashboard />)
    expect(screen.getByRole('alert').textContent).toBe('usage.loadError')
  })
})
