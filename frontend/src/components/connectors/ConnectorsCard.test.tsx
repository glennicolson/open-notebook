import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, within } from '@testing-library/react'

import { ConnectorsCard } from './ConnectorsCard'

// useTranslation is mocked globally in setup.ts (t returns the key string)

const state = vi.hoisted(() => ({
  startOAuth: vi.fn(),
  test: vi.fn(),
  remove: vi.fn(),
}))

vi.mock('@/lib/hooks/use-sources-batch', () => ({
  useConnectorTypes: () => ({
    data: [
      {
        type: 'google_drive',
        label: 'Google Drive',
        auth: 'oauth',
        docs_anchor: 'google-drive',
        config_fields: [],
        secret_fields: [],
        selection_fields: [],
      },
      {
        type: 'github',
        label: 'GitHub',
        auth: 'token',
        docs_anchor: 'github-and-gitlab',
        config_fields: [],
        secret_fields: [],
        selection_fields: [],
      },
    ],
  }),
  useConnectors: () => ({
    isLoading: false,
    data: [
      {
        id: 'connector:drive',
        type: 'google_drive',
        name: 'Team drive',
        config: {},
        secrets_set: { client_id: true, client_secret: true },
        status: 'needs_auth',
        account: null,
        last_sync_at: null,
        last_error: null,
        created: null,
      },
      {
        id: 'connector:gh',
        type: 'github',
        name: 'Docs repo',
        config: {},
        secrets_set: { token: true },
        status: 'error',
        account: 'docs-bot',
        last_sync_at: null,
        last_error: 'Bad credentials',
        created: null,
      },
    ],
  }),
  useTestConnector: () => ({ mutate: state.test, isPending: false }),
  useDeleteConnector: () => ({ mutate: state.remove, isPending: false }),
  useStartOAuth: () => ({ mutate: state.startOAuth, isPending: false }),
  useSaveConnector: () => ({ mutate: vi.fn(), isPending: false }),
}))

describe('ConnectorsCard', () => {
  beforeEach(() => vi.clearAllMocks())

  it('lists connectors with status, account and last error', () => {
    render(<ConnectorsCard />)
    const [drive, github] = screen.getAllByTestId('connector-row')
    expect(within(drive).getByText('sourcesBatch.statusNeedsAuth')).toBeInTheDocument()
    expect(within(github).getByText('sourcesBatch.statusError')).toBeInTheDocument()
    expect(within(github).getByText('Bad credentials')).toBeInTheDocument()
    expect(within(github).getByText('sourcesBatch.account')).toBeInTheDocument()
    // Only OAuth connectors get an Authorize button.
    expect(within(github).queryByRole('button', { name: 'sourcesBatch.authorize' })).not.toBeInTheDocument()
  })

  it('starts OAuth with this page as the redirect and follows the provider link', () => {
    const assign = vi.fn()
    vi.stubGlobal('location', { ...window.location, origin: 'https://notebook.example.test', assign })
    state.startOAuth.mockImplementation((_vars, options) =>
      options.onSuccess({ authorization_url: 'https://accounts.example.test/auth?x=1' })
    )
    render(<ConnectorsCard />)
    const [drive] = screen.getAllByTestId('connector-row')
    fireEvent.click(within(drive).getByRole('button', { name: 'sourcesBatch.authorize' }))
    expect(state.startOAuth).toHaveBeenCalledWith(
      {
        id: 'connector:drive',
        redirectUri: 'https://notebook.example.test/settings/connectors/oauth',
      },
      expect.anything()
    )
    expect(assign).toHaveBeenCalledWith('https://accounts.example.test/auth?x=1')
    vi.unstubAllGlobals()
  })

  it('tests a connection and opens the edit form', () => {
    render(<ConnectorsCard />)
    const [, github] = screen.getAllByTestId('connector-row')
    fireEvent.click(within(github).getByRole('button', { name: 'sourcesBatch.testConnection' }))
    expect(state.test).toHaveBeenCalledWith('connector:gh')
    fireEvent.click(within(github).getByRole('button', { name: 'common.edit' }))
    expect(screen.getByText('sourcesBatch.editConnector')).toBeInTheDocument()
  })
})
