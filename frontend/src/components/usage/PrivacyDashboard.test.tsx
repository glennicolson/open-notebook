import { describe, it, expect, vi, beforeEach } from 'vitest'
import { fireEvent, render, screen, within } from '@testing-library/react'

import { PrivacyDashboard } from './PrivacyDashboard'
import {
  usePrivacyLedger,
  usePrivacyStatus,
  usePrivacySummary,
  useUpdatePrivacySettings,
} from '@/lib/hooks/use-privacy'

// useTranslation is mocked globally (t returns the key).

vi.mock('@/lib/hooks/use-privacy', () => ({
  usePrivacyStatus: vi.fn(),
  usePrivacySummary: vi.fn(),
  usePrivacyLedger: vi.fn(),
  useUpdatePrivacySettings: vi.fn(),
}))

const status = {
  local_only: false,
  local_only_locked: false,
  local_only_env_var: 'OPEN_NOTEBOOK_LOCAL_ONLY',
  recording_enabled: true,
  recording_locked: false,
  recording_env_var: 'OPEN_NOTEBOOK_USAGE_TRACKING',
  retention_days: 90,
  allowed_hosts: [],
  allowed_hosts_env_var: 'OPEN_NOTEBOOK_LOCAL_ONLY_ALLOWED_HOSTS',
}

const summary = {
  start: '2026-03-01T00:00:00+00:00',
  end: '2026-03-31T00:00:00+00:00',
  requests: 15,
  bytes_sent: 2_504_500,
  local_requests: 10,
  local_bytes_sent: 4_500,
  external_requests: 5,
  external_bytes_sent: 2_500_000,
  blocked_requests: 3,
  hosts: [
    { host: 'api.openai.com', is_local: false, providers: ['openai'], requests: 5, bytes_sent: 2_500_000, last_seen: '2026-03-02T10:00:00+00:00' },
    { host: '127.0.0.1', is_local: true, providers: ['ollama'], requests: 10, bytes_sent: 4_500, last_seen: '2026-03-02T11:00:00+00:00' },
  ],
}

const ledgerEvent = {
  id: 'usage_event:1',
  created: '2026-03-02T10:00:00+00:00',
  kind: 'fetch',
  feature: 'source_processing',
  provider: 'jina',
  model: '',
  input_tokens: 0,
  output_tokens: 0,
  tokens_estimated: false,
  latency_ms: 900,
  success: true,
  blocked: false,
  error_class: null,
  dest_host: 'r.jina.ai',
  dest_is_local: false,
  egress: true,
  chars_sent: 40,
  bytes_sent: 40,
  content_hash: '0123456789abcdef',
  notebook_id: null,
  source_id: 'source:42',
  note_id: null,
}

const asQuery = (value: unknown) => value as never
const mutate = vi.fn()

function mockData({
  statusData = status as unknown,
  summaryData = summary as unknown,
  ledgerData = { events: [ledgerEvent], total: 60, limit: 25, offset: 0 } as unknown,
  isError = false,
} = {}) {
  vi.mocked(usePrivacyStatus).mockReturnValue(asQuery({ data: statusData, isError }))
  vi.mocked(usePrivacySummary).mockReturnValue(asQuery({ data: summaryData, isError: false }))
  vi.mocked(usePrivacyLedger).mockReturnValue(asQuery({ data: ledgerData, isError: false }))
  vi.mocked(useUpdatePrivacySettings).mockReturnValue(asQuery({ mutate, isPending: false }))
}

const lastLedgerFilters = () => vi.mocked(usePrivacyLedger).mock.calls.at(-1)?.[0]

describe('PrivacyDashboard', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('turns local-only mode on from the toggle', () => {
    mockData()
    render(<PrivacyDashboard />)

    expect(screen.getByTestId('local-only-state').textContent).toBe('privacy.off')
    const toggle = screen.getByRole('checkbox', { name: 'privacy.localOnlyLabel' })
    expect(toggle.getAttribute('aria-checked')).toBe('false')
    fireEvent.click(toggle)
    expect(mutate).toHaveBeenCalledWith({ local_only_mode: true })
  })

  it('locks the toggle when the environment forces the mode on', () => {
    mockData({ statusData: { ...status, local_only: true, local_only_locked: true } })
    render(<PrivacyDashboard />)

    const toggle = screen.getByRole('checkbox', { name: 'privacy.localOnlyLabel' })
    expect(toggle.getAttribute('aria-checked')).toBe('true')
    expect(toggle).toBeDisabled()
    expect(screen.getByTestId('local-only-locked').textContent).toBe('privacy.localOnlyLocked')
    expect(screen.getByTestId('local-only-state').textContent).toBe('privacy.on')

    fireEvent.click(toggle)
    expect(mutate).not.toHaveBeenCalled()
  })

  it('says that the user-supplied URL is still fetched', () => {
    mockData()
    render(<PrivacyDashboard />)
    expect(screen.getByText('privacy.localOnlyUrlNote')).toBeDefined()
    expect(screen.getByText('privacy.limits')).toBeDefined()
  })

  it('turns recording off and saves a new retention', () => {
    mockData()
    render(<PrivacyDashboard />)

    fireEvent.click(screen.getByRole('checkbox', { name: 'privacy.recordingLabel' }))
    expect(mutate).toHaveBeenCalledWith({ recording_enabled: false })

    const save = screen.getByRole('button', { name: 'common.save' })
    expect(save).toBeDisabled()
    const retention = screen.getByLabelText('privacy.retentionLabel')
    fireEvent.change(retention, { target: { value: '0' } })
    expect(save).toBeDisabled()
    fireEvent.change(retention, { target: { value: '14' } })
    fireEvent.click(save)
    expect(mutate).toHaveBeenLastCalledWith({ retention_days: 14 })
  })

  it('locks recording when the environment turns it off', () => {
    mockData({ statusData: { ...status, recording_enabled: false, recording_locked: true } })
    render(<PrivacyDashboard />)
    expect(screen.getByRole('checkbox', { name: 'privacy.recordingLabel' })).toBeDisabled()
    expect(screen.getByText('privacy.recordingLocked')).toBeDefined()
  })

  it('summarises what left the machine, host by host', () => {
    mockData()
    render(<PrivacyDashboard />)

    const block = screen.getByTestId('privacy-summary')
    expect(within(block).getByText('privacy.summarySentence')).toBeDefined()
    expect(within(block).getByText('privacy.summaryBlocked')).toBeDefined()
    expect(screen.getByText('api.openai.com')).toBeDefined()
    expect(screen.getByText('2.5 MB')).toBeDefined()
    expect(screen.getByText('4.5 KB')).toBeDefined()
  })

  it('says so when nothing left the machine', () => {
    mockData({
      summaryData: { ...summary, external_requests: 0, external_bytes_sent: 0, blocked_requests: 0, hosts: [] },
    })
    render(<PrivacyDashboard />)
    const block = screen.getByTestId('privacy-summary')
    expect(within(block).getByText('privacy.summaryNone')).toBeDefined()
    expect(within(block).queryByText('privacy.summaryBlocked')).toBeNull()
  })

  it('changes the summary period', () => {
    mockData()
    render(<PrivacyDashboard />)
    expect(vi.mocked(usePrivacySummary)).toHaveBeenLastCalledWith(30)
    const period = screen.getByRole('group', { name: 'usage.range' })
    fireEvent.click(within(period).getAllByRole('button')[2])
    expect(vi.mocked(usePrivacySummary)).toHaveBeenLastCalledWith(90)
  })

  it('shows what a ledger entry records, and not the content', () => {
    mockData()
    render(<PrivacyDashboard />)

    expect(screen.getByText('r.jina.ai')).toBeDefined()
    expect(screen.getByText('usage.kindFetch')).toBeDefined()
    expect(screen.getByText('40 B')).toBeDefined()
    expect(screen.getByText('0123456789abcdef')).toBeDefined()
    expect(screen.getByText('source:42')).toBeDefined()
  })

  it('filters the ledger by destination, provider and date', () => {
    mockData()
    render(<PrivacyDashboard />)
    expect(lastLedgerFilters()).toEqual({
      destination: 'all',
      provider: undefined,
      start: undefined,
      end: undefined,
      limit: 25,
      offset: 0,
    })

    // Page forward, then filter: the filter goes back to the first page.
    fireEvent.click(screen.getByRole('button', { name: 'usage.next' }))
    expect(lastLedgerFilters()?.offset).toBe(25)

    const destination = screen.getByRole('group', { name: 'privacy.destination' })
    fireEvent.click(within(destination).getByRole('button', { name: 'privacy.external' }))
    expect(lastLedgerFilters()).toMatchObject({ destination: 'external', offset: 0 })

    // Providers offered are the ones seen in the summary.
    const provider = screen.getByLabelText('usage.provider') as HTMLSelectElement
    expect([...provider.options].map((o) => o.value)).toEqual(['', 'ollama', 'openai'])
    fireEvent.change(provider, { target: { value: 'openai' } })
    fireEvent.change(screen.getByLabelText('privacy.from'), { target: { value: '2026-03-01' } })
    fireEvent.change(screen.getByLabelText('privacy.to'), { target: { value: '2026-03-07' } })
    expect(lastLedgerFilters()).toEqual({
      destination: 'external',
      provider: 'openai',
      start: '2026-03-01',
      end: '2026-03-07',
      limit: 25,
      offset: 0,
    })
  })

  it('says so when no entry matches', () => {
    mockData({ ledgerData: { events: [], total: 0, limit: 25, offset: 0 } })
    render(<PrivacyDashboard />)
    expect(screen.getByText('privacy.ledgerEmpty')).toBeDefined()
  })

  it('marks refused requests as blocked', () => {
    mockData({
      ledgerData: {
        events: [{ ...ledgerEvent, blocked: true, success: false, egress: false, bytes_sent: 0 }],
        total: 1,
        limit: 25,
        offset: 0,
      },
    })
    render(<PrivacyDashboard />)
    expect(screen.getByText('usage.statusBlocked')).toBeDefined()
  })

  it('reports a load failure', () => {
    mockData({ statusData: undefined, isError: true })
    render(<PrivacyDashboard />)
    expect(screen.getByRole('alert').textContent).toBe('privacy.loadError')
  })
})
