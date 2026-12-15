import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen } from '@testing-library/react'

import { SourceSyncPanel } from './SourceSyncPanel'

// useTranslation is mocked globally in setup.ts (t returns the key string)

const state = vi.hoisted(() => ({ sync: undefined as unknown, check: vi.fn() }))

vi.mock('@/lib/hooks/use-sources-batch', () => ({
  useSourceSyncStatus: () => ({ data: state.sync }),
  useCheckSourceUpdates: () => ({ mutate: state.check, isPending: false }),
}))

describe('SourceSyncPanel', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    state.sync = undefined
  })

  it('shows origin, status and changes, with a check button', () => {
    state.sync = {
      source_id: 'source:s1',
      origin_kind: 'url',
      can_check: true,
      last_checked_at: '2026-12-10T08:00:00Z',
      check_status: 'updated',
      content_changed_at: '2026-12-10T08:00:00Z',
      changes: [{ created: '2026-12-10T08:00:00Z', changed_ranges: 3, old_length: 1200, new_length: 1350 }],
    }
    render(<SourceSyncPanel sourceId="source:s1" />)
    expect(screen.getByText('sourcesBatch.originUrl')).toBeInTheDocument()
    expect(screen.getByText('sourcesBatch.statusUpdated')).toBeInTheDocument()
    expect(screen.getByText(/sourcesBatch.changeSummary/)).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'sourcesBatch.checkForUpdates' }))
    expect(state.check).toHaveBeenCalled()
  })

  it('hides the check button when the source cannot be checked', () => {
    state.sync = {
      source_id: 'source:s1',
      origin_kind: 'connector',
      can_check: false,
      last_checked_at: null,
      check_status: null,
      content_changed_at: null,
      changes: [],
    }
    render(<SourceSyncPanel sourceId="source:s1" />)
    expect(screen.getByText('sourcesBatch.neverChecked')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'sourcesBatch.checkForUpdates' })).not.toBeInTheDocument()
  })

  it('renders nothing for an upload', () => {
    state.sync = { source_id: 'source:s1', origin_kind: null, can_check: false, changes: [] }
    const { container } = render(<SourceSyncPanel sourceId="source:s1" />)
    expect(container).toBeEmptyDOMElement()
  })
})
