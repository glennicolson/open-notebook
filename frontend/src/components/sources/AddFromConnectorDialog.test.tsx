import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen } from '@testing-library/react'

import { AddFromConnectorDialog } from './AddFromConnectorDialog'

// useTranslation is mocked globally in setup.ts (t returns the key string)

const state = vi.hoisted(() => ({
  create: vi.fn(),
  run: vi.fn(),
  remove: vi.fn(),
  browse: vi.fn(),
}))

vi.mock('@/lib/hooks/use-sources-batch', () => ({
  useConnectors: () => ({
    data: [
      {
        id: 'connector:notion',
        type: 'notion',
        name: 'Wiki',
        config: {},
        secrets_set: {},
        status: 'ok',
        account: null,
        last_sync_at: null,
        last_error: null,
        created: null,
      },
    ],
  }),
  useConnectorTypes: () => ({
    data: [
      {
        type: 'notion',
        label: 'Notion',
        auth: 'token',
        docs_anchor: 'notion',
        config_fields: [],
        secret_fields: [],
        selection_fields: [
          { name: 'page_ids', label: 'Pages', kind: 'list', required: false, help: null, options: [], default: [] },
          { name: 'include_children', label: 'Include child pages', kind: 'bool', required: false, help: null, options: [], default: true },
        ],
      },
    ],
  }),
  useConnectorSyncs: () => ({
    data: [
      {
        id: 'connector_sync:s1',
        notebook_id: 'notebook:n1',
        connector_id: 'connector:notion',
        connector_type: 'notion',
        name: 'Wiki pages',
        selection: {},
        auto_sync: true,
        interval_minutes: 360,
        max_items: 50,
        last_sync_at: null,
        last_status: 'never',
        last_error: null,
        last_added: 0,
        last_updated: 0,
        total_added: 0,
        next_run_at: null,
        command_id: null,
      },
    ],
  }),
  useBrowseConnector: (connectorId: string, parent: string, q: string) => state.browse(connectorId, parent, q),
  useCreateConnectorSync: () => ({ mutate: state.create, isPending: false }),
  useRunConnectorSync: () => ({ mutate: state.run, isPending: false }),
  useDeleteConnectorSync: () => ({ mutate: state.remove, isPending: false }),
}))

const entries = {
  '': [
    { id: 'page-team', title: 'Team', kind: 'page', has_children: true, selectable_as: 'page_ids', detail: null },
    { id: 'db-tasks', title: 'Tasks', kind: 'database', has_children: false, selectable_as: 'database_ids', detail: '12 rows' },
  ],
  'page-team': [
    { id: 'page-onboarding', title: 'Onboarding', kind: 'page', has_children: false, selectable_as: 'page_ids', detail: null },
  ],
} as Record<string, unknown[]>

describe('AddFromConnectorDialog', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    state.browse.mockImplementation((connectorId: string, parent: string) => ({
      isLoading: false,
      isError: false,
      data: connectorId ? entries[parent] ?? [] : [],
    }))
  })

  it('browses, drills down and submits the ticked entries as the selection', () => {
    render(<AddFromConnectorDialog open onOpenChange={vi.fn()} notebookId="notebook:n1" />)
    // Pick the connector through the Select's native fallback.
    fireEvent.click(screen.getByRole('combobox', { name: 'sourcesBatch.chooseConnector' }))
    fireEvent.click(screen.getByRole('option', { name: 'Wiki' }))

    fireEvent.click(screen.getByRole('checkbox', { name: 'Tasks' }))
    fireEvent.click(screen.getByRole('button', { name: 'Team' }))
    expect(state.browse).toHaveBeenLastCalledWith('connector:notion', 'page-team', '')
    fireEvent.click(screen.getByRole('checkbox', { name: 'Onboarding' }))

    fireEvent.click(screen.getByRole('button', { name: 'sourcesBatch.addSync' }))
    expect(state.create).toHaveBeenCalledWith(
      {
        connector_id: 'connector:notion',
        name: '',
        selection: { page_ids: ['page-onboarding'], include_children: true, database_ids: ['db-tasks'] },
        auto_sync: true,
        interval_minutes: 360,
        run_now: true,
      },
      expect.anything()
    )
  })

  it('rejects an interval outside the allowed range', () => {
    render(<AddFromConnectorDialog open onOpenChange={vi.fn()} notebookId="notebook:n1" />)
    fireEvent.click(screen.getByRole('combobox', { name: 'sourcesBatch.chooseConnector' }))
    fireEvent.click(screen.getByRole('option', { name: 'Wiki' }))
    fireEvent.change(screen.getByLabelText('sourcesBatch.syncInterval'), { target: { value: '2' } })
    expect(screen.getByText('sourcesBatch.syncIntervalRange')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'sourcesBatch.addSync' })).toBeDisabled()
  })
})
